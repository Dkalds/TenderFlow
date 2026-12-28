"""La categoría de cada test, inferida por ``tests/conftest.py`` de su ruta y su nombre.

Los ``id`` de los parametrize no llevan tokens a propósito: entran en ``item.name``,
y un ``_e2e`` o un ``integration_`` ahí marcaría a ESTE test y lo sacaría de
``make test-unit``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.conftest import _infer_marker, pytest_collection_modifyitems


@pytest.mark.parametrize(
    ("modulo", "nombre", "esperado"),
    [
        pytest.param("tests/test_stats.py", "test_x", "unit", id="por-defecto"),
        pytest.param(
            "tests/test_dashboard_smoke.py",
            "test_dashboard_smoke_load_property_integration",
            "e2e",
            id="extremo-a-extremo-manda",
        ),
        pytest.param("tests/test_property_based.py", "test_x", "property", id="propiedades"),
        pytest.param("tests/integration/test_api.py", "test_x", "integration", id="ruta"),
        pytest.param("tests/test_api.py", "test_integration_webhook", "integration", id="nombre"),
        # El token de carga casa como palabra: `load` vive dentro de «download».
        pytest.param("tests/test_bulk_downloader.py", "test_x", "unit", id="descargador"),
        pytest.param("tests/test_exports_download_session.py", "test_x", "unit", id="descarga"),
        pytest.param("tests/test_payload_webhook.py", "test_x", "unit", id="carga-util"),
        pytest.param("tests/test_load_scraper_placsp.py", "test_x", "load", id="prefijo"),
        pytest.param("tests/test_scraper_load.py", "test_x", "load", id="sufijo"),
        pytest.param("tests/load/test_escenarios.py", "test_x", "load", id="directorio"),
        pytest.param("tests/test_performance.py", "test_api_load", "load", id="rendimiento"),
        pytest.param("tests/test_api_performance.py", "test_x", "load", id="rendimiento-sufijo"),
    ],
)
def test_categoria_por_modulo_y_nombre(modulo: str, nombre: str, esperado: str) -> None:
    assert _infer_marker(modulo, nombre) == esperado


def test_fuera_del_gate_local_solo_quedan_los_modulos_de_carga_declarados() -> None:
    """Qué módulos reales se quedan fuera de ``make check``, con nombre y apellido.

    ``make check`` corre ``unit or integration``: un módulo marcado ``load`` no se
    ejecuta en local y nada lo avisa. Quien añada uno lo declara aquí.
    """
    raiz = Path(__file__).resolve().parents[1]
    modulos = (m.relative_to(raiz).as_posix() for m in (raiz / "tests").rglob("test_*.py"))

    assert sorted(ruta for ruta in modulos if _infer_marker(ruta, "test_x") == "load") == [
        "tests/test_load_scraper_placsp.py",
        "tests/test_performance.py",
    ]


def _marcas_del_hook(modulo: Path, raiz: Path) -> list[str]:
    """Pasa un item con ruta absoluta por el hook real, como hace pytest."""
    item = MagicMock(path=modulo, fixturenames=())
    item.name = "test_calcula_kpi"
    item.iter_markers.return_value = []
    pytest_collection_modifyitems(SimpleNamespace(rootpath=raiz), [item])
    return [llamada.args[0].name for llamada in item.add_marker.call_args_list]


@pytest.mark.parametrize(
    ("padre", "modulo", "esperado"),
    [
        pytest.param("work-performance", "test_foo.py", "unit", id="padre-rendimiento"),
        pytest.param("work-performance", "test_performance.py", "load", id="modulo-rendimiento"),
        pytest.param("Downloads", "test_foo.py", "unit", id="padre-descargas"),
        pytest.param("property-lab", "test_foo.py", "unit", id="padre-propiedades"),
        pytest.param("property-lab", "test_property_based.py", "property", id="modulo-propiedades"),
        pytest.param("demo_e2e", "test_foo.py", "unit", id="padre-extremo-a-extremo"),
        pytest.param("integration", "test_foo.py", "unit", id="padre-integracion"),
    ],
)
def test_marker_ignora_los_directorios_padre_del_checkout(
    padre: str, modulo: str, esperado: str
) -> None:
    raiz = Path("/home/u") / padre / "repo"

    assert _marcas_del_hook(raiz / "tests" / modulo, raiz) == [esperado]


def test_marker_con_el_modulo_fuera_de_la_raiz_mira_solo_su_nombre() -> None:
    """Un ``--rootdir`` que apunta a otro sitio no devuelve los padres al juego."""
    modulo = Path("/home/u/work-performance/repo/tests/test_foo.py")

    assert _marcas_del_hook(modulo, Path("/otra/raiz")) == ["unit"]
