"""Los umbrales que recuerdan (``services/recalibracion_verdad.py``, ADR-049).

Lo que importa es la segunda mitad: que la recalibración sola no pueda tapar un dato que
empeora. Cada caso es una serie diaria de (filas malas, filas miradas).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from db import registros_mantenimiento as registros
from db.database import connect
from scheduler import reprocesos
from scheduler.jobs import informe_mensual
from services import recalibracion_verdad as memoria
from services.verdad_dominio import UMBRAL_IMPORTE_SIN_TIPO, UMBRAL_UTE, UMBRALES_FECHA_LIMITE

UTE = replace(UMBRAL_UTE, medido=1.0, fecha="2026-01-01")
_DIA_1 = date(2026, 2, 1)


def _ute(malas: int, total: int) -> dict[str, object]:
    return {
        "ute": {
            "pct_filas_afectadas": round(100.0 * malas / total, 2),
            "filas_afectadas": malas,
            "total_filas": total,
        }
    }


def _simular(
    dias: Iterable[tuple[int, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[memoria.Estado, list[tuple[int, str]]]:
    """Pasa la auditoría un día tras otro. Devuelve el estado final y (día, aviso)."""
    monkeypatch.setattr("services.verdad_dominio.UMBRAL_UTE", UTE)
    monkeypatch.setattr(memoria, "TODOS_LOS_UMBRALES", (UTE,))
    guardados: dict[str, memoria.Estado] = {}
    avisos: list[tuple[int, str]] = []
    for n, (malas, total) in enumerate(dias):
        dia = (_DIA_1 + timedelta(days=n)).isoformat()
        guardados, nuevos = memoria.repasar(_ute(malas, total), guardados, dia)
        avisos += [(n, a) for a in nuevos]
    return guardados[UTE.nombre], avisos


ANTES = [(1_000, 100_000)] * 10


def test_una_purga_recalibra_a_la_semana_y_avisa_una_vez_por_cambio(monkeypatch) -> None:
    # Se van 80.000 filas buenas: las malas son las mismas y el porcentaje sube a 5.
    estado, avisos = _simular(ANTES + [(1_000, 20_000)] * 20, monkeypatch)

    assert [n for n, _ in avisos] == [10, 16]
    assert "cambió el corpus" in avisos[1][1] and "1000 filas malas de 100000" in avisos[1][1]
    assert (estado.medido, estado.fuera_desde) == (5.0, None)
    assert estado.aflojado == "2026-02-17"


@pytest.mark.parametrize(
    "despues",
    [
        pytest.param([(3_000, 100_000)] * 40, id="mas filas malas en el mismo corpus"),
        pytest.param([(3_000, 130_000)] * 40, id="el corpus crece y con peor porcentaje"),
        pytest.param([(1_500, 20_000)] * 40, id="purga que coincide con mas filas malas"),
        pytest.param(
            [(400 + 20 * n, 20_000) for n in range(30)], id="purga y luego empeora poco a poco"
        ),
        pytest.param([(1_000, 90_000), (1_200, 90_000)] * 20, id="el corpus apenas cambio"),
        # Reparado a 300, 900 filas malas ya no son «las de antes», aunque sean menos de 1.000.
        pytest.param(
            [(300, 100_000)] * 5 + [(900, 50_000)] * 30, id="reparacion y luego purga con defecto"
        ),
        # La purga se lleva malas y buenas, y el defecto las repone antes de quitar el 20 %.
        pytest.param(
            [(min(650 + 30 * n, 990), max(int(100_000 * 0.98**n), 78_000)) for n in range(1, 40)],
            id="purga por tandas con defecto creciente",
        ),
    ],
)
def test_si_el_dato_empeora_nunca_recalibra(despues, monkeypatch) -> None:
    estado, avisos = _simular(ANTES + despues, monkeypatch)

    assert estado.medido == UTE.medido
    assert estado.fuera_desde is not None
    assert not [a for _, a in avisos if "ajustado" in a]
    # Uno al salirse y, como mucho, otro cada vez que se dobla: no uno al día.
    assert 1 <= len(avisos) <= 3


def test_tras_recalibrar_el_corpus_de_antes_no_justifica_otro_ajuste(monkeypatch) -> None:
    estado, avisos = _simular(
        ANTES + [(400, 20_000)] * 10 + [(700, 20_000)] * 20,
        monkeypatch,
    )

    # 2 % se ajusta; subir después a 3,5 % sin otra purga es empeorar, aunque 700 siga
    # por debajo de las 1.000 de antes.
    assert estado.medido == 2.0
    assert estado.fuera_desde == "2026-02-21"
    assert [n for n, _ in avisos] == [10, 16, 20]


@pytest.mark.parametrize(
    ("serie", "aviso"),
    [
        (ANTES + [(1_000, 20_000)] * 7, "límite ajustado de 1.1 a 5.5"),
        ([(2_000, 100_000)] + [(1_000, 100_000)] * 3, "de vuelta en rango"),
    ],
)
def test_un_cambio_que_no_se_aviso_se_decide_otra_vez(serie, aviso, monkeypatch) -> None:
    ayer, _ = _simular(serie[:-1], monkeypatch)
    hoy, avisos = _simular(serie, monkeypatch)
    assert aviso in avisos[-1][1]

    guardados = memoria.sin_avisar({UTE.nombre: hoy}, {UTE.nombre: ayer})
    manana = (_DIA_1 + timedelta(days=len(serie))).isoformat()
    nuevos, otra_vez = memoria.repasar(_ute(*serie[-1]), guardados, manana)

    assert aviso in otra_vez[0]
    assert nuevos[UTE.nombre].fuera_desde is None


def test_la_mejora_endurece_sola_y_sin_correo(monkeypatch) -> None:
    estado, avisos = _simular([(200, 100_000)] * 7, monkeypatch)

    assert (estado.medido, avisos) == (0.2, [])
    # Lo que ayer cabía en el límite de partida, ya no.
    _, avisos = _simular([(200, 100_000)] * 7 + [(900, 100_000)], monkeypatch)
    assert [n for n, _ in avisos] == [7]


def test_volver_exige_tres_dias_y_doblarse_avisa_otra_vez(monkeypatch) -> None:
    malas = [1_000, 2_000, 2_100, 1_000, 2_000, 4_000, 1_000, 1_000, 1_000, 1_000]
    _, avisos = _simular([(m, 100_000) for m in malas], monkeypatch)

    assert [n for n, _ in avisos] == [1, 5, 8]
    assert "Peor que en el último aviso" in avisos[1][1]
    assert "de vuelta en rango" in avisos[2][1]


def test_un_porcentaje_alto_avisa_al_acercarse_al_tope() -> None:
    """Un 72 % no puede doblarse: avisa a la mitad de lo que le falta para el 100."""
    placsp = replace(UMBRALES_FECHA_LIMITE["placsp"], medido=60.0)
    estado, avisados = None, []
    for n, valor in enumerate([72.0, 80.0, 86.0, 92.0, 93.0, 100.0, 100.0]):
        medida = memoria.Medida(placsp, valor, "x")
        estado, aviso = memoria.decidir(medida, estado, (_DIA_1 + timedelta(days=n)).isoformat())
        if aviso:
            avisados.append(valor)
    assert avisados == [72.0, 86.0, 93.0, 100.0]


def test_lo_que_se_repara_o_es_un_objetivo_no_se_afloja() -> None:
    def ajustes(umbral, malas: Sequence[int]) -> list[str]:
        estado, salida = None, []
        for n, (m, total) in enumerate(zip(malas, [100_000] * 10 + [20_000] * 20, strict=True)):
            valor = 100.0 * m / total if umbral.margen_pct else float(m)
            medida = memoria.Medida(umbral, valor, "x", m, total)
            estado, aviso = memoria.decidir(
                medida, estado, (_DIA_1 + timedelta(days=n)).isoformat()
            )
            salida.append(aviso or "")
        return [a for a in salida if "ajustado" in a]

    placsp = replace(UMBRALES_FECHA_LIMITE["placsp"], medido=1.0)
    assert ajustes(UTE, [1_000] * 30)
    assert not ajustes(placsp, [1_000] * 30)
    assert not ajustes(UMBRAL_IMPORTE_SIN_TIPO, [0] * 10 + [5] * 20)


def test_repetir_el_mismo_dia_no_cuenta_dos_veces() -> None:
    guardados: dict[str, memoria.Estado] = {}
    for _ in range(10):
        guardados, _avisos = memoria.repasar(_ute(100, 100_000), guardados, "2026-02-01")

    [estado] = guardados.values()
    assert (len(estado.muestras), estado.medido) == (1, UMBRAL_UTE.medido)


def test_un_valor_mas_reciente_en_el_codigo_manda() -> None:
    # También con la misma fecha: quien recalibra escribe la de hoy.
    for fecha in ("2026-02-01", UMBRAL_UTE.fecha):
        guardado = memoria.Estado(5.0, fecha)
        assert memoria.vigentes({UMBRAL_UTE.nombre: guardado})[UMBRAL_UTE.nombre] == UMBRAL_UTE

    guardado = replace(guardado, fecha="2027-02-01")
    assert memoria.vigentes({UMBRAL_UTE.nombre: guardado})[UMBRAL_UTE.nombre].medido == 5.0


def test_una_seccion_sin_medir_avisa_cada_dia() -> None:
    datos = {"ute": {"error": "statement timeout"}}
    for dia in ("2026-02-01", "2026-02-02"):
        assert memoria.repasar(datos, {}, dia)[1] == [
            "sección 'ute' no pudo medirse: statement timeout"
        ]


# ── Con BD ──────────────────────────────────────────────────────────────────


def _fuera(nombre: str, desde: str | None, aflojado: str | None = None) -> None:
    estado = memoria.Estado(
        1.0, "2027-01-01", (memoria.Muestra("2027-01-01", 2.0, 3, 4),), desde, 2.0, aflojado
    )
    memoria.guardar({nombre: estado})
    assert memoria.estados()[nombre] == estado


def test_el_aviso_se_manda_una_vez_y_se_recuerda(tmp_db, monkeypatch) -> None:
    from scripts import audit_domain_truth as auditoria

    enviados: list[str] = []
    salidas = ["fallida", "suprimida_nivel"]

    def _notify(*_a: object, body: str, **_k: object) -> str:
        enviados.append(body)
        return salidas.pop(0) if salidas else "enviada"

    monkeypatch.setattr("observability.notify", _notify)
    datos = _ute(50_000, 100_000)

    # Los dos primeros no salen: se repite hasta que uno sale, y solo entonces calla. Desde
    # cuándo falla sí se guarda, que es lo que mira la reparación.
    for avisados in (None, None, 50.0, 50.0):
        auditoria._alertar(datos, ["UTE"], memoria.estados())
        estado = memoria.estados()[UMBRAL_UTE.nombre]
        assert (estado.avisado, estado.fuera_desde is None) == (avisados, False)
    assert len(enviados) == 3
    assert len(set(enviados)) == 1

    # Sin memoria que leer no se calla: avisa de todo.
    auditoria._alertar(datos, ["UTE"], None)
    assert enviados[-1] == "- UTE"


def test_lo_que_mide_la_auditoria_de_verdad_se_guarda_y_se_vuelve_a_leer(tmp_db) -> None:
    from services.verdad_dominio import medir_bd

    nuevos, avisos = memoria.repasar(medir_bd(), {})
    memoria.guardar(nuevos)

    assert avisos == []
    assert memoria.estados() == nuevos
    assert {"ute/pct_filas_afectadas", "importe/filas_nuevas_sin_tipo"} <= set(nuevos)


def test_la_relectura_se_repite_una_vez_por_violacion(tmp_db) -> None:
    [placsp] = [r for r in reprocesos.REPROCESOS if r.nombre == "relectura-placsp"]
    hoy = datetime.now(UTC).date()
    reprocesos._guardar("relectura-placsp", completada=placsp.version)

    def acabo_hace(dias: int) -> None:
        with connect() as c:
            c.execute(
                "UPDATE ingestion_cursors SET updated_at = %s "
                "WHERE source = 'reproceso_relectura-placsp'",
                ((datetime.now(UTC) - timedelta(days=dias)).isoformat(),),
            )

    acabo_hace(10)
    assert reprocesos._pendiente(placsp) is None

    _fuera("fecha_limite/placsp", (hoy - timedelta(days=9)).isoformat())
    assert reprocesos._pendiente(placsp) == ""

    # Ya se releyó después de salirse: otra vez no lo va a arreglar.
    acabo_hace(8)
    assert reprocesos._pendiente(placsp) is None


def test_el_informe_mensual_dice_que_esta_fuera_y_que_se_ajusto(tmp_db) -> None:
    cierre = datetime(2027, 1, 31, 23, 59, 59, tzinfo=UTC)
    [sin_nada] = informe_mensual._verdad_del_dato(cierre)
    assert (sin_nada.valor, sin_nada.cumple) == (None, None)

    _fuera(UMBRAL_UTE.nombre, "2027-01-05")
    _fuera("fecha_limite/pscp", None, "2027-01-20")
    _fuera("fecha_limite/ted", None, "2026-12-20")

    [linea] = informe_mensual._verdad_del_dato(cierre)
    assert (linea.valor, linea.cumple) == (1, False)
    assert linea.nota == (
        "ute/pct_filas_afectadas desde el 2027-01-05; "
        "fecha_limite/pscp ajustado el 2027-01-20 porque cambió el corpus"
    )
    assert not registros.leer(registros.UMBRAL, UMBRAL_UTE.nombre).ok
