"""Criterios, garantía, solvencia y lotes del anuncio de la PSCP (``scraper.pscp_anuncio``).

Los dos JSON son recortes de anuncios reales (2026-12-25), sin datos de
contacto: ``anunci_lots.json`` tiene dos lotes con volumen de negocios cifrado y
``anunci_contracte_unic.json`` es un contrato único con clasificación.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from db.upsert import CondicionesDeAviso
from scraper.pscp_anuncio import codigo_procedimiento, leer_anuncio

_FIXTURES = Path(__file__).parent / "fixtures" / "pscp"
_ID = "pscp:X"


def _publicacion(nombre: str) -> dict[str, Any]:
    detalle = json.loads((_FIXTURES / f"{nombre}.json").read_text(encoding="utf-8"))
    publicacion: dict[str, Any] = detalle["dades"]["publicacio"]
    return publicacion


def _leer(nombre: str) -> CondicionesDeAviso:
    return leer_anuncio(_ID, _publicacion(nombre))


def test_un_contrato_unico_guarda_todo_en_el_expediente() -> None:
    aviso = _leer("anunci_contracte_unic")
    condiciones = aviso.condiciones

    assert aviso.lotes == []
    assert aviso.procedimiento == "1"
    assert aviso.peso_precio_pct == 69.0
    raiz = [c for c in condiciones.criterios if c.padre_orden is None]
    assert [(c.descripcion, c.peso_pct, c.es_precio) for c in raiz] == [
        ("Preu", 69.0, True),
        ("Resta de criteris de valoració automàtica", 31.0, False),
    ]
    # Los subcriterios suman lo que pesa el suyo y no llevan porcentaje propio.
    hijos = [c for c in condiciones.criterios if c.padre_orden == raiz[1].orden]
    assert sum(c.peso or 0 for c in hijos) == 31.0
    assert {c.peso_pct for c in hijos} == {None}
    assert [(g.porcentaje, g.descripcion) for g in condiciones.garantias] == [
        (5.0, "Garantía definitiva")
    ]
    assert [(s.clase, s.tipo_codigo, s.umbral_importe) for s in condiciones.solvencia] == [
        ("economica", "5", None),  # «1,5 vegades el pressupost»: sin cifra
        ("tecnica", None, None),
        ("clasificacion", "V5-2", None),
    ]


def test_con_lotes_cada_condicion_va_a_su_lote() -> None:
    aviso = _leer("anunci_lots")

    assert [(lote.numero, lote.cpv, lote.importe) for lote in aviso.lotes] == [
        ("1", "72224000", 16025.28),
        ("2", "72224000", 25646.72),
    ]
    assert all(lote.importe_tipo == "sin_iva" for lote in aviso.lotes)
    condiciones = aviso.condiciones
    todas = [*condiciones.criterios, *condiciones.garantias, *condiciones.solvencia]
    assert {c.lote_numero for c in todas} == {"1", "2"}
    # El importe que el órgano escribe como una cifra suelta, en las dos solvencias.
    assert [
        (s.clase, s.lote_numero, s.umbral_importe, s.moneda) for s in condiciones.solvencia
    ] == [
        ("economica", "1", 19390.59, "EUR"),
        ("tecnica", "1", 19390.59, "EUR"),
        ("economica", "2", 31032.53, "EUR"),
        ("tecnica", "2", 31032.53, "EUR"),
    ]


@pytest.mark.parametrize(
    ("minimo", "umbral"),
    [
        ("132906.28", 132906.28),
        ("100.000", 100_000.0),
        ("45.000€", 45_000.0),
        ("45.000 EUR", 45_000.0),
        ("190.000 € IVA exclòs.", 190_000.0),
        ("900 €", 900.0),
        # Sin moneda y por debajo del mínimo no es dinero: veces, trabajos o un año.
        ("1,5", None),
        ("3.00", None),
        ("2025", None),
        ("0.00", None),
        ("Consultar PCAP", None),
    ],
)
def test_solo_un_importe_verosimil_es_umbral(minimo: str, umbral: float | None) -> None:
    publicacion = {
        "dadesPublicacioLot": [
            {
                "solvenciesEconomiques": [
                    {
                        "criteriSolvencia": {"id": 1008218, "text": "Volum anual de negocis"},
                        "valorMinimExigit": minimo,
                    }
                ]
            }
        ]
    }

    (requisito,) = leer_anuncio(_ID, publicacion).condiciones.solvencia

    assert requisito.umbral_importe == umbral
    # Lo que no se lee como importe se queda a la vista en la descripción.
    assert (minimo in (requisito.descripcion or "")) is (umbral is None or "IVA" in minimo)


def test_los_textos_llegan_sin_los_caracteres_que_xml_no_admite() -> None:
    criterio = {"ponderacio": 40, "criteri": {"text": "Memòria\x0btècnica\x1f"}}

    aviso = leer_anuncio(_ID, {"dadesPublicacioLot": [{"criterisAdjudicacio": [criterio]}]})

    (leido,) = aviso.condiciones.criterios
    assert leido.descripcion == "Memòria tècnica"


def test_un_anuncio_sin_datos_no_inventa_condiciones() -> None:
    aviso = leer_anuncio(_ID, {})

    assert (aviso.procedimiento, aviso.peso_precio_pct, aviso.lotes) == (None, None, [])
    condiciones = aviso.condiciones
    assert (condiciones.criterios, condiciones.garantias, condiciones.solvencia) == ([], [], [])


@pytest.mark.parametrize(
    ("texto", "codigo"),
    [
        ("Obert", "1"),
        ("Obert simplificat", "9"),
        ("  obert  ", "1"),
        ("Un procediment nou", "Un procediment nou"),
        ("", None),
        (None, None),
    ],
)
def test_codigo_procedimiento(texto: str | None, codigo: str | None) -> None:
    assert codigo_procedimiento(texto) == codigo
