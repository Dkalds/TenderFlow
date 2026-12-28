"""Helpers puros de clustering de ``services.analytics.clusters``."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from sklearn.cluster import KMeans, MiniBatchKMeans
from sklearn.feature_extraction import text as sklearn_text

from services.analytics import clusters

# Dos grupos de títulos que repiten vocabulario, así que superan ``min_df=2``, y
# un último documento cuyas palabras no salen en ningún otro.
_TEXTOS = (
    [f"Sistema ERP SAP para gestión financiera lote {i}" for i in range(10)]
    + [f"Mantenimiento aplicaciones SAP ABAP módulo {i}" for i in range(10)]
    + ["quórum xilófono zeppelin"]
)


def test_sin_fichero_de_stopwords_no_hay_ninguna(monkeypatch: pytest.MonkeyPatch) -> None:
    clusters._stopwords.cache_clear()
    monkeypatch.setattr(clusters, "_STOPWORDS_PATH", Path("/no/existe.txt"))
    assert clusters._stopwords() == ()

    monkeypatch.undo()
    clusters._stopwords.cache_clear()
    assert "de" in clusters._stopwords()


@pytest.mark.parametrize(("filas", "clase"), [(100, KMeans), (60_000, MiniBatchKMeans)])
def test_kmeans_por_lotes_con_muchas_filas(filas: int, clase: type) -> None:
    assert isinstance(clusters._kmeans_factory(3, filas), clase)


@pytest.mark.parametrize(("filas", "k_max"), [(10, 2), (10_000, clusters._MAX_CLUSTERS)])
def test_k_max_crece_con_las_filas_hasta_el_tope(filas: int, k_max: int) -> None:
    assert clusters._k_max_for(filas) == k_max


def test_optimal_k_encuentra_los_grupos_separados() -> None:
    np.random.seed(42)
    datos = np.vstack([np.random.randn(30, 5) + i * 10 for i in range(4)])

    k, etiquetas = clusters._optimal_k_con_etiquetas(datos, k_min=2, k_max=5)

    assert k == 4
    assert etiquetas is not None
    assert len(set(etiquetas)) == 4


def test_optimal_k_sin_rango_que_probar_devuelve_k_min_sin_etiquetas() -> None:
    assert clusters._optimal_k_con_etiquetas(np.zeros((5, 3)), k_min=3, k_max=2) == (3, None)


def test_ctfidf_etiqueta_cada_grupo_con_sus_palabras() -> None:
    textos = [
        "servicio limpieza edificio",
        "limpieza oficinas limpieza",
        "desarrollo software aplicacion",
        "software desarrollo sistema",
    ]

    etiquetas = clusters._ctfidf_labels(textos, np.array([0, 0, 1, 1]), top_n=2)

    assert set(etiquetas) == {0, 1}
    assert "limpieza" in etiquetas[0]
    assert "software" in etiquetas[1]
    assert clusters._ctfidf_labels([], np.array([])) == {}


@pytest.mark.parametrize(
    "forzados",
    [
        pytest.param({}, id="vectorizador-real"),
        # ``TfidfVectorizer`` ya normaliza por defecto: sin este caso, quitar el
        # ``normalize`` de la función no rompería nada.
        pytest.param({"norm": None}, id="vectorizador-sin-normalizar"),
    ],
)
def test_embeddings_son_el_tfidf_con_cada_fila_de_norma_1(
    forzados: dict[str, None], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = sklearn_text.TfidfVectorizer
    creados: list[sklearn_text.TfidfVectorizer] = []

    def espia(**kwargs: object) -> sklearn_text.TfidfVectorizer:
        creados.append(original(**{**kwargs, **forzados}))
        return creados[-1]

    monkeypatch.setattr(sklearn_text, "TfidfVectorizer", espia)

    emb = clusters._tfidf_embeddings(_TEXTOS)

    crudo = creados[-1].transform(_TEXTOS).toarray()
    normas = np.linalg.norm(crudo, axis=1, keepdims=True)
    # Precondiciones del corpus: la última fila no tiene vocabulario, las demás
    # reparten pesos distintos (binarizar se notaría) y, sin ``norm``, el
    # vectorizador no las deja ya con norma 1.
    assert not crudo[-1].any()
    assert all(np.unique(fila[fila > 0]).size > 1 for fila in crudo[:-1])
    if forzados:
        assert not np.allclose(normas[:-1], 1.0, rtol=0, atol=1e-6)

    # Conserva los pesos relativos de cada fila; la de norma 0 se queda a cero.
    esperado = np.divide(crudo, normas, out=np.zeros_like(crudo), where=normas > 0)
    assert emb.shape == crudo.shape
    np.testing.assert_allclose(emb, esperado, rtol=0, atol=1e-6)
