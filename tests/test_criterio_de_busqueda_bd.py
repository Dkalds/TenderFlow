"""Un solo criterio de coincidencia: Investigador, alertas, listado y asistente.

Hasta 2026-12 cada superficie tenía el suyo. La lista del Investigador buscaba
palabras; la alerta creada desde ella, la frase entera como subcadena; y el
asistente contaba sobre los cinco expedientes que le tocaban de contexto. Medido
en producción el 2026-12-26: «mantenimiento sap» eran 522 expedientes en la lista
y 11 en su alerta.

Aquí corren las cuatro contra las mismas filas (Postgres, ``tmp_db``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.repositories import investigador as repo
from services.investigador.busqueda import Resultado, buscar_por_texto, preparar

_HOY = datetime.now(UTC).date()
_FUTURO = (_HOY + timedelta(days=20)).isoformat()
_PASADO = (_HOY - timedelta(days=20)).isoformat()


@pytest.fixture()
def corpus(tmp_db):
    from db.upsert import Licitacion, upsert_licitaciones

    base: dict[str, Any] = {"estado": "PUB", "fecha_publicacion": "2026-03-10"}
    filas: list[dict[str, Any]] = [
        {
            "id_externo": "SAP-JUNTAS",
            "titulo": "Mantenimiento SAP",
            "organo_contratacion": "Diputación de Sevilla",
            "ccaa": "Andalucía",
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
            "ccaa": "Andalucía",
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
            "ccaa": "Andalucía",
            "importe": None,
            "fecha_publicacion": "2026-04-10",
        },
        {
            "id_externo": "SOLO-UNA",
            "titulo": "Mantenimiento de ascensores",
            "organo_contratacion": "Universidad de Sevilla",
            "ccaa": "Andalucía",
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


def _completos(resultado: Resultado) -> list[str]:
    return [h["id_externo"] for h in resultado.hits if not h["terminos_ausentes"]]


_CON_TODO = {"SAP-JUNTAS", "SAP-SEPARADAS", "SAP-ORGANO", "ADJUDICADA"}
_A_TIEMPO = {"SAP-JUNTAS", "SAP-ORGANO"}


class TestUnSoloCriterio:
    def test_la_lista_la_alerta_el_listado_y_el_recuento_dicen_lo_mismo(self, corpus):
        from db.repositories.licitaciones import LicitacionRepository
        from services.watchlist_rules import WatchlistRule, count_matches, list_matches
        from shared.dto import FiltrosLicitacion

        frase = "mantenimiento sap"
        resultado = _buscar(frase)
        regla = WatchlistRule(keyword=frase)
        consulta, ambito = preparar(frase)
        listado, total = LicitacionRepository().list_paginated(FiltrosLicitacion(q=frase))

        assert set(_completos(resultado)) == _CON_TODO
        assert {str(f["id_externo"]) for f in listado} == _CON_TODO
        # La alerta casa las mismas y calla las que ya no están a tiempo (#908).
        assert {str(m["id_externo"]) for m in list_matches(regla)} == _A_TIEMPO
        assert count_matches(regla) == len(_A_TIEMPO)
        assert (
            resultado.total
            == total
            == repo.resumen_de_coincidencias(consulta.terminos_de_busqueda, ambito)["total"]
            == 4
        )

    @pytest.mark.parametrize("frase", ["sap b", "sap 2"])
    def test_un_caracter_suelto_no_ensancha_el_listado(self, corpus, frase):
        from db.repositories.licitaciones import LicitacionRepository
        from shared.dto import FiltrosLicitacion

        assert LicitacionRepository().list_paginated(FiltrosLicitacion(q=frase))[1] == 0

    def test_la_cifra_que_numera_algo_cuenta_igual_en_la_lista_y_en_la_alerta(self, corpus):
        """La alerta de «sap 2» perdía el «2» y avisaba de todo SAP."""
        from services.watchlist_rules import WatchlistRule, count_matches

        assert _completos(_buscar("sap 2")) == []
        assert count_matches(WatchlistRule(keyword="sap 2")) == 0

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
    def test_un_porcentaje_no_obliga_a_buscar_la_frase_tal_cual(self, frase, literal):
        from db.terminos_busqueda import es_literal

        assert es_literal(frase) is literal

    @pytest.mark.parametrize("keyword", ["erp", "cuerp"])
    def test_el_organo_casa_por_palabra_entera(self, corpus, keyword):
        """«erp» está dentro de «Cuerpo» y no es lo que se busca."""
        from services.watchlist_rules import WatchlistRule, count_matches

        assert count_matches(WatchlistRule(keyword=keyword)) == 0

    def test_una_alerta_solo_de_palabras_vacias_no_casa_el_corpus(self, corpus):
        from services.watchlist_rules import WatchlistRule, count_matches

        assert count_matches(WatchlistRule(keyword="contra")) == 0


class TestSubcadena:
    def test_dice_que_palabras_no_estan(self, corpus):
        """Sin ellas, un parcial salía bajo «Con todas tus palabras»."""
        from db.repositories.investigador import Ambito

        filas = repo.anuncios_literales(["scensor", "zzzqq", "ab"], Ambito(), limit=5)

        assert [(f["id_externo"], f["ausentes"]) for f in filas] == [("SOLO-UNA", ["zzzqq", "ab"])]


class TestEnPlazo:
    def test_abiertas_deja_fuera_lo_vencido_y_lo_que_no_publica_plazo(self, corpus):
        assert _completos(_buscar("mantenimiento sap abiertas")) == ["SAP-JUNTAS"]
        assert set(_completos(_buscar("mantenimiento sap sin adjudicar"))) == {
            "SAP-JUNTAS",
            "SAP-SEPARADAS",
            "SAP-ORGANO",
        }

    def test_la_alerta_con_plazo_no_avisa_de_lo_adjudicado(self, corpus):
        from services.watchlist_rules import WatchlistRule, list_matches

        regla = WatchlistRule(keyword="mantenimiento sap", plazo_min_dias=0)

        assert [m["id_externo"] for m in list_matches(regla)] == ["SAP-JUNTAS"]


def test_un_importe_cero_no_cumple_un_maximo_en_ninguna_pantalla(tmp_db):
    """La fuente pone 0 cuando no informa el importe: no es «hasta 50.000 €»."""
    from db.repositories.aggregates import AggregateRepository
    from db.repositories.aggregates.filtros import LicitacionesFilters
    from db.repositories.licitaciones import LicitacionRepository
    from db.upsert import Licitacion, upsert_licitaciones
    from services.watchlist_rules import WatchlistRule, list_matches
    from shared.dto import FiltrosLicitacion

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
    ids = {
        "listado": listado.list_paginated(FiltrosLicitacion(**maximo))[0],
        "listado con texto": listado.list_paginated(FiltrosLicitacion(q="sap", **maximo))[0],
        "cursor": listado.list_cursor(FiltrosLicitacion(**maximo), limit=10),
        "avanzada": listado.search_advanced(**maximo)[0],
        "export": listado.fetch_for_pdf(limit=10, **maximo),
        "investigador": _buscar("mantenimiento hasta 50.000 €").hits,
        "alerta": list_matches(WatchlistRule(keyword="mantenimiento", max_importe=50_000.0)),
    }

    for camino, filas in ids.items():
        assert {str(f["id_externo"]) for f in filas} == {"BARATA"}, camino
    assert AggregateRepository().overview_kpis(LicitacionesFilters(**maximo))["total"] == 1
    # Sin máximo sigue a la vista: el filtro la descarta, no la borra.
    assert listado.list_paginated(FiltrosLicitacion())[1] == 3


class TestLaAlertaGuardaLosFiltrosDeLaFrase:
    """Importe máximo, provincia y cierre (v204): la alerta acota como la lista.

    La lista enseña también lo que ya no admite oferta; de eso la alerta no
    avisa, así que se compara con lo que sigue a tiempo.
    """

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
    def test_avisa_de_lo_que_la_lista_ensena(self, corpus, frase, criterios, esperados):
        from services.watchlist_rules import WatchlistRule, count_matches, list_matches

        regla = WatchlistRule(keyword="mantenimiento", **criterios)
        ids = {str(m["id_externo"]) for m in list_matches(regla)}

        assert ids == esperados
        assert ids == set(_completos(_buscar(frase))) & {"SAP-JUNTAS", "SAP-ORGANO", "SOLO-UNA"}
        assert count_matches(regla) == len(ids)

    def test_la_ventana_de_cierre_incluye_sus_dos_dias(self, corpus):
        from services.watchlist_rules import WatchlistRule, list_matches

        def ids(desde: int | None, hasta: int | None) -> set[str]:
            regla = WatchlistRule(
                keyword="mantenimiento",
                cierre_desde=None if desde is None else _HOY + timedelta(days=desde),
                cierre_hasta=None if hasta is None else _HOY + timedelta(days=hasta),
            )
            return {str(m["id_externo"]) for m in list_matches(regla)}

        # Cierran a los 20 días; SAP-ORGANO no publica plazo y no entra en ninguna.
        assert ids(20, 20) == {"SAP-JUNTAS", "SOLO-UNA"}
        assert ids(21, None) == set()
        assert ids(None, 19) == set()


class TestOrganoYProvincia:
    def test_la_provincia_mira_la_columna_y_si_falta_el_organo(self, corpus):
        """SOLO-UNA no publica provincia: la dice el nombre de su órgano."""
        resultado = _buscar("mantenimiento en Sevilla")

        assert set(_completos(resultado)) == {"SAP-JUNTAS", "SOLO-UNA"}

    def test_el_nombre_del_organo_encuentra_sus_expedientes(self, corpus):
        assert _completos(_buscar("hospital")) == ["SAP-ORGANO"]


class TestOrden:
    @pytest.mark.parametrize(
        ("orden", "primeros"),
        [
            ("importe", ["SAP-SEPARADAS", "SAP-JUNTAS", "ADJUDICADA", "SAP-ORGANO"]),
            # Lo vencido y lo que no publica plazo, detrás.
            ("plazo", ["ADJUDICADA", "SAP-JUNTAS"]),
            ("recientes", ["SAP-SEPARADAS", "SAP-ORGANO"]),
        ],
    )
    def test_ordena_los_completos_y_despues_van_los_parciales(self, corpus, orden, primeros):
        ids = [h["id_externo"] for h in _buscar("mantenimiento sap", orden=orden).hits]

        assert ids[: len(primeros)] == primeros
        assert ids[-1] == "SOLO-UNA"


class TestCifrasDelAsistente:
    def test_cuenta_en_la_base_y_dice_con_que_criterio(self, corpus):
        from services.investigador.cifras import cifras_para_ask

        cifras = cifras_para_ask("¿Cuántas licitaciones de mantenimiento SAP hay en Andalucía?")

        assert "Expedientes que lo cumplen: 3" in cifras
        assert "con el plazo sin vencer: 1" in cifras
        assert "400.000 €" in cifras
        assert "2 de 3 publican importe" in cifras
        assert "mantenimiento, sap" in cifras
        assert "Andalucía" in cifras.splitlines()[0]

    def test_que_organo_licita_mas_no_exige_esas_palabras(self, corpus):
        from services.investigador.cifras import cifras_para_ask

        cifras = cifras_para_ask("¿Qué órgano licita más mantenimiento SAP?")

        assert "Expedientes que lo cumplen: 4" in cifras
        assert "Diputación de Sevilla: 1 (100.000 €)" in cifras

    @pytest.mark.parametrize(
        ("pregunta", "terminos"),
        [
            (
                "¿Cuántas licitaciones de administración electrónica hay?",
                "administración electrónica",
            ),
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
    def test_quita_la_forma_de_preguntar_y_no_el_tema(self, monkeypatch, pregunta, terminos):
        """Las palabras de contar también son temas: solo se quita la construcción."""
        from services.investigador import cifras

        pedidos: list[tuple[str, ...]] = []

        def _resumen(buscados: Any, _ambito: Any) -> dict[str, Any]:
            pedidos.append(buscados.palabras)
            raise RuntimeError("basta con el criterio")

        monkeypatch.setattr(cifras.repo, "resumen_de_coincidencias", _resumen)
        cifras.cifras_para_ask(pregunta)

        assert pedidos == [tuple(terminos.split())]

    def test_un_filtro_quitado_tampoco_cuenta(self, corpus):
        from services.investigador.cifras import cifras_para_ask

        cifras = cifras_para_ask("mantenimiento SAP en Andalucía", omitir=["lugar"])

        assert "Expedientes que lo cumplen: 4" in cifras

    def test_sin_nada_que_acote_no_hay_cifras(self, corpus):
        from services.investigador.cifras import cifras_para_ask

        assert cifras_para_ask("¿Qué hay de las licitaciones?") == ""
