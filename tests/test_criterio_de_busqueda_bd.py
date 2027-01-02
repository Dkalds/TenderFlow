"""Un solo criterio de coincidencia: Investigador, alertas, listado, asistente y MCP.

Las cinco superficies corren contra las mismas filas. Cuando cada una tenía el
suyo, «mantenimiento sap» eran 522 expedientes en la lista y 11 en su alerta
(producción, 2026-12-26).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories import investigador as repo
from db.repositories.aggregates import AggregateRepository
from db.repositories.aggregates.filtros import LicitacionesFilters
from db.repositories.licitaciones import LicitacionRepository
from db.sql_fragments import UNIVERSOS_RETIRADOS
from db.terminos_busqueda import es_literal
from db.upsert import Licitacion, upsert_licitaciones
from mcp_server.tools.dominio import buscar_licitaciones
from services.investigador import cifras
from services.investigador.busqueda import Resultado, buscar_por_texto, preparar
from services.investigador.cifras import cifras_para_ask
from services.watchlist_rules import WatchlistRule, count_matches, list_matches
from shared.dto import FiltrosLicitacion
from tests.dedupe_comun import marcar

_HOY = datetime.now(UTC).date()
_FUTURO = (_HOY + timedelta(days=20)).isoformat()
_PASADO = (_HOY - timedelta(days=20)).isoformat()


@pytest.fixture()
def corpus(tmp_db):
    base: dict[str, Any] = {
        "estado": "PUB",
        "fecha_publicacion": "2026-03-10",
        "ccaa": "Andalucía",
    }
    filas: list[dict[str, Any]] = [
        {
            "id_externo": "SAP-JUNTAS",
            "titulo": "Mantenimiento SAP",
            "organo_contratacion": "Diputación de Sevilla",
            "provincia": "Sevilla",
            "fecha_limite": _FUTURO,
            "importe": 100_000.0,
        },
        {
            # Las dos palabras, separadas y en otro orden: la subcadena no la veía.
            "id_externo": "SAP-SEPARADAS",
            "titulo": "Licencias SAP",
            "descripcion": "Incluye el mantenimiento de las licencias.",
            "organo_contratacion": "Ayuntamiento de Málaga",
            "provincia": "Málaga",
            "fecha_limite": _PASADO,
            "importe": 300_000.0,
            "fecha_publicacion": "2026-05-10",
        },
        {
            # Una de las dos la pone el órgano.
            "id_externo": "SAP-ORGANO",
            "titulo": "Suministro SAP",
            "organo_contratacion": "Consorcio de Mantenimiento de Hospitales",
            "importe": None,
            "fecha_publicacion": "2026-04-10",
        },
        {
            "id_externo": "SOLO-UNA",
            "titulo": "Mantenimiento de ascensores",
            "organo_contratacion": "Universidad de Sevilla",
            "fecha_limite": _FUTURO,
            "importe": 5_000.0,
        },
        {
            "id_externo": "ADJUDICADA",
            "titulo": "Mantenimiento SAP adjudicado",
            "organo_contratacion": "Cuerpo Nacional de Policía",
            "ccaa": "Madrid",
            "estado": "ADJ",
            "fecha_limite": _FUTURO,
            "importe": 50_000.0,
        },
    ]
    upsert_licitaciones([Licitacion(**{**base, **f}) for f in filas])


def _buscar(q: str, **kw: Any) -> Resultado:
    consulta, ambito = preparar(q, **kw)
    return buscar_por_texto(consulta, ambito, 20)


def _completos(q: str) -> list[str]:
    return [h["id_externo"] for h in _buscar(q).hits if not h["terminos_ausentes"]]


def _avisa_de(regla: WatchlistRule) -> set[str]:
    ids = {str(m["id_externo"]) for m in list_matches(regla)}
    assert count_matches(regla) == len(ids)
    return ids


def test_la_lista_la_alerta_el_listado_y_el_recuento_dicen_lo_mismo(corpus):
    frase = "mantenimiento sap"
    con_todo = {"SAP-JUNTAS", "SAP-SEPARADAS", "SAP-ORGANO", "ADJUDICADA"}
    consulta, ambito = preparar(frase)
    listado, total = LicitacionRepository().list_paginated(FiltrosLicitacion(q=frase))
    resumen = repo.resumen_de_coincidencias(consulta.terminos_de_busqueda, ambito)

    assert set(_completos(frase)) == con_todo
    assert {str(f["id_externo"]) for f in listado} == con_todo
    assert _buscar(frase).total == total == resumen["total"] == 4
    # La alerta casa las mismas y calla las que ya no están a tiempo (#908).
    assert _avisa_de(WatchlistRule(keyword=frase)) == {"SAP-JUNTAS", "SAP-ORGANO"}


@pytest.mark.parametrize(
    "frase",
    [
        "mantenimiento sap",  # en SAP-ORGANO, «mantenimiento» solo está en el órgano
        "manteniment sap",  # catalán: lo casa el grupo de equivalencias
        "nacional policia",  # solo en el órgano, y sin la tilde
        "sap 2",
        "SAP-JUNTAS",
        'sap -adjudicado "licencias sap"',
    ],
)
def test_el_mcp_encuentra_lo_mismo_que_el_listado(corpus, frase):
    listado, total = LicitacionRepository().list_paginated(FiltrosLicitacion(q=frase))
    mcp = buscar_licitaciones(frase)

    assert {f["id_externo"] for f in mcp["resultados"]} == {f["id_externo"] for f in listado}
    assert mcp["total"] == total


@pytest.mark.parametrize("estado", ["pending", "confirmed"])
def test_el_mcp_tampoco_ensena_las_republicaciones(corpus, estado):
    marcar("SAP-ORGANO", "SAP-JUNTAS", estado)
    listado, total = LicitacionRepository().list_paginated(FiltrosLicitacion(q="mantenimiento sap"))
    mcp = buscar_licitaciones("mantenimiento sap")

    assert {f["id_externo"] for f in mcp["resultados"]} == {f["id_externo"] for f in listado}
    assert mcp["total"] == total == 3


@pytest.mark.parametrize("universo", UNIVERSOS_RETIRADOS)
def test_el_mcp_tampoco_ensena_lo_que_se_retiro_del_radar(corpus, universo):
    """Un aviso retirado conserva su estado y su plazo: saldría como si siguiera abierto."""
    with connect() as conn:
        conn.execute(  # lo que escribe `db.reparaciones_datos.retirar`
            "UPDATE licitaciones SET analysis_universe = %s, inclusion_reason = NULL, "
            "tecnologia = NULL WHERE id_externo = 'SAP-ORGANO'",
            (universo,),
        )
    listado, total = LicitacionRepository().list_paginated(FiltrosLicitacion(q="mantenimiento sap"))
    mcp = buscar_licitaciones("mantenimiento sap")

    assert {f["id_externo"] for f in mcp["resultados"]} == {f["id_externo"] for f in listado}
    assert mcp["total"] == total == 3


def test_el_mcp_solo_ensena_las_agregadas_si_se_piden(corpus):
    """Una de las dos diferencias queridas con el listado, que sí las enseña."""
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET estado = 'AGR' WHERE id_externo = 'ADJUDICADA'")
    listado, _ = LicitacionRepository().list_paginated(FiltrosLicitacion(q="mantenimiento sap"))
    en_mcp = {f["id_externo"] for f in buscar_licitaciones("mantenimiento sap")["resultados"]}
    pedidas = buscar_licitaciones("mantenimiento sap", estado=["AGR"])["resultados"]

    assert {f["id_externo"] for f in listado} - en_mcp == {"ADJUDICADA"}
    assert [f["id_externo"] for f in pedidas] == ["ADJUDICADA"]


def test_el_mcp_pone_delante_lo_que_lleva_las_palabras_en_el_titulo(corpus):
    """Por fecha irían primero SAP-SEPARADAS y SAP-ORGANO."""
    ids = [f["id_externo"] for f in buscar_licitaciones("mantenimiento sap")["resultados"]]

    assert set(ids[:2]) == {"SAP-JUNTAS", "ADJUDICADA"}


@pytest.mark.parametrize("frase", ["sap b", "sap 2"])
def test_un_caracter_suelto_no_ensancha_el_listado(corpus, frase):
    assert LicitacionRepository().list_paginated(FiltrosLicitacion(q=frase))[1] == 0


def test_la_cifra_que_numera_algo_cuenta_en_la_lista(corpus):
    assert _completos("sap 2") == []


@pytest.mark.parametrize(
    "keyword",
    [
        "sap 2",  # perdía el «2» y avisaba de todo SAP
        "erp",  # está dentro de «Cuerpo» y no es lo que se busca
        "cuerp",
        "contra",  # solo palabras vacías: no casa el corpus entero
    ],
)
def test_la_alerta_no_avisa_de_lo_que_no_se_busca(corpus, keyword):
    assert count_matches(WatchlistRule(keyword=keyword)) == 0


@pytest.mark.parametrize(
    ("frase", "literal"),
    [
        ("energía 100% renovable", False),
        ("100%", True),
        (r"C:\100%_x", True),
        ("cod_123", True),
        ("%", True),
    ],
)
def test_un_porcentaje_no_obliga_a_buscar_la_frase_tal_cual(frase, literal):
    assert es_literal(frase) is literal


def test_la_subcadena_dice_que_palabras_no_estan(corpus):
    """Sin ellas, un parcial salía bajo «Con todas tus palabras»."""
    filas = repo.anuncios_literales(["scensor", "zzzqq", "ab"], repo.Ambito(), limit=5)

    assert [(f["id_externo"], f["ausentes"]) for f in filas] == [("SOLO-UNA", ["zzzqq", "ab"])]


@pytest.mark.parametrize(
    ("frase", "esperados"),
    [
        # Fuera lo vencido y lo que no publica plazo.
        ("mantenimiento sap abiertas", ["SAP-JUNTAS"]),
        ("mantenimiento sap sin adjudicar", ["SAP-JUNTAS", "SAP-ORGANO", "SAP-SEPARADAS"]),
        # SOLO-UNA no publica provincia: la dice el nombre de su órgano.
        ("mantenimiento en Sevilla", ["SAP-JUNTAS", "SOLO-UNA"]),
        ("hospital", ["SAP-ORGANO"]),
    ],
)
def test_plazo_provincia_y_organo_en_la_lista(corpus, frase, esperados):
    assert sorted(_completos(frase)) == esperados


def test_la_alerta_con_plazo_no_avisa_de_lo_adjudicado(corpus):
    regla = WatchlistRule(keyword="mantenimiento sap", plazo_min_dias=0)
    assert [m["id_externo"] for m in list_matches(regla)] == ["SAP-JUNTAS"]


def test_un_importe_cero_no_cumple_un_maximo_en_ninguna_pantalla(tmp_db):
    """La fuente pone 0 cuando no informa el importe: no es «hasta 50.000 €»."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=id_externo,
                titulo=f"Mantenimiento SAP {id_externo}",
                tecnologia="SAP",
                estado="PUB",
                fecha_publicacion="2026-03-10",
                fecha_limite=_FUTURO,
                importe=importe,
            )
            for id_externo, importe in (("CERO", 0.0), ("BARATA", 0.5), ("CARA", 90_000.0))
        ]
    )
    listado = LicitacionRepository()
    maximo = {"importe_max": 50_000.0}
    caminos = {
        "listado": listado.list_paginated(FiltrosLicitacion(**maximo))[0],
        "listado con texto": listado.list_paginated(FiltrosLicitacion(q="sap", **maximo))[0],
        "cursor": listado.list_cursor(FiltrosLicitacion(**maximo), limit=10),
        "avanzada": listado.search_advanced(**maximo)[0],
        "export": listado.fetch_for_pdf(limit=10, **maximo),
        "investigador": _buscar("mantenimiento hasta 50.000 €").hits,
        "alerta": list_matches(WatchlistRule(keyword="mantenimiento", max_importe=50_000.0)),
    }

    ids = {camino: {str(f["id_externo"]) for f in filas} for camino, filas in caminos.items()}
    assert ids == {camino: {"BARATA"} for camino in caminos}
    assert AggregateRepository().overview_kpis(LicitacionesFilters(**maximo))["total"] == 1
    # Sin máximo sigue a la vista: el filtro la descarta, no la borra.
    assert listado.list_paginated(FiltrosLicitacion())[1] == 3


@pytest.mark.parametrize(
    ("frase", "criterios", "esperados"),
    [
        ("mantenimiento en Sevilla", {"provincia": "Sevilla"}, {"SAP-JUNTAS", "SOLO-UNA"}),
        ("mantenimiento en Málaga", {"provincia": "Málaga"}, set()),
        ("mantenimiento hasta 50.000 €", {"max_importe": 50_000.0}, {"SOLO-UNA"}),
        # El tope entra: 100.000 € son «hasta 100.000 €».
        (
            "mantenimiento hasta 100.000 €",
            {"max_importe": 100_000.0},
            {"SAP-JUNTAS", "SOLO-UNA"},
        ),
    ],
)
def test_la_alerta_acota_como_la_lista(corpus, frase, criterios, esperados):
    """La lista enseña también lo que ya no admite oferta; de eso la alerta no avisa."""
    a_tiempo = {"SAP-JUNTAS", "SAP-ORGANO", "SOLO-UNA"}

    assert _avisa_de(WatchlistRule(keyword="mantenimiento", **criterios)) == esperados
    assert set(_completos(frase)) & a_tiempo == esperados


@pytest.mark.parametrize(
    ("ventana", "esperados"),
    [
        # Cierran a los 20 días; SAP-ORGANO no publica plazo y no entra en ninguna.
        ({"cierre_desde": 20, "cierre_hasta": 20}, {"SAP-JUNTAS", "SOLO-UNA"}),
        ({"cierre_desde": 21}, set()),
        ({"cierre_hasta": 19}, set()),
    ],
)
def test_la_ventana_de_cierre_incluye_sus_dos_dias(corpus, ventana, esperados):
    fechas = {campo: _HOY + timedelta(days=dias) for campo, dias in ventana.items()}
    assert _avisa_de(WatchlistRule(keyword="mantenimiento", **fechas)) == esperados


@pytest.mark.parametrize(
    ("orden", "primeros"),
    [
        ("importe", ["SAP-SEPARADAS", "SAP-JUNTAS", "ADJUDICADA", "SAP-ORGANO"]),
        # Lo vencido y lo que no publica plazo, detrás.
        ("plazo", ["ADJUDICADA", "SAP-JUNTAS"]),
        ("recientes", ["SAP-SEPARADAS", "SAP-ORGANO"]),
    ],
)
def test_ordena_los_completos_y_despues_van_los_parciales(corpus, orden, primeros):
    ids = [h["id_externo"] for h in _buscar("mantenimiento sap", orden=orden).hits]

    assert ids[: len(primeros)] == primeros
    assert ids[-1] == "SOLO-UNA"


def test_el_asistente_cuenta_en_la_base_y_dice_con_que_criterio(corpus):
    texto = cifras_para_ask("¿Cuántas licitaciones de mantenimiento SAP hay en Andalucía?")

    assert "Expedientes que lo cumplen: 3" in texto
    assert "con el plazo sin vencer: 1" in texto
    assert "400.000 €" in texto
    assert "2 de 3 publican importe" in texto
    assert "mantenimiento, sap" in texto
    assert "Andalucía" in texto.splitlines()[0]


def test_que_organo_licita_mas_no_exige_esas_palabras(corpus):
    texto = cifras_para_ask("¿Qué órgano licita más mantenimiento SAP?")

    assert "Expedientes que lo cumplen: 4" in texto
    assert "Diputación de Sevilla: 1 (100.000 €)" in texto


def test_un_filtro_quitado_tampoco_cuenta(corpus):
    texto = cifras_para_ask("mantenimiento SAP en Andalucía", omitir=["lugar"])
    assert "Expedientes que lo cumplen: 4" in texto


def test_sin_nada_que_acote_no_hay_cifras(corpus):
    assert cifras_para_ask("¿Qué hay de las licitaciones?") == ""


@pytest.mark.parametrize(
    ("pregunta", "terminos"),
    [
        ("¿Cuántas licitaciones de administración electrónica hay?", "administración electrónica"),
        ("contratos de distribución eléctrica", "distribución eléctrica"),
        ("¿cuántas obras de media tensión hay?", "obras media tensión"),
        ("¿importe total de residencias de mayores?", "residencias mayores"),
        ("¿Cuánto se ha gastado en ciberseguridad?", "ciberseguridad"),
        ("¿Cuál es el presupuesto medio de limpieza?", "limpieza"),
        ("¿Cuántas empresas ganaron limpieza?", "limpieza"),
        ("¿Qué comunidad autónoma compra más licencias Microsoft?", "licencias microsoft"),
        ("¿Cuánto suman los contratos de SAP?", "sap"),
        ("reparto por comunidades de contratos de SAP", "sap"),
    ],
)
def test_quita_la_forma_de_preguntar_y_no_el_tema(monkeypatch, pregunta, terminos):
    """Las palabras de contar también son temas: solo se quita la construcción."""
    pedidos: list[tuple[str, ...]] = []

    def _resumen(buscados: Any, _ambito: Any) -> dict[str, Any]:
        pedidos.append(buscados.palabras)
        raise RuntimeError("basta con el criterio")

    monkeypatch.setattr(cifras.repo, "resumen_de_coincidencias", _resumen)
    cifras_para_ask(pregunta)

    assert pedidos == [tuple(terminos.split())]
