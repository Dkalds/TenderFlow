"""El motor de ``GET /exports/download``: consulta, maquetación y respuesta, sin BD.

Los tests llaman a la corrutina del handler en vez de pasar por ``TestClient``. El
enrutado se cubre en ``tests/test_exports.py`` y la autenticación en
``tests/test_unit_export_idor.py``.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
from collections.abc import Callable, Mapping
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import HTTPException

import api.routes.exports as exports_mod
from db.repositories.aggregates.organos import OrganoListaFila
from services import exports
from services.analytics import organos_lista
from services.analytics.competitors import CompetitorEntry, CompetitorResult
from services.analytics.geography import GeoEntry, GeoResult
from services.analytics.tecnologias import TecnologiaEntry, TecnologiasResult
from services.analytics.utes import UTEFilters, UTEMiembro, UTEResult
from services.pdf_tabular import construir_pdf_tabular


def _descargar(formato: str = "pdf", **parametros: Any) -> Any:
    """La respuesta de ``download_export``.

    Llamado a mano, los ``Query(...)`` por defecto del handler no se resuelven
    (solo lo hace FastAPI): se pasa aquí el valor que declara cada uno.
    """
    firma = inspect.signature(exports_mod.download_export).parameters
    defectos = {n: p.default.default for n, p in firma.items() if not n.startswith("_")}
    llamada = exports_mod.download_export(
        **{**defectos, **parametros, "format": formato}, _user={"user_id": 1}
    )
    return asyncio.run(llamada)


@pytest.mark.parametrize("filas", [[], [{"col_a": "value1", "col_b": "value2"}] * 2])
def test_el_maquetador_devuelve_un_pdf(filas: list[dict[str, Any]]) -> None:
    assert construir_pdf_tabular(filas, "Test Title")[:5] == b"%PDF-"


# ── El corpus en PDF ─────────────────────────────────────────────────────────


def test_la_descarga_devuelve_el_pdf_construido_con_las_filas() -> None:
    with (
        patch("services.pdf_tabular.construir_pdf_tabular", return_value=b"%PDF-fake") as construir,
        patch("services.licitaciones.fetch_for_pdf", return_value=[{"a": 1}]) as consultar,
    ):
        respuesta = _descargar(ccaa="Madrid")

    assert respuesta.body == b"%PDF-fake"
    assert respuesta.media_type == "application/pdf"
    assert ".pdf" in respuesta.headers["content-disposition"]
    assert consultar.call_count == 1
    filas, titulo = construir.call_args.args
    assert filas == [{"a": 1}]
    assert "Madrid" in titulo


def test_los_filtros_de_la_peticion_llegan_a_la_consulta() -> None:
    """La exportación exporta lo que se pidió, no el corpus entero."""
    filtros = {
        "ccaa": "Madrid",
        "estado": "PUB",
        "q": "SAP",
        "tecnologia": "S/4HANA",
        "fecha_desde": "2026-01-01",
        "fecha_hasta": "2026-06-30",
        "importe_min": 10_000.0,
        "importe_max": 500_000.0,
        "provincia": "Madrid,Toledo",
        "procedimiento": "1,6",
        "limit": 250,
    }
    with (
        patch("services.pdf_tabular.construir_pdf_tabular", return_value=b"%PDF-fake"),
        patch("services.licitaciones.fetch_for_pdf", return_value=[]) as consultar,
    ):
        _descargar(**filtros)

    assert consultar.call_args.kwargs == {
        **filtros,
        "solo_abiertas": False,
        "cierre_desde": None,
        "cierre_hasta": None,
    }


def test_un_fallo_de_la_consulta_no_devuelve_un_pdf_a_medias() -> None:
    """Tragarse la excepción daría un fichero vacío con un 200 encima."""
    with (
        patch("services.pdf_tabular.construir_pdf_tabular") as construir,
        patch("services.licitaciones.fetch_for_pdf", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError, match="boom"),
    ):
        _descargar()

    assert not construir.called, "se maquetó un PDF con una consulta que falló"


def test_el_pdf_no_se_maqueta_sobre_el_event_loop() -> None:
    """Consulta y maquetación corren en el threadpool: sobre el bucle, la API entera
    se pararía mientras dura la exportación. ``test_async_handlers_no_blocking_io.py``
    lo vigila leyendo el AST; esto, ejecutando.
    """
    hilos: dict[str, int] = {}

    def _maquetar(rows: list[dict[str, Any]], title: str) -> bytes:
        hilos["maquetado"] = threading.get_ident()
        return b"%PDF-fake"

    def _consultar(**_kwargs: object) -> list[dict[str, Any]]:
        hilos["consulta"] = threading.get_ident()
        return []

    with (
        patch("services.pdf_tabular.construir_pdf_tabular", side_effect=_maquetar),
        patch("services.licitaciones.fetch_for_pdf", side_effect=_consultar),
    ):
        _descargar()

    assert hilos["maquetado"] != threading.get_ident()
    # Un solo salto al threadpool por petición (api/concurrency.py), no N sueltos.
    assert hilos["consulta"] == hilos["maquetado"]


def test_la_exportacion_no_deja_el_pdf_en_memoria_del_proceso() -> None:
    """La memoria de una exportación se libera al terminar la petición."""
    marca = b"%PDF-marca-de-retencion"
    with (
        patch("services.pdf_tabular.construir_pdf_tabular", return_value=marca),
        patch("services.licitaciones.fetch_for_pdf", return_value=[{"a": 1}]),
    ):
        _descargar()

    retienen = [
        nombre
        for nombre, valor in vars(exports_mod).items()
        if isinstance(valor, (dict, list, set))
        and marca in (valor.values() if isinstance(valor, dict) else valor)
    ]
    assert not retienen, f"el módulo retiene los bytes del PDF exportado: {retienen}"


# ── Las secciones de Competencia y Mercado: bajan su tabla, no el listado ────


@pytest.fixture()
def tabla(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, object], list[Any]]:
    """Dobla el servicio de una sección y devuelve la lista de filtros que recibe."""

    def _tabla(servicio: str, resultado: object) -> list[Any]:
        vistos: list[Any] = []
        monkeypatch.setattr(exports, servicio, lambda f, **_: vistos.append(f) or resultado)
        return vistos

    return _tabla


def test_competidores_sale_de_su_servicio_con_sus_filtros(tabla) -> None:
    entrada = CompetitorEntry(nombre="ACME", count=3, importe=1000.0, cuota=12.5, nifs=["A1", "A2"])
    vistos = tabla("get_competitors", CompetitorResult(competitors=[entrada]))

    filas = exports.filas_de_seccion(
        "competidores",
        {
            "ccaa": "Madrid",
            "estado": "RES",
            "q": "sap",  # la tabla de competidores no busca por texto
            "fecha_desde": "2026-01-01",
            "tecnologia": None,
            "limit": 10000,
        },
    )

    assert [f["Nombre"] for f in filas] == ["ACME"]
    # Las listas y las fichas anidadas no caben en una celda: fuera.
    assert not {"nifs", "mayor", "anterior"} & set(filas[0])
    assert (vistos[0].ccaa, vistos[0].estado) == ("Madrid", "RES")
    # Las mismas filas que la tabla de la pantalla.
    assert (vistos[0].limit, vistos[0].orden) == (500, "importe")


def test_geografia_ignora_los_filtros_que_su_pantalla_no_aplica(tabla) -> None:
    galicia = GeoEntry(ccaa="Galicia", count=2, importe=50.0, pct=1.0)
    vistos = tabla("get_geography", GeoResult(by_ccaa=[galicia]))

    filas = exports.filas_de_seccion("geografia", {"estado": "PUB", "tecnologia": "SAP"})

    assert filas == [
        {
            "Comunidad autónoma": "Galicia",
            "Licitaciones": 2,
            "Importe (€)": 50.0,
            "% del total": 1.0,
            "Importe medio (€)": None,
        }
    ]
    assert vistos[0].tecnologia == "SAP"


def test_utes_y_tecnologias_salen_de_sus_tablas(tabla) -> None:
    ute = UTEMiembro(nombre="UTE A", count=2, importe=5.0)
    sap = TecnologiaEntry(
        tecnologia="SAP", count=3, importe=30.0, importe_medio=10.0, pct=50.0, pct_adjudicado=20.0
    )
    tabla("get_utes", UTEResult(top_miembros=[ute]))
    tabla("get_tecnologias", TecnologiasResult(tecnologias=[sap]))

    assert exports.filas_de_seccion("utes", {})[0]["Nombre"] == "UTE A"
    assert exports.filas_de_seccion("tecnologias", {})[0]["% adjudicado"] == 20.0


def test_organos_baja_la_lista_entera_con_las_cifras_de_su_pantalla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lista = [
        OrganoListaFila(
            organo=f"Órgano {n}",
            organo_norm=f"organo {n}",
            ccaa="Madrid",
            licitaciones=n,
            importe=9.0 * n,
            abiertas=1,
            vencen=2,
            ultima_publicacion="2026-12-28",
        )
        for n in range(1, 701)
    ]
    monkeypatch.setattr(organos_lista, "_del_ambito", lambda filtros: lista)

    # Los 700, sin el tope de 500 del ranking; primero el que más publica.
    filas = exports.filas_de_seccion("organos", {})
    assert len(filas) == 700
    assert filas[0] == {
        "Órgano": "Órgano 700",
        "Comunidad autónoma": "Madrid",
        "Licitaciones": 700,
        "Importe (€)": 6300.0,
        "Abiertas": 1,
        "Vencen en 12 meses": 2,
        "Última publicación": "2026-12-28",
    }
    # Con lo que hay en el buscador, los que casan.
    assert [
        f["Órgano"] for f in exports.filas_de_seccion("organos", {"organo_q": "ORGANO 69"})
    ] == [
        *(f"Órgano {n}" for n in range(699, 689, -1)),
        "Órgano 69",
    ]


def test_una_seccion_en_pdf_es_un_422() -> None:
    with pytest.raises(HTTPException) as error:
        _descargar("pdf", recurso="competidores", limit=50000)
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    ("formato", "tipo", "contenido"),
    [
        ("csv", "text/csv", b"UTE A"),
        ("excel", "spreadsheetml", b"PK"),  # un .xlsx es un zip
    ],
)
def test_la_ruta_baja_la_seccion(
    monkeypatch: pytest.MonkeyPatch, formato: str, tipo: str, contenido: bytes
) -> None:
    filas = [{"Nombre": "UTE A", "Licitaciones": 2}]
    monkeypatch.setattr(exports, "filas_de_seccion", lambda seccion, filtros: filas)
    monkeypatch.setattr(exports_mod, "log_event", lambda **_: None)

    respuesta = _descargar(formato, recurso="utes")

    assert tipo in respuesta.media_type
    assert contenido in respuesta.body
    assert "utes" in respuesta.headers["content-disposition"]


def test_un_filtro_mal_escrito_es_un_422(monkeypatch: pytest.MonkeyPatch) -> None:
    def invalido(seccion: str, filtros: Mapping[str, object]) -> object:
        return UTEFilters.model_validate({"fecha_desde": ["no", "es", "texto"]})

    monkeypatch.setattr(exports, "filas_de_seccion", invalido)

    with pytest.raises(HTTPException) as error:
        _descargar("csv", recurso="utes")
    assert error.value.status_code == 422
