"""v195: en la vista de canónicas, un anuncio previo no tapa a su licitación.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``, que apunta a esta revisión. Aquí, lo
propio de la revisión: que encadena detrás de ``v194``, que el downgrade
restaura exactamente el cuerpo de ``v168`` y que entre los dos solo cambia el
primer criterio de orden.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

_VERSIONES = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions"

#: El primer criterio de ``v168``, congelado: el fragmento vivo puede seguir cambiando.
_RANGO_DE_FUENTE_V168 = (
    "CASE WHEN l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_' THEN 0 "
    "WHEN l.fuente = 'ted' THEN 2 ELSE 1 END"
)
_ANUNCIO_PREVIO = (
    "CASE WHEN l.estado IN ('PRE', 'CPM') OR l.fuente = 'placsp_consultas' THEN 1 ELSE 0 END"
)


def _cargar(nombre: str = "v195_mv_canonicas_anuncio_previo_al_final") -> Any:
    spec = importlib.util.spec_from_file_location(nombre, _VERSIONES / f"{nombre}.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _sql_emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_encadena_con_v194() -> None:
    modulo = _cargar()
    assert modulo.revision == "v195_mv_canonicas_anuncio_previo_al_final"
    assert modulo.down_revision == "v194_documentos_origen_retirado"


def test_el_downgrade_restaura_el_cuerpo_de_v168() -> None:
    assert _cargar()._CUERPO_ANTERIOR == _cargar("v168_mv_canonicas_universo_producto")._CUERPO


def test_solo_se_antepone_el_criterio_del_anuncio_previo() -> None:
    modulo = _cargar()
    assert modulo._CUERPO_ANTERIOR.count(_RANGO_DE_FUENTE_V168) == 1
    nuevo = f"{_ANUNCIO_PREVIO}, {_RANGO_DE_FUENTE_V168}"
    assert modulo._CUERPO_ANTERIOR.replace(_RANGO_DE_FUENTE_V168, nuevo) == modulo._CUERPO


def test_permuta_sin_dejar_la_superficie_sin_vista() -> None:
    """La vista nueva se construye entera antes de tirar la vieja."""
    emitido = _sql_emitido("upgrade")
    crear = next(i for i, s in enumerate(emitido) if s.startswith("CREATE MATERIALIZED VIEW"))
    tirar = emitido.index("DROP MATERIALIZED VIEW IF EXISTS licitaciones_canonicas")
    assert "licitaciones_canonicas_v195 AS" in emitido[crear]
    assert crear < tirar
    assert any("uq_licitaciones_canonicas_id_externo" in s for s in emitido)


def test_fuera_de_postgres_no_emite_nada() -> None:
    assert _sql_emitido("upgrade", dialecto="sqlite") == []
    assert _sql_emitido("downgrade", dialecto="sqlite") == []
