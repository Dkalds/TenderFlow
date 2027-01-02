"""CU-65 — lo que quedó desierto o se anuló y vuelve a salir, de la ingesta a la campana."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.resultados import ResultadoSinAdjudicar, reemplazar_de_expedientes
from services.relanzamientos import convocatoria_anterior, recalcular_relanzamientos
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    bandeja,
    exigir,
    insertar,
    mover,
    presentar,
    sembrar_adjudicacion,
)

_TITULO = "Mantenimiento evolutivo de la sede electrónica y del gestor de expedientes"
_ORGANO = 55


def _hace(dias: int) -> str:
    return (date.today() - timedelta(days=dias)).isoformat()


@pytest.fixture()
def organo(api_db) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (%s, 'Ayuntamiento de Pruebas', "
            "'ayuntamiento de pruebas', now(), now())",
            (_ORGANO,),
        )


def _convocatoria(id_externo: str, *, publicada: int, plazo: int, **campos: Any) -> None:
    sembrar_licitacion(
        id_externo,
        campos.pop("titulo", _TITULO),
        organo_id=_ORGANO,
        fecha_publicacion=_hace(publicada),
        fecha_limite=_hace(publicada - plazo),
        **{"estado": "PUB", "importe": 90_000.0, "importe_tipo": "sin_iva", **campos},
    )


def _desierto(id_externo: str, lote: str = "", motivo: Any = "desierto") -> None:
    fila = ResultadoSinAdjudicar(licitacion_id=id_externo, lote_numero=lote, motivo=motivo)
    reemplazar_de_expedientes({id_externo: [fila]})


def _relanzadas(sesion: Sesion) -> list[dict[str, Any]]:
    todos = bandeja(sesion, sesion.organization_id)["items"]
    return [a for a in todos if a["type"] == "licitacion_relanzada"]


def _cierre() -> None:
    """Los tres pasos del cierre que tocan esto, en su orden."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from services.avisos_outbox import emitir_avisos

    recalcular_relanzamientos()
    emitir_avisos()
    dispatch_pending()


@pytest.fixture(autouse=True)
def _sin_correo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", lambda **_k: True)


def test_cu65_el_desierto_que_vuelve_a_salir_se_dice_se_busca_y_se_avisa(client, organo):
    """CU-65 — ficha, lista, alerta guardada y campana, desde la misma deducción."""
    _convocatoria("REL-1", publicada=80, plazo=20, estado="RES")
    _desierto("REL-1")
    ana = abrir_sesion("relanza-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("relanza-bea@example.com", nombre="Bea")
    carla = abrir_sesion("relanza-carla@example.com", nombre="Carla")
    exigir(ana.post("/watchlist/items", json={"id_externo": "REL-1"}), 201)
    # Bea se presentó y cerró la oportunidad cuando quedó desierto.
    oportunidad = abrir_oportunidad(bea, "REL-1")["id"]
    presentar(bea, oportunidad)
    mover(bea, oportunidad, status="lost", outcome_reason_code="desierto_o_anulado")

    # La ficha de la que quedó desierta lo dice; antes constaba como adjudicada sin decir a quién.
    anterior = exigir(ana.get("/licitaciones/REL-1"))
    assert [r["motivo"] for r in anterior["sin_adjudicar"]] == ["desierto"]
    assert (anterior["adjudicatarios"], anterior["parece_relanzar_a"]) == ([], None)

    _cierre()
    assert _relanzadas(ana) == []  # todavía no ha salido otra

    # Sale de nuevo, con más presupuesto y más plazo.
    _convocatoria("REL-2", publicada=5, plazo=35, importe=105_000.0)
    _convocatoria("REL-OTRA", publicada=5, plazo=35, titulo="Suministro de vestuario laboral")
    _cierre()

    ficha = exigir(ana.get("/licitaciones/REL-2"))
    assert ficha["parece_relanzar_a"] == {
        "id_externo": "REL-1",
        "titulo": _TITULO,
        "motivo": "desierto",
        "fecha_publicacion": _hace(80),
        "importe": 90_000.0,
        "importe_tipo": "sin_iva",
        "importe_actual": 105_000.0,
        "dias_de_plazo": 20,
        "dias_de_plazo_actual": 35,
    }

    # En la lista, el valor por el que se filtra.
    lista = exigir(ana.get("/licitaciones/en-plazo"))["items"]
    assert {fila["id_externo"]: fila["convocatoria_anterior"] for fila in lista} == {
        "REL-2": "desierto",
        "REL-OTRA": None,
    }

    # Una alerta guardada que solo mira eso.
    regla = {"nombre": "Segundas vueltas", "solo_relanzadas": True}
    assert exigir(ana.post("/watchlist/rules/preview", json=regla))["total"] == 1
    exigir(ana.post("/watchlist/rules", json=regla), 201)
    (guardada,) = exigir(ana.get("/watchlist/rules"))["items"]
    assert (guardada["solo_relanzadas"], guardada["match_count"]) == (True, 1)
    casan = exigir(ana.get(f"/watchlist/rules/{guardada['id']}/matches"))["items"]
    assert [fila["id_externo"] for fila in casan] == ["REL-2"]

    # Y el aviso a quien la seguía y a quien la dio por cerrada, sin repetir.
    _cierre()
    (aviso,) = _relanzadas(ana)
    assert aviso["licitacion_id"] == "REL-2"
    assert aviso["title"] == f"Parece que vuelve a salir un concurso que seguías: {_TITULO}"
    assert aviso["body"].startswith("El anterior quedó desierto. Ofertas hasta el ")
    assert len(_relanzadas(bea)) == 1
    assert _relanzadas(carla) == []


@pytest.mark.parametrize("juntas", [True, False])
def test_la_nueva_que_sale_por_dos_fuentes_avisa_una_vez(client, organo, juntas):
    _convocatoria("REL-1", publicada=80, plazo=20, estado="ANUL")
    ana = abrir_sesion("relanza-ana@example.com", client, nombre="Ana")
    exigir(ana.post("/watchlist/items", json={"id_externo": "REL-1"}), 201)
    _convocatoria("REL-2", publicada=8, plazo=10)
    if not juntas:
        _cierre()
    _convocatoria("COPIA-2", publicada=5, plazo=35, fuente="pscp")
    _cierre()
    assert {nueva: "REL-1" for nueva in ("REL-2", "COPIA-2")} == _pares()
    assert len(_relanzadas(ana)) == 1

    # Si la segunda también se anula, la tercera es otro concurso y otro aviso.
    exigir(ana.post("/watchlist/items", json={"id_externo": "REL-2"}), 201)
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET estado = 'ANUL', fecha_limite = %s WHERE id_externo = 'REL-2'",
            (_hace(3),),
        )
    _convocatoria("REL-3", publicada=1, plazo=35)
    _cierre()
    assert _pares()["REL-3"] == "REL-2"
    avisos = [a["licitacion_id"] for a in _relanzadas(ana)]
    assert len(avisos) == 2
    assert "REL-3" in avisos


def test_si_la_anterior_acaba_adjudicada_la_regla_la_suelta_como_la_ficha(client, organo):
    """El par se recalcula al cerrar la pasada; hasta entonces no puede contarla solo la regla."""
    _convocatoria("REL-1", publicada=80, plazo=20, estado="ANUL")
    _convocatoria("REL-2", publicada=5, plazo=35)
    recalcular_relanzamientos()
    ana = abrir_sesion("relanza-ana@example.com", client, nombre="Ana")

    def contadas(nombre: str) -> tuple[int, Any]:
        regla = {"nombre": nombre, "solo_relanzadas": True}
        total = exigir(ana.post("/watchlist/rules/preview", json=regla))["total"]
        return total, exigir(ana.get("/licitaciones/REL-2"))["parece_relanzar_a"]

    total, anterior = contadas("Antes")
    assert (total, anterior["id_externo"]) == (1, "REL-1")
    with connect() as c:
        c.execute("UPDATE licitaciones SET estado = 'RES' WHERE id_externo = 'REL-1'")
    assert contadas("Después") == (0, None)


def test_solo_cuenta_lo_que_de_verdad_acabo_sin_contrato(organo):
    """Un lote desierto entre adjudicados no es un concurso desierto, y el anulado sí vuelve."""
    parcial = "Servicio de vigilancia de los edificios administrativos provinciales"
    _convocatoria("REL-PARCIAL", publicada=90, plazo=20, estado="RES", titulo=parcial)
    sembrar_adjudicacion("REL-PARCIAL", "Adjudicataria SA")
    _desierto("REL-PARCIAL", lote="2")
    _convocatoria("REL-PARCIAL-2", publicada=10, plazo=30, titulo=parcial)
    _convocatoria("REL-ANUL", publicada=90, plazo=20, estado="ANUL")
    _convocatoria("REL-ANUL-2", publicada=10, plazo=30)
    # Un año después es la renovación, no la segunda convocatoria.
    tarde = "Suministro de reactivos para el laboratorio de salud pública"
    _convocatoria("REL-TARDE", publicada=380, plazo=20, estado="ANUL", titulo=tarde)
    _convocatoria("REL-TARDE-2", publicada=10, plazo=30, titulo=tarde)
    # PSCP pone «anulada» en el expediente por una fila de lote: el otro lote sigue vivo.
    lotes = "Renovación de la red de comunicaciones de los centros educativos"
    _convocatoria("REL-LOTE", publicada=90, plazo=20, estado="ANUL", titulo=lotes)
    for numero in "12":
        insertar("lotes", licitacion_id="REL-LOTE", numero=numero, fecha_extraccion=_hace(90))
    _desierto("REL-LOTE", lote="2", motivo="desistimiento")
    _convocatoria("REL-LOTE-2", publicada=10, plazo=30, titulo=lotes)

    recalcular_relanzamientos()
    assert _pares() == {"REL-ANUL-2": "REL-ANUL"}
    # Si la anulada acaba adjudicándose, el enlace desaparece en la pasada siguiente.
    with connect() as c:
        c.execute("UPDATE licitaciones SET estado = 'RES' WHERE id_externo = 'REL-ANUL'")
    recalcular_relanzamientos()
    assert _pares() == {}


def _pares() -> dict[str, str]:
    """``{licitación: la anterior}``, tal como quedan guardados."""
    with connect() as c:
        filas = c.execute("SELECT licitacion_id, anterior_id FROM relanzamientos").fetchall()
    return {str(f[0]): str(f[1]) for f in filas}


def test_la_copia_de_otra_fuente_ni_es_la_segunda_ni_la_tapa(organo):
    """Dos plataformas publican lo mismo con días de diferencia, y nadie las ha emparejado."""
    _convocatoria("REL-1", publicada=80, plazo=20, estado="RES")
    _desierto("REL-1")
    _convocatoria("COPIA-1", publicada=78, plazo=18, fuente="pscp")
    otra = "Adquisición de licencias de ofimática para los servicios centrales"
    _convocatoria("OTRA-1", publicada=80, plazo=20, estado="ANUL", titulo=otra)
    _convocatoria("COPIA-2", publicada=6, plazo=36, titulo=otra, fuente="placsp_agregadas")
    # El lote mensual es la misma PLACSP con otra etiqueta.
    _convocatoria("OTRA-2", publicada=5, plazo=35, titulo=otra, fuente="bulk_202612")

    recalcular_relanzamientos()
    assert _pares() == {"OTRA-2": "OTRA-1", "COPIA-2": "OTRA-1"}


def test_ted_trae_la_segunda_pero_no_dice_que_la_primera_fallo(organo):
    """Cada aviso suyo es una fila: la del anuncio no se entera de cómo acabó."""
    _convocatoria("REL-1", publicada=80, plazo=20, estado="ANUL")
    _convocatoria("TED-2", publicada=5, plazo=35, fuente="ted")
    otra = "Adquisición de licencias de ofimática para los servicios centrales"
    _convocatoria("TED-OTRA-1", publicada=80, plazo=20, estado="RES", titulo=otra, fuente="ted")
    _desierto("TED-OTRA-1")
    _convocatoria("OTRA-2", publicada=5, plazo=35, titulo=otra)

    recalcular_relanzamientos()
    assert _pares() == {"TED-2": "REL-1"}


def test_el_sistema_dinamico_en_el_que_aun_se_entra_no_ha_fallado(organo):
    """Consta como adjudicado desde las primeras empresas admitidas, y sigue abierto años."""
    _convocatoria(
        "SDA-1",
        publicada=80,
        plazo=20,
        estado="ADJ",
        sistema_contratacion="sda",
        fecha_fin=_hace(-900),
    )
    _desierto("SDA-1")
    _convocatoria("REL-2", publicada=5, plazo=35)
    recalcular_relanzamientos()
    assert _pares() == {}

    # Cuando se acaba, sí.
    with connect() as c:
        c.execute("UPDATE licitaciones SET fecha_fin = %s WHERE id_externo = 'SDA-1'", (_hace(1),))
    recalcular_relanzamientos()
    assert _pares() == {"REL-2": "SDA-1"}


def test_el_titulo_corto_que_dice_que_es_la_segunda_tambien_se_encuentra(organo):
    corto = "Gestor de expedientes municipal"
    _convocatoria("REL-1", publicada=80, plazo=20, estado="ANUL", titulo=corto)
    _convocatoria(
        "REL-2",
        publicada=5,
        plazo=35,
        importe=105_000.0,
        titulo=f"{corto} (segunda convocatoria por haberse declarado desierta la anterior licitación)",
    )
    recalcular_relanzamientos()
    assert _pares() == {"REL-2": "REL-1"}


def test_sin_saber_si_lleva_iva_no_se_dice_que_el_presupuesto_cambio(organo):
    _convocatoria("REL-1", publicada=80, plazo=20, estado="ANUL", importe_tipo=None)
    _convocatoria("REL-2", publicada=5, plazo=35, importe=108_900.0, importe_tipo=None)
    recalcular_relanzamientos()

    anterior = convocatoria_anterior("REL-2")
    assert anterior is not None
    assert (anterior.importe, anterior.importe_actual) == (90_000.0, None)
