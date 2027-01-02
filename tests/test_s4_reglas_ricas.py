"""Reglas de watchlist con los seis criterios de S4.4, contra Postgres.

* **Paridad**: la vista previa y el detalle de una regla dan el mismo total.
* **A tiempo**: una regla solo trae lo que aún admite oferta, una vez por
  expediente. ``None`` en un criterio significa «no filtra».
* **Universo**: ``banda_min`` puntúa sobre el mismo conjunto que el Radar.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect, connect_read
from db.repositories.watchlist_rules import ids_que_casan
from services.watchlist_rules import (
    WatchlistRule,
    clausulas_criterios,
    count_matches,
    count_matches_bounded,
    create_rule,
    detalle_con_total,
    exclusiones,
    list_matches,
    list_rules,
    llegada_tardia,
    matches_since,
    serie_semanal,
    update_rule,
)
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion


def _dia(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _sembrar(id_externo: str, titulo: str, **campos: Any) -> None:
    """Un expediente publicado ayer, abierto y con un mes de plazo salvo que se diga otra cosa."""
    base = {
        "estado": "PUB",
        "fecha_publicacion": _dia(-1),
        "fecha_limite": _dia(30),
        "fecha_extraccion": _dia(-1),
    }
    sembrar_licitacion(id_externo, titulo, **(base | campos))


_MADRID, _CERRADA = "S4-SAP-MADRID", "S4-SAP-CERRADA"
_VENCIDA, _OTRA = "S4-SAP-SIN-PLAZO", "S4-OTRA-TECNOLOGIA"


@pytest.fixture(autouse=True)
def _corpus(tmp_db: Any) -> None:
    """Cuatro expedientes que separan cada criterio de los demás.

    Cada fuente escribe a su manera el órgano, el procedimiento y el tipo de contrato.
    """
    _sembrar(
        _MADRID,
        "Mantenimiento SAP para el ayuntamiento",
        organo_contratacion="Ayuntamiento de Alcañiz",
        importe=200000.0,
        ccaa="Madrid",
        tecnologia="SAP,SALESFORCE",
        procedimiento="01",
        tipo_contrato="Serveis",
    )
    _sembrar(
        _CERRADA,
        "Mantenimiento SAP ya adjudicado",
        organo_contratacion="Ayuntamiento de Alcaniz",
        importe=300000.0,
        ccaa="Madrid",
        estado="ADJ",
        tecnologia="SAP",
        procedimiento="1",
        tipo_contrato="2",
    )
    _sembrar(
        _VENCIDA,
        "Mantenimiento SAP con el plazo vencido",
        organo_contratacion="Diputación de Teruel",
        importe=150000.0,
        ccaa="Aragon",
        tecnologia="SAP",
        procedimiento="3",
        tipo_contrato="services",
        fecha_limite=_dia(-1),
    )
    _sembrar(
        _OTRA,
        "Suministro de ordenadores",
        organo_contratacion="Ayuntamiento de Alcañiz",
        importe=90000.0,
        cpv="30200000",
        ccaa="Madrid",
        tecnologia="OTROS",
        procedimiento="1",
        tipo_contrato="Subministraments",
        fecha_limite=_dia(1),
    )


def _ids(rule: WatchlistRule) -> set[str]:
    return {m["id_externo"] for m in list_matches(rule, limit=50)}


# ── Una regla solo trae lo que sigue a tiempo ────────────────────────────────


@pytest.mark.parametrize(
    ("criterios", "esperados"),
    [
        # El plazo y el estado filtran, los pida la regla o no.
        ({"keyword": "SAP"}, {_MADRID}),
        # Para quien no puede preparar una oferta en menos de N días.
        ({"plazo_min_dias": 10}, {_MADRID}),
        # Lo adjudicado o vencido no tiene banda en el Radar: aquí tampoco.
        ({"keyword": "SAP", "banda_min": "Descarte"}, {_MADRID}),
        ({"keyword": "SAP", "banda_min": "Caliente"}, set()),
    ],
)
def test_una_regla_no_trae_lo_cerrado_ni_lo_vencido(
    criterios: dict[str, Any], esperados: set[str]
) -> None:
    assert _ids(WatchlistRule(**criterios)) == esperados


@pytest.mark.parametrize(
    ("exclusion", "columna", "excluida", "conservada"),
    [
        pytest.param({"excluir_cpvs": ["725"]}, "cpv", "72500000", "72200000", id="por_cpv"),
        pytest.param(
            {"excluir_organos": ["AYUNTAMIENTO DE ALCANIZ"]},
            "organo_contratacion",
            "Ayuntamiento de Alcañiz",
            "Diputación de Teruel",
            id="por_organo",
        ),
    ],
)
def test_una_exclusion_quita_lo_suyo_y_conserva_lo_que_no_trae_el_dato(
    exclusion: dict[str, Any], columna: str, excluida: str, conservada: str
) -> None:
    """``NOT LIKE`` sobre ``NULL`` descartaría la fila: no saberlo no es casar."""
    for id_externo, valor in (("FUERA", excluida), ("DENTRO", conservada), ("SIN-DATO", None)):
        _sembrar(id_externo, "Excluibles", **{columna: valor})

    assert _ids(WatchlistRule(keyword="Excluibles", **exclusion)) == {"DENTRO", "SIN-DATO"}


@pytest.mark.parametrize(
    ("llegada", "cierre", "tardia"),
    [
        pytest.param(None, "2026-03-10", None, id="sin_llegada"),
        pytest.param("2026-03-09T08:00:00+00:00", None, None, id="sin_cierre"),
        pytest.param("2026-03-10", "2026-03-10T13:00:00+00:00", None, id="mismo_dia_sin_hora"),
        pytest.param("2026-03-11", "2026-03-10T13:00:00+00:00", True, id="dia_despues_sin_hora"),
        pytest.param(
            "2026-03-10T12:59:59+00:00", "2026-03-10T13:00:00+00:00", False, id="un_segundo_antes"
        ),
        pytest.param(
            "2026-03-10T13:00:00+00:00", "2026-03-10T13:00:00+00:00", True, id="al_cierre"
        ),
        # Sin hora de cierre vale el día entero, y el día es el peninsular (UTC+1).
        pytest.param("2026-03-10T22:59:00+00:00", "2026-03-10", False, id="el_dia_del_cierre"),
        pytest.param("2026-03-10T23:00:00+00:00", "2026-03-10", True, id="pasada_la_medianoche"),
    ],
)
def test_llegada_tardia(llegada: str | None, cierre: str | None, tardia: bool | None) -> None:
    """Lo que no se puede saber da ``None``: ni culpa a la ingesta ni la exime."""
    assert llegada_tardia({"primera_extraccion": llegada, "fecha_limite": cierre}) is tardia


@pytest.mark.parametrize(
    ("criterios", "motivos"),
    [
        ({"ccaas": ["Galicia", "Madrid"]}, []),
        ({"ccaas": ["Galicia", "Asturias"]}, ["Comunidad: Galicia, Asturias"]),
        ({"ccaa": "Galicia", "ccaas": ["Madrid"]}, []),
        ({"cpvs": ["301", "48"]}, ["CPV: 301, 48"]),
        ({"tecnologias": ["ORACLE", "SAP"]}, []),
        ({"provincias": ["Lugo", "Ourense"]}, ["Provincia: Lugo, Ourense"]),
        ({"excluir_cpvs": ["72"]}, ["CPV excluidos: 72"]),
        # Sin estimación no casa: no se sabe cuántas ofertas tendrá.
        ({"max_ofertas_esperadas": 20}, ["Ofertas esperadas, como mucho: 20"]),
        (
            {"excluir_organos": ["Ayuntamiento de Alcañiz"]},
            ["Órganos excluidos: Ayuntamiento de Alcañiz"],
        ),
    ],
)
def test_las_exclusiones_miran_las_listas_de_la_regla(
    criterios: dict[str, Any], motivos: list[str]
) -> None:
    """Una regla de varias comunidades salía como si no filtrara por ninguna."""
    [(_, resultado)] = exclusiones(WatchlistRule(**criterios), [_MADRID]).values()
    assert resultado == motivos


def test_el_cierre_intradia_se_aplica_antes_de_contar_listar_o_avisar() -> None:
    hace_un_minuto = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    for id_externo, cierre in (("YA", hace_un_minuto), ("HOY", _dia(0))):
        _sembrar(id_externo, "Intradia", fecha_limite=cierre)
    regla = WatchlistRule(keyword="Intradia", plazo_min_dias=0)

    assert count_matches(regla) == 1
    assert _ids(regla) == {"HOY"}
    assert [fila["id_externo"] for fila in matches_since(regla, _dia(-1))] == ["HOY"]
    regla.banda_min = "Descarte"
    filas, total = detalle_con_total(regla, 5)
    assert (total, filas[0]["id_externo"]) == (1, "HOY")
    assert "/100" in filas[0]["motivo"] and "Descarte" in filas[0]["motivo"]


def test_una_regla_no_trae_duplicados_ni_confirmados_ni_pendientes() -> None:
    """El mismo contrato por TED y por PLACSP era dos alertas."""
    for id_externo, estado in (
        ("S4-DUP-CONF", "confirmed"),
        ("S4-DUP-PEND", "pending"),
        ("S4-DUP-RECH", "rejected"),
    ):
        _sembrar(id_externo, "Mantenimiento SAP, aviso TED")
        with connect() as c:
            c.execute(
                "INSERT INTO licitaciones_duplicados "
                "(licitacion_id, canonical_id, clave_match, confianza, status) "
                "VALUES (%s, %s, 'test', 1.0, %s)",
                (id_externo, _MADRID, estado),
            )
    assert _ids(WatchlistRule(keyword="SAP")) == {_MADRID, "S4-DUP-RECH"}


def test_sin_fecha_limite_avisa_si_es_reciente_y_no_esta_en_evaluacion() -> None:
    """Un anuncio previo no trae plazo y sí interesa; un «en evaluación» sin
    plazo, o uno que nadie cerró en origen desde hace años, no."""
    for id_externo, estado, publicada in (
        ("S4-PREVIO", "PRE", -1),
        ("S4-SIN-ESTADO", None, -1),
        ("S4-EVALUACION", "EV", -1),
        ("S4-OLVIDADA", "PUB", -730),
    ):
        _sembrar(
            id_externo,
            "Consulta SAP",
            estado=estado,
            fecha_publicacion=_dia(publicada),
            fecha_limite=None,
        )
    assert _ids(WatchlistRule(keyword="Consulta SAP")) == {"S4-PREVIO", "S4-SIN-ESTADO"}


@pytest.mark.parametrize(
    ("criterios", "avisos"),
    [
        ({}, 3),
        # «En plazo» es como llega una alerta creada desde el Investigador.
        ({"plazo_min_dias": 0}, 3),
        ({"plazo_min_dias": 10, "banda_min": "Descarte"}, 2),
    ],
)
def test_la_serie_semanal_cuenta_lo_que_ya_cerro_si_admitio_oferta(
    criterios: dict[str, Any], avisos: int
) -> None:
    """Dice cuántos avisos habría dado: si midiera lo abierto hoy, las semanas
    viejas saldrían vacías y una regla ruidosa parecería tranquila."""
    regla = WatchlistRule(keyword="SAP", **criterios)
    assert sum(s["n"] for s in serie_semanal(regla)) == avisos


# ── Cada criterio, por separado: esté o no a tiempo ──────────────────────────

_TODAS_SAP = {_MADRID, _CERRADA, _VENCIDA}
_DE_ALCANIZ = {_MADRID, _CERRADA, _OTRA}


@pytest.mark.parametrize(
    ("criterio", "valor", "esperados"),
    [
        ("keyword", "SAP", _TODAS_SAP),
        ("ccaa", "Madrid", _DE_ALCANIZ),
        # La columna es un CSV: con igualdad se perdían los multi-tecnología.
        ("tecnologia", "SALESFORCE", {_MADRID}),
        ("tecnologia", "SAP", _TODAS_SAP),
        # El órgano casa pese a la tilde y a la caja, y por palabras.
        ("organo", "AYUNTAMIENTO DE ALCAÑIZ", _DE_ALCANIZ),
        ("organo", "Ajuntament d'Alcañiz", _DE_ALCANIZ),
        ("organo", "Diputación Provincial de Teruel", {_VENCIDA}),
        ("organo", "Ayuntamiento de Teruel", set()),
        # El código CODICE, con ceros o sin ellos.
        ("procedimiento", "1", _DE_ALCANIZ),
        ("procedimiento", "01", _DE_ALCANIZ),
        ("procedimiento", "3", {_VENCIDA}),
        # El código del catálogo o la palabra del selector antiguo.
        ("tipo_contrato", "2", _TODAS_SAP),
        ("tipo_contrato", "servicios", _TODAS_SAP),
        ("tipo_contrato", "1", {_OTRA}),
        ("tipo_contrato", "suministros", {_OTRA}),
        ("tipo_contrato", "3", set()),
    ],
)
def test_cada_criterio(criterio: str, valor: str, esperados: set[str]) -> None:
    clausulas = clausulas_criterios(WatchlistRule(**{criterio: valor}))
    assert set(ids_que_casan(clausulas, limit=50)) == esperados


# ── Paridad preview / matches ────────────────────────────────────────────────

_REGLAS = [
    WatchlistRule(keyword="SAP"),
    # La banda que nadie alcanza va en medio: su 0 no desplaza a las siguientes.
    WatchlistRule(keyword="SAP", banda_min="Caliente"),
    WatchlistRule(keyword="SAP", banda_min="Descarte"),
    WatchlistRule(tecnologia="SAP"),
    WatchlistRule(organo="Ayuntamiento de Alcañiz"),
    WatchlistRule(procedimiento="1"),
    WatchlistRule(tipo_contrato="servicios"),
    WatchlistRule(plazo_min_dias=10),
    WatchlistRule(keyword="SAP", tecnologia="SAP", procedimiento="1"),
]


def test_preview_detalle_y_badge_dan_el_mismo_total() -> None:
    """``POST /preview`` cuenta, ``GET /{id}/matches`` lista y el badge acota:
    por debajo del techo, los tres dicen lo mismo."""
    conteos = [count_matches(regla) for regla in _REGLAS]
    assert conteos == [1, 0, 1, 1, 2, 2, 1, 1, 1]
    assert [len(list_matches(regla, limit=1000)) for regla in _REGLAS] == conteos
    assert count_matches_bounded(_REGLAS) == conteos


# ── Persistencia ─────────────────────────────────────────────────────────────


def test_los_seis_criterios_sobreviven_al_crud() -> None:
    user_id, org_id = crear_usuario_con_organizacion("s4-reglas@example.test")
    criterios = {
        "tecnologia": "SAP",
        "organo": "Ayuntamiento de Alcañiz, S.A.",
        "procedimiento": "1",
        "tipo_contrato": "servicios",
        "banda_min": "Tibia",
        "plazo_min_dias": 15,
    }
    regla = WatchlistRule(nombre="SAP abierto en Alcañiz", keyword="SAP", **criterios)

    def guardados(rule_id: int) -> dict[str, Any]:
        [guardada] = [r for r in list_rules(user_id, org_id) if r.id == rule_id]
        return guardada.model_dump(include=set(criterios))

    rule_id = create_rule(user_id, regla, organization_id=org_id)
    assert guardados(rule_id) == criterios
    # El órgano se guarda además plegado: hacerlo en cada consulta impediría usar índice.
    with connect_read() as c:
        [plegado] = c.execute(
            "SELECT organo_norm FROM watchlist_rules WHERE id = %s", (rule_id,)
        ).fetchone()
    assert plegado and plegado == plegado.lower()
    assert "ñ" not in plegado

    assert update_rule(user_id, rule_id, regla.model_copy(update={"plazo_min_dias": 5}), org_id)
    assert guardados(rule_id) == criterios | {"plazo_min_dias": 5}
