"""v208: en la vista de canónicas, un expediente cerrado de PSCP no tapa a su relanzamiento.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``, y que la vista elija el relanzamiento,
``tests/test_canonica_orden_pg.py``. Aquí, lo propio de la revisión: que el
downgrade restaura el cuerpo de ``v205`` y que entre los dos solo cambia el
tercer criterio.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

from db.sql_fragments import clave_canonica_sql

_VERSIONES = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions"


def _cargar(nombre: str = "v208_mv_canonicas_relanzamiento_pscp") -> Any:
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


def test_encadena_con_v207() -> None:
    modulo = _cargar()
    assert modulo.revision == "v208_mv_canonicas_relanzamiento_pscp"
    assert modulo.down_revision == "v207_adj_nif_normalizado_indice"


def test_el_downgrade_restaura_el_cuerpo_de_v205() -> None:
    v205 = _cargar("v205_mv_canonicas_relanzamiento")
    assert _cargar()._CUERPO_ANTERIOR == v205._CUERPO
    assert any(s.endswith(f" AS {v205._CUERPO}") for s in _emitido("downgrade"))


def test_solo_cambia_el_tercer_criterio() -> None:
    """Las mismas filas y columnas: todo lo que va antes del ORDER BY es idéntico."""
    modulo = _cargar()
    nuevo, anterior = modulo._CUERPO, modulo._CUERPO_ANTERIOR
    assert nuevo.partition(" ORDER BY ")[0] == anterior.partition(" ORDER BY ")[0]
    assert nuevo.replace(modulo._CERRADA_RELANZADA, modulo._CERRADA_EN_PLACSP) == anterior


def test_la_gemela_se_busca_por_la_expresion_del_indice() -> None:
    """Sin la expresión exacta de ``idx_lic_clave_canonica_v101``, el EXISTS recorre la tabla."""
    assert _cargar()._huella("licitaciones") == clave_canonica_sql("licitaciones")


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
