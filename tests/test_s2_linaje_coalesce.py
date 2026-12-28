"""El linaje de inclusión no se borra en una re-ingesta (S2.2).

Sin BD: se afirma sobre el SQL generado (``db.upsert._LIC_UPDATES``), que es
donde vive la decisión. El linaje no lo publica la fuente — lo decide el camino
de ingesta —, así que cualquier camino que construya la ``Licitacion`` con los
defaults ``None`` borraba con ``excluded.*`` lo que otro camino había escrito.
"""

from __future__ import annotations

import re
from dataclasses import fields

import pytest

from db.upsert import (
    _LIC_COALESCE_UPDATE_FIELDS,
    _LIC_INSERT_ONLY_FIELDS,
    _LIC_KEYS,
    _LIC_UPDATES,
    Licitacion,
)

#: ``{columna: expresión}`` del ``DO UPDATE SET``. Se corta por el inicio de la
#: siguiente asignación: ``COALESCE(a, b)`` lleva comas propias.
_ASIGNACIONES = dict(a.split("=", 1) for a in re.split(r",\s(?=\w+=)", _LIC_UPDATES))

_SIN_OPINION = (
    # El linaje: por qué está la fila y con qué versión se decidió.
    # ``analysis_universe`` es el denominador de las métricas.
    "inclusion_reason",
    "filter_version",
    "analysis_universe",
    "classifier_model_version",
    # Las cuatro de ML: un conector nunca las calcula, y los pasos que las poseen
    # escriben por UPDATE explícito. Sin COALESCE cada pasada del ATOM las pisaba
    # con NULL y ``tech_signal_merge`` barría la tabla entera para curarlo.
    "ml_proba",
    "ml_tecnologias",
    "ml_proba_max",
    "ml_tech_principal",
    # v138: solo el parser CODICE lee `NoticeTypeCode`.
    "tipos_anuncio",
    # Las originales.
    "fecha_limite",
    "procedimiento",
    "tramitacion",
    "peso_precio_pct",
)


@pytest.mark.parametrize("columna", _SIN_OPINION)
def test_un_none_de_la_ingesta_no_borra_lo_que_habia(columna: str) -> None:
    assert columna in {f.name for f in fields(Licitacion)}
    assert columna in _LIC_COALESCE_UPDATE_FIELDS
    assert _ASIGNACIONES[columna] == f"COALESCE(excluded.{columna}, licitaciones.{columna})"


@pytest.mark.parametrize("columna", ["estado", "titulo"])
def test_una_columna_normal_sigue_sobreescribiendose(columna: str) -> None:
    """COALESCE es la excepción, no la regla: el estado debe pisarse."""
    assert _ASIGNACIONES[columna] == f"excluded.{columna}"


def test_el_update_cubre_todas_las_columnas_menos_la_clave_y_las_de_solo_insert() -> None:
    assert set(_ASIGNACIONES) == set(_LIC_KEYS) - {"id_externo"} - set(_LIC_INSERT_ONLY_FIELDS)


def test_primera_extraccion_se_escribe_solo_en_el_insert() -> None:
    """``primera_extraccion`` (v100) es el primer avistamiento: entra en el
    INSERT y el ``DO UPDATE SET`` no la nombra, ni siquiera con COALESCE (una
    fila con NULL recibiría la fecha de hoy y se re-notificaría)."""
    assert frozenset({"primera_extraccion"}) == _LIC_INSERT_ONLY_FIELDS
    assert "primera_extraccion" in _LIC_KEYS
    assert "primera_extraccion" not in _LIC_UPDATES


def test_primera_extraccion_no_la_fija_el_parseo() -> None:
    """Sin valor explícito la pone el upsert al escribir, no el parseo."""
    lic = Licitacion(id_externo="X", titulo="t", fecha_extraccion="2026-09-01T08:00:00+00:00")
    assert lic.primera_extraccion is None
    explicita = Licitacion(id_externo="X", titulo="t", primera_extraccion="2025-01-01")
    assert explicita.primera_extraccion == "2025-01-01"
