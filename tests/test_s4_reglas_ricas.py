"""Reglas de watchlist con los seis criterios de S4.4.

Integración (``tmp_db``). Tres cosas que hay que garantizar y que no se ven
mirando el código:

1. **Paridad**: la vista previa y el detalle de una regla dan el mismo total.
   Divergieron una vez porque cada uno construía su propio predicado.
2. **A tiempo**: una regla solo trae lo que aún admite oferta, una vez por
   expediente. ``None`` en un criterio significa «no filtra».
3. **Universo**: ``banda_min`` puntúa sobre el mismo conjunto que el Radar
   (``AggregateRepository.scoring_candidates``): abiertas y en plazo.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.repositories.watchlist_rules import ids_que_casan
from services.watchlist_rules import (
    WatchlistRule,
    _llegada_tardia,
    clausulas_criterios,
    count_matches,
    count_matches_bounded,
    detalle_con_total,
    list_matches,
    matches_since,
    serie_semanal,
)
from shared.dates import hoy_peninsular

_HOY = hoy_peninsular()
_MANANA = (_HOY + timedelta(days=1)).isoformat()
_EN_UN_MES = (_HOY + timedelta(days=30)).isoformat()
_AYER = (_HOY - timedelta(days=1)).isoformat()


def _sembrar(filas: list[dict[str, object]]) -> None:
    from db.database import connect

    columnas = (
        "id_externo",
        "titulo",
        "descripcion",
        "organo_contratacion",
        "importe",
        "cpv",
        "ccaa",
        "estado",
        "tecnologia",
        "procedimiento",
        "tipo_contrato",
        "fecha_publicacion",
        "fecha_limite",
        "fecha_extraccion",
    )
    marcadores = ", ".join(["%s"] * len(columnas))
    with connect() as c:
        for fila in filas:
            c.execute(
                f"INSERT INTO licitaciones ({', '.join(columnas)}) VALUES ({marcadores})",  # noqa: S608
                tuple(fila.get(col) for col in columnas),
            )


@pytest.fixture()
def duenya(tmp_db) -> tuple[int, int]:
    """Usuario y organización personal reales. Devuelve ``(user_id, org_id)``.

    ``watchlist_rules.organization_id`` tiene FK contra ``organizations`` desde
    la revisión v64, así que el ``organization_id=1`` literal que usaban estos
    tests solo pasaba porque la suite nunca había corrido contra Postgres. La
    FK es correcta y se queda: una regla apunta a una organización que existe o
    no apunta a ninguna — un id colgado dejaría filas que ninguna consulta con
    scope organizativo puede volver a encontrar, y que ningún borrado de equipo
    limpia (la FK es ``ON DELETE CASCADE``).
    """
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email="s4-reglas@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Dueña de las reglas",
    )
    return user_id, int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


@pytest.fixture()
def corpus(tmp_db):
    """Cuatro expedientes que separan cada criterio de los demás."""
    _sembrar(
        [
            {
                "id_externo": "S4-SAP-MADRID",
                "titulo": "Mantenimiento SAP para el ayuntamiento",
                "descripcion": "Soporte funcional",
                "organo_contratacion": "Ayuntamiento de Alcañiz",
                "importe": 200000.0,
                "cpv": "72000000",
                "ccaa": "Madrid",
                "estado": "PUB",
                "tecnologia": "SAP,SALESFORCE",
                "procedimiento": "01",
                "tipo_contrato": "Serveis",
                "fecha_publicacion": _AYER,
                "fecha_limite": _EN_UN_MES,
                "fecha_extraccion": _AYER,
            },
            {
                "id_externo": "S4-SAP-CERRADA",
                "titulo": "Mantenimiento SAP ya adjudicado",
                "descripcion": "Soporte funcional",
                "organo_contratacion": "Ayuntamiento de Alcaniz",
                "importe": 300000.0,
                "cpv": "72000000",
                "ccaa": "Madrid",
                "estado": "ADJ",
                "tecnologia": "SAP",
                "procedimiento": "1",
                "tipo_contrato": "2",
                "fecha_publicacion": _AYER,
                "fecha_limite": _EN_UN_MES,
                "fecha_extraccion": _AYER,
            },
            {
                "id_externo": "S4-SAP-SIN-PLAZO",
                "titulo": "Mantenimiento SAP con el plazo vencido",
                "descripcion": "Soporte funcional",
                "organo_contratacion": "Diputación de Teruel",
                "importe": 150000.0,
                "cpv": "72000000",
                "ccaa": "Aragon",
                "estado": "PUB",
                "tecnologia": "SAP",
                "procedimiento": "3",
                "tipo_contrato": "services",
                "fecha_publicacion": _AYER,
                "fecha_limite": _AYER,
                "fecha_extraccion": _AYER,
            },
            {
                "id_externo": "S4-OTRA-TECNOLOGIA",
                "titulo": "Suministro de ordenadores",
                "descripcion": "Equipamiento",
                "organo_contratacion": "Ayuntamiento de Alcañiz",
                "importe": 90000.0,
                "cpv": "30200000",
                "ccaa": "Madrid",
                "estado": "PUB",
                "tecnologia": "OTROS",
                "procedimiento": "1",
                "tipo_contrato": "Subministraments",
                "fecha_publicacion": _AYER,
                "fecha_limite": _MANANA,
                "fecha_extraccion": _AYER,
            },
        ]
    )
    return tmp_db


def _ids(rule: WatchlistRule) -> set[str]:
    return {m["id_externo"] for m in list_matches(rule, limit=50)}


def _ids_por_criterio(rule: WatchlistRule) -> set[str]:
    """Lo que casa con los criterios, esté o no a tiempo: aísla cada filtro."""
    return set(ids_que_casan(clausulas_criterios(rule), limit=50))


# ── Una regla solo trae lo que sigue a tiempo ────────────────────────────────


def test_una_regla_no_trae_lo_cerrado_ni_lo_vencido(corpus):
    """Los criterios por defecto valen ``None`` y no filtran; el plazo y el
    estado sí, los pida la regla o no."""
    regla = WatchlistRule(keyword="SAP")
    assert _ids_por_criterio(regla) == {"S4-SAP-MADRID", "S4-SAP-CERRADA", "S4-SAP-SIN-PLAZO"}
    assert _ids(regla) == {"S4-SAP-MADRID"}
    assert count_matches(regla) == 1


def test_el_cierre_intradia_se_aplica_antes_de_contar_listar_o_avisar(corpus):
    _sembrar(
        [
            {
                "id_externo": lic,
                "titulo": "Intradia",
                "estado": "PUB",
                "fecha_publicacion": _AYER,
                "fecha_limite": cierre,
                "fecha_extraccion": _AYER,
            }
            for lic, cierre in (
                ("YA", (datetime.now(UTC) - timedelta(minutes=1)).isoformat()),
                ("HOY", _HOY.isoformat()),
            )
        ]
    )
    regla = WatchlistRule(keyword="Intradia", plazo_min_dias=0)
    assert count_matches(regla) == 1
    assert _ids(regla) == {"HOY"}
    assert [fila["id_externo"] for fila in matches_since(regla, _AYER)] == ["HOY"]
    regla.banda_min = "Descarte"
    filas, total = detalle_con_total(regla, 5)
    assert total == 1 and filas[0]["id_externo"] == "HOY"
    assert "/100" in filas[0]["motivo"] and "Descarte" in filas[0]["motivo"]


def test_una_regla_no_trae_duplicados_ni_confirmados_ni_pendientes(corpus):
    """El mismo contrato por TED y por PLACSP era dos alertas."""
    from db.database import connect

    base = {
        "titulo": "Mantenimiento SAP, aviso TED",
        "estado": "PUB",
        "fecha_publicacion": _AYER,
        "fecha_limite": _EN_UN_MES,
        "fecha_extraccion": _AYER,
    }
    casos = {"S4-DUP-CONF": "confirmed", "S4-DUP-PEND": "pending", "S4-DUP-RECH": "rejected"}
    _sembrar([{**base, "id_externo": lic_id} for lic_id in casos])
    with connect() as c:
        for lic_id, estado in casos.items():
            c.execute(
                "INSERT INTO licitaciones_duplicados "
                "(licitacion_id, canonical_id, clave_match, confianza, status) "
                "VALUES (%s, 'S4-SAP-MADRID', 'test', 1.0, %s)",
                (lic_id, estado),
            )
    assert _ids(WatchlistRule(keyword="SAP")) == {"S4-SAP-MADRID", "S4-DUP-RECH"}


def test_sin_fecha_limite_avisa_si_es_reciente_y_no_esta_en_evaluacion(corpus):
    """Un anuncio previo no trae plazo y sí interesa; un «en evaluación» sin
    plazo, o uno que nadie cerró en origen desde hace años, no."""
    hace_dos_anyos = (_HOY - timedelta(days=730)).isoformat()
    _sembrar(
        [
            {
                "id_externo": lic_id,
                "titulo": "Consulta SAP",
                "estado": estado,
                "fecha_publicacion": publicada,
                "fecha_extraccion": _AYER,
            }
            for lic_id, estado, publicada in (
                ("S4-PREVIO", "PRE", _AYER),
                ("S4-SIN-ESTADO", None, _AYER),
                ("S4-EVALUACION", "EV", _AYER),
                ("S4-OLVIDADA", "PUB", hace_dos_anyos),
            )
        ]
    )
    assert _ids(WatchlistRule(keyword="Consulta SAP")) == {"S4-PREVIO", "S4-SIN-ESTADO"}


def test_la_serie_semanal_cuenta_lo_que_ya_cerro_si_admitio_oferta(corpus):
    """La serie dice cuántos avisos habría dado: si midiera lo abierto hoy, las
    semanas viejas saldrían vacías y una regla ruidosa parecería tranquila."""
    assert sum(s["n"] for s in serie_semanal(WatchlistRule(keyword="SAP"))) == 3
    # «En plazo» es como llega una alerta creada desde el Investigador.
    assert sum(s["n"] for s in serie_semanal(WatchlistRule(keyword="SAP", plazo_min_dias=0))) == 3
    regla = WatchlistRule(keyword="SAP", plazo_min_dias=10, banda_min="Descarte")
    assert sum(s["n"] for s in serie_semanal(regla)) == 2


def test_los_criterios_nuevos_a_none_no_estrechan_nada(corpus):
    con_nulos = WatchlistRule(
        keyword="SAP",
        ccaa="Madrid",
        tecnologia=None,
        organo=None,
        procedimiento=None,
        tipo_contrato=None,
        banda_min=None,
        plazo_min_dias=None,
    )
    assert count_matches(con_nulos) == count_matches(WatchlistRule(keyword="SAP", ccaa="Madrid"))


# ── Paridad preview / matches ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "regla",
    [
        WatchlistRule(keyword="SAP"),
        WatchlistRule(tecnologia="SAP"),
        WatchlistRule(organo="Ayuntamiento de Alcañiz"),
        WatchlistRule(procedimiento="1"),
        WatchlistRule(tipo_contrato="servicios"),
        WatchlistRule(plazo_min_dias=10),
        WatchlistRule(keyword="SAP", tecnologia="SAP", procedimiento="1"),
    ],
)
def test_preview_y_matches_dan_el_mismo_total(corpus, regla):
    """La vista previa (``POST /preview``) y el detalle (``GET /{id}/matches``)
    llaman los dos a ``count_matches``: la paridad es por construcción y este
    test la fija para que siga siéndolo."""
    total = count_matches(regla)
    assert total == count_matches(regla)
    assert len(list_matches(regla, limit=1000)) == total


def test_el_conteo_acotado_del_badge_coincide_con_el_exacto_cuando_cabe(corpus):
    """Por debajo del techo, «al menos tantas» y «exactamente tantas» son lo
    mismo; si divergen es que las dos rutas construyen predicados distintos."""
    reglas = [
        WatchlistRule(keyword="SAP"),
        # Con banda: la que nadie alcanza va en medio para que un 0 no desplace
        # el conteo de las siguientes.
        WatchlistRule(keyword="SAP", banda_min="Caliente"),
        WatchlistRule(keyword="SAP", banda_min="Descarte"),
        WatchlistRule(tecnologia="SAP"),
    ]
    conteos = count_matches_bounded(reglas)
    assert conteos == [count_matches(r) for r in reglas]
    assert conteos[1] == 0
    assert conteos[2] > 0


# ── Cada criterio, por separado ──────────────────────────────────────────────


def test_tecnologia_explota_el_csv_y_no_compara_por_igualdad(corpus):
    """``licitaciones.tecnologia`` guarda ``"SAP,SALESFORCE"``: con igualdad,
    filtrar por SALESFORCE escondía justo los expedientes multi-tecnología."""
    assert _ids(WatchlistRule(tecnologia="SALESFORCE")) == {"S4-SAP-MADRID"}
    assert "S4-SAP-MADRID" in _ids(WatchlistRule(tecnologia="SAP"))


def test_organo_casa_pese_a_la_tilde_y_a_la_caja(corpus):
    """Los dos lados se pliegan: «Alcañiz» y «Alcaniz» son el mismo órgano."""
    ids = _ids_por_criterio(WatchlistRule(organo="AYUNTAMIENTO DE ALCAÑIZ"))
    assert {"S4-SAP-MADRID", "S4-SAP-CERRADA", "S4-OTRA-TECNOLOGIA"} == ids


def test_procedimiento_y_tipo_de_contrato_filtran(corpus):
    assert _ids_por_criterio(WatchlistRule(procedimiento="3")) == {"S4-SAP-SIN-PLAZO"}
    assert _ids_por_criterio(WatchlistRule(tipo_contrato="suministros")) == {"S4-OTRA-TECNOLOGIA"}


def test_el_tipo_de_contrato_casa_con_el_codigo_y_con_el_texto_de_cada_fuente(corpus):
    """La columna guarda «2», «Serveis» o «services» para lo mismo: la regla
    casa con los tres, la escriba con el código del catálogo o con la palabra
    que ofrecía el selector antiguo."""
    servicios = {"S4-SAP-MADRID", "S4-SAP-CERRADA", "S4-SAP-SIN-PLAZO"}
    assert _ids_por_criterio(WatchlistRule(tipo_contrato="2")) == servicios
    assert _ids_por_criterio(WatchlistRule(tipo_contrato="servicios")) == servicios
    assert _ids_por_criterio(WatchlistRule(tipo_contrato="1")) == {"S4-OTRA-TECNOLOGIA"}
    assert _ids_por_criterio(WatchlistRule(tipo_contrato="3")) == set()


def test_el_procedimiento_es_el_codigo_sin_ceros(corpus):
    """La columna guarda el código CODICE (``01`` o ``1``), no la palabra: una
    regla «abierto» no casaba con nada y la alerta no avisaba nunca."""
    abiertos = {"S4-SAP-MADRID", "S4-SAP-CERRADA", "S4-OTRA-TECNOLOGIA"}
    assert _ids_por_criterio(WatchlistRule(procedimiento="1")) == abiertos
    assert _ids_por_criterio(WatchlistRule(procedimiento="01")) == abiertos


def test_el_organo_casa_por_palabras_como_en_el_investigador(corpus):
    """Lo que se escribe no es el nombre exacto de la fuente: «Diputación
    Provincial de Teruel» es la «Diputación de Teruel», y el órgano de una
    regla creada desde el Investigador casa con las mismas filas."""
    provincial = WatchlistRule(organo="Diputación Provincial de Teruel")
    assert _ids_por_criterio(provincial) == {"S4-SAP-SIN-PLAZO"}
    assert _ids_por_criterio(WatchlistRule(organo="Ajuntament d'Alcañiz")) == {
        "S4-SAP-MADRID",
        "S4-SAP-CERRADA",
        "S4-OTRA-TECNOLOGIA",
    }
    assert _ids_por_criterio(WatchlistRule(organo="Ayuntamiento de Teruel")) == set()


@pytest.mark.parametrize(
    ("regla", "columna", "excluida", "conservada"),
    [
        pytest.param(
            WatchlistRule(excluir_cpvs=["725"]), "cpv", "72500000", "72200000", id="por_cpv"
        ),
        pytest.param(
            WatchlistRule(excluir_organos=["AYUNTAMIENTO DE ALCANIZ"]),
            "organo_contratacion",
            "Ayuntamiento de Alcañiz",
            "Diputación de Teruel",
            id="por_organo",
        ),
    ],
)
def test_una_exclusion_quita_lo_suyo_y_conserva_lo_que_no_trae_el_dato(
    tmp_db, regla, columna, excluida, conservada
):
    """``NOT LIKE`` sobre ``NULL`` descartaría la fila: no saberlo no es casar."""
    _sembrar(
        [
            {
                "id_externo": lic_id,
                "titulo": "Soporte",
                "estado": "PUB",
                columna: valor,
                "fecha_publicacion": _AYER,
                "fecha_limite": _EN_UN_MES,
                "fecha_extraccion": _AYER,
            }
            for lic_id, valor in (("FUERA", excluida), ("DENTRO", conservada), ("SIN-DATO", None))
        ]
    )
    assert _ids(regla) == {"DENTRO", "SIN-DATO"}


def test_plazo_min_dias_descarta_lo_que_vence_antes(corpus):
    """Una regla para quien no puede preparar una oferta en menos de N días."""
    ids = _ids(WatchlistRule(plazo_min_dias=10))
    assert "S4-SAP-MADRID" in ids
    assert "S4-OTRA-TECNOLOGIA" not in ids, "vence mañana"
    assert "S4-SAP-SIN-PLAZO" not in ids, "el plazo ya venció"


def test_banda_min_acota_al_universo_puntuable_del_radar(corpus):
    """Criterio de S4.4: el mismo universo que ``scoring_candidates``.

    Un expediente adjudicado o con el plazo vencido no es una oportunidad, así
    que no tiene banda; puntuarlo daría una que en el Radar no existe.
    """
    assert _ids(WatchlistRule(keyword="SAP", banda_min="Descarte")) == {"S4-SAP-MADRID"}


def test_banda_min_mantiene_la_paridad_de_totales(corpus):
    regla = WatchlistRule(keyword="SAP", banda_min="Descarte")
    assert count_matches(regla) == len(list_matches(regla, limit=1000))


# ── ¿Se nos escapó por llegar tarde? ─────────────────────────────────────────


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
def test_llegada_tardia(llegada, cierre, tardia):
    """Lo que no se puede saber da ``None``: ni culpa a la ingesta ni la exime."""
    assert _llegada_tardia({"primera_extraccion": llegada, "fecha_limite": cierre}) is tardia


# ── Persistencia ─────────────────────────────────────────────────────────────


def test_los_seis_criterios_sobreviven_al_crud(corpus, duenya):
    from services.watchlist_rules import create_rule, list_rules, update_rule

    user_id, org_id = duenya
    regla = WatchlistRule(
        nombre="SAP abierto en Alcañiz",
        keyword="SAP",
        tecnologia="SAP",
        organo="Ayuntamiento de Alcañiz",
        procedimiento="1",
        tipo_contrato="servicios",
        banda_min="Tibia",
        plazo_min_dias=15,
    )
    rule_id = create_rule(user_id, regla, organization_id=org_id)
    guardada = next(r for r in list_rules(user_id, org_id) if r.id == rule_id)
    assert guardada.tecnologia == "SAP"
    assert guardada.organo == "Ayuntamiento de Alcañiz"
    assert guardada.procedimiento == "1"
    assert guardada.tipo_contrato == "servicios"
    assert guardada.banda_min == "Tibia"
    assert guardada.plazo_min_dias == 15

    assert update_rule(user_id, rule_id, regla.model_copy(update={"plazo_min_dias": 5}), org_id)
    reeditada = next(r for r in list_rules(user_id, org_id) if r.id == rule_id)
    assert reeditada.plazo_min_dias == 5


def test_organo_norm_se_persiste_plegado(corpus, duenya):
    """La normalización se guarda: aplicarla en cada consulta sobre la columna
    de la tabla grande impediría usar índice."""
    from db.database import connect_read
    from services.watchlist_rules import create_rule

    user_id, org_id = duenya
    rule_id = create_rule(
        user_id,
        WatchlistRule(organo="Ayuntamiento de Alcañiz, S.A."),
        organization_id=org_id,
    )
    with connect_read() as c:
        fila = c.execute(
            "SELECT organo, organo_norm FROM watchlist_rules WHERE id = %s", (rule_id,)
        ).fetchone()
    assert fila[0] == "Ayuntamiento de Alcañiz, S.A."
    assert fila[1] and fila[1] == fila[1].lower()
    assert "ñ" not in fila[1]
