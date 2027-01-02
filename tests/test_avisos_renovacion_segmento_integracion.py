"""Avisos de los contratos que vencen del segmento de una regla, contra Postgres."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from db.database import connect
from db.events import get_events_by_type, pending_events
from db.repositories.cuentas import CuentasRepository
from db.repositories.notification_preferences import guardar_varias
from db.repositories.renovaciones import (
    casan_con_segmentos,
    totales_ventana,
    vencimientos_de_la_ventana,
)
from db.repositories.webhooks import WebhookRepository
from scheduler.jobs.event_dispatch import dispatch_pending
from scheduler.kpi_precompute import run_kpi_precompute
from services import avisos_renovacion_segmento as productor
from services import segmento_renovaciones as segmentos
from services import vencimientos_de_reglas as vencimientos
from services.avisos_outbox import emitir_vencimientos_de_cuentas
from services.cartera import emitir_avisos_de_fin
from services.renovaciones_prorroga import sumar_meses
from services.vencimientos_de_reglas import VENTANA, vencimientos_de_reglas
from services.watchlist_rules import WatchlistRule, create_rule
from tests.usuarios import (
    crear_miembro,
    crear_organizacion,
    crear_usuario,
    crear_usuario_con_organizacion,
)

HOY = date.today()


def _en_meses(meses: int, *, dias: int = 0) -> str:
    """La fecha que cae ``meses`` meses después de hoy, más ``dias``."""
    iso = sumar_meses(HOY.isoformat(), meses)
    assert iso is not None
    return (date.fromisoformat(iso) + timedelta(days=dias)).isoformat()


def _ejecutar(sql: str, *parametros: object) -> None:
    with connect() as c:
        c.execute(sql, parametros)


def _contrato(
    id_externo: str,
    fecha_fin: str | None,
    *,
    empresas: tuple[tuple[str, float | None], ...] = (("Incumbente SA", 120_000.0),),
    **campos: Any,
) -> None:
    fila: dict[str, Any] = {
        "id_externo": id_externo,
        "titulo": f"Soporte SAP {id_externo}",
        "estado": "ADJ",
        "organo_contratacion": "Ayuntamiento de Pruebas",
        "tecnologia": "SAP",
        "ccaa": "Madrid",
        "cpv": "72000000",
        "fecha_publicacion": "2024-01-01",
        "fecha_extraccion": "2024-01-01",
        "fecha_fin": fecha_fin,
        "analysis_universe": "technology_observed",
        "fuente": "placsp",
        **campos,
    }
    _ejecutar(
        f"INSERT INTO licitaciones ({', '.join(fila)}) VALUES ({', '.join(['%s'] * len(fila))})",  # noqa: S608 -- columnas fijadas por el test, valores parametrizados
        *fila.values(),
    )
    for nombre, importe in empresas:
        _ejecutar(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion) "
            "VALUES (%s, %s, %s, '2024-02-01', '2024-02-01')",
            id_externo,
            nombre,
            importe,
        )


def _mover_fin(id_externo: str, fecha_fin: str) -> None:
    _ejecutar("UPDATE licitaciones SET fecha_fin = %s WHERE id_externo = %s", fecha_fin, id_externo)


def _regla(user_id: int, org_id: int, *, visibility: str = "private", **criterios: Any) -> int:
    return create_rule(
        user_id, WatchlistRule(**criterios), organization_id=org_id, visibility=visibility
    )


def _avisos() -> list[dict[str, Any]]:
    return [e["payload"] for e in get_events_by_type(productor.EVENTO)]


def _ids(payload: dict[str, Any]) -> set[str]:
    return {fila[0] for fila in payload["avisados"]}


@pytest.fixture()
def ana(tmp_db) -> tuple[int, int]:
    """``(user_id, org_id)``."""
    return crear_usuario_con_organizacion("segmento-ana@example.test")


@pytest.fixture()
def cuerpos(monkeypatch) -> list[dict[str, Any]]:
    """Lo que sale por los webhooks, sin red."""
    entregados: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "db.webhooks.entregar_firmado",
        lambda **kw: entregados.append(json.loads(kw["body"])["data"]) or True,
    )
    return entregados


def _webhook(nombre: str, organization_id: int | None) -> None:
    WebhookRepository().create(
        name=nombre,
        url=f"https://hooks.example.test/{nombre}",
        event_types=["renovacion.*"],
        organization_id=organization_id,
    )


@pytest.fixture()
def con_regla_sap(ana) -> tuple[int, int]:
    """Ana, con una regla que casa con «SEG-1», que vence en cinco meses."""
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    return ana


def test_la_primera_pasada_agrupa_por_regla_y_dice_quien_lo_tiene(ana):
    for i in range(12):
        _contrato(f"SEG-{i:02d}", _en_meses(5, dias=i))
    _contrato("SEG-FUERA-VENTANA", _en_meses(14))
    _contrato("SEG-VENCIDO", (HOY - timedelta(days=3)).isoformat())
    _contrato("SEG-OTRA-TEC", _en_meses(5), tecnologia="Salesforce")
    regla = _regla(*ana, nombre="SAP en Madrid", tecnologia="SAP", ccaa="Madrid")

    assert productor.emitir_vencimientos_de_segmentos() == 1

    (aviso,) = _avisos()
    assert aviso["rule_id"] == regla
    assert aviso["total"] == 12
    assert len(aviso["contratos"]) == productor.MAX_CONTRATOS_EN_AVISO
    assert _ids(aviso) == {f"SEG-{i:02d}" for i in range(12)}
    assert aviso["contratos"][0] == {
        "licitacion_id": "SEG-00",
        "titulo": "Soporte SAP SEG-00",
        "organo": "Ayuntamiento de Pruebas",
        "adjudicatarias": [{"empresa": "Incumbente SA", "importe_adjudicado": 120_000.0}],
        "fecha_fin": _en_meses(5),
        "fecha_fin_origen": "real",
        "ventana_meses": 6,
    }
    assert aviso["importe_base"] == "sin_iva"
    assert aviso["aviso_titulo"] == "12 contratos por vencer"
    assert "Lo tiene Incumbente SA (120.000 € sin IVA)" in aviso["aviso_detalle"]
    assert "(publicada)" in aviso["aviso_detalle"]
    assert aviso["aviso_detalle"].endswith("Y 9 más.")
    assert aviso["seguidores"] == [{"user_id": ana[0], "organization_id": ana[1]}]


def test_el_enlace_filtra_por_el_segmento_de_la_regla(ana):
    _contrato("SEG-1", _en_meses(11), importe=90_000.0, organo_contratacion="Diputación de Ávila")
    _regla(*ana, tecnologia="SAP", organo="Diputación de Ávila", min_importe=50_000, cpv="72")
    productor.emitir_vencimientos_de_segmentos()

    ruta = urlparse(_avisos()[0]["enlace"])
    assert ruta.path == "/mi-pipeline"
    assert parse_qs(ruta.query) == {
        "vista": ["renovaciones"],
        "meses": ["12"],
        "en_prorroga": ["0"],
        "tecnologia": ["SAP"],
        "importe_min": ["50000"],
        "cpv": ["72"],
        "organo": ["Diputación de Ávila"],
    }


def test_una_fecha_calculada_dice_desde_que(ana):
    inicio = sumar_meses(_en_meses(5), -24)
    _contrato("SEG-CALC", None, fecha_inicio=inicio, duracion_valor=2, duracion_unidad="ANN")
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    (aviso,) = _avisos()
    assert aviso["contratos"][0]["fecha_fin_origen"] == "estimada_inicio"
    assert "(calculada: inicio más duración)" in aviso["aviso_detalle"]


def test_varias_adjudicatarias_son_un_contrato_y_no_se_suman(ana):
    empresas = (("Uno SL", 80_000.0), ("Dos SL", None), ("Tres", 1.0))
    _contrato("SEG-UTE", _en_meses(3), empresas=empresas)
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    (aviso,) = _avisos()
    assert aviso["total"] == 1
    adjudicatarias = aviso["contratos"][0]["adjudicatarias"]
    assert [a["importe_adjudicado"] for a in adjudicatarias] == [80_000.0, None, 1.0]
    assert "Uno SL (80.000 € sin IVA), Dos SL (importe sin dato) y 1 más" in aviso["aviso_detalle"]


def test_cada_criterio_del_segmento_acota(ana):
    """Dos contratos iguales salvo en lo que mira el criterio: solo casa uno."""
    casos: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = {
        "keyword": ({"keyword": "nóminas"}, {"titulo": "Gestión de nominas"}, {}),
        "cpv": ({"cpv": "4800"}, {"cpv": "48000000"}, {}),
        "ccaa": ({"ccaa": "Galicia"}, {"ccaa": "Galicia"}, {}),
        "organo": (
            {"organo": "Diputación de Lugo"},
            {"organo_contratacion": "DIPUTACIÓN DE LUGO"},
            {},
        ),
        "tecnologia": ({"tecnologia": "Oracle"}, {"tecnologia": "Oracle"}, {}),
        "provincia": ({"provincia": "Ávila"}, {"provincia": "Ávila"}, {"provincia": "Soria"}),
        "tipo_contrato": ({"tipo_contrato": "1"}, {"tipo_contrato": "1"}, {"tipo_contrato": "2"}),
        "procedimiento": ({"procedimiento": "3"}, {"procedimiento": "3"}, {"procedimiento": "1"}),
        "min_importe": ({"min_importe": 1e6}, {"empresas": (("Grande", 2e6),)}, {}),
        "max_importe": ({"max_importe": 100.0}, {"empresas": (("Mínima", 50.0),)}, {}),
    }
    for campo, (_, casa, no_casa) in casos.items():
        _contrato(f"SI-{campo}", _en_meses(5), **casa)
        _contrato(f"NO-{campo}", _en_meses(5), **no_casa)
    reglas = {_regla(*ana, **criterio): campo for campo, (criterio, _, _) in casos.items()}

    assert productor.emitir_vencimientos_de_segmentos() == len(casos)

    assert {reglas[aviso["rule_id"]]: _ids(aviso) for aviso in _avisos()} == {
        campo: {f"SI-{campo}"} for campo in casos
    }


@pytest.mark.parametrize(
    ("importe", "criterio"),
    [(None, {"min_importe": 1}), (None, {"max_importe": 100.0}), (0.0, {"max_importe": 100.0})],
)
def test_sin_importe_publicado_no_cumple_un_filtro_de_importe(ana, importe, criterio):
    _contrato("SEG-SIN-IMPORTE", _en_meses(5), empresas=(("Incumbente", importe),))
    _regla(*ana, tecnologia="SAP", **criterio)
    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_no_avisan_las_reglas_sin_segmento_ni_las_pausadas(con_regla_sap):
    # Criterios de la presentación de ofertas: no dicen nada de un adjudicado.
    _regla(*con_regla_sap, plazo_min_dias=10)
    _regla(*con_regla_sap, banda_min="Caliente")
    _regla(*con_regla_sap, cierre_desde=HOY, cierre_hasta=HOY + timedelta(days=30))
    _ejecutar("UPDATE watchlist_rules SET active = 0 WHERE tecnologia = 'SAP'")

    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_el_plazo_y_el_cierre_se_ignoran_si_hay_segmento(ana):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP", plazo_min_dias=10, cierre_hasta=HOY, banda_min="Caliente")
    assert productor.emitir_vencimientos_de_segmentos() == 1


def test_la_regla_compartida_avisa_solo_a_su_duena_en_su_organizacion(ana):
    bea, _ = crear_usuario_con_organizacion("segmento-bea@example.test")
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP", visibility="organization")
    productor.emitir_vencimientos_de_segmentos()

    (evento,) = pending_events()
    assert evento["event_type"] == productor.EVENTO
    assert evento["organization_id"] == ana[1]
    assert bea not in {s["user_id"] for s in evento["payload"]["seguidores"]}


@pytest.mark.parametrize(
    ("al_evaluar", "antes_de_repartir", "sale"),
    [
        ("organization", None, True),
        ("private", None, False),
        ("private", "UPDATE watchlist_rules SET visibility = 'organization'", False),
        ("organization", "UPDATE watchlist_rules SET visibility = 'private'", False),
        ("organization", "UPDATE watchlist_rules SET active = 0", False),
        (
            "organization",
            "UPDATE domain_events "
            "SET payload_json = (payload_json::jsonb - 'regla_compartida')::text",
            False,
        ),
    ],
    ids=["compartida", "privada", "pasa-a-compartida", "pasa-a-privada", "se-pausa", "sin-marca"],
)
def test_al_webhook_del_equipo_solo_sale_la_regla_que_era_y_sigue_siendo_compartida(
    tmp_db, cuerpos, al_evaluar, antes_de_repartir, sale
):
    """La campana de su dueña no depende de eso: es suya en todos los casos."""
    equipo = crear_organizacion("segmento-equipo")
    ana = (crear_miembro(equipo, "segmento-ana@example.test"), equipo)
    _webhook("equipo", equipo)
    _contrato("SEG-1", _en_meses(5))
    regla = _regla(*ana, tecnologia="SAP", visibility=al_evaluar)
    assert productor.emitir_vencimientos_de_segmentos() == 1
    if antes_de_repartir:
        _ejecutar(antes_de_repartir)
    dispatch_pending()

    assert [datos["rule_id"] for datos in cuerpos] == ([regla] if sale else [])
    assert not any("regla_compartida" in datos for datos in cuerpos)
    with connect() as c:
        campana = c.execute("SELECT user_id, rule_id FROM user_notifications").fetchall()
    assert [tuple(fila) for fila in campana] == [(ana[0], regla)]


@pytest.mark.parametrize("en_pausa", [False, True])
def test_la_regla_privada_sale_por_el_webhook_de_la_organizacion_personal(ana, cuerpos, en_pausa):
    """Ahí no hay nadie más. El de la instancia lo leen otros y no la recibe."""
    _webhook("mio", ana[1])
    _webhook("instancia", None)
    _contrato("SEG-1", _en_meses(5))
    regla = _regla(*ana, tecnologia="SAP")
    assert productor.emitir_vencimientos_de_segmentos() == 1
    if en_pausa:
        _ejecutar("UPDATE watchlist_rules SET active = 0")
    dispatch_pending()

    assert [datos["rule_id"] for datos in cuerpos] == ([] if en_pausa else [regla])


def test_quien_dejo_la_organizacion_no_recibe_el_aviso(con_regla_sap):
    _ejecutar(
        "UPDATE organization_memberships SET status = 'revoked' "
        "WHERE user_id = %s AND organization_id = %s",
        *con_regla_sap,
    )
    assert productor.emitir_vencimientos_de_segmentos() == 0


def _oportunidad(org_id: int, licitacion_id: str, status: str, responsable: int | None) -> None:
    _ejecutar(
        "INSERT INTO pursuits (organization_id, licitacion_id, status, responsible_user_id, "
        " created_at, updated_at) VALUES (%s, %s, %s, %s, '2026-09-01', '2026-09-01')",
        org_id,
        licitacion_id,
        status,
        responsable,
    )


def _en_cartera(
    org_id: int, licitacion_id: str, *, responsable: int | None, fecha_fin: str | None
) -> None:
    _oportunidad(org_id, licitacion_id, "won", responsable)
    _ejecutar(
        "INSERT INTO contratos_cartera (organization_id, pursuit_id, licitacion_id, "
        " fecha_fin_efectiva, created_at, updated_at) "
        "SELECT organization_id, id, licitacion_id, %s, '2026-09-01', '2026-09-01' "
        "FROM pursuits WHERE licitacion_id = %s",
        fecha_fin,
        licitacion_id,
    )


def test_guardar_o_preparar_un_contrato_no_calla_su_aviso(ana):
    """El favorito avisa a 30, 7 y 1 días y la oportunidad no mira el fin: aquí faltan meses."""
    user_id, org_id = ana
    _contrato("SEG-FAVORITO", _en_meses(5))
    _contrato("SEG-OPORTUNIDAD", _en_meses(2))
    _ejecutar(
        "INSERT INTO watchlist_items (user_key, user_id, id_externo, created_at, "
        " organization_id) VALUES ('clave', %s, 'SEG-FAVORITO', '2026-09-01', %s)",
        user_id,
        org_id,
    )
    _oportunidad(org_id, "SEG-OPORTUNIDAD", "preparing", user_id)
    _regla(user_id, org_id, tecnologia="SAP")

    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[0]) == {"SEG-FAVORITO", "SEG-OPORTUNIDAD"}


@pytest.fixture()
def cuenta(ana) -> tuple[int, int]:
    """Ana, cuya organización sigue como cuenta al «Ayuntamiento Seguido»."""
    CuentasRepository().follow(
        organization_id=ana[1], organo_nombre="AYUNTAMIENTO SEGUIDO", user_id=ana[0]
    )
    return ana


def _contrato_de_cuenta(id_externo: str, fecha_fin: str) -> None:
    _contrato(id_externo, fecha_fin, organo_contratacion="Ayuntamiento Seguido")


def test_seguir_la_cuenta_no_calla_lo_que_su_aviso_no_conto(cuenta):
    """El de la cuenta solo salta al cruzar los seis meses: antes y después no dice nada."""
    _contrato_de_cuenta("SEG-CUENTA", _en_meses(5))
    _contrato_de_cuenta("SEG-CUENTA-LEJOS", _en_meses(11))
    _regla(*cuenta, tecnologia="SAP")

    assert emitir_vencimientos_de_cuentas() == 0
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[0]) == {"SEG-CUENTA", "SEG-CUENTA-LEJOS"}


def test_lo_que_ya_conto_la_cuenta_no_se_repite_hasta_los_tres_meses(cuenta):
    fin = (HOY + timedelta(days=180)).isoformat()
    _contrato_de_cuenta("SEG-CUENTA", fin)
    _contrato_de_cuenta("SEG-PRORROGADO", fin)
    mia = _regla(*cuenta, tecnologia="SAP")
    suya = _regla(*crear_usuario_con_organizacion("segmento-otro@example.test"), tecnologia="SAP")
    assert emitir_vencimientos_de_cuentas() == 2
    # La cuenta avisó de otro final: del nuevo no ha dicho nada.
    _mover_fin("SEG-PRORROGADO", _en_meses(9))

    productor.emitir_vencimientos_de_segmentos()
    por_regla = {a["rule_id"]: _ids(a) for a in _avisos()}
    assert por_regla[mia] == {"SEG-PRORROGADO"}
    # Lo que se avisó a una organización no silencia a otra.
    assert por_regla[suya] == {"SEG-CUENTA", "SEG-PRORROGADO"}

    # A tres meses la cuenta ya no avisa, y la regla sí.
    productor.emitir_vencimientos_de_segmentos(HOY + timedelta(days=100))
    assert "SEG-CUENTA" in _ids([a for a in _avisos() if a["rule_id"] == mia][-1])


def test_quien_apago_el_aviso_de_la_cuenta_recibe_el_de_su_regla(cuenta):
    _contrato_de_cuenta("SEG-CUENTA", (HOY + timedelta(days=180)).isoformat())
    _regla(*cuenta, tecnologia="SAP")
    guardar_varias(cuenta[0], [("cuenta.vencimiento_proximo", "in_app", "off", None)])
    assert emitir_vencimientos_de_cuentas() == 1

    assert productor.emitir_vencimientos_de_segmentos() == 1


def test_la_cartera_propia_queda_fuera_solo_si_alguien_recibe_su_aviso(ana):
    """`pursuit.cartera_vence` va al responsable: sin él no le llega a nadie."""
    user_id, org_id = ana
    fin = _en_meses(5)
    for id_externo, responsable, fecha_fin in (
        ("SEG-CARTERA", user_id, fin),
        ("SEG-SIN-RESPONSABLE", None, fin),
        ("SEG-RESPONSABLE-FUERA", crear_usuario("segmento-baja@example.test"), fin),
        ("SEG-SIN-FECHA", user_id, None),
    ):
        _contrato(id_externo, fin)
        _en_cartera(org_id, id_externo, responsable=responsable, fecha_fin=fecha_fin)
    _regla(user_id, org_id, tecnologia="SAP")

    emitir_avisos_de_fin()
    productor.emitir_vencimientos_de_segmentos()

    de_cartera = {
        e["payload"]["licitacion_id"]
        for e in get_events_by_type("pursuit.cartera_vence")
        if user_id in e["payload"]["destinatarios"]
    }
    assert de_cartera == {"SEG-CARTERA"}
    assert _ids(_avisos()[0]) == {"SEG-SIN-RESPONSABLE", "SEG-RESPONSABLE-FUERA", "SEG-SIN-FECHA"}


def _pasar_dias(dias: int) -> None:
    """Como si el último aviso y la última evaluación fueran de hace ``dias``."""
    marca = (HOY - timedelta(days=dias)).isoformat()
    _ejecutar(
        "UPDATE domain_events SET created_at = %s WHERE event_type = %s", marca, productor.EVENTO
    )
    _ejecutar(
        "UPDATE ingestion_cursors SET last_seen_updated = %s WHERE source = %s",
        marca,
        productor.CURSOR,
    )


def test_se_evalua_una_vez_al_dia(con_regla_sap, monkeypatch):
    assert productor.emitir_vencimientos_de_segmentos() == 1

    monkeypatch.setattr(
        productor, "filas_de_reglas_a_evaluar", lambda: pytest.fail("no debía evaluar")
    )
    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_dos_pasadas_a_la_vez_avisan_una_vez(con_regla_sap, monkeypatch):
    """La segunda arranca cuando la primera ya leyó qué se avisó y aún no ha escrito."""
    de_la_otra: list[int] = []

    def _con_otra_pasada_en_medio(**kwargs):
        monkeypatch.setattr(productor, "vencimientos_de_la_ventana", vencimientos_de_la_ventana)
        de_la_otra.append(productor.emitir_vencimientos_de_segmentos())
        return vencimientos_de_la_ventana(**kwargs)

    monkeypatch.setattr(productor, "vencimientos_de_la_ventana", _con_otra_pasada_en_medio)
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert de_la_otra == [0]
    assert len(_avisos()) == 1


def test_una_pasada_que_falla_no_deja_el_dia_sin_evaluar(con_regla_sap, monkeypatch):
    def _falla(**_):
        raise RuntimeError("consulta caída")

    with monkeypatch.context() as m:
        m.setattr(productor, "vencimientos_de_la_ventana", _falla)
        with pytest.raises(RuntimeError):
            productor.emitir_vencimientos_de_segmentos()
    assert productor.emitir_vencimientos_de_segmentos() == 1


def test_una_regla_descansa_entre_avisos_y_no_pierde_lo_que_cruza(con_regla_sap):
    productor.emitir_vencimientos_de_segmentos()
    _contrato("SEG-2", _en_meses(5))

    _pasar_dias(productor.DIAS_ENTRE_AVISOS - 1)
    assert productor.emitir_vencimientos_de_segmentos() == 0

    _pasar_dias(productor.DIAS_ENTRE_AVISOS)
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[-1]) == {"SEG-2"}


@pytest.mark.parametrize(
    ("meses", "avisa"),
    [
        (5, False),
        # Una prórroga corta lo saca de la ventana de 6 y lo devuelve a la de 12.
        (7, False),
        # Baja a la ventana de 3: es más urgente que lo que se contó.
        (2, True),
    ],
)
def test_una_fecha_que_se_mueve_solo_reavisa_si_dice_algo_nuevo(con_regla_sap, meses, avisa):
    productor.emitir_vencimientos_de_segmentos()

    _mover_fin("SEG-1", _en_meses(meses))
    _pasar_dias(30)
    assert productor.emitir_vencimientos_de_segmentos() == int(avisa)


def test_una_prorroga_de_un_ano_es_otro_final(ana):
    """Avisado a 3 meses, prorrogado un año: vuelve a contarse al acercarse otra vez."""
    _contrato("SEG-1", _en_meses(1))
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    prorrogado = _en_meses(13)
    dentro_de_ocho = date.fromisoformat(_en_meses(8))
    ventana = productor.ventana_cruzada(prorrogado, dentro_de_ocho, productor.VENTANAS_MESES)
    assert ventana == 6
    contrato: Any = {"ventana_meses": ventana, "fecha_fin": prorrogado}
    previos = productor._avisos_previos(get_events_by_type(productor.EVENTO))
    assert not productor._ya_avisado(contrato, previos["SEG-1"])


def test_el_segmento_se_resuelve_en_una_consulta_por_tanda(ana, monkeypatch):
    _contrato("SEG-1", _en_meses(5))
    # La primera regla va dos veces: es un solo segmento.
    for cpv in (
        "72",
        "72",
        *(f"72{i:02d}" for i in range(1, segmentos.SEGMENTOS_POR_CONSULTA + 1)),
    ):
        _regla(*ana, tecnologia="SAP", cpv=cpv)
    tandas: list[int] = []

    def _contar(lote, ids):
        tandas.append(len(lote))
        return casan_con_segmentos(lote, ids)

    monkeypatch.setattr(segmentos, "casan_con_segmentos", _contar)
    productor.emitir_vencimientos_de_segmentos()
    assert tandas == [segmentos.SEGMENTOS_POR_CONSULTA, 1]


def test_las_reglas_juntan_sus_vencimientos_sin_repetir_un_contrato(tmp_db):
    _contrato("SEG-2", _en_meses(8))
    # Dos lotes, y solo uno llega al importe de la regla: entra el contrato con los dos.
    _contrato("SEG-1", _en_meses(5), empresas=(("Una SA", 90_000.0), ("Otra SL", 9_000.0)))
    _contrato("SEG-BARATO", _en_meses(3), empresas=(("Mini SL", 3_000.0),), ccaa="Galicia")
    _contrato("SEG-AJENO", _en_meses(4), tecnologia="ORACLE", ccaa="Galicia")
    reglas = [
        WatchlistRule(tecnologia="SAP", min_importe=50_000),
        WatchlistRule(ccaa="Madrid", min_importe=50_000),
        # Sin mercado: el plazo no dice nada de un contrato que se acaba.
        WatchlistRule(plazo_min_dias=15),
    ]

    leidos = vencimientos_de_reglas(reglas, limit=1)
    assert leidos.total == 2
    (primero,) = leidos.items
    assert (primero.licitacion_id, primero.empresas) == ("SEG-1", ["Una SA", "Otra SL"])
    # Una UTE repite el importe en cada miembro: no se da uno como si fuera el total.
    assert primero.importe_adjudicado is None
    assert vencimientos_de_reglas(reglas[2:], limit=1).total == 0


def test_los_vencimientos_miran_todos_los_cpv_y_lo_que_la_regla_excluye(tmp_db):
    _contrato("SEG-72", _en_meses(3), cpv="72260000")
    _contrato("SEG-48", _en_meses(4), cpv="48000000")
    _contrato("SEG-50", _en_meses(5), cpv="50000000")

    def _vencen(**criterios: Any) -> list[str]:
        leidos = vencimientos_de_reglas([WatchlistRule(**criterios)], limit=10)
        return [v.licitacion_id for v in leidos.items]

    # Varios CPV no caben en el filtro de la pestaña Renovaciones, pero sí aquí.
    assert _vencen(cpvs=["72", "48"]) == ["SEG-72", "SEG-48"]
    assert _vencen(tecnologia="SAP", excluir_cpvs=["72"]) == ["SEG-48", "SEG-50"]


def test_la_ventana_de_vencimientos_se_lee_precalculada(tmp_db, monkeypatch):
    _contrato("SEG-1", _en_meses(5))
    regla = WatchlistRule(tecnologia="SAP")
    en_vivo = vencimientos_de_reglas([regla], limit=4)
    run_kpi_precompute()

    def _otra_vez() -> list[tuple[str, float | None]]:
        raise AssertionError("se recorrió la ventana entera teniéndola guardada")

    monkeypatch.setattr(vencimientos, "VENTANA", replace(VENTANA, calcular=_otra_vez))
    assert vencimientos_de_reglas([regla], limit=4) == en_vivo
    assert en_vivo.total == 1


def test_la_ventana_del_aviso_es_la_de_la_pantalla(ana):
    """El aviso no puede tener su propia idea de qué contratos vencen."""
    _contrato("SEG-1", _en_meses(5))
    _contrato("SEG-2", _en_meses(11))
    _contrato("SEG-LEJOS", _en_meses(13))
    _contrato("SEG-NO-TEC", _en_meses(5), analysis_universe="other", tecnologia=None)
    # La PSCP guarda su propio universo: entra por la etiqueta o por el CPV, como en el listado.
    pscp = {"analysis_universe": "pscp_observed", "fuente": "pscp"}
    _contrato("SEG-PSCP", _en_meses(6), **pscp)
    _contrato(
        "SEG-PSCP-CPV", _en_meses(7), **pscp, tecnologia=None, inclusion_reason="cpv_ti_universe"
    )
    _contrato("SEG-PSCP-SIN", _en_meses(7), **pscp, tecnologia=None)
    # Una lista de contratos menores ya celebrados no es algo que se relicite.
    _contrato("SEG-PSCP-AGR", _en_meses(7), **pscp, estado="AGR")
    _contrato("SEG-SIN-ESTADO", _en_meses(8), estado=None)
    filas = vencimientos_de_la_ventana(months_ahead=12)
    assert [f["licitacion_id"] for f in filas] == [
        "SEG-1",
        "SEG-PSCP",
        "SEG-PSCP-CPV",
        "SEG-SIN-ESTADO",
        "SEG-2",
    ]
    (totales,) = totales_ventana(
        months_ahead=12, tecnologias=None, riesgo_alto=0.5, dias_caliente=90
    )
    assert totales["contratos_venciendo"] == len(filas)
