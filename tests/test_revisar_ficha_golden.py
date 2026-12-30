"""Revisión a teclado de los casos del golden de la ficha.

El teclado se sustituye por una lista de respuestas. Lo que se fija es lo que
queda en disco después de cada una: la revisión se hace a ratos, y un corte a
media sesión no puede costar lo ya etiquetado.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from scripts.revisar_ficha_golden import _numero_es, anadir, estado, revisar
from services.rag.ficha_golden import (
    CasoGolden,
    HechoGolden,
    escribir_golden,
    escribir_paginas,
    escribir_pendientes,
    leer_caso,
    leer_pendientes,
)

_CITA = "criterio precio tendrá una ponderación del 60 por ciento"
_PAGINA = {
    "documento_id": 7,
    "page_number": 1,
    "tipo": "legal",
    "filename": "pcap.pdf",
    "texto": f"El {_CITA}. La calidad técnica se valorará con hasta 40 puntos sobre el total.",
}


def _respuestas(*valores: str) -> Callable[[str], str]:
    """Un ``input()`` de mentira: al acabarse las respuestas, EOF (Ctrl-D)."""
    return MagicMock(side_effect=[*valores, EOFError])


def _hecho(descripcion: str, **campos: Any) -> dict[str, Any]:
    evidencia = [{"documento_id": 7, "page_number": 1, "quote": _CITA}]
    return {"description": descripcion, "confidence": 0.9, "evidence": evidencia, **campos}


def _criterio(peso: float, nombre: str = "Precio") -> dict[str, Any]:
    return _hecho("Criterio de adjudicación", name=nombre, weight_pct=peso, criterion_type="price")


def _solvencia(**campos: Any) -> dict[str, Any]:
    return _hecho("Tres trabajos similares en los últimos tres años", **campos)


def _crear(
    carpeta: Path, *, completo: bool = False, veredicto: str | None = None, **hechos: Any
) -> Path:
    escribir_golden(
        carpeta,
        CasoGolden.model_validate(
            {
                "licitacion_id": "EXP-1",
                "completo": completo,
                "capturado_el": "2026-10-11",
                "extraction_version": "tender-facts-v6",
                "model": "modelo-x",
                "status_origen": "extracted",
                "hechos": {
                    familia: [{"veredicto": veredicto, "hecho": h} for h in items]
                    for familia, items in hechos.items()
                },
            }
        ),
    )
    escribir_paginas(carpeta, [_PAGINA])
    return carpeta


@pytest.fixture()
def crear(tmp_path: Path) -> Callable[..., Path]:
    """Escribe un caso con esos hechos por familia y devuelve su carpeta."""
    return lambda **kwargs: _crear(tmp_path / "caso", **kwargs)


def _hechos(caso: Path, familia: str = "award_criteria") -> list[HechoGolden]:
    return leer_caso(caso).golden.hechos.get(familia, [])


def _veredictos(caso: Path, familia: str = "award_criteria") -> list[str | None]:
    return [h.veredicto for h in _hechos(caso, familia)]


def test_guarda_cada_veredicto_y_retoma_donde_iba(crear) -> None:
    caso = crear(award_criteria=[_criterio(60), _criterio(40, "Calidad"), _criterio(5)])

    assert revisar(caso, leer=_respuestas("c", "i", "q")) == 2
    assert _veredictos(caso) == ["correcto", "incorrecto", None]

    assert revisar(caso, leer=_respuestas("c")) == 1
    assert _veredictos(caso) == ["correcto", "incorrecto", "correcto"]


@pytest.mark.parametrize(
    ("respuestas", "veredictos"),
    [(("s", "c"), [None, "correcto"]), (("c",), ["correcto", None])],
    ids=["saltar", "eof_a_media_revision"],
)
def test_lo_que_no_se_contesta_queda_sin_veredicto(crear, respuestas, veredictos) -> None:
    caso = crear(award_criteria=[_criterio(60), _criterio(40, "Calidad")])

    assert revisar(caso, leer=_respuestas(*respuestas)) == 1

    assert _veredictos(caso) == veredictos
    assert sorted(p.name for p in caso.iterdir()) == ["golden.json", "paginas.jsonl"]


@pytest.mark.parametrize(
    ("respuestas", "guardados", "veredicto", "peso", "valor_extraido"),
    [
        (("v", "60", ""), 1, "corregido", 60, {"weight_pct": 40}),
        (("v", "abc", "60", ""), 1, "corregido", 60, {"weight_pct": 40}),
        (("v", "", "", "c"), 1, "correcto", 40, None),
        (("v", "60"), 0, None, 40, None),
    ],
    ids=["valor_bueno", "valor_invalido_se_repite", "sin_cambiar_nada", "eof_a_media_correccion"],
)
def test_corregir_guarda_el_valor_bueno_y_el_original(
    crear, respuestas, guardados, veredicto, peso, valor_extraido
) -> None:
    caso = crear(award_criteria=[_criterio(40)])

    assert revisar(caso, leer=_respuestas(*respuestas)) == guardados

    (hecho,) = _hechos(caso)
    assert (hecho.veredicto, hecho.valor_extraido) == (veredicto, valor_extraido)
    assert (hecho.hecho["weight_pct"], hecho.hecho["name"]) == (peso, "Precio")


def test_una_familia_sin_campos_clave_no_ofrece_corregir(crear) -> None:
    caso = crear(technical_solvency=[_solvencia()])

    assert revisar(caso, leer=_respuestas("v", "c")) == 1
    assert _veredictos(caso, "technical_solvency") == ["correcto"]


def test_los_pendientes_pasan_al_golden_y_el_fichero_desaparece(crear) -> None:
    caso = crear(award_criteria=[_criterio(60)], veredicto="correcto")
    escribir_pendientes(
        caso, [("award_criteria", _criterio(40, "Calidad")), ("technical_solvency", _solvencia())]
    )

    assert revisar(caso, leer=_respuestas("c", "i")) == 2

    assert _veredictos(caso) == ["correcto", "correcto"]
    assert _veredictos(caso, "technical_solvency") == ["incorrecto"]
    assert leer_pendientes(caso) == []
    assert not (caso / "pendientes.json").exists()


def test_un_pendiente_saltado_sigue_pendiente(crear) -> None:
    caso = crear()
    escribir_pendientes(caso, [("award_criteria", _criterio(40, "Calidad"))])

    assert revisar(caso, leer=_respuestas("s")) == 0

    assert len(leer_pendientes(caso)) == 1
    assert _veredictos(caso) == []


def test_anadir_rechaza_una_cita_que_no_esta_en_la_pagina(crear) -> None:
    caso = crear(completo=True)
    cita = "calidad técnica se valorará con hasta 40 puntos"
    inventada = "esta frase no aparece en ninguna página del pliego"
    respuestas = _respuestas(
        "award_criteria", "7", "1", inventada, cita, "40", "Calidad técnica", "", ""
    )

    assert anadir(caso, leer=respuestas) == 1

    (hecho,) = _hechos(caso)
    assert hecho.veredicto == "añadido"
    assert (hecho.hecho["weight_pct"], hecho.hecho["name"]) == (40, "Calidad técnica")
    assert hecho.hecho["confidence"] == 1.0
    assert hecho.hecho["evidence"][0]["page_number"] == 1
    assert hecho.hecho["description"] == cita


def test_anadir_se_niega_en_un_caso_parcial(crear, capsys: pytest.CaptureFixture[str]) -> None:
    caso = crear(completo=False)

    assert anadir(caso, leer=_respuestas("award_criteria")) == 0

    assert leer_caso(caso).golden.hechos == {}
    assert "completo" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("casos", "completos", "veredicto", "cumple"),
    [
        (10, 3, "correcto", True),
        (9, 3, "correcto", False),
        (10, 2, "correcto", False),
        (10, 3, None, False),
    ],
    ids=["cumple", "nueve_casos", "dos_completos", "sin_revisar"],
)
def test_estado_exige_diez_casos_tres_completos_y_todo_revisado(
    tmp_path: Path, casos: int, completos: int, veredicto: str | None, cumple: bool
) -> None:
    for n in range(casos):
        _crear(
            tmp_path / f"caso-{n:02d}",
            completo=n < completos,
            veredicto=veredicto,
            award_criteria=[_criterio(60)],
        )

    assert estado(tmp_path) is cumple


@pytest.mark.parametrize(
    ("escrito", "esperado"),
    [
        ("150.000", "150000"),
        ("1.250.000,50", "1250000.50"),
        ("1,250,000.75", "1250000.75"),
        ("60,5", "60.5"),
        ("12.5", "12.5"),
        ("150 000 €", "150000"),
        ("40%", "40"),
        ("abc", "abc"),
    ],
)
def test_numero_es_entiende_como_se_escribe_un_importe_en_un_pliego(
    escrito: str, esperado: str
) -> None:
    assert _numero_es(escrito) == esperado


def test_un_importe_con_punto_de_miles_no_se_guarda_como_decimal(
    crear, capsys: pytest.CaptureFixture[str]
) -> None:
    # «150.000» es ciento cincuenta mil. Leído como decimal dejaría en el
    # golden un «correcto» de 150 €, y la extracción buena saldría como error.
    caso = crear(economic_solvency=[_solvencia(amount_eur=100000.0)])

    assert revisar(caso, leer=_respuestas("v", "150.000")) == 1

    (hecho,) = _hechos(caso, "economic_solvency")
    assert hecho.hecho["amount_eur"] == 150000.0
    assert hecho.valor_extraido == {"amount_eur": 100000.0}
    # Y se enseña lo que se ha entendido, para que un malentendido se vea.
    assert "150000" in capsys.readouterr().out


def test_anadir_entiende_los_importes_y_el_guion_deja_un_campo_sin_valor(crear) -> None:
    caso = crear(completo=True)

    assert anadir(caso, leer=_respuestas("lots", "7", "1", _CITA, "-", "1.250.000,50", "", "")) == 1

    (hecho,) = _hechos(caso, "lots")
    assert hecho.hecho["lot_number"] is None
    assert hecho.hecho["amount_eur"] == 1250000.5
