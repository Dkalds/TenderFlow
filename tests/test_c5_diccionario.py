"""El diccionario de tecnologías como dato (C5.6, D28): manda la tabla y la semilla es el suelo."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest

import services.tecnologias_diccionario as mod
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository
from scraper.lineage import current_filter_version

type Fijar = Callable[[dict[str, list[str]] | Exception], None]


@pytest.fixture
def en_tabla(monkeypatch: pytest.MonkeyPatch) -> Iterator[Fijar]:
    """Fija lo que devuelve la tabla, o el error que da, y vacía la caché de 60 s."""

    def _fijar(contenido: dict[str, list[str]] | Exception) -> None:
        def _activo(_self: Any) -> dict[str, list[str]]:
            if isinstance(contenido, Exception):
                raise contenido
            return contenido

        monkeypatch.setattr(TecnologiasKeywordsRepository, "diccionario_activo", _activo)
        monkeypatch.setattr(TecnologiasKeywordsRepository, "terminos_automaticos", lambda _s: {})
        mod.invalidar()

    yield _fijar
    mod.invalidar()


@pytest.mark.parametrize("contenido", [{}, RuntimeError("BD caída")], ids=["vacia", "sin-bd"])
def test_sin_tabla_manda_la_semilla(en_tabla: Fijar, contenido: Any) -> None:
    """Quedarse sin diccionario no degradaría el filtro: lo apagaría."""
    en_tabla(contenido)
    assert mod.vigente() == (mod.semilla(), mod._hash_de(mod.semilla()))
    assert "SAP" in mod.semilla()


def test_una_lectura_fallida_es_un_diccionario_vacio(monkeypatch: pytest.MonkeyPatch) -> None:
    def _sin_bd(_self: Any) -> Any:
        raise RuntimeError("BD caída")

    monkeypatch.setattr(TecnologiasKeywordsRepository, "listar", _sin_bd)
    repo = TecnologiasKeywordsRepository()
    assert repo.diccionario_activo() == repo.terminos_automaticos() == {}


def test_la_tabla_gana_a_la_semilla(en_tabla: Fijar) -> None:
    en_tabla({"SAP": ["sap s/4hana"]})
    assert mod.vigente()[0] == {"SAP": ["sap s/4hana"]}


def test_el_orden_y_las_mayusculas_no_cambian_el_hash() -> None:
    """Dos formas de escribir lo mismo no pueden invalidar el linaje entero."""
    assert mod._hash_de({"SAP": ["SAP", "Sap Hana"]}) == mod._hash_de({"SAP": ["sap hana", "sap"]})


def test_el_universo_cpv_entra_en_el_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con otro universo, las mismas keywords no dejan entrar lo mismo."""
    antes = mod._hash_de({"SAP": ["sap"]})
    monkeypatch.setattr(mod, "CPV_PREFIXES_UNIVERSO", (*mod.CPV_PREFIXES_UNIVERSO, "99"))
    assert mod._hash_de({"SAP": ["sap"]}) != antes


def test_editar_el_diccionario_cambia_el_linaje_y_los_dos_consumidores(en_tabla: Fijar) -> None:
    import scraper.filters as filtros
    from services.tech_signal import _tech_patterns

    en_tabla({"SAP": ["sap"]})
    antes = current_filter_version()
    assert antes.startswith("keywords-")
    assert antes == mod._hash_de({"SAP": ["sap"]})
    assert filtros.matches_technology("Migración a SAP") == (True, {"SAP": ["sap"]})
    assert not filtros.matches_technology("van a desaparecer")[0]  # límite de palabra
    assert set(_tech_patterns()) == {"SAP"}

    en_tabla({"SAP": ["sap"], "BTP": ["btp"]})
    assert current_filter_version() != antes
    assert filtros.matches_technology("Plataforma BTP") == (True, {"BTP": ["btp"]})
    assert set(_tech_patterns()) == {"SAP", "BTP"}


def test_la_siembra_reproduce_la_semilla(tmp_db) -> None:
    mod.sembrar_desde_semilla()

    en_bd = TecnologiasKeywordsRepository().diccionario_activo()
    assert {tec: sorted(kws) for tec, kws in en_bd.items()} == {
        tec: sorted(kws) for tec, kws in mod.semilla().items()
    }


@pytest.mark.parametrize(
    ("keyword", "esperado"),
    [("gestion", 2), ("GESTIÓN", 2), ("100% nube", 1), ("a_b", 0)],
)
def test_el_impacto_pliega_tildes_y_no_usa_comodines(db, keyword: str, esperado: int) -> None:
    """Con y sin tilde, la misma cifra; `%` y `_` son texto. Lo ya etiquetado no cuenta."""
    hoy = datetime.now(UTC).date().isoformat()
    with db.connect() as c:
        for id_externo, titulo, descripcion, tecnologia in (
            ("IMP-1", "Gestión documental", None, None),
            ("IMP-2", "Servicio", "gestion de archivos", None),
            ("IMP-3", "Correo 100% nube", None, None),
            ("IMP-4", "Correo 100 buzones en la nube, axb", None, None),
            ("IMP-5", "Gestión de SAP 100% nube", None, "SAP"),
        ):
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, descripcion, tecnologia, "
                "fecha_publicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
                (id_externo, titulo, descripcion, tecnologia, hoy, hoy),
            )

    assert TecnologiasKeywordsRepository().impacto(keyword)["expedientes_nuevos"] == esperado


@pytest.mark.parametrize(
    ("metodo", "ruta", "extra"),
    [
        ("PUT", "", {"json": {"tecnologia": "SAP", "keyword": "sap btp"}}),
        ("DELETE", "", {"params": {"tecnologia": "SAP", "keyword": "sap btp"}}),
        ("POST", "/sembrar", {}),
        ("GET", "/impacto", {"params": {"keyword": "sap btp"}}),
    ],
    ids=["anadir", "retirar", "sembrar", "impacto"],
)
def test_editar_exige_admin(
    monkeypatch: pytest.MonkeyPatch, metodo: str, ruta: str, extra: dict[str, Any]
) -> None:
    from fastapi.testclient import TestClient

    import api.routes.tecnologias_keywords as rutas
    from api.app import app
    from tests.usuarios import autenticado_como, principal_de_sesion

    tabla = MagicMock()
    monkeypatch.setattr(rutas, "_repo", tabla)
    monkeypatch.setattr(rutas, "sembrar_desde_semilla", tabla.sembrar)

    with autenticado_como(principal_de_sesion(5, scopes=["*"])):
        respuesta = TestClient(app).request(metodo, f"/api/v1/tecnologias/keywords{ruta}", **extra)

    assert respuesta.status_code == 403, respuesta.text
    assert tabla.mock_calls == []
