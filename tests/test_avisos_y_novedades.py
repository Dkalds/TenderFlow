"""Avisos con nombre: qué subtipo recibe cada cambio de un expediente (``services/avisos.py``).

Un cambio que no encaja en ningún subtipo no se descarta: sale como genérico.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from services.avisos import (
    CATALOGO_AVISOS,
    SUBTIPOS,
    aviso_documento_nuevo,
    clasificar_cambio,
    etiqueta_de,
)
from shared.numeric import formatear_euros


def _lic(**campos: Any) -> dict[str, Any]:
    return {"estado": "PUB", "fecha_limite": "2026-10-01", "importe": 100_000.0, **campos}


def test_todo_subtipo_tiene_etiqueta_y_uno_desconocido_degrada_al_generico() -> None:
    assert all(CATALOGO_AVISOS[subtipo].strip() for subtipo in SUBTIPOS)
    assert etiqueta_de("inventado") == CATALOGO_AVISOS["cambio"]


@pytest.mark.parametrize(
    ("antes", "despues", "subtipo"),
    [
        pytest.param({}, {}, "cambio", id="misma-fecha"),
        pytest.param({}, {"fecha_limite": "2026-09-20"}, "plazo_acortado", id="acortado"),
        pytest.param(
            {}, {"fecha_limite": "2026-10-01T23:59:00"}, "cambio", id="mismo-dia-con-hora"
        ),
        pytest.param({}, {"importe": 100_000.001}, "cambio", id="centimos-de-redondeo"),
        pytest.param({"importe": None}, {}, "cambio", id="importe-que-faltaba"),
        pytest.param({}, {"estado": "ANUL"}, "anulado", id="anulado"),
        pytest.param({}, {"estado": "ADJ"}, "adjudicado", id="adjudicado"),
        # Nunca se deduce de «adjudicado sin adjudicatario»: también es un hueco de ingesta.
        pytest.param({}, {"estado": "RES", "resultado": None}, "cambio", id="resuelta-a-secas"),
        pytest.param({}, {"estado": "RES", "resultado": "desierto"}, "desierto", id="desierto"),
        pytest.param({}, {"estado": "RES", "resultado": "renuncia"}, "anulado", id="renuncia"),
        # El motivo no cambia de un día a otro: sin estado nuevo, el aviso es del plazo.
        pytest.param(
            {"estado": "RES"},
            {"estado": "RES", "resultado": "desierto", "fecha_limite": "2026-10-12"},
            "plazo_ampliado",
            id="desierto-que-ya-se-sabia",
        ),
        pytest.param(
            {"estado": "ADJ"}, {"estado": "RES", "resultado": "desierto"}, "cambio", id="ya-cerrado"
        ),
        pytest.param(
            {"estado": "RES"}, {"estado": "PUB", "resultado": "desierto"}, "cambio", id="se-reabre"
        ),
        pytest.param(
            {"estado": "ANUL"},
            {"estado": "ANUL", "importe": 5.0},
            "importe_corregido",
            id="estado-terminal-que-no-cambia",
        ),
        # Un expediente anulado suele cambiar también de fecha y de importe.
        pytest.param(
            {},
            {"estado": "ANUL", "fecha_limite": "2026-11-01", "importe": 200_000.0},
            "anulado",
            id="lo-terminal-gana",
        ),
        pytest.param(
            {},
            {"fecha_limite": "2026-10-12", "importe": 200_000.0},
            "plazo_ampliado",
            id="el-plazo-gana-al-importe",
        ),
    ],
)
def test_subtipo_del_cambio(antes: dict[str, Any], despues: dict[str, Any], subtipo: str) -> None:
    assert clasificar_cambio(_lic(**antes), _lic(**despues)).subtipo == subtipo

    def test_cambio_de_hora_se_compara_por_instante_y_se_cuenta_en_madrid(self) -> None:
        antes = _lic(fecha_limite="2026-09-30T22:30:00Z")
        despues = _lic(fecha_limite="2026-10-01T00:15:00+02:00")
        aviso = clasificar_cambio(antes, despues)
        assert aviso.subtipo == "plazo_acortado"
        assert "01/10/2026 a las 00:15 (hora peninsular)" in aviso.titulo
        assert aviso.detalle and "01/10/2026 a las 00:30" in aviso.detalle
        assert clasificar_cambio(despues, antes).subtipo == "plazo_ampliado"
        equivalente = _lic(fecha_limite="2026-10-01T00:30:00+02:00")
        assert clasificar_cambio(antes, equivalente).subtipo == "cambio"


@pytest.mark.parametrize(
    ("despues", "subtipo", "en_titulo", "en_detalle"),
    [
        ({"fecha_limite": "2026-10-12"}, "plazo_ampliado", "12/10/2026", "01/10/2026"),
        ({"importe": 150_000.0}, "importe_corregido", "150.000", "100.000"),
    ],
)
def test_el_aviso_dice_el_valor_nuevo_y_el_viejo(
    despues: dict[str, Any], subtipo: str, en_titulo: str, en_detalle: str
) -> None:
    aviso = clasificar_cambio(_lic(), _lic(**despues))
    assert aviso.subtipo == subtipo
    assert en_titulo in aviso.titulo
    assert en_detalle in (aviso.detalle or "")


def test_euros_acepta_decimal_y_degrada_lo_ilegible() -> None:
    """``numeric`` llega como ``Decimal``; lo que no es un número no rompe el texto."""
    aviso = clasificar_cambio(_lic(importe=Decimal("1000000")), _lic(importe=Decimal("1500000")))
    assert aviso.titulo == "Importe corregido a 1.500.000 €"
    assert formatear_euros("abc") == "—"
    assert formatear_euros(None) == "—"


@pytest.mark.parametrize(
    ("campos", "detalle"),
    [
        (None, None),
        (["organo_contratacion"], "organo_contratacion"),
        (["titulo", "cpv"], "cpv, titulo"),
        ([f"c{i}" for i in range(9)], "c0, c1, c2, c3, c4"),
    ],
    ids=["sin-campos", "uno", "ordenados", "no-mas-de-cinco"],
)
def test_el_generico_dice_que_campos_cambiaron(
    campos: list[str] | None, detalle: str | None
) -> None:
    aviso = clasificar_cambio(_lic(), _lic(), campos)
    assert (aviso.subtipo, aviso.detalle) == ("cambio", detalle)


@pytest.mark.parametrize(
    ("tipo", "titulo"),
    [
        ("PCAP", "Documento nuevo: PCAP"),
        # `technical` es el valor de la columna; al correo llega su nombre.
        ("technical", "Documento nuevo: Pliego técnico (PPT)"),
        (None, "Documento nuevo en el expediente"),
    ],
)
def test_documento_nuevo_lleva_el_tipo_en_el_titular(tipo: str | None, titulo: str) -> None:
    aviso = aviso_documento_nuevo(tipo)
    assert (aviso.subtipo, aviso.titulo) == ("documento_nuevo", titulo)
