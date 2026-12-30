"""El plano de datos corre el último commit cuyas migraciones casan con la BD.

Del 2026-11-26 al 12-01 la ingesta estuvo parada en el preflight de schema
porque ``scrape-daily.yml`` hacía checkout de una ``master`` con migraciones que
nadie había aplicado. ``scheduler.generacion_compatible`` elige el commit; el
preflight sigue decidiendo si se escribe.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from db import schema_revision
from scheduler import generacion_compatible as gen

# a <- b <- c, como una cadena lineal de Alembic.
_GRAFO = {"a": (), "b": ("a",), "c": ("b",)}
_RUTAS = {rev: f"versions/{rev}.py" for rev in _GRAFO}


def _git(raiz: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(raiz), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit(raiz: Path, fichero: str, mensaje: str) -> str:
    ruta = raiz / fichero
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(mensaje, encoding="utf-8")
    _git(raiz, "add", fichero)
    _git(raiz, "commit", "-q", "-m", mensaje)
    return _git(raiz, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def _historia(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, str]]:
    """Historia: migración a, código, migración b, código, migración c (HEAD)."""
    raiz = tmp_path_factory.mktemp("historia")
    _git(raiz, "init", "-q")
    return raiz, {
        "a": _commit(raiz, "versions/a.py", "a"),
        "codigo_1": _commit(raiz, "app.py", "1"),
        "b": _commit(raiz, "versions/b.py", "b"),
        "codigo_2": _commit(raiz, "app.py", "2"),
        "c": _commit(raiz, "versions/c.py", "c"),
    }


@pytest.fixture
def repo(tmp_path: Path, _historia: tuple[Path, dict[str, str]]) -> dict[str, str]:
    """Una copia de ``_historia`` en ``tmp_path``: crearla son 16 procesos de git."""
    raiz, commits = _historia
    shutil.copytree(raiz, tmp_path, dirs_exist_ok=True)
    return commits


def _elegir(raiz: Path, aplicadas: tuple[str, ...]) -> gen.Eleccion:
    return gen.elegir(raiz=raiz, aplicadas=lambda: aplicadas, grafo=lambda: (_GRAFO, _RUTAS))


@pytest.mark.parametrize(
    ("aplicadas", "pendientes"),
    [
        pytest.param(("c",), frozenset(), id="al_dia"),
        pytest.param(("a",), frozenset({"b", "c"}), id="por_detras"),
        pytest.param((), frozenset({"a", "b", "c"}), id="bd_vacia"),
        pytest.param(("x",), None, id="revision_desconocida"),
    ],
)
def test_revisiones_pendientes(
    aplicadas: tuple[str, ...], pendientes: frozenset[str] | None
) -> None:
    assert gen.revisiones_pendientes(aplicadas, _GRAFO) == pendientes


def test_revisiones_pendientes_sigue_las_dos_ramas_de_un_merge() -> None:
    grafo = {"a": (), "b1": ("a",), "b2": ("a",), "m": ("b1", "b2")}
    assert gen.revisiones_pendientes(("m",), grafo) == frozenset()
    assert gen.revisiones_pendientes(("b1",), grafo) == {"b2", "m"}


def test_bd_por_detras_corre_el_ultimo_commit_antes_de_la_primera_pendiente(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    eleccion = _elegir(tmp_path, ("a",))
    assert eleccion.cambia
    assert eleccion.sha == repo["codigo_1"]
    assert eleccion.pendientes == ("b", "c")


def test_lo_mergeado_sin_migracion_tras_la_ultima_aplicada_sigue_corriendo(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    assert _elegir(tmp_path, ("b",)).sha == repo["codigo_2"]


def test_bd_al_dia_se_queda_en_la_punta(tmp_path: Path, repo: dict[str, str]) -> None:
    eleccion = _elegir(tmp_path, ("c",))
    assert (eleccion.sha, eleccion.cambia) == (repo["c"], False)


def test_bd_con_revisiones_desconocidas_deja_decidir_al_preflight(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    eleccion = _elegir(tmp_path, ("z",))
    assert (eleccion.sha, eleccion.cambia) == (repo["c"], False)


def test_bd_ilegible_no_cambia_de_commit(tmp_path: Path, repo: dict[str, str]) -> None:
    def _rota() -> tuple[str, ...]:
        raise RuntimeError("DATABASE_URL vacía")

    eleccion = gen.elegir(raiz=tmp_path, aplicadas=_rota, grafo=lambda: (_GRAFO, _RUTAS))
    assert (eleccion.sha, eleccion.cambia) == (repo["c"], False)
    assert "DATABASE_URL vacía" in eleccion.motivo


def test_migracion_ausente_de_la_historia_no_cambia_de_commit(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    rutas = {**_RUTAS, "c": "versions/nunca_commiteada.py"}
    eleccion = gen.elegir(raiz=tmp_path, aplicadas=lambda: ("a",), grafo=lambda: (_GRAFO, rutas))
    assert (eleccion.sha, eleccion.cambia) == (repo["c"], False)


def test_el_grafo_del_repo_tiene_las_cabezas_que_exige_el_preflight() -> None:
    grafo, rutas = gen.grafo_del_repo()
    hijas = {padre for padres in grafo.values() for padre in padres}
    cabezas, conocidas = schema_revision.revisiones_repo()
    assert tuple(sorted(set(grafo) - hijas)) == cabezas
    assert tuple(sorted(grafo)) == conocidas
    assert all((gen.RAIZ / ruta).is_file() for ruta in rutas.values())


def test_main_anota_el_cambio_y_los_modulos_que_el_commit_no_tiene(
    tmp_path: Path,
    repo: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "wf.yml").write_text(
        "run: python -m app\nrun: python -m pip install x\n"
        "run: python -m scheduler.generacion_compatible\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(gen, "RAIZ", tmp_path)
    monkeypatch.setattr(
        gen,
        "elegir",
        lambda raiz: gen.Eleccion(repo["a"], True, "migraciones pendientes", ("b", "c")),
    )

    gen.main(["--workflow", "wf.yml"])

    err = capsys.readouterr().err
    assert "::warning title=Migración pendiente::La BD no tiene b, c" in err
    assert "migrate.yml" in err
    # `app.py` llegó después de `a`; `pip` no es del repo y el selector corre antes del cambio.
    assert "::warning title=Workflow más nuevo que el código::wf.yml llama a app," in err


def test_sin_modulos_ausentes_no_anota_el_workflow(tmp_path: Path, repo: dict[str, str]) -> None:
    (tmp_path / "wf.yml").write_text("run: python -m app\n", encoding="utf-8")

    assert gen.modulos_ausentes(tmp_path, repo["codigo_1"], "wf.yml") == []


def test_bd_sin_migraciones_no_salta_al_principio_del_repo(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    """Un DSN a una BD nueva no es una producción atrasada."""
    eleccion = _elegir(tmp_path, ())
    assert (eleccion.sha, eleccion.cambia) == (repo["c"], False)


def test_una_migracion_que_llega_por_un_merge_vuelve_al_commit_anterior_al_merge(
    tmp_path: Path, repo: dict[str, str]
) -> None:
    """Con `--first-parent` el commit que la trajo es el merge, no el de la rama."""
    _git(tmp_path, "checkout", "-q", "-b", "rama", repo["c"])
    _commit(tmp_path, "versions/d.py", "d")
    _git(tmp_path, "checkout", "-q", "-")
    antes_del_merge = _commit(tmp_path, "app.py", "3")
    _git(tmp_path, "merge", "-q", "--no-ff", "rama", "-m", "merge")
    grafo = {**_GRAFO, "d": ("c",)}
    rutas = {**_RUTAS, "d": "versions/d.py"}

    eleccion = gen.elegir(raiz=tmp_path, aplicadas=lambda: ("c",), grafo=lambda: (grafo, rutas))

    assert (eleccion.sha, eleccion.pendientes) == (antes_del_merge, ("d",))


def test_la_salida_por_stdout_es_solo_lo_que_lee_github_output(tmp_path: Path) -> None:
    """Una línea de más en stdout rompería `>> $GITHUB_OUTPUT`, y `continue-on-error` lo callaría."""
    salida = subprocess.run(
        [sys.executable, "-m", "scheduler.generacion_compatible"],
        cwd=gen.RAIZ,
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "ENV": "dev", "DATABASE_URL": ""},
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout

    lineas = salida.splitlines()
    assert [linea.split("=")[0] for linea in lineas] == ["sha", "cambia"]
    assert lineas[1] == "cambia=false"
