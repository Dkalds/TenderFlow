"""Tests del mantenimiento mensual: informe, simulacro y lo que avisa el healthcheck."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml
from pydantic import SecretStr

from config import settings
from db import informe_mensual as sql
from db import registros_mantenimiento as registros
from db import simulacro as sql_simulacro
from db.database import connect
from llm.budget import BudgetGuard
from observability.ops_events import flush_events, record_event
from scheduler import healthcheck, reprocesos
from scheduler.jobs import informe_mensual as informe
from scheduler.jobs.informe_mensual import Metrica
from scheduler.reparacion_protegida import Estado
from scripts import simulacro_restauracion as simulacro
from tests.escenarios import sembrar_licitacion
from tests.workflows_comun import runs_de_github

_AHORA = datetime(2026, 12, 2, 2, 41, tzinfo=UTC)
_WORKFLOW = Path(__file__).parents[1] / ".github/workflows/mantenimiento-mensual.yml"
_LOCAL = "postgresql://u:p@localhost:5432"


def _respuesta_https(*trozos: bytes) -> MagicMock:
    respuesta = MagicMock()
    respuesta.__enter__.return_value.iter_content.return_value = list(trozos)
    return respuesta


def test_repetir_un_periodo_lo_reescribe_y_se_compara_con_el_anterior(tmp_db) -> None:
    registros.registrar(registros.INFORME, "2026-10", ok=True, datos={"metricas": {"bd_mb": 10}})
    registros.registrar(registros.INFORME, "2026-11", ok=False)
    registros.registrar(registros.INFORME, "2026-11", ok=True, duracion_s=3.5)

    ultimo = registros.ultimo(registros.INFORME)
    anterior = registros.ultimo(registros.INFORME, antes_de="2026-11")

    assert ultimo is not None
    assert (ultimo.periodo, ultimo.ok, ultimo.duracion_s) == ("2026-11", True, 3.5)
    assert anterior is not None
    assert (anterior.periodo, anterior.datos) == ("2026-10", {"metricas": {"bd_mb": 10}})


# ── Informe ─────────────────────────────────────────────────────────────────


def _ingesta(hace: timedelta, status: str = "ok") -> None:
    inicio = _AHORA - hace
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs (run_id, started_at, ended_at, status) "
            "VALUES (%s, %s, %s, %s)",
            (
                inicio.isoformat(),
                inicio.isoformat(),
                (inicio + timedelta(hours=1)).isoformat(),
                status,
            ),
        )


def test_la_frescura_es_la_del_peor_momento_y_cuenta_el_tramo_abierto(tmp_db) -> None:
    desde = _AHORA - timedelta(days=30)
    assert sql.mayor_hueco_de_ingesta_horas(desde, _AHORA) is None

    _ingesta(timedelta(hours=60))
    _ingesta(timedelta(hours=50), "error")  # no refresca nada
    _ingesta(timedelta(hours=20))
    _ingesta(timedelta(days=40), "error")  # fuera de la ventana

    assert sql.pasadas_de_ingesta(desde) == (2, 3)
    assert sql.mayor_hueco_de_ingesta_horas(desde, _AHORA) == pytest.approx(40)
    con_tramo_abierto = sql.mayor_hueco_de_ingesta_horas(desde, _AHORA + timedelta(hours=40))
    assert con_tramo_abierto == pytest.approx(59)


def test_la_cobertura_de_importe_es_la_de_lo_abierto(tmp_db) -> None:
    filas = [("a", "PUB", 100.0), ("b", "PUB", None), ("c", "RES", None), ("d", "ADJ", 5.0)]
    for id_externo, estado, importe in filas:
        sembrar_licitacion(id_externo, "Sintética", estado=estado, importe=importe)

    assert sql.cobertura_de_importe() == (1, 2)


def test_cuenta_los_eventos_de_su_tipo_en_la_ventana(tmp_db) -> None:
    record_event("mv_canonicas_refresh", value=1)
    record_event("mv_canonicas_refresh", value=1)
    record_event("turno_relanzado", value=5, detail="scrape-daily.yml")
    flush_events()

    hace_nada = datetime.now(UTC) - timedelta(minutes=5)
    assert sql.eventos_desde("mv_canonicas_refresh", hace_nada) == 2
    assert sql.eventos_desde("turno_relanzado", hace_nada) == 1
    assert sql.eventos_desde("turno_relanzado", hace_nada + timedelta(hours=1)) == 0
    assert sql.tamano_bd_bytes() > 0


def test_lo_que_no_se_midio_sale_sin_medir_y_lo_que_esta_fuera_primero() -> None:
    anterior = registros.Registro("2026-10", _AHORA, True, None, {"metricas": {"bd_mb": 8584}})
    asunto, texto, html = informe.componer(
        "2026-11",
        [
            Metrica("bd_mb", "Tamaño de la base", 12610, "MB"),
            Metrica("render_usd", "Factura de Render", None, nota="panel <Billing>"),
            Metrica("frescura", "Frescura", 40.5, "h", "≤ 36 h", False),
        ],
        anterior,
    )

    assert asunto == "Outvey 2026-11: 1 fuera de objetivo"
    assert [li for li in texto.splitlines() if li][1:] == [
        "Frescura | 40,5 h | ≤ 36 h | FUERA",
        "Tamaño de la base | 12.610 MB | +4.026",
        "Factura de Render | sin medir | panel <Billing>",
    ]
    assert "Comparado con 2026-10" in html
    assert "panel &lt;Billing&gt;" in html


@pytest.mark.parametrize(
    ("gasto", "valor", "cumple"),
    [(0.0, None, None), (12.345, 12.35, True), (80.0, 80.0, False)],
)
def test_el_gasto_llm_es_el_del_mes_que_cierra_y_a_cero_no_se_da_por_gratis(
    monkeypatch, gasto: float, valor: float | None, cumple: bool | None
) -> None:
    claves: list[str] = []
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 50.0)
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:1/0")
    monkeypatch.setattr(
        BudgetGuard, "spent", lambda self, ventana: claves.append(self._key(ventana)) or gasto
    )

    (metrica,) = informe._gasto_llm(informe._mes_cerrado(_AHORA))

    assert (metrica.valor, metrica.cumple) == (valor, cumple)
    assert claves[0].endswith(":monthly:2026-11")


def test_el_informe_cuenta_lo_que_no_se_pudo_reparar(tmp_db) -> None:
    (sin_empezar,) = informe._reparaciones()
    assert (sin_empezar.valor, sin_empezar.nota) == (None, "ninguna ha empezado")

    # La 9 aún tiene su segundo intento pendiente: no cuenta.
    estado = Estado(contadas=13263, ensayada=True, apartadas={"7": 2, "8": 2, "9": 1})
    registros.registrar(registros.REPARACION, "separar-empresas:v1", ok=True, datos=asdict(estado))
    metricas = {m.clave: m for m in informe.medir(_AHORA)}
    medida = metricas["reparaciones_apartadas"]
    assert (medida.valor, medida.cumple) == (2, None)
    assert medida.nota == "separar-empresas:v1: 2 de 13263"

    estado = Estado(contadas=13263, descartada=True)
    registros.registrar(registros.REPARACION, "separar-empresas:v1", ok=False, datos=asdict(estado))
    (descartada,) = informe._reparaciones()
    assert descartada.nota == "separar-empresas:v1: descartada, 13263 sin arreglar"
    assert descartada.valor == 13263


def test_el_informe_cuenta_lo_que_no_se_pudo_releer(tmp_db) -> None:
    ausentes, sin_corregir, sin_empezar = informe._relecturas()
    assert (ausentes.valor, ausentes.nota) == (None, "")
    assert (sin_corregir.valor, sin_corregir.nota) == (None, "")
    assert (sin_empezar.valor, sin_empezar.nota) == (None, "ninguna ha empezado")

    placsp = {
        "en_curso": "2025-04",
        "saltados": ["2025-02"],
        "ausentes": {"2025-04": 3},
        "fallos": {"2025-04": 1},
    }
    for nombre, estado in (
        ("relectura-placsp", placsp),
        ("relectura-ted", {"en_curso": "2026-06", "descartada": True}),
        ("relectura-pscp", {}),
    ):
        registros.registrar(registros.RELECTURA, nombre, ok=True, datos=estado)
    medidas = {m.clave: m for m in informe.medir(_AHORA)}
    assert medidas["relecturas_ausentes"].valor == 3
    assert "relectura-placsp: 2025-04 (3)" in medidas["relecturas_ausentes"].nota
    medida = medidas["relecturas_sin_leer"]
    assert medida.valor == 2
    assert medida.nota == (
        "relectura-placsp: va por 2025-04, saltados 2025-02; relectura-ted: descartada en 2026-06"
    )

    reprocesos._guardar("relectura-placsp", completada=99)
    pscp = {"en_curso": "entera", "repetidos": {"entera": 112}}
    registros.registrar(registros.RELECTURA, "relectura-pscp", ok=True, datos=pscp)
    _, sin_corregir, sin_leer = informe._relecturas()
    assert sin_leer.nota.startswith("relectura-placsp: terminada, saltados 2025-02; ")
    assert (sin_corregir.valor, sin_corregir.nota) == (
        113,
        "con varias filas sin lote, relectura-pscp: entera (112); "
        "con fallos, relectura-placsp: 2025-04 (1)",
    )


def test_la_factura_de_vercel_suma_los_cargos_y_sin_token_no_se_mide(monkeypatch) -> None:
    cierre = informe._mes_cerrado(_AHORA)
    assert informe._vercel(cierre)[0].valor is None

    monkeypatch.setattr(settings, "VERCEL_TOKEN", SecretStr("t0k3n"))
    monkeypatch.setattr(settings, "VERCEL_TEAM_ID", "team_x")
    respuesta = _respuesta_https(b'{"BilledCost": 12.5}\n{"Bill', b'edCost": "7.25"}\n')
    with patch.object(informe, "pinned_https_request", return_value=respuesta) as peticion:
        assert informe._vercel(cierre)[0].valor == 19.75
    assert "from=2026-11-01T00:00:00Z&to=2026-12-01T00:00:00Z" in peticion.call_args.args[1]


def test_los_minutos_de_runner_recorren_las_paginas(monkeypatch) -> None:
    run = {
        "status": "completed",
        "run_started_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:30:00Z",
    }
    en_marcha = run | {"status": "in_progress"}

    def listar(_repo: str, workflow: str, *, pagina: int, **_kw: Any) -> tuple[int, list[Any]]:
        if workflow != "scrape-daily.yml":
            return 0, []
        return 101, [run] * 100 if pagina == 1 else [run, en_marcha]

    monkeypatch.setattr(informe, "listar_runs", listar)
    assert informe._minutos_de_runner("a/b", "t", _AHORA) == 101 * 30

    monkeypatch.setattr(informe, "listar_runs", lambda *a, **k: None)
    assert informe._minutos_de_runner("a/b", "t", _AHORA) is None


def test_los_sondeos_del_informe_son_los_programados(monkeypatch) -> None:
    """Los de un PR no mueven ni el porcentaje ni el número."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "a/b")
    monkeypatch.setenv("GITHUB_TOKEN", "t0k3n")
    comun = {"id": 1, "status": "completed", "created_at": "2026-12-01T00:00:00Z"}
    comun |= {"run_started_at": None}
    runs = [
        *[comun | {"event": "pull_request", "conclusion": "failure"}] * 50,
        *[comun | {"event": "schedule", "conclusion": "success"}] * 9,
        comun | {"event": "workflow_dispatch", "conclusion": "failure"},
    ]

    def github(_metodo: str, url: str, **_kw: Any) -> MagicMock:
        return _respuesta_https(json.dumps(runs_de_github(url, runs)).encode())

    monkeypatch.setattr("shared.github_actions.pinned_https_request", github)

    sondeos = informe._github(_AHORA)[0]
    assert (sondeos.valor, sondeos.nota) == (90.0, "10 sondeos en el periodo")


def test_dos_pasadas_en_un_turno_no_tapan_el_que_se_perdio(monkeypatch, tmp_db) -> None:
    """Contando pasadas, un día con seis repartidas en cinco turnos daba cero perdidos."""
    ahora = datetime(2026, 12, 2, 0, 30, tzinfo=UTC)  # el turno de las 00:23 sigue abierto
    monkeypatch.setattr(informe, "VENTANA_DIAS", 1)
    horas = ["04:25", "12:30", "13:00", "14:53", "16:24", "20:23"]  # nada entre 08:23 y 12:23
    runs = [{"created_at": f"2026-12-01T{hora}:00Z"} for hora in horas]
    monkeypatch.setattr(informe, "listar_runs", lambda *a, **k: (len(runs), runs))

    perdidos = informe._turnos(ahora)[0]
    assert (perdidos.valor, perdidos.cumple, perdidos.nota) == (1, False, "de 5")

    monkeypatch.setattr(informe, "listar_runs", lambda *a, **k: None)
    sin_medir = informe._turnos(ahora)[0]
    assert (sin_medir.valor, sin_medir.cumple) == (None, None)


@pytest.mark.parametrize(("entrega", "codigo"), [(True, 0), (False, 1)])
def test_el_informe_entero_se_guarda_se_compara_y_se_envia(
    tmp_db, monkeypatch, entrega: bool, codigo: int
) -> None:
    """Contra la base real: una fuente rota no tumba el resto y el correo decide el código."""
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "alguien@example.com")
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(informe, "listar_runs", lambda *a, **k: None)
    monkeypatch.setattr(informe, "_vercel", MagicMock(side_effect=RuntimeError("proveedor caído")))
    registros.registrar(registros.INFORME, "2026-10", ok=True, datos={"metricas": {"bd_mb": 1}})

    with patch.object(informe.alerts, "enviar_email_transaccional", return_value=entrega) as correo:
        assert informe.main(_AHORA) == codigo

    assert correo.call_args.kwargs["to_addr"] == "alguien@example.com"
    assert "Comparado con 2026-10" in correo.call_args.kwargs["texto"]
    guardado = registros.ultimo(registros.INFORME)
    assert guardado is not None
    assert (guardado.periodo, guardado.ok) == ("2026-11", False)
    assert guardado.datos["metricas"]["bd_mb"] > 0
    assert {"llm_usd", "render_usd", "runner_min", "Vercel"} <= set(guardado.datos["sin_medir"])
    assert {"simulacro_dias", "Vercel"} <= set(guardado.datos["fuera_de_objetivo"])


# ── Healthcheck ─────────────────────────────────────────────────────────────


def _avisos(*, hay_corpus: bool = True) -> list[str]:
    warnings: list[str] = []
    with connect() as c:
        healthcheck._incorporar_mantenimiento(c, [], warnings, {}, hay_corpus=hay_corpus)
    return warnings


def _envejecer(tipo: str, edad: timedelta) -> None:
    with connect() as c:
        c.execute(
            "UPDATE registros_mantenimiento SET registrado_at = now() - %s WHERE tipo = %s",
            (edad, tipo),
        )


def test_avisa_si_nunca_hubo_simulacro_vencido_el_plazo_y_con_corpus(tmp_db, monkeypatch) -> None:
    """El primer cron es el día 2: hasta que venza el plazo no falta ninguno."""
    ahora = datetime.now(UTC)
    monkeypatch.setattr(registros, "SIMULACRO_DESDE", ahora - timedelta(days=46))
    assert _avisos() == ["simulacro_restauracion_nunca"]
    assert _avisos(hay_corpus=False) == []

    monkeypatch.setattr(registros, "SIMULACRO_DESDE", ahora - timedelta(days=44))
    assert _avisos() == []

    registros.registrar(registros.SIMULACRO, "2027-01-02T02:41:00+00:00", ok=False)
    assert _avisos() == ["simulacro_restauracion_fallido"]


def test_avisa_del_simulacro_viejo_y_del_fallido(tmp_db) -> None:
    registros.registrar(registros.SIMULACRO, "2026-10-02T02:41:00+00:00", ok=True)
    assert _avisos() == []

    _envejecer(registros.SIMULACRO, timedelta(days=46))
    assert _avisos() == ["simulacro_restauracion_viejo:46"]

    registros.registrar(registros.SIMULACRO, "2026-11-02T02:41:00+00:00", ok=False)
    assert _avisos() == ["simulacro_restauracion_viejo:46", "simulacro_restauracion_fallido"]


def test_avisa_del_vigia_que_dejo_de_funcionar(tmp_db) -> None:
    registros.registrar(registros.SIMULACRO, "2026-11-02T02:41:00+00:00", ok=True)
    registros.registrar(registros.VIGIA, registros.ULTIMA, ok=True)
    assert _avisos() == []

    _envejecer(registros.VIGIA, timedelta(hours=3))
    assert _avisos() == ["vigia_turnos_parado:3.0h"]

    # Sigue corriendo y fallando: la fecha que cuenta es la de la última buena.
    registros.registrar(registros.VIGIA, registros.ULTIMO_FALLO, ok=False)
    assert _avisos() == ["vigia_turnos_parado:3.0h"]


def test_avisa_del_vigia_que_nunca_ha_tenido_una_ronda_buena(tmp_db) -> None:
    """Un token de otro repositorio o caducado desde el primer día."""
    registros.registrar(registros.SIMULACRO, "2026-11-02T02:41:00+00:00", ok=True)
    assert _avisos() == []

    registros.registrar(registros.VIGIA, registros.ULTIMO_FALLO, ok=False)
    assert _avisos() == ["vigia_turnos_sin_ronda_buena"]

    _envejecer(registros.VIGIA, timedelta(hours=3))  # le quitaron el token: ya no corre
    assert _avisos() == []


def test_sin_la_tabla_el_healthcheck_sigue(tmp_db) -> None:
    """El código llega antes que ``v217``: no puede tumbar el informe."""
    with connect() as c:
        c.execute("ALTER TABLE registros_mantenimiento RENAME TO otra")
    try:
        info: dict[str, object] = {}
        avisos: list[str] = []
        with connect() as c:
            healthcheck._incorporar_mantenimiento(c, [], avisos, info, hay_corpus=True)
            assert c.execute("SELECT 1").fetchone()[0] == 1
        assert "mantenimiento_error" in info
        assert avisos == ["mantenimiento_no_medido"]
    finally:
        with connect() as c:
            c.execute("ALTER TABLE otra RENAME TO registros_mantenimiento")


# ── Simulacro ───────────────────────────────────────────────────────────────

#: Columnas de rastro que sí viajan: sin las marcas de duplicado no se reconstruye
#: `licitaciones_canonicas`. En producción son 4 filas con un número, sin correos.
_RASTRO_ADMITIDO = {("licitaciones_duplicados", "resolved_by")}


def test_no_se_copian_filas_de_personas_ni_de_clientes(tmp_db) -> None:
    """Sobre el esquema real: solo mercado, y nada que cuelgue de algo excluido."""
    with connect() as c:
        estructura = sql_simulacro.leer_estructura(c)
        # ``ml_feedback.user_id`` no tiene clave foránea: hay que mirar las columnas.
        columnas = c.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            r"AND column_name ~ '(^|_)(user_id|user_key|email|by)$'"
        ).fetchall()
    con_datos = simulacro.tablas_con_datos(estructura)

    assert {"licitaciones", "adjudicaciones", "documentos", "alembic_version"} <= con_datos
    prohibidas = {"users", "organizations", "api_keys", "sessions", "audit_log", "favorites"}
    assert not prohibidas & con_datos
    assert not {"documento_chunks", "documento_pages", "licitacion_tecnologia_score"} & con_datos
    for origen, destino in estructura.claves_foraneas:
        assert origen not in con_datos or destino in con_datos, (origen, destino)

    rastro = {(str(t), str(col)) for t, col in columnas}
    assert ("ml_feedback", "user_id") in rastro
    assert {(t, col) for t, col in rastro if t in con_datos} == _RASTRO_ADMITIDO


def test_la_foto_y_las_vistas_se_leen_de_una_base_real(tmp_db) -> None:
    sembrar_licitacion(
        "a",
        "Servicio sintético de mantenimiento de aplicaciones",
        inclusion_reason="cpv_ti_universe",
        fecha_extraccion="2026-12-01T00:00:00+00:00",
    )

    foto = sql_simulacro.en_origen(lambda c: sql_simulacro.fotografiar(c, ["licitaciones"]))
    assert foto.filas == {"licitaciones": 1}
    assert foto.ultima_extraccion is not None
    assert foto.ultima_extraccion.startswith("2026-12-01")

    with connect() as c:
        medidas = sql_simulacro.refrescar_vistas(c)
        llenas = sql_simulacro.vistas_con_filas(c)
    assert {"licitaciones_canonicas", "empresas_agregados"} <= set(medidas)
    assert "licitaciones_canonicas" in llenas
    assert "empresas_agregados" not in llenas


def _estructura(**campos: tuple[str, ...]) -> sql_simulacro.Estructura:
    vacia: dict[str, Any] = dict.fromkeys(("tablas", "claves_foraneas", "extensiones", "roles"), ())
    return sql_simulacro.Estructura(**(vacia | campos))


def test_el_destino_recibe_solo_los_roles_que_le_faltan(tmp_db) -> None:
    ejecutadas: list[str] = []
    with connect() as c:
        actual = c.execute("SELECT current_user").fetchone()[0]

        def execute(consulta: str) -> Any:
            return (
                c.execute(consulta)
                if consulta.startswith("SELECT")
                else ejecutadas.append(consulta)
            )

        sql_simulacro.preparar_destino(
            SimpleNamespace(execute=execute),  # type: ignore[arg-type]
            _estructura(extensiones=("vector",), roles=("public", actual, "rol_que_no_existe")),
        )

    assert ejecutadas == [
        'CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA public',
        'CREATE ROLE "rol_que_no_existe" NOLOGIN',
    ]


def test_una_tabla_sin_clasificar_no_viaja() -> None:
    estructura = _estructura(tablas=("licitaciones", "recien_creada", "users"))
    assert simulacro.tablas_con_datos(estructura) == {"licitaciones"}


def _foto(filas: dict[str, int], **cambios: Any) -> sql_simulacro.Foto:
    base: dict[str, Any] = {"revision": "v217", "ultima_extraccion": "2026-12-01T00:00:00"}
    return sql_simulacro.Foto(filas=filas, **(base | cambios))


def test_comparar_tolera_la_ingesta_y_ve_lo_que_falta() -> None:
    origen = _foto({"licitaciones": 100_000, "lotes": 5})

    assert simulacro.comparar(origen, _foto({"licitaciones": 100_150, "lotes": 5})) == []
    assert simulacro.comparar(origen, _foto({"licitaciones": 90_000, "lotes": 0})) == [
        "licitaciones: 90000 filas de 100000",
        "lotes: 0 filas de 5",
    ]
    distinta = _foto(dict(origen.filas), revision="v216", ultima_extraccion="2026-11-01T00:00:00")
    assert len(simulacro.comparar(origen, distinta)) == 2


@pytest.mark.parametrize(
    ("origen", "destino", "motivo"),
    [
        (f"{_LOCAL}/produccion", "postgresql://u:p@db.example.com:5432/simulacro", "local"),
        (f"{_LOCAL}/produccion", f"{_LOCAL}/produccion", "la misma base"),
        ("postgresql://u:p@pooler.example.com:6543/postgres", f"{_LOCAL}/simulacro", "6543"),
    ],
    ids=["destino-remoto", "la-misma-base", "pooler-de-transaccion"],
)
def test_no_se_copia_entre_bases_que_no_valen(origen: str, destino: str, motivo: str) -> None:
    with pytest.raises(SystemExit, match=motivo):
        simulacro.comprobar_destino(origen, destino)


def test_los_errores_que_se_publican_no_llevan_valores() -> None:
    stderr = (
        'pg_restore: error: COPY failed for table "empresas": ERROR:  duplicate key\n'
        "DETAIL:  Key (nif)=(X0000000T) already exists.\n"
        'CONTEXT:  COPY empresas, line 3: "X0000000T\tPersona Inventada"\n'
        "pg_restore: error: could not execute query: Key (nif)=(X0000000T)\n"
    )
    publicado = simulacro._sin_datos(stderr)

    assert 'COPY failed for table "empresas"' in publicado
    assert "X0000000T" not in publicado
    assert "Persona" not in publicado


def _copia(fecha: str, estado: str = "COMPLETED") -> dict[str, str]:
    return {"inserted_at": fecha, "status": estado}


@pytest.mark.parametrize(
    ("cuerpo", "estado"),
    [
        ({"backups": [_copia("2026-12-01T03:00:00Z")]}, "recientes"),
        ({"backups": [_copia("2026-11-20T03:00:00Z")]}, "viejas"),
        ({"backups": [_copia("2026-12-01T03:00:00Z", "FAILED")], "pitr_enabled": False}, "ninguna"),
        (
            {"physical_backup_data": {"latest_physical_backup_date_unix": _AHORA.timestamp()}},
            "recientes",
        ),
        (["otra forma"], "sin_medir"),
    ],
)
def test_las_copias_de_supabase_se_leen_o_se_declaran_sin_medir(cuerpo: Any, estado: str) -> None:
    origen = f"postgresql://postgres.{'a' * 20}:p@pooler.example.com:5432/postgres"
    respuesta = _respuesta_https(json.dumps(cuerpo).encode())
    with patch.object(simulacro, "pinned_https_request", return_value=respuesta):
        assert simulacro.copias_del_proveedor(origen, "t0k3n", _AHORA)["estado"] == estado


def test_sin_token_las_copias_de_supabase_no_se_miden() -> None:
    assert simulacro.copias_del_proveedor("postgresql://u@localhost/x", "", _AHORA) == {
        "estado": "sin_medir",
        "motivo": "falta SUPABASE_ACCESS_TOKEN",
    }


def test_un_fallo_corta_el_simulacro_y_queda_anotado_sin_su_mensaje() -> None:
    """El mensaje de psycopg puede citar valores: se publica la fase y el tipo."""
    with patch.object(sql_simulacro, "en_origen", side_effect=ValueError("X0000000T")):
        fallos, datos = simulacro.simular("postgresql://a/b", "postgresql://localhost/c")

    assert fallos == ["leer_origen: ValueError"]
    assert "leer_origen" in datos["fases_s"]  # type: ignore[operator]


def test_el_postgres_del_simulacro_no_escribe_filas_en_el_log_del_job() -> None:
    servicio = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["simulacro"]
    args = servicio["services"]["postgres"]["env"]["POSTGRES_INITDB_ARGS"]
    assert "log_min_messages=fatal" in args


def test_sin_donde_anotarlo_no_copia_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_URL", SecretStr("postgresql://u:p@db.example/prod"))
    monkeypatch.setenv("SIMULACRO_DATABASE_URL", f"{_LOCAL}/simulacro")
    with (
        patch.object(registros, "ultimo", side_effect=RuntimeError("falta la tabla")),
        patch.object(simulacro, "simular") as simular,
        pytest.raises(RuntimeError, match="falta la tabla"),
    ):
        simulacro.main()
    simular.assert_not_called()
