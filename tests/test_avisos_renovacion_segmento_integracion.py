"""Avisos de los contratos que vencen del segmento de una regla, contra Postgres."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from db.database import connect, connect_read
from db.repositories.renovaciones import casan_con_segmentos, vencimientos_de_la_ventana
from services import avisos_renovacion_segmento as productor
from services.renovaciones_prorroga import sumar_meses
from services.watchlist_rules import WatchlistRule, create_rule

HOY = date.today()


def _en_meses(meses: int, *, dias: int = 0) -> str:
    """La fecha que cae ``meses`` meses después de hoy, más ``dias``."""
    iso = sumar_meses(HOY.isoformat(), meses)
    assert iso is not None
    return (date.fromisoformat(iso) + timedelta(days=dias)).isoformat()


def _persona(email: str) -> tuple[int, int]:
    """``(user_id, org_id)`` de una cuenta nueva con su organización personal."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email=email,
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Comercial",
    )
    return user_id, int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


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
    with connect() as c:
        c.execute(
            f"INSERT INTO licitaciones ({', '.join(fila)}) VALUES ({', '.join(['%s'] * len(fila))})",  # noqa: S608 -- columnas fijadas por el test, valores parametrizados
            tuple(fila.values()),
        )
        for nombre, importe in empresas:
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
                " fecha_adjudicacion, fecha_extraccion) VALUES (%s, %s, %s, '2024-02-01', "
                " '2024-02-01')",
                (id_externo, nombre, importe),
            )


def _mover_fin(id_externo: str, fecha_fin: str) -> None:
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_fin = %s WHERE id_externo = %s", (fecha_fin, id_externo)
        )


def _regla(user_id: int, org_id: int, **criterios: Any) -> int:
    visibility = criterios.pop("visibility", "private")
    return create_rule(
        user_id, WatchlistRule(**criterios), organization_id=org_id, visibility=visibility
    )


def _avisos() -> list[dict[str, Any]]:
    from db.events import get_events_by_type

    return [e["payload"] for e in get_events_by_type(productor.EVENTO)]


def _ids(payload: dict[str, Any]) -> set[str]:
    return {fila[0] for fila in payload["avisados"]}


@pytest.fixture()
def ana(tmp_db) -> tuple[int, int]:
    return _persona("segmento-ana@example.test")


# ── El primer aviso ──────────────────────────────────────────────────────────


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
    primero = aviso["contratos"][0]
    assert primero == {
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
    assert ruta.path == "/mercado"
    assert parse_qs(ruta.query) == {
        "vista": ["renovaciones"],
        "meses": ["12"],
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
    _contrato(
        "SEG-UTE", _en_meses(3), empresas=(("Uno SL", 80_000.0), ("Dos SL", None), ("Tres", 1.0))
    )
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    (aviso,) = _avisos()
    assert aviso["total"] == 1
    assert [a["importe_adjudicado"] for a in aviso["contratos"][0]["adjudicatarias"]] == [
        80_000.0,
        None,
        1.0,
    ]
    assert "Uno SL (80.000 € sin IVA), Dos SL (importe sin dato) y 1 más" in aviso["aviso_detalle"]


# ── Qué regla avisa y de qué ─────────────────────────────────────────────────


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

    for aviso in _avisos():
        campo = reglas[aviso["rule_id"]]
        assert _ids(aviso) == {f"SI-{campo}"}, campo


@pytest.mark.parametrize(
    ("importe", "criterio"),
    [(None, {"min_importe": 1}), (None, {"max_importe": 100.0}), (0.0, {"max_importe": 100.0})],
)
def test_sin_importe_publicado_no_cumple_un_filtro_de_importe(ana, importe, criterio):
    _contrato("SEG-SIN-IMPORTE", _en_meses(5), empresas=(("Incumbente", importe),))
    _regla(*ana, tecnologia="SAP", **criterio)
    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_no_avisan_las_reglas_sin_segmento_ni_las_pausadas(ana):
    _contrato("SEG-1", _en_meses(5))
    # Criterios de la presentación de ofertas: no dicen nada de un adjudicado.
    _regla(*ana, plazo_min_dias=10)
    _regla(*ana, banda_min="Caliente")
    _regla(*ana, cierre_desde=HOY, cierre_hasta=HOY + timedelta(days=30))
    pausada = _regla(*ana, tecnologia="SAP")
    with connect() as c:
        c.execute("UPDATE watchlist_rules SET active = 0 WHERE id = %s", (pausada,))

    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_el_plazo_y_el_cierre_se_ignoran_si_hay_segmento(ana):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP", plazo_min_dias=10, cierre_hasta=HOY, banda_min="Caliente")
    assert productor.emitir_vencimientos_de_segmentos() == 1


# ── Organización ─────────────────────────────────────────────────────────────


def test_la_regla_compartida_avisa_solo_a_su_duena_en_su_organizacion(ana):
    bea = _persona("segmento-bea@example.test")
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP", visibility="organization")
    productor.emitir_vencimientos_de_segmentos()

    with connect_read() as c:
        ((organizacion,),) = c.execute(
            "SELECT organization_id FROM domain_events WHERE event_type = %s", (productor.EVENTO,)
        ).fetchall()
    assert organizacion == ana[1]
    assert bea[0] not in {s["user_id"] for s in _avisos()[0]["seguidores"]}


def test_quien_dejo_la_organizacion_no_recibe_el_aviso(ana):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    with connect() as c:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' "
            "WHERE organization_id = %s AND user_id = %s",
            (ana[1], ana[0]),
        )
    assert productor.emitir_vencimientos_de_segmentos() == 0


# ── Lo que ya avisa otra vía ─────────────────────────────────────────────────


def _oportunidad(org_id: int, licitacion_id: str, status: str, responsable: int | None) -> int:
    with connect() as c:
        ((pursuit_id,),) = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, status, responsible_user_id, "
            " created_at, updated_at) VALUES (%s, %s, %s, %s, '2026-09-01', '2026-09-01') "
            "RETURNING id",
            (org_id, licitacion_id, status, responsable),
        ).fetchall()
    return int(pursuit_id)


def _en_cartera(
    org_id: int, licitacion_id: str, *, responsable: int | None, fecha_fin: str | None
) -> None:
    pursuit_id = _oportunidad(org_id, licitacion_id, "won", responsable)
    with connect() as c:
        c.execute(
            "INSERT INTO contratos_cartera (organization_id, pursuit_id, licitacion_id, "
            " fecha_fin_efectiva, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, '2026-09-01', '2026-09-01')",
            (org_id, pursuit_id, licitacion_id, fecha_fin),
        )


def test_guardar_o_preparar_un_contrato_no_calla_su_aviso(ana):
    """El favorito avisa a 30, 7 y 1 días y la oportunidad no mira el fin: aquí faltan meses."""
    user_id, org_id = ana
    _contrato("SEG-FAVORITO", _en_meses(5))
    _contrato("SEG-OPORTUNIDAD", _en_meses(2))
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, created_at, "
            " organization_id) VALUES ('clave', %s, 'SEG-FAVORITO', '2026-09-01', %s)",
            (user_id, org_id),
        )
    _oportunidad(org_id, "SEG-OPORTUNIDAD", "preparing", user_id)
    _regla(user_id, org_id, tecnologia="SAP")

    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[0]) == {"SEG-FAVORITO", "SEG-OPORTUNIDAD"}


@pytest.fixture()
def cuenta(ana) -> tuple[int, int]:
    """Ana, cuya organización sigue como cuenta al «Ayuntamiento Seguido»."""
    from db.repositories.cuentas import CuentasRepository

    CuentasRepository().follow(
        organization_id=ana[1], organo_nombre="AYUNTAMIENTO SEGUIDO", user_id=ana[0]
    )
    return ana


def _contrato_de_cuenta(id_externo: str, fecha_fin: str) -> None:
    _contrato(id_externo, fecha_fin, organo_contratacion="Ayuntamiento Seguido")


def test_seguir_la_cuenta_no_calla_lo_que_su_aviso_no_conto(cuenta):
    """El de la cuenta solo salta al cruzar los seis meses: antes y después no dice nada."""
    from services.avisos_outbox import emitir_vencimientos_de_cuentas

    _contrato_de_cuenta("SEG-CUENTA", _en_meses(5))
    _contrato_de_cuenta("SEG-CUENTA-LEJOS", _en_meses(11))
    _regla(*cuenta, tecnologia="SAP")

    assert emitir_vencimientos_de_cuentas() == 0
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[0]) == {"SEG-CUENTA", "SEG-CUENTA-LEJOS"}


def test_lo_que_ya_conto_la_cuenta_no_se_repite_hasta_los_tres_meses(cuenta):
    from services.avisos_outbox import emitir_vencimientos_de_cuentas

    fin = (HOY + timedelta(days=180)).isoformat()
    _contrato_de_cuenta("SEG-CUENTA", fin)
    _contrato_de_cuenta("SEG-PRORROGADO", fin)
    mia = _regla(*cuenta, tecnologia="SAP")
    otra = _persona("segmento-otro@example.test")
    suya = _regla(*otra, tecnologia="SAP")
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
    from db.repositories.notification_preferences import guardar_varias
    from services.avisos_outbox import emitir_vencimientos_de_cuentas

    _contrato_de_cuenta("SEG-CUENTA", (HOY + timedelta(days=180)).isoformat())
    _regla(*cuenta, tecnologia="SAP")
    guardar_varias(cuenta[0], [("cuenta.vencimiento_proximo", "in_app", "off", None)])
    assert emitir_vencimientos_de_cuentas() == 1

    assert productor.emitir_vencimientos_de_segmentos() == 1


def test_la_cartera_propia_queda_fuera_solo_si_alguien_recibe_su_aviso(ana):
    """`pursuit.cartera_vence` va al responsable: sin él no le llega a nadie."""
    from services.cartera import emitir_avisos_de_fin

    user_id, org_id = ana
    baja_id, _ = _persona("segmento-baja@example.test")
    fin = _en_meses(5)
    for id_externo, responsable, fecha_fin in (
        ("SEG-CARTERA", user_id, fin),
        ("SEG-SIN-RESPONSABLE", None, fin),
        ("SEG-RESPONSABLE-FUERA", baja_id, fin),
        ("SEG-SIN-FECHA", user_id, None),
    ):
        _contrato(id_externo, fin)
        _en_cartera(org_id, id_externo, responsable=responsable, fecha_fin=fecha_fin)
    _regla(user_id, org_id, tecnologia="SAP")

    emitir_avisos_de_fin()
    productor.emitir_vencimientos_de_segmentos()

    from db.events import get_events_by_type

    de_cartera = {
        e["payload"]["licitacion_id"]
        for e in get_events_by_type("pursuit.cartera_vence")
        if user_id in e["payload"]["destinatarios"]
    }
    assert de_cartera == {"SEG-CARTERA"}
    assert _ids(_avisos()[0]) == {"SEG-SIN-RESPONSABLE", "SEG-RESPONSABLE-FUERA", "SEG-SIN-FECHA"}


# ── Una vez ──────────────────────────────────────────────────────────────────


def _pasar_dias(dias: int) -> None:
    """Como si el último aviso y la última evaluación fueran de hace ``dias``."""
    with connect() as c:
        c.execute(
            "UPDATE domain_events SET created_at = %s WHERE event_type = %s",
            ((HOY - timedelta(days=dias)).isoformat(), productor.EVENTO),
        )
        c.execute(
            "UPDATE ingestion_cursors SET last_seen_updated = %s WHERE source = %s",
            ((HOY - timedelta(days=dias)).isoformat(), productor.CURSOR),
        )


def test_se_evalua_una_vez_al_dia(ana, monkeypatch):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    assert productor.emitir_vencimientos_de_segmentos() == 1

    monkeypatch.setattr(
        productor, "filas_de_reglas_a_evaluar", lambda: pytest.fail("no debía evaluar")
    )
    assert productor.emitir_vencimientos_de_segmentos() == 0


def test_dos_pasadas_a_la_vez_avisan_una_vez(ana, monkeypatch):
    """La segunda arranca cuando la primera ya leyó qué se avisó y aún no ha escrito."""
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    de_la_otra: list[int] = []

    def _con_otra_pasada_en_medio(**kwargs):
        monkeypatch.setattr(productor, "vencimientos_de_la_ventana", vencimientos_de_la_ventana)
        de_la_otra.append(productor.emitir_vencimientos_de_segmentos())
        return vencimientos_de_la_ventana(**kwargs)

    monkeypatch.setattr(productor, "vencimientos_de_la_ventana", _con_otra_pasada_en_medio)
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert de_la_otra == [0]
    assert len(_avisos()) == 1


def test_una_pasada_que_falla_no_deja_el_dia_sin_evaluar(ana, monkeypatch):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")

    def _falla(**_):
        raise RuntimeError("consulta caída")

    with monkeypatch.context() as m:
        m.setattr(productor, "vencimientos_de_la_ventana", _falla)
        with pytest.raises(RuntimeError):
            productor.emitir_vencimientos_de_segmentos()
    assert productor.emitir_vencimientos_de_segmentos() == 1


def test_una_regla_descansa_entre_avisos_y_no_pierde_lo_que_cruza(ana):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()
    _contrato("SEG-2", _en_meses(5))

    _pasar_dias(productor.DIAS_ENTRE_AVISOS - 1)
    assert productor.emitir_vencimientos_de_segmentos() == 0

    _pasar_dias(productor.DIAS_ENTRE_AVISOS)
    assert productor.emitir_vencimientos_de_segmentos() == 1
    assert _ids(_avisos()[-1]) == {"SEG-2"}


@pytest.mark.parametrize(
    ("fin_nuevo", "avisa"),
    [
        (_en_meses(5), False),
        # Una prórroga corta lo saca de la ventana de 6 y lo devuelve a la de 12.
        (_en_meses(7), False),
        # Baja a la ventana de 3: es más urgente que lo que se contó.
        (_en_meses(2), True),
    ],
)
def test_una_fecha_que_se_mueve_solo_reavisa_si_dice_algo_nuevo(ana, fin_nuevo, avisa):
    _contrato("SEG-1", _en_meses(5))
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    _mover_fin("SEG-1", fin_nuevo)
    _pasar_dias(30)
    assert productor.emitir_vencimientos_de_segmentos() == int(avisa)


def test_una_prorroga_de_un_ano_es_otro_final(ana):
    """Avisado a 3 meses, prorrogado un año: vuelve a contarse al acercarse otra vez."""
    _contrato("SEG-1", _en_meses(1))
    _regla(*ana, tecnologia="SAP")
    productor.emitir_vencimientos_de_segmentos()

    _mover_fin("SEG-1", _en_meses(13))
    dentro_de_ocho = date.fromisoformat(_en_meses(8))
    ventana = productor.ventana_cruzada(_en_meses(13), dentro_de_ocho, productor.VENTANAS_MESES)
    assert ventana == 6
    contrato: Any = {"ventana_meses": ventana, "fecha_fin": _en_meses(13)}
    previos = productor._avisos_previos(
        [{"payload": _avisos()[0]}]  # type: ignore[typeddict-item]  # solo se lee `payload`
    )
    assert not productor._ya_avisado(contrato, previos["SEG-1"])


# ── La consulta en lote ──────────────────────────────────────────────────────


def test_el_segmento_se_resuelve_en_una_consulta_por_tanda(ana, monkeypatch):
    _contrato("SEG-1", _en_meses(5))
    for i in range(productor.SEGMENTOS_POR_CONSULTA + 1):
        _regla(*ana, tecnologia="SAP", cpv=f"72{i:02d}" if i else "72")
    # La misma regla dos veces es un solo segmento.
    _regla(*ana, tecnologia="SAP", cpv="72")
    tandas: list[int] = []

    def _contar(segmentos, ids):
        tandas.append(len(segmentos))
        return casan_con_segmentos(segmentos, ids)

    monkeypatch.setattr(productor, "casan_con_segmentos", _contar)
    productor.emitir_vencimientos_de_segmentos()
    assert tandas == [productor.SEGMENTOS_POR_CONSULTA, 1]


def test_la_ventana_del_aviso_es_la_de_la_pantalla(ana):
    """El aviso no puede tener su propia idea de qué contratos vencen."""
    from db.repositories.renovaciones import totales_ventana

    _contrato("SEG-1", _en_meses(5))
    _contrato("SEG-2", _en_meses(11))
    _contrato("SEG-LEJOS", _en_meses(13))
    _contrato("SEG-NO-TEC", _en_meses(5), analysis_universe="other")
    filas = vencimientos_de_la_ventana(months_ahead=12)
    assert [f["licitacion_id"] for f in filas] == ["SEG-1", "SEG-2"]
    (totales,) = totales_ventana(
        months_ahead=12, tecnologias=None, riesgo_alto=0.5, dias_caliente=90
    )
    assert totales["contratos_venciendo"] == len(filas)
