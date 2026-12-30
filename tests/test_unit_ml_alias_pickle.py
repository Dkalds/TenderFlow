"""Los ``.pkl`` publicados cuando los clasificadores vivían en ``scraper/`` siguen cargando.

Cada artefacto guarda la ruta del módulo de su clase: borrar un alias de
``scraper/`` antes de reentrenar rompería ``ml_scoring`` en producción.
"""

from __future__ import annotations

import importlib
import pickle

import pytest


@pytest.mark.parametrize(
    ("viejo", "nuevo", "nombre"),
    [
        ("scraper.ml_classifier", "services.ml.sap_classifier", "SAPClassifier"),
        ("scraper.tech_classifier", "services.ml.tech_classifier", "TechnologyClassifier"),
        ("scraper.ml_pipeline", "services.ml.classifier_pipeline", "SentenceEmbeddingTransformer"),
        # Un nombre privado: pickle guarda funciones por su ruta, sean públicas o no.
        ("scraper.ml_pipeline", "services.ml.classifier_pipeline", "_augment_text"),
    ],
)
def test_un_pickle_con_la_ruta_vieja_resuelve_al_modulo_nuevo(
    viejo: str, nuevo: str, nombre: str
) -> None:
    """Protocolo 0 a mano: ``c<módulo>\\n<nombre>\\n.`` es un GLOBAL y nada más."""
    modulo = importlib.import_module(nuevo)

    resuelto = pickle.loads(f"c{viejo}\n{nombre}\n.".encode())  # noqa: S301 - bytes de esta línea

    assert resuelto is getattr(modulo, nombre)
    # El mismo módulo, no una copia: habría dos ``_MODEL_PATH`` que parchear.
    assert importlib.import_module(viejo) is modulo
