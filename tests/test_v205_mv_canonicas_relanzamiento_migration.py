"""v205: en la vista de canónicas, un expediente cerrado no tapa a su relanzamiento.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``, y que la vista elija el relanzamiento,
``tests/test_canonica_orden_pg.py``. Aquí, lo propio de la revisión: que el
downgrade restaura el cuerpo de ``v198`` y que entre los dos solo cambia el orden.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

_VERSIONES = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions"


def _cargar(nombre: str = "v205_mv_canonicas_relanzamiento") -> Any:
    spec = importlib.util.spec_from_file_location(nombre, _VERSIONES / f"{nombre}.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_encadena_con_v204() -> None:
    modulo = _cargar()
    assert modulo.revision == "v205_mv_canonicas_relanzamiento"
    assert modulo.down_revision == "v204_watchlist_rules_ambito"


def test_el_downgrade_restaura_el_cuerpo_de_v198() -> None:
    v198 = _cargar("v198_mv_canonicas_organo_slug")
    assert _cargar()._CUERPO_ANTERIOR == v198._CUERPO
    assert any(s.endswith(f" AS {v198._CUERPO}") for s in _emitido("downgrade"))


def test_solo_cambia_el_orden() -> None:
    """Las mismas filas y columnas: todo lo que va antes del ORDER BY es idéntico."""
    modulo = _cargar()
    nuevo, anterior = modulo._CUERPO, modulo._CUERPO_ANTERIOR
    assert nuevo.partition(" ORDER BY ")[0] == anterior.partition(" ORDER BY ")[0]
    assert nuevo.replace(f"{modulo._CERRADA_EN_PLACSP}, ", "") == anterior


def test_permuta_sin_dejar_la_superficie_sin_vista() -> None:
    emitido = _emitido("upgrade")
    crear = next(i for i, s in enumerate(emitido) if s.startswith("CREATE MATERIALIZED VIEW"))
    tirar = emitido.index("DROP MATERIALIZED VIEW IF EXISTS licitaciones_canonicas")
    assert crear < tirar
    assert any("idx_licitaciones_canonicas_organo" in s for s in emitido)
    assert emitido[-1] == "RESET statement_timeout"


def test_fuera_de_postgres_no_emite_nada() -> None:
    assert _emitido("upgrade", dialecto="sqlite") == []
    assert _emitido("downgrade", dialecto="sqlite") == []
