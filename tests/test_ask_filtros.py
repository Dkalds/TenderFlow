"""Filtros de corpus de ``/ask``: el mismo contrato que ``/search/semantic``, sin BD.

Que el SQL resultante sea válido y acote de verdad lo prueban
``tests/test_search_backend_hybrid.py`` y ``tests/test_search_semantic_hybrid.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from api.routes.ask import AskRequest, _prepare_ask_context
from api.routes.search import SemanticSearchRequest
from db.repositories.base import ambito_busqueda_sql
from db.repositories.licitaciones import LicitacionRepository
from db.sql_fragments import columna_nucleo_sql, fecha_valida_sql, tecnologia_en_csv_sql
from services.investigador.busqueda import Resultado
from services.licitaciones import search_for_ask

#: Lo que manda el Investigador con los filtros globales activos.
_FILTROS: dict[str, Any] = {
    "ccaa": ["Galicia", "Madrid"],
    "tecnologia": ["SAP"],
    "fecha_desde": "2026-01-01",
    "fecha_hasta": "2026-06-30",
}


class TestContrato:
    def test_el_mismo_cuerpo_vale_para_buscar_y_para_preguntar(self):
        """Un solo objeto de filtros para los dos modos de la pantalla."""
        busqueda = SemanticSearchRequest.model_validate({"q": "soporte sap", **_FILTROS})
        pregunta = AskRequest.model_validate({"question": "soporte sap", **_FILTROS})

        assert pregunta.model_dump(include=set(_FILTROS)) == _FILTROS
        assert busqueda.model_dump(include=set(_FILTROS)) == _FILTROS

    @pytest.mark.parametrize(
        ("bruto", "esperado"),
        [("SAP", ["SAP"]), ("SAP, ORACLE", ["SAP", "ORACLE"]), (None, [])],
    )
    def test_la_forma_anterior_del_contrato_sigue_valiendo(self, bruto, esperado):
        """El OpenAPI publicó ``str | None``: esos clientes no pueden recibir ahora un 422."""
        req = AskRequest.model_validate(
            {"question": "soporte sap", "ccaa": bruto, "tecnologia": bruto}
        )

        assert req.ccaa == esperado
        assert req.tecnologia == esperado

    @pytest.mark.parametrize("filtro", [{"tecnologia": 5}, {"ccaa": [{"x": 1}]}])
    def test_un_tipo_que_no_es_texto_sigue_siendo_invalido(self, filtro):
        with pytest.raises(ValidationError):
            AskRequest.model_validate({"question": "soporte sap", **filtro})


class TestLosFiltrosLleganAlRetrieval:
    @pytest.fixture()
    def buscar(self) -> Iterator[MagicMock]:
        with patch(
            "services.investigador.busqueda.buscar", return_value=Resultado([], "fts")
        ) as doble:
            yield doble

    @pytest.mark.parametrize(
        ("cuerpo", "semantica", "cambia"),
        [
            (_FILTROS, False, _FILTROS),
            # La misma flag que la lista: el asistente también busca por significado.
            ({}, True, {"semantica": True}),
            # «Buscar el texto tal cual» vale también para el contexto del asistente.
            ({"interpretar": False}, False, {"interpretar": False}),
        ],
        ids=["filtros", "semantica", "sin interpretar"],
    )
    def test_el_modo_general_pasa_lo_pedido(self, cuerpo, semantica, cambia):
        req = AskRequest.model_validate({"question": "soporte sap", **cuerpo})

        with patch("services.licitaciones.search_for_ask", return_value=[]) as buscar:
            docs, mode, _declarados, fallida = _prepare_ask_context(req, semantica)

        por_defecto = {
            "ccaa": [],
            "tecnologia": [],
            "fecha_desde": None,
            "fecha_hasta": None,
            "interpretar": True,
            "omitir": [],
            "semantica": False,
        }
        buscar.assert_called_once_with("soporte sap", req.top_k, **(por_defecto | cambia))
        assert (docs, mode, fallida) == ([], "general", False)

    def test_un_fallo_de_la_busqueda_se_declara(self):
        """Que la búsqueda falle no es lo mismo que no encontrar nada."""
        req = AskRequest(question="soporte sap")
        with patch("services.licitaciones.search_for_ask", side_effect=RuntimeError("bd caída")):
            docs, mode, _declarados, fallida = _prepare_ask_context(req)

        assert (docs, mode, fallida) == ([], "general", True)

    def test_responde_la_busqueda_del_investigador_con_su_flag(self, buscar):
        assert search_for_ask("soporte sap", 5, **_FILTROS, semantica=True) == []

        consulta, ambito, top_k = buscar.call_args.args
        assert top_k == 5
        assert consulta.terminos == ("soporte", "sap")
        assert ambito.ccaa == ("Galicia", "Madrid")
        assert ambito.tecnologia == ("SAP",)
        assert (ambito.fecha_desde, ambito.fecha_hasta) == ("2026-01-01", "2026-06-30")
        assert buscar.call_args.kwargs == {"semantica": True}

    def test_el_motor_de_texto_recibe_la_pregunta_entendida(self, buscar):
        """Los filtros que dice la pregunta acotan el contexto, y los explícitos mandan."""
        search_for_ask("soporte SAP abiertas en Andalucía", 5, ccaa=None, tecnologia="SAP, ORACLE")

        consulta, ambito, _top_k = buscar.call_args.args
        assert consulta.terminos == ("soporte", "sap")
        assert ambito.ccaa_del_texto == ("Andalucía",)
        assert ambito.tecnologia == ("SAP", "ORACLE")
        assert ambito.solo_abiertas is True

    def test_un_fallo_de_la_busqueda_se_propaga(self, buscar):
        """Sin red de LIKE: ``/ask`` tiene que poder distinguir «falló» de «no hay nada»."""
        buscar.side_effect = RuntimeError("bd")
        with pytest.raises(RuntimeError):
            search_for_ask("soporte sap", 5)


_LIMITE = columna_nucleo_sql("fecha_limite", "l")
#: «ERP,SAP» también es SAP: el código se busca en el CSV, nunca por igualdad.
_DOS_TECNOLOGIAS = ([tecnologia_en_csv_sql("l.tecnologia", n=2)], ["SAP", "ORACLE"])


class TestAmbitoBusquedaSql:
    """Las cláusulas del ámbito, las mismas para el texto y para la fusión."""

    @pytest.mark.parametrize(
        ("filtros", "esperado"),
        [
            ({}, ([], [])),
            ({"ccaa": ["Madrid"]}, (["l.ccaa = %s"], ["Madrid"])),
            ({"ccaa": "Madrid"}, (["l.ccaa = %s"], ["Madrid"])),
            ({"ccaa": [" Madrid "]}, (["l.ccaa = %s"], ["Madrid"])),
            ({"ccaa": ["Galicia", "Madrid"]}, (["l.ccaa IN (%s, %s)"], ["Galicia", "Madrid"])),
            ({"tecnologia": ["SAP", "ORACLE"]}, _DOS_TECNOLOGIAS),
            ({"tecnologia": "SAP, ORACLE"}, _DOS_TECNOLOGIAS),
            # Un "" colado sería un filtro que no casa con nada.
            ({"ccaa": ["", "  "], "tecnologia": " , "}, ([], [])),
            (
                {"fecha_desde": "2026-01-01", "fecha_hasta": "2026-06-30"},
                (
                    ["l.fecha_publicacion >= %s", "l.fecha_publicacion <= %s"],
                    ["2026-01-01", "2026-06-30"],
                ),
            ),
            ({"fecha_desde": "ayer", "fecha_hasta": "2026-13"}, ([], [])),
            # `fecha_limite` lleva la hora: con techo exclusivo, el día pedido entra entero.
            (
                {"cierre_desde": "2026-10-09", "cierre_hasta": "2026-10-11"},
                (
                    [fecha_valida_sql("fecha_limite", "l"), f"{_LIMITE} >= %s", f"{_LIMITE} < %s"],
                    ["2026-10-09", "2026-10-12"],
                ),
            ),
            ({"cierre_desde": "hoy", "cierre_hasta": "2026-02-31"}, ([], [])),
        ],
    )
    def test_clausulas_y_parametros(self, filtros, esperado):
        assert ambito_busqueda_sql("l", **filtros) == esperado

    def test_el_procedimiento_compara_codigos_sin_ceros(self):
        """La fuente publica ``01`` y ``1`` para lo mismo, como en el listado."""
        clausulas, params = ambito_busqueda_sql("l", procedimiento=["06", "3", " "])

        assert params == ["3", "6"]
        assert len(clausulas) == 1
        assert "ltrim(trim(l.procedimiento), '0')" in clausulas[0]
        assert clausulas[0].count("%s") == 2

    def test_los_parametros_siguen_el_orden_de_las_clausulas(self):
        clausulas, params = ambito_busqueda_sql(
            "l",
            ccaa=["Madrid"],
            tecnologia=["SAP"],
            fecha_desde="2026-01-01",
            cierre_desde="2026-10-09",
            procedimiento=["6"],
        )

        assert params == ["Madrid", "SAP", "2026-01-01", "2026-10-09", "6"]
        assert sum(c.count("%s") for c in clausulas) == len(params)


def test_el_fts_aplica_los_cuatro_filtros():
    with patch("db.repositories.licitaciones.busqueda.connect_read") as connect_read:
        execute = connect_read.return_value.__enter__.return_value.execute
        execute.return_value = MagicMock(description=(), **{"fetchall.return_value": []})
        LicitacionRepository().search_fts_docs("soporte sap", limit=5, **_FILTROS)

    sql, params = execute.call_args.args
    clausulas, valores = ambito_busqueda_sql("l", **_FILTROS)
    for clausula in clausulas:
        assert clausula in sql
    assert list(params) == ["soporte sap", *valores, "soporte sap", 5]
    assert sql.count("%s") == len(params)
