"""Tests para services/contract_events (derivación desde licitaciones_history)
y las lecturas de ``db/contrato_eventos`` (línea de tiempo y feed)."""

from __future__ import annotations

import pytest

from db.contrato_eventos import eventos_por_tipo, eventos_recientes, timeline
from db.repositories.aggregates import LicitacionesFilters
from db.upsert import (
    Adjudicacion,
    Licitacion,
    replace_adjudicaciones_batch,
    upsert_licitaciones_with_history,
)
from services.contract_events import _classify, derive_new_events


def upsert(lic_id="C-001", **campos):
    """Upsert con historial (mismo camino que la ingesta real)."""
    licitacion = {
        "id_externo": lic_id,
        "titulo": "Mantenimiento SAP",
        "estado": "PUB",
        "importe": 100000.0,
        "fecha_publicacion": "2026-01-10",
        **campos,
    }
    return upsert_licitaciones_with_history([Licitacion(**licitacion)], source="test")


def eventos(db):
    with db.connect_read() as c:
        return [
            tuple(fila)
            for fila in c.execute(
                "SELECT tipo, campo, valor_antes, valor_despues, importe_delta "
                "FROM contrato_eventos WHERE licitacion_id = 'C-001' ORDER BY id"
            ).fetchall()
        ]


@pytest.mark.parametrize(
    ("versiones", "esperados"),
    [
        (
            [{"estado": "PUB"}, {"estado": "ADJ"}],
            [("adjudicacion", "estado", "PUB", "ADJ", None)],
        ),
        # El «después» del primer cambio sale del snapshot del segundo, no de la fila actual.
        (
            [{"estado": "PUB"}, {"estado": "ADJ"}, {"estado": "RES"}],
            [
                ("adjudicacion", "estado", "PUB", "ADJ", None),
                ("formalizacion", "estado", "ADJ", "RES", None),
            ],
        ),
        (
            [{"estado": "PUB"}, {"estado": "ANUL"}],
            [("anulacion", "estado", "PUB", "ANUL", None)],
        ),
        (
            [{"importe": 100000.0}, {"importe": 125000.0}],
            [("modificacion", "importe", "100000.0", "125000.0", 25000.0)],
        ),
        (
            [{"fecha_fin": "2026-12-31"}, {"fecha_fin": "2027-06-30"}],
            [("prorroga", "fecha_fin", "2026-12-31", "2027-06-30", None)],
        ),
        (
            [{"fecha_fin": "2027-06-30"}, {"fecha_fin": "2026-12-31"}],
            [("modificacion", "fecha_fin", "2027-06-30", "2026-12-31", None)],
        ),
        # 24 meses → 3 años en una fila de historial: un evento, no uno por campo.
        (
            [
                {"duracion_valor": 24, "duracion_unidad": "MON"},
                {"duracion_valor": 3, "duracion_unidad": "ANN"},
            ],
            [("prorroga", "duracion_valor", "24.0", "3.0", None)],
        ),
        ([{"titulo": "Original"}, {"titulo": "Corregido"}], []),
    ],
    ids=[
        "adjudicacion",
        "cadena_de_estados",
        "anulacion",
        "importe",
        "extension",
        "recorte",
        "valor_y_unidad",
        "solo_titulo",
    ],
)
def test_derivacion(db, versiones, esperados):
    for version in versiones:
        upsert(**version)

    assert derive_new_events() == len(esperados)
    assert derive_new_events() == 0  # cursor avanzado, nada nuevo
    assert eventos(db) == esperados


@pytest.mark.parametrize(
    ("campo", "antes", "despues"),
    [
        # Medido el 2026-11-03: 900 de 1.695 «prórrogas» eran un dato nuevo, no una ampliación.
        ("fecha_fin", None, "2027-06-30"),
        ("fecha_fin", "", "2027-06-30"),
        ("duracion_valor", None, 24),
        ("duracion_unidad", None, "MON"),
        # 12 345 678,91 en una columna `real`, según cómo se serialice: el
        # redondeo a float4 del historial antiguo no es una modificación.
        ("importe", 12_345_700.0, 12_345_679.0),
    ],
)
def test_lo_que_no_es_evento(campo, antes, despues):
    assert _classify(campo, antes, despues) is None


@pytest.mark.parametrize(
    ("campo", "antes", "despues", "tipo", "delta"),
    [
        ("duracion_valor", 12, 24, "prorroga", None),
        ("importe", 100_000.0, 125_000.0, "modificacion", 25_000.0),
    ],
)
def test_lo_que_si_es_evento(campo, antes, despues, tipo, delta):
    assert _classify(campo, antes, despues)[:2] == (tipo, delta)


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        ((24, "MON"), (3, "ANN"), "prorroga"),
        ((2, "ANN"), (18, "MON"), "modificacion"),
        ((12, "MON"), (1, "ANN"), None),
        ((365, "DAY"), (1, "ANN"), None),
    ],
)
@pytest.mark.parametrize("campo", ["duracion_valor", "duracion_unidad"])
def test_la_duracion_se_compara_en_la_misma_unidad(campo, antes, despues, esperado):
    """24 meses → 3 años amplía el contrato aunque el número baje."""
    antes, despues = (
        dict(zip(("duracion_valor", "duracion_unidad"), par, strict=True))
        for par in (antes, despues)
    )
    evento = _classify(
        campo, antes[campo], despues[campo], antes_estado=antes, despues_estado=despues
    )
    assert (evento[0] if evento else None) == esperado


def _adjudicada(fecha: str) -> None:
    adjudicacion = Adjudicacion(
        licitacion_id="C-001",
        nombre="Ganadora SL",
        importe_adjudicado=1873.0,
        fecha_adjudicacion=fecha,
    )
    replace_adjudicaciones_batch({"C-001": [adjudicacion]})


def test_timeline_une_hitos_implicitos_y_eventos(db):
    upsert(estado="PUB")
    upsert(estado="ADJ")
    _adjudicada("2026-03-01")
    derive_new_events()

    items = timeline("C-001")
    assert items[0]["tipo"] == "publicacion"  # orden cronológico
    assert items[0]["detalle"] == "Mantenimiento SAP"
    assert "adjudicacion" in [i["tipo"] for i in items]
    assert any("Ganadora SL" in (i.get("detalle") or "") for i in items)


def test_timeline_da_cada_duracion_en_la_unidad_que_tenia(db):
    """El evento solo guarda los números. El último cambio no tiene snapshot
    siguiente: su unidad es la de la fila actual."""
    upsert(duracion_valor=24.0, duracion_unidad="MON")
    upsert(duracion_valor=3.0, duracion_unidad="ANN")
    upsert(duracion_valor=3.0, duracion_unidad="ANN", importe=90000.0)
    upsert(duracion_valor=48.0, duracion_unidad="MON", importe=90000.0)
    derive_new_events()

    filas = [
        (i["campo"], i["valor_antes"], i["unidad_antes"], i["valor_despues"], i["unidad_despues"])
        for i in timeline("C-001")
        if i["tipo"] != "publicacion"
    ]
    assert filas == [
        ("duracion_valor", "24.0", "MON", "3.0", "ANN"),
        ("importe", "100000.0", None, "90000.0", None),
        ("duracion_valor", "3.0", "ANN", "48.0", "MON"),
    ]


@pytest.mark.parametrize(
    ("estado", "detalle"),
    [
        # El caso real: contrato menor de la UPC, adjudicado el 8 de octubre y
        # publicado en la relación agregada del 3 de diciembre.
        ("AGR", "Publicación agregada: el órgano publica el contrato después de adjudicarlo"),
        ("ADJ", "Publicado después de la adjudicación"),
    ],
)
def test_timeline_explica_la_publicacion_posterior_a_la_adjudicacion(db, estado, detalle):
    upsert(estado=estado, fecha_publicacion="2026-12-03")
    _adjudicada("2026-10-08")

    items = timeline("C-001")

    assert [(i["fecha"], i["tipo"]) for i in items] == [
        ("2026-10-08", "adjudicacion"),
        ("2026-12-03", "publicacion"),
    ]
    assert items[1]["detalle"] == detalle


def test_timeline_no_explica_un_agr_publicado_antes_de_adjudicarse(db):
    """El estado es la última fase y la publicación la primera: un expediente que
    se anunció y luego pasó a la publicación agregada conserva su título."""
    upsert(estado="AGR", fecha_publicacion="2025-05-28")
    _adjudicada("2025-10-07")

    publicacion = next(i for i in timeline("C-001") if i["tipo"] == "publicacion")

    assert publicacion["detalle"] == "Mantenimiento SAP"


def test_eventos_recientes_acota_por_ambito(db):
    """El feed mide el mismo universo de licitaciones que el resto del Resumen."""
    upsert("C-MAD", ccaa="Madrid", tecnologia="SAP", importe=100000.0)
    upsert("C-MAD", ccaa="Madrid", tecnologia="SAP", importe=150000.0)
    upsert("C-CAT", ccaa="Cataluña", tecnologia="ORACLE", importe=100000.0)
    upsert("C-CAT", ccaa="Cataluña", tecnologia="ORACLE", importe=90000.0)
    derive_new_events()

    def expedientes(**filtros):
        filas = eventos_recientes(dias=365, filters=LicitacionesFilters(**filtros))
        return sorted(e["licitacion_id"] for e in filas)

    # Ámbito vacío = tabla entera: ni un filtro de más.
    assert expedientes() == ["C-CAT", "C-MAD"]
    assert len(eventos_recientes(dias=365)) == 2
    assert expedientes(ccaa="Madrid") == ["C-MAD"]
    assert expedientes(tecnologia="ORACLE") == ["C-CAT"]
    # importe_min mira la licitación, no el delta del movimiento.
    assert expedientes(importe_min=120000) == ["C-MAD"]


def test_eventos_recientes_acota_por_fecha_del_movimiento(db):
    """`desde`/`hasta` recortan por la fecha del evento, no por la publicación."""
    upsert(importe=100000.0)
    upsert(importe=150000.0)
    derive_new_events()
    with db.connect() as c:
        c.execute("UPDATE contrato_eventos SET fecha = %s", ("2026-02-15",))

    assert len(eventos_recientes(desde="2026-02-01", hasta="2026-02-28")) == 1
    assert eventos_recientes(desde="2026-03-01") == []
    assert eventos_recientes(desde="2026-01-01", hasta="2026-02-01") == []


def test_eventos_recientes_filtra_por_tipo(db):
    upsert(importe=100000.0, fecha_fin="2026-12-31")
    upsert(importe=150000.0, fecha_fin="2027-12-31")
    derive_new_events()

    assert len(eventos_recientes(dias=365)) == 2
    (prorroga,) = eventos_recientes(tipos=("prorroga",), dias=365)
    assert (prorroga["tipo"], prorroga["titulo"]) == ("prorroga", "Mantenimiento SAP")


def test_eventos_por_tipo_cuenta_la_ventana_entera(db):
    """El reparto cuenta todos los movimientos de la ventana, sin el tope del feed."""
    upsert("C-MAD", ccaa="Madrid", importe=100000.0, fecha_fin="2026-12-31")
    upsert("C-MAD", ccaa="Madrid", importe=150000.0, fecha_fin="2027-12-31")
    upsert("C-CAT", ccaa="Cataluña", importe=100000.0)
    upsert("C-CAT", ccaa="Cataluña", importe=90000.0)
    derive_new_events()

    reparto = eventos_por_tipo(dias=365)
    assert reparto == [{"tipo": "modificacion", "n": 2}, {"tipo": "prorroga", "n": 1}]
    assert sum(t["n"] for t in reparto) == len(eventos_recientes(dias=365, limit=500))
    # La página del feed no recorta el reparto.
    assert len(eventos_recientes(dias=365, limit=1)) == 1

    madrid = eventos_por_tipo(dias=365, filters=LicitacionesFilters(ccaa="Madrid"))
    assert madrid == [{"tipo": "modificacion", "n": 1}, {"tipo": "prorroga", "n": 1}]
    assert eventos_por_tipo(tipos=("prorroga",), dias=365) == [{"tipo": "prorroga", "n": 1}]
    assert eventos_por_tipo(desde="2099-01-01") == []
