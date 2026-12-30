"""Los tres cambios de lectura salen de ``feature_flags``, y la variable los fuerza."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

from config import settings
from db import lecturas
from db.feature_flags import set_flag


@pytest.fixture(autouse=True)
def _sin_restos() -> Iterator[None]:
    lecturas._vigentes.clear()
    yield
    lecturas._vigentes.clear()


def test_sin_fila_se_lee_como_siempre(tmp_db: tuple[ModuleType, Path]) -> None:
    lecturas.refrescar()
    assert not any(lecturas.activa(ajuste) for ajuste in lecturas.AJUSTES)


def test_la_flag_enciende_solo_la_suya_y_a_partir_del_refresco(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    from db.sql_fragments import columna_nucleo, param_instante_sql

    set_flag("nucleo_tipado_lectura")
    assert columna_nucleo("importe") == "importe"
    lecturas.refrescar()
    assert columna_nucleo("importe") == "importe_num"
    assert param_instante_sql() == "%s"

    set_flag("nucleo_tipado_lectura", enabled=False)
    lecturas.refrescar()
    assert columna_nucleo("importe") == "importe"


def test_la_variable_de_entorno_manda_sobre_la_flag(
    tmp_db: tuple[ModuleType, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from db.repositories.follows import lectura_desde_follows

    set_flag("follows_lectura")
    lecturas.refrescar()
    assert lectura_desde_follows()
    monkeypatch.setattr(settings, "FOLLOWS_LECTURA", False)
    assert not lectura_desde_follows()

    set_flag("follows_lectura", enabled=False)
    lecturas.refrescar()
    monkeypatch.setattr(settings, "FOLLOWS_LECTURA", True)
    assert lectura_desde_follows()


def test_si_la_base_no_responde_sigue_lo_ultimo_leido(tmp_db: tuple[ModuleType, Path]) -> None:
    set_flag("follows_lectura")
    lecturas.refrescar()
    with patch("db.feature_flags.is_enabled", side_effect=OSError("sin base")):
        lecturas.refrescar()
    assert lecturas.activa("FOLLOWS_LECTURA")
