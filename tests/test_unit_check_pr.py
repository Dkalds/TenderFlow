"""``check_pr``: migraciones append-only, tamaño y revisión escrita."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import check_pr as gate

_V1 = "db/alembic/versions/v001_a.py"


def _git(root: Path, *args: str) -> None:
    identidad = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    subprocess.run(["git", *identidad, *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / _V1).parent.mkdir(parents=True)
    (tmp_path / _V1).write_text("revision = 'v001'\n", encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "rama")
    return tmp_path


def test_una_revision_nueva_pasa(repo: Path) -> None:
    (repo / "db/alembic/versions/v002_b.py").write_text("revision = 'v002'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "nueva")

    assert gate.main(["--base", "master"], repo) == 0


def test_se_juzgan_solo_las_migraciones_que_anade_el_pr(repo: Path) -> None:
    nueva = "db/alembic/versions/v002_b.py"
    (repo / nueva).write_text("revision = 'v002'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "nueva")

    assert gate.migraciones_nuevas(repo, "master") == [nueva]


def test_el_pr_avisa_de_la_migracion_que_parara_la_entrega() -> None:
    versiones = Path(gate._ROOT / gate._VERSIONES)
    # v230 (una FK en un bloque DO) dejó la entrega parada el 2026-12-30; v229 pasó sola.
    v229, v230 = (next(versiones.glob(f"{v}_*.py")) for v in ("v229", "v230"))
    rutas = [f"{gate._VERSIONES}{r.name}" for r in (v229, v230)]

    (a_mano,) = gate.migraciones_a_mano(gate._ROOT, rutas)
    assert "v230" in a_mano
    assert gate.migraciones_a_mano(gate._ROOT, []) == []
    # Lo que no se puede clasificar no pasa por aditivo.
    (sin_veredicto,) = gate.migraciones_a_mano(gate._ROOT, [f"{gate._VERSIONES}v99999_x.py"])
    assert "sin clasificar" in sin_veredicto


def test_el_pr_no_entra_con_una_migracion_sin_preparar(tmp_path: Path) -> None:
    versiones = Path(gate._ROOT / gate._VERSIONES)
    v229, v230 = (
        f"{gate._VERSIONES}{next(versiones.glob(f'{v}_*.py')).name}" for v in ("v229", "v230")
    )
    historial = tmp_path / "historial.json"
    historial.write_text("{}", encoding="utf-8")

    fallos = gate.migraciones_sin_preparar(gate._ROOT, [v229, v230], str(historial))
    assert fallos and all(f.startswith("v230") for f in fallos)
    # Sin historial, una aditiva pasa igual; lo que no se puede juzgar, no.
    assert gate.migraciones_sin_preparar(gate._ROOT, [v229], "") == []
    assert gate.migraciones_sin_preparar(gate._ROOT, [f"{gate._VERSIONES}v99999_x.py"], "")


def test_el_workflow_puede_clasificar(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin ``ENV`` la configuración exige la de producción y ninguna migración se clasifica."""
    doc = yaml.safe_load((gate._ROOT / ".github/workflows/pr-title.yml").read_text("utf-8"))
    (paso,) = (p for p in doc["jobs"]["reglas"]["steps"] if "check_pr.py" in p.get("run", ""))
    monkeypatch.delenv("ENV", raising=False)
    for nombre, valor in paso["env"].items():
        monkeypatch.setenv(nombre, valor)

    v229 = next(Path(gate._ROOT / gate._VERSIONES).glob("v229_*.py")).name
    assert gate.migraciones_a_mano(gate._ROOT, [f"{gate._VERSIONES}{v229}"]) == []


def test_un_evento_del_pr_no_cancela_el_check_de_otro() -> None:
    """Un check requerido cancelado bloquea el PR sin salir en rojo."""
    doc = yaml.safe_load((gate._ROOT / ".github/workflows/pr-title.yml").read_text("utf-8"))
    assert not [d for d in (doc, *doc["jobs"].values()) if "concurrency" in d]


def test_el_aviso_de_migracion_se_responde_en_la_descripcion() -> None:
    a_mano = "v230_x"
    (fallo,) = gate.fallos_de_la_descripcion("", 0, False, [a_mano])
    assert "v230" in fallo
    explicado = "Migración: la aplico con migrate.yml en cuanto se integre."
    assert gate.fallos_de_la_descripcion(explicado, 0, False, [a_mano]) == []
    assert gate.fallos_de_la_descripcion(f"<!-- {explicado} -->", 0, False, [a_mano])


@pytest.mark.parametrize("cambio", ["editar", "borrar", "renombrar"])
def test_una_revision_integrada_no_se_toca(
    repo: Path, cambio: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if cambio == "editar":
        (repo / _V1).write_text("revision = 'v001'  # retocada\n", encoding="utf-8")
    elif cambio == "borrar":
        (repo / _V1).unlink()
    else:
        (repo / _V1).rename(repo / "db/alembic/versions/v001_c.py")

    assert gate.main(["--base", "master"], repo) == 1
    assert _V1 in capsys.readouterr().out


def test_sin_base_solo_falla_en_el_pr(repo: Path) -> None:
    assert gate.main(["--base", "origin/no-existe"], repo) == 0
    assert gate.main(["--base", "origin/no-existe", "--pr"], repo) == 1


def test_solo_cuentan_las_lineas_de_codigo_de_produccion() -> None:
    numstat = (
        "10\t2\tservices/a.py\n5\t0\tweb/src/b.tsx\n900\t0\ttests/test_a.py\n"
        "900\t0\tweb/src/b.test.tsx\n900\t0\tdocs/a.md\n-\t-\tweb/public/x.py\n"
    )
    assert gate.codigo_tocado(numstat) == (15, True)


@pytest.mark.parametrize(
    ("numstat", "esperado"),
    [
        ("0\t40\tservices/a.py\n", (0, True)),  # borrar código también se revisa
        ("900\t1\trequirements.txt\n", (0, True)),
        ("3\t0\tDockerfile.api\n", (0, True)),
        ("3\t0\tdocs/a.md\n9\t0\ttests/test_a.py\n", (0, False)),
    ],
)
def test_que_obliga_a_revisar(numstat: str, esperado: tuple[int, bool]) -> None:
    assert gate.codigo_tocado(numstat) == esperado


_REVISION = "## Revisión\n\nSubagente `revisor`: dos hallazgos, los dos aplicados en el PR.\n"


@pytest.mark.parametrize(
    ("cuerpo", "codigo", "fallos"),
    [
        ("", 0, 0),  # solo documentación
        ("", 10, 1),
        (_REVISION, 10, 0),
        ("## Revisión\n\n<!-- quién, qué encontró y qué se hizo con cada hallazgo -->\n", 10, 1),
        (_REVISION, gate.TOPE + 1, 1),
        (_REVISION + "\nTamaño: renombrado mecánico de un paquete.\n", gate.TOPE + 1, 0),
        (_REVISION + "\n**Tamaño**: renombrado mecánico de un paquete.\n", gate.TOPE + 1, 0),
        (_REVISION + "\nTamaño:\n\nOtro párrafo que no es el motivo.\n", gate.TOPE + 1, 1),
        ("## Revisión\n\n### Hallazgos\n\n" + "Dos hallazgos, aplicados. " * 3, 10, 0),
    ],
)
def test_la_descripcion(cuerpo: str, codigo: int, fallos: int) -> None:
    assert len(gate.fallos_de_la_descripcion(cuerpo, codigo, codigo > 0)) == fallos


_BOT = "renovate[bot]"


@pytest.mark.parametrize(
    ("autor", "del_commit", "ficheros", "salida"),
    [
        (_BOT, _BOT, ["requirements.txt", "web/package-lock.json"], 0),
        (_BOT, _BOT, [".github/workflows/ci.yml", "docker/Dockerfile.web"], 0),
        (_BOT, _BOT, ["requirements.txt", "services/a.py"], 1),
        (_BOT, _BOT, ["scripts/requirements.txt"], 1),
        # Alguien empuja a la rama de Renovate: el PR sigue siendo del bot.
        (_BOT, "otra persona", [".github/workflows/ci.yml"], 1),
        ("Dkalds", _BOT, ["requirements.txt"], 1),
        ("", _BOT, ["requirements.txt"], 1),
    ],
)
def test_renovate_no_lleva_revision_si_solo_sube_versiones(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    autor: str,
    del_commit: str,
    ficheros: list[str],
    salida: int,
) -> None:
    for fichero in ficheros:
        (repo / fichero).parent.mkdir(parents=True, exist_ok=True)
        (repo / fichero).write_text("x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "sube", f"--author={del_commit} <a@example.com>")
    monkeypatch.setenv("PR_AUTHOR", autor)
    monkeypatch.setenv("PR_BODY", "")

    assert gate.main(["--base", "master", "--pr"], repo) == salida


def test_el_workflow_dice_quien_abrio_el_pr() -> None:
    doc = yaml.safe_load((gate._ROOT / ".github/workflows/pr-title.yml").read_text("utf-8"))
    (paso,) = (p for p in doc["jobs"]["reglas"]["steps"] if "check_pr.py" in p.get("run", ""))
    # `user.login` y no `github.actor`: este último es quien empujó el último commit.
    assert paso["env"]["PR_AUTHOR"] == "${{ github.event.pull_request.user.login }}"
