"""Releer PSCP entera no cambia lo que la fuente no cambió, tampoco si se corta."""

from __future__ import annotations

from typing import Any, cast

import pytest

from db.database import connect, get_cursor, set_cursor
from scraper.connectors import pscp
from scraper.connectors.base import escribir_relectura, run_connector
from scraper.connectors.pscp import PscpConnector
from tests.conectores_comun import REGISTRO_PSCP, UUID_PSCP
from tests.test_avisos_outbox_integracion import _payloads, _seguir
from tests.test_connectors_pscp import _SesionConGuion
from tests.usuarios import crear_usuario_con_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")

_EXP = "CTTI-2026-00123"
_ID = f"pscp:{UUID_PSCP}:{_EXP}"
_CURSOR = {"last_seen_updated": "2026-12-29T09:00:00.000Z", "last_entry_id": "row-zz"}
#: La marca que comparten 1,8 de los 2,1 millones de filas del dataset.
_MARCA = "2026-07-13T13:26:08.273Z"


def _fila(expediente: str, marca: str, rid: str, **campos: object) -> dict[str, object]:
    return {
        **REGISTRO_PSCP,
        "codi_expedient": expediente,
        ":updated_at": marca,
        ":id": rid,
        **campos,
    }


#: Más que un lote de escritura: lo que va delante y detrás cae en lotes distintos.
_RELLENO = [_fila(f"OTRO-{i}", _MARCA, f"row-m{i:04d}") for i in range(205)]


def _todo(sql: str, *params: object) -> list[Any]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, list(params)).fetchall()]


def _foto() -> dict[str, list[Any]]:
    return {
        "licitacion": _todo(
            "SELECT estado, importe, fecha_actualizacion_fuente FROM licitaciones "
            "WHERE id_externo = %s",
            _ID,
        ),
        "lotes": _todo("SELECT numero FROM lotes WHERE licitacion_id = %s ORDER BY 1", _ID),
        "adjudicaciones": _todo(
            "SELECT nif, primera_extraccion FROM adjudicaciones WHERE licitacion_id = %s "
            "ORDER BY 1",
            _ID,
        ),
        "historial": _todo("SELECT id_externo, changed_fields FROM licitaciones_history"),
        "eventos": _todo("SELECT tipo, detalle FROM contrato_eventos"),
    }


@pytest.fixture
def releer(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``ejecutar(desde=…)`` contra un guion de filas; con ``muere_en``, el job se corta ahí."""
    monkeypatch.setattr(pscp.settings, "PSCP_DATASET_ID", "abcd-1234")
    monkeypatch.setattr(PscpConnector, "completar_documentos", lambda self: None)

    def _releer(filas: list[dict[str, object]], muere_en: str = "") -> Any:
        parse = PscpConnector.parse

        def _parse(self: PscpConnector, raw: Any) -> Any:
            if raw.payload[":id"] == muere_en:
                raise SystemExit
            return parse(self, raw)

        sesion = _SesionConGuion(filas)
        with monkeypatch.context() as m:
            m.setattr(pscp.requests, "Session", lambda: sesion)
            m.setattr(PscpConnector, "parse", _parse)
            return pscp.ejecutar(desde="2000-01-01")

    return _releer


def _ingerido(*filas: dict[str, object]) -> None:
    """Deja la base como si la ingesta ya hubiera leído ``filas``, con el cursor al día."""
    conector = PscpConnector(dataset_id="abcd-1234", session=_SesionConGuion(list(filas)))
    run_connector(conector)
    with connect() as c:
        for tabla in ("domain_events", "contrato_eventos", "licitaciones_history"):
            c.execute(f"DELETE FROM {tabla}")  # noqa: S608 — nombres fijos
    set_cursor("pscp", **_CURSOR)


@pytest.mark.parametrize("muere_en", ["", "row-z"])
def test_una_fase_vieja_no_pisa_a_la_nueva(releer: Any, muere_en: str) -> None:
    vieja = _fila(_EXP, "2026-07-10T00:00:00.000Z", "row-a")
    nueva = _fila(_EXP, "2026-12-20T00:00:00.000Z", "row-z", fase_publicacio="Formalització")
    _ingerido(nueva)
    correo = "sigue@example.test"
    _seguir(correo, *crear_usuario_con_organizacion(correo), id_externo=_ID)
    antes = _foto()

    if muere_en:
        with pytest.raises(SystemExit):
            releer([vieja, *_RELLENO, nueva], muere_en)
        assert _todo("SELECT count(*) FROM licitaciones") == [(1,)]
    else:
        releer([vieja, *_RELLENO, nueva])
        assert _todo("SELECT count(*) FROM licitaciones") == [(206,)]

    assert _foto() == antes
    assert _payloads("licitacion.cambiada") == []
    cursor = get_cursor("pscp") or {}
    assert {k: cursor[k] for k in _CURSOR} == _CURSOR


def test_si_la_fuente_se_cae_no_escribe_nada_ni_va_a_la_cola_de_fallos() -> None:
    """La cola reintenta la pasada diaria, que no es lo que falló."""
    paginas = [_RELLENO[:1000] + [_fila(f"MAS-{i}", _MARCA, f"row-n{i:04d}") for i in range(795)]]
    conector = PscpConnector(
        dataset_id="abcd-1234", session=_SesionConGuion(*paginas, siempre=400), desde="2000-01-01"
    )
    assert run_connector(conector).fetch_failed
    assert _todo("SELECT count(*) FROM licitaciones") == [(0,)]
    assert _todo("SELECT count(*) FROM failed_extractions") == [(0,)]


def _lote(n: int, rid: str) -> dict[str, object]:
    return _fila(
        _EXP,
        _MARCA,
        rid,
        fase_publicacio="Adjudicació",
        numero_lot=str(n),
        pressupost_licitacio_sense=str(n * 1000),
        denominacio_adjudicatari=f"Empresa {n}, S.L.",
        identificacio_adjudicatari=f"B1111111{n}",
        import_adjudicacio_sense=str(n * 900),
    )


def test_los_lotes_de_un_expediente_llegan_todos_y_no_mueven_su_importe(releer: Any) -> None:
    """PSCP da una fila por lote, todas con la misma marca y cada una con su presupuesto."""
    primero, segundo = _lote(1, "row-a"), _lote(2, "row-z")
    # Guardado con el presupuesto del lote 2, el último que llegó.
    _ingerido(segundo)
    antes = _foto()

    releer([primero, *_RELLENO, segundo])

    despues = _foto()
    assert despues["lotes"] == [("1",), ("2",)]
    assert [nif for nif, _ in despues["adjudicaciones"]] == ["B11111111", "B11111112"]
    # La que ya estaba no pasa por nueva.
    assert despues["adjudicaciones"][1] == antes["adjudicaciones"][0]
    assert (despues["licitacion"], despues["historial"]) == (antes["licitacion"], [])


@pytest.mark.parametrize(
    ("duradas", "esperado"),
    [
        (("2 anys", "2 anys"), (None, None, 2, "ANN")),
        (("2 anys", "3 anys"), (None, None, None, None)),
        # El mismo número en otra unidad no es la misma duración.
        (("2 anys", "2 mesos"), (None, None, None, None)),
        (("2 anys", None), (None, None, None, None)),
        # Empiezan en días distintos y acaban el mismo: el fin sí lo dicen todos.
        (
            ("21/09/2023 a 20/12/2025", "24/10/2023 a 20/12/2025"),
            (None, "2025-12-20", None, None),
        ),
    ],
)
def test_del_plazo_se_guarda_solo_lo_que_dicen_todos_los_lotes(
    releer: Any, duradas: tuple[str | None, str | None], esperado: tuple[object, ...]
) -> None:
    filas = [
        _lote(n, rid) | ({"durada_contracte": d} if d else {})
        for n, rid, d in zip((1, 2), ("row-a", "row-z"), duradas, strict=True)
    ]
    # Lo que quedara guardado de antes tampoco sobrevive a una contradicción.
    _ingerido(_lote(1, "row-a") | {"durada_contracte": "5 anys"})

    for _ in range(2):
        releer([filas[0], *_RELLENO, filas[1]])
        assert _todo(
            "SELECT fecha_inicio, fecha_fin, duracion_valor, duracion_unidad "
            "FROM licitaciones WHERE id_externo = %s",
            _ID,
        ) == [esperado]


@pytest.mark.parametrize("nueva", ["row-a", "row-z"])
def test_dos_lotes_que_se_contradicen_con_marcas_distintas_no_dejan_el_plazo_de_uno(
    releer: Any, nueva: str
) -> None:
    filas = [
        _lote(n, rid)
        | {"durada_contracte": f"{n + 1} anys"}
        | ({":updated_at": "2026-12-20T00:00:00.000Z"} if rid == nueva else {})
        for n, rid in ((1, "row-a"), (2, "row-z"))
    ]
    plazo = "SELECT duracion_valor, fecha_fin FROM licitaciones WHERE id_externo = %s"
    _ingerido(filas[0])

    releer([filas[0], *_RELLENO, filas[1]])
    assert _todo(plazo, _ID) == [(None, None)]

    conector = PscpConnector(dataset_id="abcd-1234", session=_SesionConGuion(filas))
    escribir_relectura(conector, conector.releer([_ID], presupuesto_s=60))
    assert _todo(plazo, _ID) == [(None, None)]


def test_releer_un_expediente_trae_todos_sus_lotes() -> None:
    filas = [_lote(1, "row-a"), _lote(2, "row-z")]
    conector = PscpConnector(dataset_id="abcd-1234", session=_SesionConGuion(filas[::-1]))
    _ingerido(*filas)
    escribir_relectura(conector, conector.releer([_ID], presupuesto_s=60))
    assert _foto()["lotes"] == [("1",), ("2",)]


@pytest.mark.parametrize("desierto", ["row-a", "row-z"])
def test_un_lote_desierto_se_guarda_venga_en_la_fila_que_venga(releer: Any, desierto: str) -> None:
    filas = [
        _lote(n, rid) | {"resultat": "Desert" if rid == desierto else "Adjudicat"}
        for n, rid in ((1, "row-a"), (2, "row-z"))
    ]
    guardado = "SELECT algun_lote_desierto FROM licitaciones WHERE id_externo = %s"
    _ingerido(*filas)
    assert _todo(guardado, _ID) == [(True,)]

    # Guardado sin leer el resultado, como lo anterior a la columna.
    with connect() as c:
        c.execute("UPDATE licitaciones SET algun_lote_desierto = NULL")
    releer([filas[0], *_RELLENO, filas[1]])
    assert _todo(guardado, _ID) == [(True,)]


def _sin_lote(n: int, rid: str, marca: str = _MARCA) -> dict[str, object]:
    return {k: v for k, v in _lote(n, rid).items() if k != "numero_lot"} | {":updated_at": marca}


def test_varias_filas_sin_lote_y_con_la_misma_marca_se_dejan_como_estaban(releer: Any) -> None:
    """Nada dice cuál vale: elegir una cambiaría el importe y el NIF sin que la fuente cambie."""
    filas = [_sin_lote(1, "row-a"), _sin_lote(2, "row-z")]
    _ingerido(filas[1])
    antes = _foto()

    assert releer([filas[0], *_RELLENO, filas[1]]).repetidos == 1
    assert _foto() == antes
    # Tampoco al releer solo ese, por un reporte de dato.
    conector = PscpConnector(dataset_id="abcd-1234", session=_SesionConGuion(filas))
    assert escribir_relectura(conector, conector.releer([_ID], presupuesto_s=60)).repetidos == 1
    assert _foto() == antes

    # Si después hay una versión posterior y única, vale esa.
    ultima = _sin_lote(3, "row-b", "2026-12-20T00:00:00.000Z")
    assert releer([*filas, ultima]).repetidos == 0
    assert [nif for nif, _ in _foto()["adjudicaciones"]] == ["B11111113"]


def test_lo_que_falla_al_releer_se_cuenta_y_no_va_a_la_cola_de_fallos(
    releer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La cola reintenta la fuente o el mes enteros, y metería expedientes que no estaban."""
    filas = [_lote(1, "row-a"), _fila("ILEGIBLE", _MARCA, "row-b")]
    _ingerido(*filas)
    parse = PscpConnector.parse

    def _parse(self: PscpConnector, raw: Any) -> Any:
        if raw.payload[":id"] == "row-b":
            raise ValueError("ilegible")
        parsed = parse(self, raw)
        assert parsed is not None
        # Una fila que la base rechaza.
        parsed.adjudicaciones[0].nombre = cast(Any, None)
        return parsed

    monkeypatch.setattr(PscpConnector, "parse", _parse)
    assert releer(filas).errores == 2
    assert _todo("SELECT count(*) FROM failed_extractions") == [(0,)]


def test_una_relectura_no_responde_por_la_pasada_diaria(releer: Any) -> None:
    """Su verde taparía que la pasada diaria lleva días sin correr."""
    _ingerido(*_RELLENO[:1])
    antes = _todo("SELECT * FROM source_ingestion_health WHERE source = 'pscp'")
    releer(_RELLENO)
    assert _todo("SELECT * FROM source_ingestion_health WHERE source = 'pscp'") == antes
