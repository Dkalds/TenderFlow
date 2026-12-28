"""PDF con las tildes cambiadas («ClÆusula»): la reparación pura.

Las palabras de los casos salen de producción (muestra del 2026-11-03): son la
tabla real, no una inventada. Lo que se fija es lo que haría daño: reparar un
documento sano, mover un offset, o no reparar uno afectado.
"""

from __future__ import annotations

from shared.letras_cambiadas import (
    MIN_HUELLAS,
    reparar_paginas,
    reparar_texto,
    tiene_letras_cambiadas,
)

_AFECTADA = "La ClÆusula 5 deberÆ cumplirse segœn los tØrminos; los aæos y el CAP˝TULO II."
_SANA = "La Cláusula 5 deberá cumplirse según los términos; los años y el CAPÍTULO II."


def test_la_tabla_real_se_repara_entera() -> None:
    assert reparar_texto(_AFECTADA) == _SANA


def test_la_sustitucion_no_cambia_el_largo() -> None:
    """Los offsets de ``documento_pages`` y de las citas siguen valiendo."""
    assert len(reparar_texto(_AFECTADA)) == len(_AFECTADA)


def test_un_documento_sano_no_se_toca() -> None:
    paginas = [_SANA, "Sin tildes en esta página."]
    assert reparar_paginas(paginas) is paginas


def test_una_huella_suelta_no_basta() -> None:
    """Un nombre extranjero aislado no convierte el documento en afectado."""
    suelta = "Contrato con aÆb Holding."
    assert not tiene_letras_cambiadas([suelta])
    assert reparar_paginas([suelta]) == [suelta]


def test_el_umbral_se_cuenta_en_todo_el_documento() -> None:
    """Cada página con una huella: juntas pasan el umbral y se reparan todas."""
    paginas = ["deberÆn"] * MIN_HUELLAS + ["Los aæos"]
    assert reparar_paginas(paginas) == ["deberán"] * MIN_HUELLAS + ["Los años"]
