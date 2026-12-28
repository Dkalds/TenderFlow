"""El árbol de decisión de `resolver()`: DIR3, nombre, sospecha, alta (ADR-032).

Decide si dos grafías son el mismo organismo; equivocarse junta dos historiales
de contratación distintos. `test_maestro_organos.py` fija el SQL y la normalización.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

import db.repositories.organos as repo_mod
import services.organos as mod
from db.repositories.organos import COLUMNAS_ORGANO_CLAVE, OrganoClave

_ESQUEMA = Path(__file__).resolve().parents[1] / "docs" / "database-schema.md"
_LEON = "ayuntamiento de leon"


def _organo(organo_id: int, nombre_normalizado: str = "organo") -> OrganoClave:
    return {"organo_id": organo_id, "nombre_normalizado": nombre_normalizado}


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Un maestro vacío; ``crear`` da el 77."""
    doble = MagicMock()
    doble.get_by_dir3.return_value = None
    doble.get_by_nombre_normalizado.return_value = None
    doble.crear.return_value = 77
    doble.candidatos_por_palabras.return_value = []
    monkeypatch.setattr(mod, "repo", doble)
    monkeypatch.setattr(repo_mod, "candidatos_por_palabras", doble.candidatos_por_palabras)
    return doble


@pytest.mark.parametrize("nombre", [None, "", "   ", "..."])
def test_lo_que_no_da_para_un_nombre_no_resuelve(nombre: Any) -> None:
    assert mod.resolver(nombre) is None


@pytest.mark.parametrize(
    ("grafia", "alias"),
    [
        pytest.param("Ayuntamiento de León", False, id="misma-grafia"),
        # Así la próxima vez resuelve por nombre aunque la fuente omita el DIR3.
        pytest.param("Excmo. Ayuntamiento de León (Servicios)", True, id="grafia-nueva"),
    ],
)
def test_el_dir3_conocido_gana_al_nombre_y_registra_la_grafia_nueva(
    repo: MagicMock, grafia: str, alias: bool
) -> None:
    repo.get_by_dir3.return_value = _organo(5, _LEON)
    repo.get_by_nombre_normalizado.return_value = _organo(404)

    r = mod.resolver(grafia, dir3="L01240891")

    assert (r.organo_id, r.via) == (5, "dir3")
    registrados = [
        (*llamada.args, llamada.kwargs["fuente"]) for llamada in repo.anadir_alias.call_args_list
    ]
    assert registrados == ([(5, "dir3")] if alias else [])


@pytest.mark.parametrize("dir3", [None, "NO-EXISTE"])
def test_sin_dir3_conocido_resuelve_el_nombre_normalizado(
    repo: MagicMock, dir3: str | None
) -> None:
    repo.get_by_nombre_normalizado.return_value = _organo(8)
    r = mod.resolver("Excmo. Ayuntamiento de León", dir3=dir3)
    assert (r.organo_id, r.via) == (8, "nombre")


def test_un_parecido_alto_va_a_revision_y_no_crea_nada(repo: MagicMock) -> None:
    """Fusionar exige evidencia; separar, no."""
    repo.candidatos_por_palabras.return_value = [_organo(12, _LEON)]

    r = mod.resolver("Ayuntamiento de Leon")

    assert (r.organo_id, r.via, r.candidato_id) == (None, "revision", 12)
    assert r.score >= mod.UMBRAL_SOSPECHA
    repo.encolar_revision.assert_called_once()
    repo.crear.assert_not_called()


def test_un_parecido_bajo_no_va_a_revision_sino_a_alta(repo: MagicMock) -> None:
    """Dos ayuntamientos distintos no se fusionan por compartir la mitad."""
    repo.candidatos_por_palabras.return_value = [_organo(12, "ayuntamiento de alcala de guadaira")]
    assert mod.resolver("Ayuntamiento de Alcalá de Henares").via == "nuevo"
    repo.encolar_revision.assert_not_called()


def test_un_nombre_desconocido_crea_organo(repo: MagicMock) -> None:
    r = mod.resolver("  Consorcio de Aguas de Bilbao  ", ccaa="pais-vasco")
    assert (r.organo_id, r.via) == (77, "nuevo")
    creado = repo.crear.call_args.kwargs
    assert (creado["nombre_canonico"], creado["ccaa"]) == (
        "Consorcio de Aguas de Bilbao",
        "pais-vasco",
    )


def test_sin_permiso_de_alta_lo_dice_y_no_escribe(repo: MagicMock) -> None:
    r = mod.resolver("Consorcio de Aguas de Bilbao", crear_si_falta=False)
    assert (r.organo_id, r.via) == (None, "nuevo")
    repo.crear.assert_not_called()


def test_un_nombre_sin_palabras_largas_no_busca_candidatos(repo: MagicMock) -> None:
    """Comparar contra el maestro entero haría el backfill interminable."""
    assert mod._candidato_mas_parecido("casa mar sol") == (None, 0.0)
    repo.candidatos_por_palabras.assert_not_called()


def test_se_queda_con_el_mas_parecido_de_varios(repo: MagicMock) -> None:
    repo.candidatos_por_palabras.return_value = [
        _organo(1, "ayuntamiento de sevilla capital"),
        _organo(2, "ayuntamiento de sevilla"),
    ]
    assert mod._candidato_mas_parecido("ayuntamiento de sevilla")[0] == 2


def test_la_similitud_de_lo_vacio_es_cero() -> None:
    assert mod.similitud("", "ayuntamiento") == 0.0


# ── Las lecturas del maestro nombran columnas: un typo tiene que fallar sin BD ──


def test_las_columnas_existen_en_organos() -> None:
    # `db.models` no declara `organos`; el esquema documentado lo genera
    # `scripts/gen_schema_doc.py` desde una base en `head` y CI lo vigila.
    seccion = (
        _ESQUEMA.read_text(encoding="utf-8").split("### `organos`", 1)[1].split("\n### ", 1)[0]
    )
    columnas = set(re.findall(r"^\| `([a-z0-9_]+)` \|", seccion, flags=re.MULTILINE))
    assert "organo_id" in columnas  # si el parseo fallara, el subset pasaría vacío
    assert set(COLUMNAS_ORGANO_CLAVE) <= columnas


@pytest.mark.parametrize(
    ("lectura", "valor", "selects"),
    [("get_by_dir3", "L01240891", 1), ("get_by_nombre_normalizado", _LEON, 2)],
)
def test_las_lecturas_piden_solo_esas_columnas(
    monkeypatch: pytest.MonkeyPatch, lectura: str, valor: str, selects: int
) -> None:
    emitido: list[str] = []

    def _ejecutar(sql: str, _params: Any = None) -> SimpleNamespace:
        emitido.append(sql)
        return SimpleNamespace(
            description=[(columna,) for columna in COLUMNAS_ORGANO_CLAVE],
            fetchall=lambda: [(5, _LEON)],
        )

    conexion = SimpleNamespace(execute=_ejecutar)
    monkeypatch.setattr(repo_mod, "connect_read", lambda: contextlib.nullcontext(conexion))

    assert getattr(repo_mod, lectura)(valor) == _organo(5, _LEON)
    (sql,) = emitido
    assert "*" not in sql
    assert sql.count("SELECT o.organo_id, o.nombre_normalizado FROM organos o") == selects
