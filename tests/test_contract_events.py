"""Tests para services/contract_events (derivación desde licitaciones_history)
y las lecturas de ``db/contrato_eventos`` (línea de tiempo y feed)."""

from __future__ import annotations

import pytest

# ---------------------------------------------------------------------------
# Fixtures y helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def upsert(db, lic_id="C-001", **kwargs):
    """Upsert con historial (mismo camino que la ingesta real)."""
    from db.upsert import Licitacion, upsert_licitaciones_with_history

    defaults = {
        "id_externo": lic_id,
        "titulo": "Mantenimiento SAP",
        "estado": "PUB",
        "importe": 100000.0,
        "fecha_publicacion": "2026-01-10",
    }
    defaults.update(kwargs)
    return upsert_licitaciones_with_history([Licitacion(**defaults)], source="test")


def eventos(db, lic_id="C-001"):
    from db.database import connect_read

    with connect_read() as c:
        return [
            dict(
                zip(
                    ("tipo", "campo", "valor_antes", "valor_despues", "importe_delta"),
                    r,
                    strict=False,
                )
            )
            for r in c.execute(
                "SELECT tipo, campo, valor_antes, valor_despues, importe_delta "
                "FROM contrato_eventos WHERE licitacion_id = %s ORDER BY id",
                (lic_id,),
            ).fetchall()
        ]


# ---------------------------------------------------------------------------
# Derivación de eventos por tipo de cambio
# ---------------------------------------------------------------------------


def test_cambio_estado_a_adj_genera_adjudicacion(db):
    from services.contract_events import derive_new_events

    upsert(db, estado="PUB")
    upsert(db, estado="ADJ")
    n = derive_new_events()

    assert n == 1
    evs = eventos(db)
    assert evs[0]["tipo"] == "adjudicacion"
    assert evs[0]["valor_antes"] == "PUB"
    assert evs[0]["valor_despues"] == "ADJ"


def test_cadena_estados_completa(db):
    from services.contract_events import derive_new_events

    upsert(db, estado="PUB")
    upsert(db, estado="ADJ")
    upsert(db, estado="RES")
    derive_new_events()

    tipos = [e["tipo"] for e in eventos(db)]
    assert tipos == ["adjudicacion", "formalizacion"]
    # El "después" del primer cambio sale del snapshot del segundo, no de la fila actual
    assert eventos(db)[0]["valor_despues"] == "ADJ"


def test_subida_de_importe_genera_modificacion_con_delta(db):
    from services.contract_events import derive_new_events

    upsert(db, importe=100000.0)
    upsert(db, importe=125000.0)
    derive_new_events()

    evs = eventos(db)
    assert evs[0]["tipo"] == "modificacion"
    assert evs[0]["importe_delta"] == 25000.0


def test_extension_fecha_fin_genera_prorroga(db):
    from services.contract_events import derive_new_events

    upsert(db, fecha_fin="2026-12-31")
    upsert(db, fecha_fin="2027-06-30")
    derive_new_events()

    evs = eventos(db)
    assert evs[0]["tipo"] == "prorroga"
    assert evs[0]["valor_despues"] == "2027-06-30"


def test_recorte_fecha_fin_es_modificacion(db):
    from services.contract_events import derive_new_events

    upsert(db, fecha_fin="2027-06-30")
    upsert(db, fecha_fin="2026-12-31")
    derive_new_events()

    assert eventos(db)[0]["tipo"] == "modificacion"


def test_anulacion(db):
    from services.contract_events import derive_new_events

    upsert(db, estado="PUB")
    upsert(db, estado="ANUL")
    derive_new_events()

    assert eventos(db)[0]["tipo"] == "anulacion"


def test_ruido_float4_del_importe_no_genera_modificacion():
    """El redondeo a float4 del importe no es una modificación de contrato.

    ``licitaciones.importe`` es ``real`` en producción, así que el snapshot de
    historial y el valor actual pueden diferir sólo por ese redondeo. Sin
    tolerancia, cada fila de historial basura escrita antes del fix de
    ``db/upsert.py`` —siguen en la tabla, el cursor las procesará— derivaría en
    un evento ``modificacion`` con un ``importe_delta`` inventado que la
    cronología de la ficha de detalle mostraría como un cambio real.
    """
    from services.contract_events import _classify

    # Los dos valores que una columna `real` puede devolver para el mismo
    # importe escrito (12 345 678,91) según cómo se serialice: 1,7e-6 relativo.
    assert _classify("importe", 12_345_700.0, 12_345_679.0) is None


@pytest.mark.parametrize(
    ("campo", "antes", "despues"),
    [
        ("fecha_fin", None, "2027-06-30"),
        ("fecha_fin", "", "2027-06-30"),
        ("duracion_valor", None, 24),
        ("duracion_unidad", None, "MON"),
    ],
)
def test_plazo_que_llega_por_primera_vez_no_es_evento(campo, antes, despues):
    """Medido el 2026-11-03: 900 de 1.695 «prórrogas» eran un dato nuevo, no una ampliación."""
    from services.contract_events import _classify

    assert _classify(campo, antes, despues) is None


def test_ampliar_la_duracion_es_prorroga():
    from services.contract_events import _classify

    evento = _classify("duracion_valor", 12, 24)
    assert evento is not None
    assert evento[0] == "prorroga"


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        (
            {"duracion_valor": 24, "duracion_unidad": "MON"},
            {"duracion_valor": 3, "duracion_unidad": "ANN"},
            "prorroga",
        ),
        (
            {"duracion_valor": 2, "duracion_unidad": "ANN"},
            {"duracion_valor": 18, "duracion_unidad": "MON"},
            "modificacion",
        ),
        (
            {"duracion_valor": 12, "duracion_unidad": "MON"},
            {"duracion_valor": 1, "duracion_unidad": "ANN"},
            None,
        ),
        (
            {"duracion_valor": 365, "duracion_unidad": "DAY"},
            {"duracion_valor": 1, "duracion_unidad": "ANN"},
            None,
        ),
    ],
)
@pytest.mark.parametrize("campo", ["duracion_valor", "duracion_unidad"])
def test_la_duracion_se_compara_en_la_misma_unidad(campo, antes, despues, esperado):
    """24 meses → 3 años amplía el contrato aunque el número baje."""
    from services.contract_events import _classify

    evento = _classify(
        campo, antes[campo], despues[campo], antes_estado=antes, despues_estado=despues
    )
    assert (evento[0] if evento else None) == esperado


def test_cambiar_valor_y_unidad_de_la_duracion_es_una_sola_prorroga(db):
    """24 meses → 3 años en una fila de historial: un evento, no uno por campo."""
    from services.contract_events import derive_new_events

    upsert(db, duracion_valor=24, duracion_unidad="MON")
    upsert(db, duracion_valor=3, duracion_unidad="ANN")
    derive_new_events()

    assert [e["tipo"] for e in eventos(db)] == ["prorroga"]


def test_modificacion_real_de_importe_sigue_generando_evento():
    from services.contract_events import _classify

    evento = _classify("importe", 100_000.0, 125_000.0)
    assert evento is not None
    tipo, delta, _detalle = evento
    assert tipo == "modificacion"
    assert delta == 25_000.0


def test_cambio_solo_titulo_no_genera_evento(db):
    from services.contract_events import derive_new_events

    upsert(db, titulo="Original")
    upsert(db, titulo="Corregido")
    assert derive_new_events() == 0
    assert eventos(db) == []


# ---------------------------------------------------------------------------
# Idempotencia y cursor
# ---------------------------------------------------------------------------


def test_derivacion_idempotente(db):
    from services.contract_events import derive_new_events

    upsert(db, estado="PUB")
    upsert(db, estado="ADJ")
    assert derive_new_events() == 1
    assert derive_new_events() == 0  # cursor avanzado, nada nuevo
    assert len(eventos(db)) == 1


# ---------------------------------------------------------------------------
# Timeline y feed
# ---------------------------------------------------------------------------


def test_timeline_une_hitos_implicitos_y_eventos(db):
    from db.contrato_eventos import timeline
    from db.upsert import Adjudicacion, replace_adjudicaciones_batch
    from services.contract_events import derive_new_events

    upsert(db, estado="PUB", fecha_publicacion="2026-01-10")
    upsert(db, estado="ADJ")
    replace_adjudicaciones_batch(
        {
            "C-001": [
                Adjudicacion(
                    licitacion_id="C-001",
                    nombre="Ganadora SL",
                    importe_adjudicado=90000.0,
                    fecha_adjudicacion="2026-03-01",
                )
            ]
        }
    )
    derive_new_events()

    items = timeline("C-001")
    tipos = [i["tipo"] for i in items]
    assert tipos[0] == "publicacion"  # orden cronológico
    assert "adjudicacion" in tipos
    assert any("Ganadora SL" in (i.get("detalle") or "") for i in items)
    publicacion = next(i for i in items if i["tipo"] == "publicacion")
    assert publicacion["detalle"] == "Mantenimiento SAP"


def _adjudicada(fecha: str) -> None:
    from db.upsert import Adjudicacion, replace_adjudicaciones_batch

    replace_adjudicaciones_batch(
        {
            "C-001": [
                Adjudicacion(
                    licitacion_id="C-001",
                    nombre="Ganadora SL",
                    importe_adjudicado=1873.0,
                    fecha_adjudicacion=fecha,
                )
            ]
        }
    )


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
    from db.contrato_eventos import timeline

    upsert(db, estado=estado, fecha_publicacion="2026-12-03")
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
    from db.contrato_eventos import timeline

    upsert(db, estado="AGR", fecha_publicacion="2025-05-28")
    _adjudicada("2025-10-07")

    publicacion = next(i for i in timeline("C-001") if i["tipo"] == "publicacion")

    assert publicacion["detalle"] == "Mantenimiento SAP"


def test_eventos_recientes_acota_por_ambito(db):
    """El feed mide el mismo universo de licitaciones que el resto del Resumen."""
    from db.contrato_eventos import eventos_recientes
    from db.repositories.aggregates import LicitacionesFilters
    from services.contract_events import derive_new_events

    upsert(db, lic_id="C-MAD", ccaa="Madrid", tecnologia="SAP", importe=100000.0)
    upsert(db, lic_id="C-MAD", ccaa="Madrid", tecnologia="SAP", importe=150000.0)
    upsert(db, lic_id="C-CAT", ccaa="Cataluña", tecnologia="ORACLE", importe=100000.0)
    upsert(db, lic_id="C-CAT", ccaa="Cataluña", tecnologia="ORACLE", importe=90000.0)
    derive_new_events()

    todos = eventos_recientes(dias=365)
    assert {e["licitacion_id"] for e in todos} == {"C-MAD", "C-CAT"}

    solo_madrid = eventos_recientes(dias=365, filters=LicitacionesFilters(ccaa="Madrid"))
    assert {e["licitacion_id"] for e in solo_madrid} == {"C-MAD"}

    solo_oracle = eventos_recientes(dias=365, filters=LicitacionesFilters(tecnologia="ORACLE"))
    assert {e["licitacion_id"] for e in solo_oracle} == {"C-CAT"}

    # importe_min mira la licitación, no el delta del movimiento.
    caros = eventos_recientes(dias=365, filters=LicitacionesFilters(importe_min=120000))
    assert {e["licitacion_id"] for e in caros} == {"C-MAD"}

    # Ámbito vacío = tabla entera: ni un filtro de más.
    assert len(eventos_recientes(dias=365, filters=LicitacionesFilters())) == len(todos)


def test_eventos_recientes_acota_por_fecha_del_movimiento(db):
    """`desde`/`hasta` recortan por la fecha del evento, no por la publicación."""
    from db.contrato_eventos import eventos_recientes
    from db.database import connect
    from services.contract_events import derive_new_events

    upsert(db, importe=100000.0)
    upsert(db, importe=150000.0)
    derive_new_events()
    with connect() as c:
        c.execute("UPDATE contrato_eventos SET fecha = %s", ("2026-02-15",))

    assert len(eventos_recientes(desde="2026-02-01", hasta="2026-02-28")) == 1
    assert eventos_recientes(desde="2026-03-01") == []
    assert eventos_recientes(desde="2026-01-01", hasta="2026-02-01") == []


def test_eventos_recientes_filtra_por_tipo(db):
    from db.contrato_eventos import eventos_recientes
    from services.contract_events import derive_new_events

    upsert(db, importe=100000.0, fecha_fin="2026-12-31")
    upsert(db, importe=150000.0, fecha_fin="2027-12-31")
    derive_new_events()

    todos = eventos_recientes(dias=365)
    prorrogas = eventos_recientes(tipos=("prorroga",), dias=365)
    assert len(todos) == 2
    assert len(prorrogas) == 1
    assert prorrogas[0]["tipo"] == "prorroga"
    assert prorrogas[0]["titulo"] == "Mantenimiento SAP"


def test_eventos_por_tipo_cuenta_la_ventana_entera(db):
    """El reparto cuenta todos los movimientos de la ventana, sin el tope del feed."""
    from db.contrato_eventos import eventos_por_tipo, eventos_recientes
    from db.repositories.aggregates import LicitacionesFilters
    from services.contract_events import derive_new_events

    upsert(db, lic_id="C-MAD", ccaa="Madrid", importe=100000.0, fecha_fin="2026-12-31")
    upsert(db, lic_id="C-MAD", ccaa="Madrid", importe=150000.0, fecha_fin="2027-12-31")
    upsert(db, lic_id="C-CAT", ccaa="Cataluña", importe=100000.0)
    upsert(db, lic_id="C-CAT", ccaa="Cataluña", importe=90000.0)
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
