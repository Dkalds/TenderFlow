"""Referencia pública de licitación: ida y vuelta, y fallo cerrado ante basura.

La URL de un expediente no puede cambiar entre despliegues (Google la tiene indexada), y
una referencia inventada tiene que dar 404 y nunca 500.
"""

from __future__ import annotations

import pytest

from shared.public_ref import codificar_ref, decodificar_ref


@pytest.mark.parametrize(
    "id_externo",
    [
        # Id real de PLACSP: el espacio y la barra impiden meterlo crudo en una URL.
        "PA-S 2026/000058",
        "2026-MULTILOTE-0001",
        "EXP/2024/123/A",
        "Contratación de servicios · Ñandú",
        "a" * 300,
    ],
)
def test_la_ref_es_segura_en_una_url_y_vuelve_al_id(id_externo: str) -> None:
    ref = codificar_ref(id_externo)
    assert not set(ref) & set("/+= ")
    assert ref.isascii()
    assert decodificar_ref(ref) == id_externo


def test_la_ref_de_un_expediente_no_cambia_entre_versiones() -> None:
    """Las URLs ya indexadas llevan este valor: otra codificación las deja en 404."""
    assert codificar_ref("PA-S 2026/000058") == "UEEtUyAyMDI2LzAwMDA1OA"


@pytest.mark.parametrize(
    "basura",
    [
        "",
        "!!!",
        "a",  # longitud imposible en base64
        "x" * 600,  # por encima del tope
        "../../etc/passwd",
        "%2F%2E%2E",
        "AAAA",  # decodifica a NUL: Postgres lo rechazaría
        "<script>",
        "PA-S 2026/000058",  # el id crudo: iría bien solo con los que no llevan barra
    ],
)
def test_entrada_invalida_devuelve_none_sin_lanzar(basura: str) -> None:
    assert decodificar_ref(basura) is None
