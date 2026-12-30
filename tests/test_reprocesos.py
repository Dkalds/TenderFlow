"""Ciclo de un reproceso versionado contra Postgres (scheduler/reprocesos.py)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from unittest.mock import patch

import pytest

from scheduler.reprocesos import REPROCESOS, Avance, Reproceso, correr, terminado


@pytest.fixture
def bd(tmp_db):
    return tmp_db[0]


def _de_tres_trozos(vistos: list[str]) -> Callable[[str], Avance]:
    def trozo(cursor: str) -> Avance:
        vistos.append(cursor)
        n = int(cursor or 0) + 1
        return Avance(str(n), n == 3, {"filas": 10})

    return trozo


def _registro(
    trozo: Callable[[str], Avance],
    version: int = 1,
    repetir_si: Callable[[], bool] | None = None,
    nombre: str = "prueba",
) -> tuple[Reproceso, ...]:
    return (
        Reproceso(
            nombre=nombre,
            version=version,
            hecha_al_estrenar=1,
            trozo=trozo,
            regla=(),
            huella="",
            repetir_si=repetir_si,
        ),
    )


def _correr(registro: tuple[Reproceso, ...], **kw) -> bool:
    kw = {"presupuesto_s": 60.0, "ceder": lambda: False, **kw}
    return correr(registro=registro, **kw)


def test_al_estrenarse_no_reprocesa_lo_que_ya_estaba_hecho(bd) -> None:
    vistos: list[str] = []
    assert _correr(_registro(_de_tres_trozos(vistos)))
    assert vistos == []
    assert bd.get_cursor("reproceso_prueba")["last_modified"] == "1"


def test_subir_la_version_reprocesa_por_trozos_una_sola_vez(bd) -> None:
    vistos: list[str] = []
    trozo = _de_tres_trozos(vistos)
    _correr(_registro(trozo))
    _correr(_registro(trozo, version=2))
    assert vistos == ["", "1", "2"]
    _correr(_registro(trozo, version=2))
    assert vistos == ["", "1", "2"]


def test_sin_tiempo_sigue_la_noche_siguiente_desde_el_cursor(bd) -> None:
    vistos: list[str] = []
    trozo = _de_tres_trozos(vistos)
    # Cada lectura del reloj adelanta 10 s: con 45 no caben los tres trozos.
    pasos: Iterator[int] = count(step=10)
    _correr(_registro(trozo, version=2), presupuesto_s=45.0, reloj=lambda: float(next(pasos)))
    assert vistos == ["", "1"]
    _correr(_registro(trozo, version=2))
    assert vistos == ["", "1", "2"]


def test_una_version_nueva_a_mitad_de_otra_empieza_desde_el_principio(bd) -> None:
    vistos: list[str] = []
    trozo = _de_tres_trozos(vistos)
    pasos: Iterator[int] = count(step=10)
    _correr(_registro(trozo, version=2), presupuesto_s=45.0, reloj=lambda: float(next(pasos)))
    vistos.clear()
    _correr(_registro(trozo, version=3))
    assert vistos == ["", "1", "2"]


def test_un_commit_anterior_no_deshace_ni_repite(bd) -> None:
    """ADR-041: con una migración pendiente corre código viejo, de versión menor."""
    vistos: list[str] = []
    trozo = _de_tres_trozos(vistos)
    _correr(_registro(trozo, version=3))
    vistos.clear()
    _correr(_registro(trozo, version=2))
    assert vistos == []
    assert bd.get_cursor("reproceso_prueba")["last_modified"] == "3"


def test_suelta_el_turno_cuando_llega_una_ingesta(bd) -> None:
    vistos: list[str] = []
    respuestas = iter([False, True])
    pasos: Iterator[int] = count(step=40)
    assert _correr(
        _registro(_de_tres_trozos(vistos), version=2),
        presupuesto_s=10_000.0,
        ceder=lambda: next(respuestas),
        reloj=lambda: float(next(pasos)),
    )
    assert vistos == []
    # Lo pendiente sigue pendiente.
    _correr(_registro(_de_tres_trozos(vistos), version=2))
    assert vistos == ["", "1", "2"]


def test_uno_que_falla_no_frena_a_los_demas_y_se_reintenta(bd) -> None:
    vistos: list[str] = []

    def roto(_cursor: str) -> Avance:
        raise RuntimeError("lector roto")

    registro = (
        *_registro(roto, version=2, nombre="roto"),
        *_registro(_de_tres_trozos(vistos), version=2, nombre="sano"),
    )
    with patch("scheduler.reprocesos.notify") as notify:
        assert _correr(registro) is False
    notify.assert_called_once()
    assert vistos == ["", "1", "2"]

    vistos.clear()
    assert _correr(_registro(_de_tres_trozos(vistos), version=2, nombre="roto"))
    assert vistos == ["", "1", "2"]


def test_el_nucleo_tipado_rellena_lo_que_falta_y_vuelve_si_deja_de_coincidir(bd) -> None:
    registro = tuple(r for r in REPROCESOS if r.nombre == "nucleo-tipado")

    def sombra() -> str:
        with bd.connect() as c:
            return str(c.execute("SELECT importe_num FROM licitaciones").fetchone()[0])

    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion, importe) "
            "VALUES ('L-1', 'Prueba', '2026-09-01T00:00:00+00:00', 1500)"
        )
    _correr(registro)
    assert sombra() == "1500.00"

    # Alguien cambia el importe sin pasar por el upsert.
    hace_diez_dias = datetime.now(UTC) - timedelta(days=10)
    with bd.connect() as c:
        c.execute("UPDATE licitaciones SET importe = 2000")
        c.execute("UPDATE ingestion_cursors SET updated_at = %s", (hace_diez_dias.isoformat(),))
    _correr(registro)
    assert sombra() == "1500.00"  # nadie lo ha medido todavía

    with bd.connect() as c:
        c.execute(
            "INSERT INTO ops_events (ts, event_type, value) "
            "VALUES (%s, 'nucleo_tipado_divergencias', 1)",
            (datetime.now(UTC).isoformat(),),
        )
    _correr(registro)
    assert sombra() == "2000.00"


def test_rehacer_repite_sin_subir_la_version_y_sigue_si_se_corta(bd) -> None:
    vistos: list[str] = []
    registro = _registro(_de_tres_trozos(vistos))
    _correr(registro)
    pasos: Iterator[int] = count(step=10)
    _correr(registro, rehacer="prueba", presupuesto_s=45.0, reloj=lambda: float(next(pasos)))
    assert vistos == ["", "1"]
    _correr(registro)  # la noche siguiente, ya sin `rehacer`
    assert vistos == ["", "1", "2"]


def test_rehacer_queda_apuntado_aunque_ceda_el_turno(bd) -> None:
    vistos: list[str] = []
    registro = _registro(_de_tres_trozos(vistos))
    _correr(registro, rehacer="prueba", ceder=lambda: True)
    assert vistos == []
    _correr(registro)
    assert vistos == ["", "1", "2"]


def test_el_que_se_repite_por_datos_espera_una_semana(bd) -> None:
    vistos: list[str] = []
    registro = _registro(_de_tres_trozos(vistos), repetir_si=lambda: True)
    _correr(registro)  # sin constancia de cuándo se hizo, y con trabajo: ya
    _correr(registro)
    assert vistos == ["", "1", "2"]

    vistos.clear()
    with bd.connect() as c:
        c.execute(
            "UPDATE ingestion_cursors SET updated_at = %s WHERE source = 'reproceso_prueba'",
            ((datetime.now(UTC) - timedelta(days=8)).isoformat(),),
        )
    _correr(registro)
    assert vistos == ["", "1", "2"]
    _correr(registro)
    assert vistos == ["", "1", "2"]


def test_empresas_espera_a_que_acabe_la_separacion(bd) -> None:
    a_medias = Avance("a medias", False, pausa=True)
    noches = [a_medias, a_medias, Avance("", True)]
    vistos: list[str] = []
    (separar,) = _registro(lambda _: noches.pop(0), version=2, nombre="separar")
    (empresas,) = _registro(_de_tres_trozos(vistos), version=2, nombre="empresas")
    registro = (separar, replace(empresas, despues_de="separar"))

    _correr(registro)
    assert vistos == []
    # Ni pidiéndolo a mano: enlazaría contratos a una ficha que aún mezcla empresas.
    _correr(registro, rehacer="empresas")
    assert vistos == []
    # La noche que termina la separación entra en la misma pasada.
    _correr(registro)
    assert vistos == ["", "1", "2"]


def test_terminado_mira_la_version_guardada(bd) -> None:
    assert not terminado("separar-empresas")
    bd.set_cursor("reproceso_separar-empresas", etag="1", last_modified="0")
    assert not terminado("separar-empresas")
    bd.set_cursor("reproceso_separar-empresas", etag=None, last_modified="1")
    assert terminado("separar-empresas")


@pytest.mark.parametrize(
    "reproceso",
    # Los dos mensuales descargan un ZIP por trozo: con la BD vacía salen por
    # `objetivo == 0` antes de descargar nada.
    REPROCESOS,
    ids=lambda r: r.nombre,
)
def test_cada_reproceso_registrado_corre_hasta_terminar(bd, reproceso: Reproceso) -> None:
    """El trozo real, contra el esquema real, sin nada que corregir."""
    # Con el que tiene que ir antes, si lo hay.
    registro = tuple(r for r in REPROCESOS if r.nombre in (reproceso.despues_de, reproceso.nombre))
    with patch("scheduler.reprocesos.notify"):
        assert _correr(registro, rehacer=reproceso.nombre)
    fila = bd.get_cursor(f"reproceso_{reproceso.nombre}")
    assert (fila["last_modified"], fila["etag"]) == (str(reproceso.version), None)


def test_ted_con_el_zip_caido_conserva_el_cursor_y_avisa(bd) -> None:
    """``run_connector`` captura el fallo de descarga: contaba como mes leído."""
    from db.dlq import list_unresolved

    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, url, fecha_extraccion) "
            "VALUES ('ted:1', 'x', 'ted', "
            "'https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion"
            "&idEvl=ABC%%3D%%3D', %s)",
            (datetime.now(UTC).isoformat(),),
        )
    registro = tuple(r for r in REPROCESOS if r.nombre == "reproceso-ted")
    with (
        patch("scraper.bulk_downloader.download_month", side_effect=ConnectionError("503")),
        patch("scheduler.reprocesos.notify") as notify,
    ):
        assert not _correr(registro, rehacer="reproceso-ted")

    assert notify.called
    fila = bd.get_cursor("reproceso_reproceso-ted")
    assert (fila["last_modified"], fila["etag"]) == ("0", "1")  # sigue en curso
    # El fallo es de esta lectura parcial, no del mes entero.
    mes = datetime.now(UTC).strftime("%Y%m")
    assert [f["fuente"] for f in list_unresolved()] == [f"ted_bulk_{mes}"]


def test_las_etiquetas_de_galicia_se_corrigen_al_estrenarse(bd) -> None:
    mezcla = "Consello de Contas de Galicia Sistema de contratación: Non aplica Tipo de"
    with bd.connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, created_at, "
            "updated_at) VALUES (1, %s, 'a', '', ''), (2, 'Consello de Contas', 'b', '', '')",
            (mezcla,),
        )
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, estado, organo_contratacion, "
            "organo_id, fecha_extraccion) VALUES (%s, 'x', %s, %s, %s, %s, '2026-12-01')",
            [
                ("galicia_rss:1", "galicia_rss", "EN CURSO ORGANO DE CONTRATACION: C", mezcla, 1),
                # Su «EJEC» salió de «Prazo execución acordo marco»: no se sabe el de verdad.
                ("galicia_rss:2", "galicia_rss", "EJEC", mezcla, 1),
                ("galicia_rss:3", "galicia_rss", "PUB", "Consello de Contas", 2),
                ("placsp:1", "placsp", "PUB", mezcla, 2),
            ],
        )
    registro = tuple(r for r in REPROCESOS if r.nombre == "etiquetas-galicia")

    assert _correr(registro)

    with bd.connect() as c:
        filas = c.execute(
            "SELECT id_externo, estado, organo_contratacion, organo_id FROM licitaciones ORDER BY 1"
        ).fetchall()
    assert [tuple(f) for f in filas] == [
        ("galicia_rss:1", "PUB", "Consello de Contas de Galicia", None),
        ("galicia_rss:2", None, "Consello de Contas de Galicia", None),
        ("galicia_rss:3", "PUB", "Consello de Contas", 2),
        ("placsp:1", "PUB", mezcla, 2),
    ]


def test_rehacer_el_importe_de_pscp_corrige_lo_guardado(bd) -> None:
    """El único que se estrenó con trabajo pendiente y sin correr solo."""
    from db.importe_tipo import contar_candidatas

    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, importe, importe_tipo, "
            "fecha_extraccion) VALUES ('pscp:1', 'Suministro', 'pscp', 100, 'desconocido', %s)",
            (datetime.now(UTC).isoformat(),),
        )
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            "fecha_extraccion) VALUES ('pscp:1', 'Empresa Sintética', 100, %s)",
            (datetime.now(UTC).isoformat(),),
        )
    registro = tuple(r for r in REPROCESOS if r.nombre == "importe-tipo-pscp")
    _correr(registro)
    assert sum(contar_candidatas().values()) == 1
    _correr(registro, rehacer="importe-tipo-pscp")
    assert sum(contar_candidatas().values()) == 0
