"""La medición de ``cac:TenderingTerms`` sobre el corpus del parser (v148).

Cuenta sobre **todas** las entradas, con el nivel de expediente y el de lote por separado.
Los casos 03, 16, 17 y 21 son expedientes reales del ATOM de PLACSP (ver
``tests/fixtures/placsp/README.md``); el 12 es sintético.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from lxml import etree

from scripts.medir_terminos_codice import informe_markdown, main, medir

_FIXTURES = Path(__file__).parent / "fixtures" / "placsp"
_SIN_FECHA = "03_sin_fecha_limite.xml"
_POR_EXPEDIENTE = "16_condiciones_expediente.xml"
_POR_LOTE = "17_condiciones_por_lote.xml"


def _entradas(*nombres: str) -> list[etree._Element]:
    return [etree.fromstring((_FIXTURES / nombre).read_bytes()) for nombre in nombres]


def _feed(*nombres: str) -> bytes:
    cuerpos = [(_FIXTURES / nombre).read_bytes().split(b"?>", 1)[1] for nombre in nombres]
    return b'<feed xmlns="http://www.w3.org/2005/Atom">' + b"".join(cuerpos) + b"</feed>"


def test_cuenta_bloques_por_nivel_sobre_todas_las_entradas() -> None:
    medicion = medir(
        _entradas(
            _SIN_FECHA,
            "12_procedimiento_tramitacion_criterios.xml",
            _POR_EXPEDIENTE,
            _POR_LOTE,
            "21_solvencia_umbral_real.xml",
        )
    )

    assert medicion.entradas == 5
    assert medicion.con_lotes == 1
    # El 03 (anuncio previo) trae `TenderingTerms` sin ninguno de los bloques.
    assert medicion.terms_expediente == 5
    assert medicion.terms_lote == 1
    bloques = medicion.por_bloque
    assert bloques["criterios"] == {"expediente": 3, "lote": 1, "cualquiera": 4}
    # Como en el feed: ninguna garantía ni solvencia a nivel de lote.
    assert bloques["garantias"] == {"expediente": 3, "lote": 0, "cualquiera": 3}
    assert bloques["solvencia_tecnica"] == {"expediente": 3, "lote": 0, "cualquiera": 3}
    assert bloques["solvencia_economica"]["cualquiera"] == 3
    assert bloques["clasificacion"]["cualquiera"] == 1
    # 5 del caso 12 (con subcriterios) + 4 del 16 + 9 del 17 (dos lotes) + 2 del 21.
    assert medicion.criterios_filas == 20
    assert medicion.porcentajes_garantia == [5.0, 5.0, 5.0, 5.0]
    assert medicion.garantias_con_importe == 0
    assert medicion.codigos_garantia == {"2": 3, "3": 1}
    # El 21 publica el volumen de negocios en `ThresholdQuantity`.
    assert medicion.solvencia_economica_con_umbral == 1
    por_estado = {e: c["entradas"] for e, c in medicion.por_estado.items()}
    assert por_estado == {"PRE": 1, "PUB": 2, "EV": 2}
    assert medicion.updated_min is not None and medicion.updated_max is not None


def test_el_informe_lleva_muestra_fecha_y_porcentajes() -> None:
    medicion = medir(_entradas(_POR_EXPEDIENTE, _SIN_FECHA))

    informe = informe_markdown(medicion, muestra="dos fixtures", fecha="2026-10-12")

    assert "Muestra: dos fixtures — 2 entradas" in informe
    assert "Medido el 2026-10-12" in informe
    assert "| criterios | 50.0 % | 0.0 % | — | 50.0 % |" in informe
    assert "| EV | 1 | 100.0 % |" in informe
    assert "`AmountRate` de garantía: min 5.0" in informe


def test_main_lee_ficheros_atom(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    feed = tmp_path / "pagina_01.atom"
    feed.write_bytes(_feed(_POR_EXPEDIENTE, _POR_LOTE))

    assert main([str(feed)]) == 0

    salida = capsys.readouterr().out
    assert "2 entradas" in salida
    assert "| criterios | 50.0 % | 50.0 % | 100.0 % | 100.0 % |" in salida


def test_main_lee_un_zip_mensual_y_desglosa_por_estado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """El desglose dice si una fase deja de publicar el bloque."""
    zip_mensual = tmp_path / "licitacionesPerfilesContratanteCompleto3_202609.zip"
    with zipfile.ZipFile(zip_mensual, "w") as zf:
        zf.writestr(
            "licitacionesPerfilesContratanteCompleto3.atom", _feed(_POR_EXPEDIENTE, _SIN_FECHA)
        )

    assert main([str(zip_mensual)]) == 0

    salida = capsys.readouterr().out
    assert "2 entradas" in salida
    assert "| PRE | 1 | 0.0 % |" in salida
    assert "| EV | 1 | 100.0 % |" in salida
