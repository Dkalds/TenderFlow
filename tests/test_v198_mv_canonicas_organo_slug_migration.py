"""v198: la vista de canónicas lleva el órgano y su slug.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``. Aquí, lo propio de la revisión: que el
downgrade restaura el cuerpo de ``v196``, que entre los dos solo cambian las
columnas y que la página de un órgano recorre el índice nuevo.
"""

from __future__ import annotations

import importlib.util
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.database import connect
from db.repositories.publico import PublicoRepository

_VERSIONES = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions"


def _cargar(nombre: str = "v198_mv_canonicas_organo_slug") -> Any:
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


def test_encadena_con_v197() -> None:
    modulo = _cargar()
    assert modulo.revision == "v198_mv_canonicas_organo_slug"
    assert modulo.down_revision == "v197_domain_event_dispatches_lease"


def test_el_downgrade_restaura_el_cuerpo_de_v196() -> None:
    v196 = _cargar("v196_mv_canonicas_anuncio_previo_al_final")
    assert _cargar()._CUERPO_ANTERIOR == v196._CUERPO
    emitido = _emitido("downgrade")
    assert any(s.endswith(f" AS {v196._CUERPO}") for s in emitido)
    # La vista de `v196` no tiene la columna que ese índice indexa.
    assert not any("organo_slug" in s for s in emitido)


def test_solo_cambian_las_columnas() -> None:
    """Las mismas filas canónicas: todo lo que va detrás del FROM es idéntico."""
    modulo = _cargar()
    nuevo, anterior = modulo._CUERPO, modulo._CUERPO_ANTERIOR
    desde = " FROM licitaciones l WHERE "
    assert nuevo.partition(desde)[2] == anterior.partition(desde)[2] != ""
    assert nuevo.partition(desde)[0].startswith(anterior.partition(desde)[0])


def test_permuta_sin_dejar_la_superficie_sin_vista() -> None:
    emitido = _emitido("upgrade")
    crear = next(i for i, s in enumerate(emitido) if s.startswith("CREATE MATERIALIZED VIEW"))
    tirar = emitido.index("DROP MATERIALIZED VIEW IF EXISTS licitaciones_canonicas")
    assert crear < tirar
    assert any("uq_licitaciones_canonicas_id_externo" in s for s in emitido)
    assert emitido[-1] == "RESET statement_timeout"


def test_fuera_de_postgres_no_emite_nada() -> None:
    assert _emitido("upgrade", dialecto="sqlite") == []
    assert _emitido("downgrade", dialecto="sqlite") == []


@pytest.mark.usefixtures("tmp_db")
def test_la_pagina_de_un_organo_recorre_su_indice_ya_ordenada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin ``Sort``: el índice da el orden, y ``LIMIT`` corta en la primera página.

    Se explica la consulta que emite ``listar``, no una copia. Con la base vacía
    el planificador elegiría otra cosa; apagar las alternativas deja solo ver si
    el filtro y el orden casan con el índice.
    """
    with connect() as c:
        espia = MagicMock(wraps=c)
        monkeypatch.setattr("db.repositories.publico.connect_read", lambda: nullcontext(espia))
        PublicoRepository().listar(organo_slug="ayuntamiento-de-x", limite=25)
        sql, params = espia.execute.call_args.args
        for camino in ("seqscan", "bitmapscan", "hashjoin", "mergejoin"):
            c.execute(f"SET LOCAL enable_{camino} = off")
        plan = "\n".join(str(f[0]) for f in c.execute("EXPLAIN " + sql, params).fetchall())
    assert "idx_licitaciones_canonicas_organo" in plan
    assert "Sort" not in plan
