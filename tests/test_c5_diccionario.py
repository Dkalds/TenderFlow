"""El diccionario de tecnologías como dato (C5.6, D28).

`config/keywords.py` era código: añadir «SAP BTP» exigía commit, revisión, merge
y despliegue, para una lista de palabras que decide qué ve el producto entero.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _sin_cache():
    """Cada test parte de la caché vacía.

    El módulo cachea el diccionario 60 s a propósito (el scraper lo consulta
    cientos de miles de veces por pasada); sin limpiar entre tests, el primero
    decidiría lo que ven los demás.
    """
    from services.tecnologias_diccionario import invalidar

    invalidar()
    yield
    invalidar()


class TestFuenteVigente:
    """La tabla manda; la semilla es el suelo."""

    def test_sin_tabla_se_usa_la_semilla(self, monkeypatch) -> None:
        """Quedarse sin diccionario no degradaría el filtro: lo apagaría."""
        import services.tecnologias_diccionario as mod

        monkeypatch.setattr(mod, "_leer", lambda: (mod.semilla(), mod._hash_de(mod.semilla())))
        diccionario, _version = mod.vigente()
        assert diccionario == mod.semilla()
        assert "SAP" in diccionario

    def test_un_fallo_de_lectura_cae_a_la_semilla_y_no_revienta(self, monkeypatch) -> None:
        import db.repositories.tecnologias_keywords as repo_mod
        import services.tecnologias_diccionario as mod

        def _boom(self):
            raise RuntimeError("BD caída")

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository, "diccionario_activo", _boom, raising=True
        )
        diccionario, version = mod.vigente(forzar=True)
        assert diccionario == mod.semilla()
        assert version.startswith("keywords-")

    def test_la_tabla_gana_a_la_semilla(self, monkeypatch) -> None:
        import db.repositories.tecnologias_keywords as repo_mod
        import services.tecnologias_diccionario as mod

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap s/4hana"]},
            raising=True,
        )
        diccionario, _ = mod.vigente(forzar=True)
        assert diccionario == {"SAP": ["sap s/4hana"]}


class TestVersion:
    """`filter_version` sigue siendo el hash del contenido."""

    def test_la_version_es_el_hash_del_contenido(self) -> None:
        import services.tecnologias_diccionario as mod

        uno = mod._hash_de({"SAP": ["sap"]})
        otro = mod._hash_de({"SAP": ["sap", "sap hana"]})
        assert uno.startswith("keywords-")
        assert uno != otro

    def test_el_orden_y_las_mayusculas_no_cambian_el_hash(self) -> None:
        """Dos formas de escribir lo mismo no pueden invalidar el linaje entero."""
        import services.tecnologias_diccionario as mod

        assert mod._hash_de({"SAP": ["SAP", "Sap Hana"]}) == mod._hash_de(
            {"SAP": ["sap hana", "sap"]}
        )

    def test_la_regla_de_universo_entra_en_el_hash(self, monkeypatch) -> None:
        """Las series de antes y después de `cpv_ti_universe` no son comparables."""
        import services.tecnologias_diccionario as mod

        antes = mod._hash_de({"SAP": ["sap"]})
        monkeypatch.setattr(mod, "CPV_PREFIXES_UNIVERSO", (*mod.CPV_PREFIXES_UNIVERSO, "99"))
        assert mod._hash_de({"SAP": ["sap"]}) != antes

    def test_current_filter_version_lee_el_vigente(self, monkeypatch) -> None:
        """El acoplamiento que hace que editar desde /ops cambie el linaje."""
        import db.repositories.tecnologias_keywords as repo_mod
        from scraper.lineage import current_filter_version

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap"]},
            raising=True,
        )
        from services.tecnologias_diccionario import invalidar, version

        invalidar()
        con_una = current_filter_version()

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap", "sap btp"]},
            raising=True,
        )
        invalidar()
        assert current_filter_version() != con_una
        # Y es el mismo hash que publica el diccionario, no otro calculado aparte.
        assert current_filter_version() == version()


class TestPatrones:
    """Lo derivado se memoiza por versión, no por tiempo."""

    def test_los_patrones_respetan_limites_de_palabra(self, monkeypatch) -> None:
        """Sin `\\b`, «sap» casa dentro de «desaparecer»."""
        import db.repositories.tecnologias_keywords as repo_mod
        from services.tecnologias_diccionario import invalidar, patrones

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap"]},
            raising=True,
        )
        invalidar()
        patron = patrones()["SAP"]
        assert patron.search("migración a SAP")
        assert not patron.search("van a desaparecer")

    def test_cambiar_el_diccionario_recompila(self, monkeypatch) -> None:
        import db.repositories.tecnologias_keywords as repo_mod
        from services.tecnologias_diccionario import invalidar, patrones

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap"]},
            raising=True,
        )
        invalidar()
        assert "BTP" not in patrones()

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository,
            "diccionario_activo",
            lambda self: {"SAP": ["sap"], "BTP": ["sap btp"]},
            raising=True,
        )
        invalidar()
        assert "BTP" in patrones()

    def test_los_dos_consumidores_ven_el_cambio(self, monkeypatch) -> None:
        """La ingesta y la señal de los pliegos no se quedan con el diccionario del arranque."""
        import db.repositories.tecnologias_keywords as repo_mod
        from scraper.filters import matches_technology
        from services.tech_signal import _tech_patterns
        from services.tecnologias_diccionario import invalidar

        def ven_btp(diccionario: dict[str, list[str]]) -> tuple[bool, bool]:
            monkeypatch.setattr(
                repo_mod.TecnologiasKeywordsRepository,
                "diccionario_activo",
                lambda self: diccionario,
            )
            invalidar()
            return "BTP" in _tech_patterns(), "BTP" in matches_technology("Migración a SAP BTP")[1]

        assert ven_btp({"SAP": ["sap"]}) == (False, False)
        assert ven_btp({"SAP": ["sap"], "BTP": ["sap btp"]}) == (True, True)


class TestSemillaYTabla:
    """El criterio de aceptación: semilla y tabla coinciden en un arranque limpio."""

    def test_la_siembra_reproduce_la_semilla(self, monkeypatch) -> None:
        import db.repositories.tecnologias_keywords as repo_mod
        import services.tecnologias_diccionario as mod

        escritas: dict[str, list[str]] = {}

        def _sembrar(self, semilla):
            escritas.update({k: list(v) for k, v in semilla.items()})
            return sum(len(v) for v in semilla.values())

        monkeypatch.setattr(
            repo_mod.TecnologiasKeywordsRepository, "sembrar", _sembrar, raising=True
        )
        insertadas = mod.sembrar_desde_semilla()
        assert escritas == mod.semilla()
        assert insertadas == sum(len(v) for v in mod.semilla().values())

    def test_la_semilla_sigue_siendo_la_de_config(self) -> None:
        from config.keywords import TECHNOLOGY_KEYWORDS
        from services.tecnologias_diccionario import semilla

        assert semilla() == {t: list(k) for t, k in TECHNOLOGY_KEYWORDS.items()}

    def test_config_declara_que_es_semilla(self) -> None:
        """Sin decirlo, alguien añadiría una keyword ahí y esperaría que entrase."""
        from pathlib import Path

        texto = (Path(__file__).resolve().parent.parent / "config" / "keywords.py").read_text(
            encoding="utf-8"
        )
        assert "SEMILLA, no fuente de verdad" in texto


class TestImpactoYPermiso:
    """El impacto dice qué añade una keyword, y solo un admin edita la lista."""

    @pytest.mark.parametrize(
        ("keyword", "esperado"),
        [("gestion", 2), ("GESTIÓN", 2), ("100% nube", 1), ("a_b", 0)],
    )
    def test_el_impacto_pliega_tildes_y_no_usa_comodines(
        self, tmp_db, keyword: str, esperado: int
    ) -> None:
        """Con y sin tilde, la misma cifra; `%` y `_` son texto."""
        from datetime import UTC, datetime

        from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository

        db_mod, _ = tmp_db
        hoy = datetime.now(UTC).date().isoformat()
        with db_mod.connect() as c:
            for id_externo, titulo, descripcion, tecnologia in (
                ("IMP-1", "Gestión documental", None, None),
                ("IMP-2", "Servicio", "gestion de archivos", None),
                ("IMP-3", "Correo 100% nube", None, None),
                ("IMP-4", "Correo 100 buzones en la nube, axb", None, None),
                # Ya está dentro: la keyword no lo añade.
                ("IMP-5", "Gestión de SAP", None, "SAP"),
            ):
                c.execute(
                    "INSERT INTO licitaciones (id_externo, titulo, descripcion, tecnologia, "
                    "fecha_publicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
                    (id_externo, titulo, descripcion, tecnologia, hoy, hoy),
                )

        impacto = TecnologiasKeywordsRepository().impacto(keyword)
        assert impacto["expedientes_nuevos"] == esperado

    @pytest.mark.parametrize(
        ("metodo", "sufijo", "extra"),
        [
            ("PUT", "", {"json": {"tecnologia": "SAP", "keyword": "sap btp"}}),
            ("DELETE", "", {"params": {"tecnologia": "SAP", "keyword": "sap btp"}}),
            ("POST", "/sembrar", {}),
            ("GET", "/impacto", {"params": {"keyword": "sap btp"}}),
        ],
        ids=["anadir", "retirar", "sembrar", "impacto"],
    )
    def test_editar_exige_admin(
        self, monkeypatch, metodo: str, sufijo: str, extra: dict[str, Any]
    ) -> None:
        from fastapi.testclient import TestClient

        import api.routes.tecnologias_keywords as rutas
        from api.app import app
        from api.routes.dual_auth import require_any_auth

        tabla = MagicMock()
        monkeypatch.setattr(rutas, "_repo", tabla)
        monkeypatch.setattr(rutas, "sembrar_desde_semilla", tabla.sembrar)
        monkeypatch.setitem(
            app.dependency_overrides,
            require_any_auth,
            lambda: {"user_id": 5, "scopes": ["*"], "is_admin": False},
        )

        respuesta = TestClient(app).request(
            metodo, f"/api/v1/tecnologias/keywords{sufijo}", **extra
        )

        assert respuesta.status_code == 403, respuesta.text
        assert tabla.mock_calls == []
