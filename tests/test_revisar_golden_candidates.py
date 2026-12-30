"""Tests de la herramienta de etiquetado del golden set.

Lo que importa fijar aquí es lo que, si falla, corrompe el único conjunto con
juicio humano del repo: que anexar no cuela filas sin etiquetar ni duplica ids,
y que el informe de estado cuenta lo mismo que ``services.ml_eval`` contaría.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from scripts.revisar_golden_candidates import (
    _escribir_jsonl,
    _leer_jsonl,
    anexar,
    cargar_modelo_local,
    estado,
    informe_umbral,
    revisar,
)
from services.ml.sap_classifier import SAPClassifier

_HOY = "2026-10-25"


def _fila(id_: str, label: int | None = None, **campos: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "titulo": f"Licitación {id_}",
        "descripcion": "",
        "label": label,
        "cpv": "72000000",
        "importe": 1000.0,
        "keyword_match": False,
        "split": "",
        "note": "",
        **campos,
    }


def _candidato(id_: str) -> dict[str, Any]:
    return _fila(
        id_,
        keyword_match=True,
        organo="Diputació de Girona",
        note="PENDIENTE DE ETIQUETAR · estrato=frontera_modelo_indeciso · ml_proba=0.512",
    )


def _filas(ruta: Path) -> list[dict[str, Any]]:
    return _leer_jsonl(ruta)[1]


def _escribir(ruta: Path, *filas: dict[str, Any]) -> Path:
    _escribir_jsonl(ruta, ["# cabecera"], list(filas))
    return ruta


@pytest.fixture()
def candidatos(tmp_path: Path) -> Callable[..., Path]:
    """Escribe el fichero de candidatos y devuelve su ruta."""
    return lambda *filas: _escribir(tmp_path / "cand.jsonl", *filas)


@pytest.fixture()
def golden(tmp_path: Path) -> Callable[..., Path]:
    """Escribe el golden y devuelve su ruta."""
    return lambda *filas: _escribir(tmp_path / "golden.jsonl", *filas)


# ── Lectura y escritura ──────────────────────────────────────────────────────


def test_conserva_la_cabecera_y_las_filas_sin_dejar_temporales(tmp_path):
    """Se guarda tras cada etiqueta, así que la escritura es atómica."""
    ruta = _escribir(tmp_path / "c.jsonl", _fila("a", 1), _fila("b"))

    cabecera, filas = _leer_jsonl(ruta)
    assert cabecera == ["# cabecera"]
    assert [f["id"] for f in filas] == ["a", "b"]
    assert list(tmp_path.iterdir()) == [ruta]


def test_un_fichero_inexistente_no_revienta(tmp_path):
    assert _leer_jsonl(tmp_path / "no-existe.jsonl") == ([], [])


# ── Anexar ───────────────────────────────────────────────────────────────────


def test_anexa_solo_lo_etiquetado_y_que_no_estaba(candidatos, golden):
    """Un duplicado en el golden sesga la métrica sin que nada falle."""
    ruta = candidatos(_fila("a", 1), _fila("b"), _fila("c", 0), _fila("d", 1))
    destino = golden(_fila("a", 1))

    assert anexar(ruta, destino) == 2
    assert sorted(f["id"] for f in _filas(destino)) == ["a", "c", "d"]
    assert anexar(ruta, destino) == 0, "reejecutarlo no vuelve a meter lo mismo"


def test_deja_que_el_split_lo_asigne_el_hash(candidatos, golden):
    """`split` vacío o no: lo reparte `asignar_splits`, no este script."""
    destino = golden()

    anexar(candidatos(_fila("a", 1, split="tune")), destino)

    assert "split" not in json.loads(destino.read_text(encoding="utf-8").splitlines()[-1])


# ── Estado ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("filas", "cumple"),
    [
        ([_fila(str(i), 1) for i in range(10)], False),
        # El hash reparte ~50/50: con 400 positivos sin keyword las dos mitades
        # superan los 60 y el holdout los 30 positivos.
        ([_fila(f"ej-{i}", 1) for i in range(400)], True),
        # Sin etiqueta no son evidencia: es el estado normal a medio etiquetar.
        ([_fila(f"ej-{i}") for i in range(400)], False),
    ],
    ids=["pequeno", "suficiente", "sin_etiquetar"],
)
def test_estado_exige_bastantes_ejemplos_etiquetados(golden, filas, cumple):
    assert estado(golden(*filas)) is cumple


# ── Bucle de etiquetado ──────────────────────────────────────────────────────


def _respuestas(*valores: str, al_final: type[BaseException] = EOFError):
    """Simula el teclado: devuelve las respuestas y luego corta como Ctrl-D."""
    return MagicMock(side_effect=[*valores, al_final])


def test_guarda_tras_cada_respuesta_y_se_reanuda(candidatos):
    """Un corte a mitad no pierde lo etiquetado, y la siguiente sesión empieza
    por el primero que quedó pendiente."""
    ruta = candidatos(_candidato("a"), _candidato("b"), _candidato("c"))

    assert revisar(ruta, leer=_respuestas("1", al_final=KeyboardInterrupt), hoy=_HOY) == 1
    assert [f["label"] for f in _filas(ruta)] == [1, None, None]

    leer = _respuestas("0", "0")
    assert revisar(ruta, leer=leer, hoy=_HOY) == 2
    assert [f["label"] for f in _filas(ruta)] == [1, 0, 0]
    assert leer.call_count == 2  # «a» no se volvió a preguntar


def test_la_etiqueta_lleva_procedencia_y_fecha(candidatos):
    ruta = candidatos(_candidato("a"))

    revisar(ruta, leer=_respuestas("1"), hoy=_HOY)

    (fila,) = _filas(ruta)
    assert (fila["source"], fila["fecha"]) == ("revisar_golden_candidates", _HOY)
    assert "PENDIENTE" not in fila["note"]


def test_saltar_no_escribe_nada(candidatos):
    ruta = candidatos(_candidato("a"))

    assert revisar(ruta, leer=_respuestas("s"), hoy=_HOY) == 0

    (fila,) = _filas(ruta)
    assert fila["label"] is None
    assert "dudoso" not in fila


def test_un_dudoso_sale_de_la_cola_hasta_que_se_pide(candidatos, golden):
    ruta = candidatos(_candidato("a"), _candidato("b"))

    revisar(ruta, leer=_respuestas("d", "s"), hoy=_HOY)
    dudoso, _ = _filas(ruta)
    assert (dudoso["dudoso"], dudoso["label"]) == (True, None)
    assert anexar(ruta, golden()) == 0, "dudoso no es negativo: no entra al golden"

    # Sesión normal: solo se pregunta por «b», el dudoso no vuelve.
    assert revisar(ruta, leer=_respuestas("1"), hoy=_HOY) == 1
    assert revisar(ruta, leer=_respuestas(), hoy=_HOY) == 0
    # Con --dudosos sí, y al etiquetarlo pierde la marca.
    assert revisar(ruta, leer=_respuestas("0"), revisitar_dudosos=True) == 1
    dudoso, _ = _filas(ruta)
    assert dudoso["label"] == 0
    assert "dudoso" not in dudoso


def test_ensena_el_anuncio_y_no_las_pistas(candidatos, capsys):
    """Órgano sí; `keyword_match` y la probabilidad del modelo no: el golden
    juzga a esas dos fuentes y verlas antes ancla la respuesta."""
    revisar(candidatos(_candidato("a")), leer=_respuestas("q"), hoy=_HOY)

    salida = capsys.readouterr().out
    assert "Diputació de Girona" in salida
    assert "Licitación a" in salida
    for pista in ("keyword_match", "ml_proba", "estrato"):
        assert pista not in salida


# ── Bootstrap del umbral en el informe ───────────────────────────────────────


class _ClfPorTitulo:
    """Probabilidad fija por ejemplo, leída del título: «Licitación pos-…»."""

    def predict(self, text, *, cpv=None, importe=None):
        proba = 0.9 if "pos" in text else 0.1
        return proba >= 0.5, proba


def _golden_separable(n: int) -> list[dict[str, Any]]:
    """``n`` positivos y ``n`` negativos que el modelo de arriba separa."""
    return [
        _fila(f"{clase}-{i}", label, split="tune")
        for i in range(n)
        for clase, label in (("pos", 1), ("neg", 0))
    ]


def test_un_modelo_que_separa_da_un_umbral_estable():
    informe = informe_umbral(_golden_separable(40), _ClfPorTitulo(), beta=1.5)
    assert informe is not None
    # Cualquier umbral en [0,30, 0,90] separa perfectamente; la rejilla
    # elige siempre el más bajo, así que no hay dispersión.
    assert informe["umbral"] == 0.30
    assert informe["sigma"] == 0.0
    assert informe["ancho_p5_p95"] == 0.0


def test_una_sola_clase_no_da_umbral():
    positivos = [f for f in _golden_separable(10) if f["label"] == 1]
    assert informe_umbral(positivos, _ClfPorTitulo(), beta=1.5) is None


@pytest.mark.parametrize(
    ("clf", "linea"),
    [
        (_ClfPorTitulo(), "umbral (bootstrap)  0.30"),
        (None, "sin modelo: no se mide"),
    ],
    ids=["con_modelo", "sin_modelo"],
)
def test_el_estado_mide_el_umbral_solo_si_hay_modelo(golden, capsys, clf, linea):
    estado(golden(*_golden_separable(20)), clf=clf)
    assert linea in capsys.readouterr().out


@pytest.mark.parametrize("resuelto", [Path("sap_classifier-abc123.pkl"), None])
def test_carga_el_artefacto_verificado_o_ninguno(monkeypatch, resuelto):
    """El que resuelve ``resolve_artifact`` (versión activa verificada por
    sha256): ``load()`` sin ruta caía al pkl local sin cotejar."""
    # ``cargar_modelo_local`` se traga cualquier excepción: se registra, no se lanza.
    load = MagicMock(return_value="clf")
    monkeypatch.setattr(SAPClassifier, "resolve_artifact", lambda: resuelto)
    monkeypatch.setattr(SAPClassifier, "load", load)

    assert cargar_modelo_local() == ("clf" if resuelto else None)
    assert [c.args for c in load.call_args_list] == ([(resuelto,)] if resuelto else [])
