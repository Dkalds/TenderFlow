"""`scripts/check_agent_docs.py` y los hooks de `.claude/hooks/`."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts import check_agent_docs
from tests.workflows_comun import leer, runs_de_github

HOOKS = Path(__file__).resolve().parents[1] / ".claude/hooks"
SKILL = "---\nname: demo\ndescription: Demo skill\n---\n\n# Demo\n"


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _install_locked_skill(root: Path) -> None:
    _write(root / ".claude/skills/demo/SKILL.md", SKILL)
    verified_hash = check_agent_docs.combined_hash(
        check_agent_docs.tree_hashes(root / ".claude/skills/demo")
    )
    _write(
        root / "skills-lock.json",
        json.dumps({"skills": {"demo": {"verifiedHash": verified_hash, "trust": "community"}}}),
    )


# ── check_agent_docs ────────────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(check_agent_docs, "ROOT", tmp_path)
    monkeypatch.setattr(check_agent_docs, "COMMANDS_DIR", tmp_path / ".claude/commands")
    monkeypatch.setattr(check_agent_docs, "CLAUDE_SKILLS", tmp_path / ".claude/skills")
    monkeypatch.setattr(check_agent_docs, "errors", [])
    monkeypatch.setattr(check_agent_docs, "warnings", [])
    return tmp_path


def _errores(check: Callable[[], None]) -> list[str]:
    check_agent_docs.errors.clear()
    check()
    return list(check_agent_docs.errors)


def test_skill_trees_accept_locked_package(repo: Path) -> None:
    _install_locked_skill(repo)

    assert _errores(check_agent_docs.check_skill_trees) == []


@pytest.mark.parametrize(
    ("fichero", "contenido", "error"),
    [
        ("demo/reference.md", "nuevo\n", "cambió de contenido sin actualizar"),
        ("demo/SKILL.md", SKILL + "v2\n", "cambió de contenido sin actualizar"),
        ("unlocked/SKILL.md", "---\nname: unlocked\n---\n", "unlocked no está declarado"),
    ],
)
def test_skill_trees_reject_drift(repo: Path, fichero: str, contenido: str, error: str) -> None:
    _install_locked_skill(repo)
    _write(repo / ".claude/skills" / fichero, contenido)

    assert any(error in e for e in _errores(check_agent_docs.check_skill_trees))


def test_skill_trees_reject_locked_skill_not_installed(repo: Path) -> None:
    _install_locked_skill(repo)
    (repo / ".claude/skills/demo/SKILL.md").unlink()

    assert _errores(check_agent_docs.check_skill_trees) == [
        "skills-lock.json: declara `demo` pero falta en .claude/skills/"
    ]


@pytest.mark.parametrize(
    ("clave", "valor", "error"),
    [
        ("verifiedHash", None, "no tiene `verifiedHash`"),
        ("trust", None, "no tiene `trust`"),
        ("trust", "totally-trustworthy", "`trust` inválido"),
    ],
)
def test_skill_trees_reject_bad_lock_entry(
    repo: Path, clave: str, valor: str | None, error: str
) -> None:
    _install_locked_skill(repo)
    lock = json.loads((repo / "skills-lock.json").read_text(encoding="utf-8"))
    del lock["skills"]["demo"][clave]
    if valor:
        lock["skills"]["demo"][clave] = valor
    _write(repo / "skills-lock.json", json.dumps(lock))

    assert any(error in e for e in _errores(check_agent_docs.check_skill_trees))


def test_tree_hashes_skip_git_ignored_files(tmp_path: Path) -> None:
    _write(tmp_path / "SKILL.md", "demo\n")
    _write(tmp_path / ".gitignore", "bin/\n")
    before = check_agent_docs.tree_hashes(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    _write(tmp_path / "bin/tool.exe", "binario descargado\n")

    assert set(check_agent_docs.tree_hashes(tmp_path)) == set(before)


def test_un_skill_que_claude_md_exige_no_puede_estar_oculto_al_modelo(repo: Path) -> None:
    _install_locked_skill(repo)
    _write(repo / "CLAUDE.md", "Cargá el skill `demo`.\n")
    settings = repo / ".claude/settings.json"

    _write(settings, json.dumps({"skillOverrides": {"demo": "name-only"}}))
    assert _errores(check_agent_docs.check_claude_skills) == []

    _write(settings, json.dumps({"skillOverrides": {"demo": "user-invocable-only"}}))
    [error] = _errores(check_agent_docs.check_claude_skills)
    assert "se lo oculta al modelo" in error


@pytest.mark.parametrize(
    ("override", "mensaje"),
    [
        ({"fantasma": "name-only"}, "`fantasma`, que no está instalado"),
        ({"demo": "user-invocable"}, "inválido: 'user-invocable'"),
    ],
    ids=["skill-no-instalado", "visibilidad-mal-escrita"],
)
def test_skill_overrides_invalidos(repo: Path, override: dict[str, str], mensaje: str) -> None:
    _install_locked_skill(repo)
    _write(repo / ".claude/settings.json", json.dumps({"skillOverrides": override}))

    [error] = _errores(check_agent_docs.check_skill_overrides)
    assert mensaje in error


def test_las_reglas_declaran_patrones_que_casan(repo: Path) -> None:
    _write(repo / "db/upsert.py", "")
    _write(repo / ".claude/rules/db.md", '---\npaths:\n  - "db/**"\n---\n\n# DB\n')
    assert _errores(check_agent_docs.check_rules) == []

    _write(repo / ".claude/rules/muerta.md", '---\npaths:\n  - "nada/**"\n---\n\n# X\n')
    _write(repo / ".claude/rules/siempre.md", "# Sin paths\n")
    muerta, siempre = _errores(check_agent_docs.check_rules)
    assert "`nada/**`" in muerta
    assert "no declara `paths:`" in siempre


def test_lo_que_se_carga_siempre_tiene_tope(repo: Path) -> None:
    mitad = "x" * (check_agent_docs.TOPE_SIEMPRE_CARGADO // 2)
    _write(repo / "AGENTS.md", mitad)
    _write(repo / "CLAUDE.md", mitad)
    assert _errores(check_agent_docs.check_always_loaded_size) == []

    _write(repo / "CLAUDE.md", mitad + "x")
    assert len(_errores(check_agent_docs.check_always_loaded_size)) == 1


@pytest.mark.parametrize(
    ("fichero", "arbol"),
    [
        (".agents/skills/demo/SKILL.md", ".agents"),
        (".codex/hooks/demo.py", ".codex"),
        (".opencode/opencode.json", ".opencode"),
        (".github/skills/demo/SKILL.md", ".github/skills"),
        (".github/copilot-instructions.md", ".github/copilot-instructions.md"),
    ],
)
def test_la_configuracion_de_otra_herramienta_se_rechaza(
    repo: Path, fichero: str, arbol: str
) -> None:
    _write(repo / fichero, "x\n")

    [error] = _errores(check_agent_docs.check_arboles_retirados)
    assert error.startswith(f"{arbol}: ")


def test_el_binario_que_queda_en_un_checkout_viejo_no_cuenta(repo: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    _write(repo / ".gitignore", ".agents/skills/demo/bin/\n")
    _write(repo / ".agents/skills/demo/bin/tool.exe", "binario descargado\n")

    assert _errores(check_agent_docs.check_arboles_retirados) == []


@pytest.mark.parametrize(
    ("fuente", "introducidos"),
    [
        pytest.param(
            "@pytest.mark.unit\ndef test_example():\n    pass",
            [("test_example", "unit")],
            id="decorator",
        ),
        pytest.param(
            "pytestmark = pytest.mark.unit\n\n\nclass TestExample:\n"
            "    pytestmark = [pytest.mark.slow, pytest.mark.integration]",
            [("TestExample", "integration"), ("<module>", "unit")],
            id="module-and-class",
        ),
        *(
            pytest.param(asignacion, [("<module>", "unit")], id=forma)
            for forma, asignacion in {
                "tuple": "pytestmark = (pytest.mark.unit,)",
                "annotated": "pytestmark: list[pytest.MarkDecorator] = [pytest.mark.unit]",
                "augmented": "pytestmark = []\npytestmark += [pytest.mark.unit]",
                "concatenated": "pytestmark = [pytest.mark.unit] + COMMON",
                "unpacked": "pytestmark = [*COMMON, pytest.mark.unit]",
                "called": "pytestmark = pytest.mark.unit()",
                "conditional": "if CONDITION:\n    pytestmark = pytest.mark.unit",
            }.items()
        ),
        # Una variable local no cuenta: pytest solo lee la del módulo y las clases.
        pytest.param(
            'pytestmark = [pytest.mark.usefixtures("tmp_db"), pytest.mark.slow]\n\n\n'
            "def test_example():\n    pytestmark = pytest.mark.unit",
            [],
            id="without-category",
        ),
    ],
)
def test_manual_category_markers(
    repo: Path, monkeypatch: pytest.MonkeyPatch, fuente: str, introducidos: list[tuple[str, str]]
) -> None:
    monkeypatch.setattr(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", frozenset())
    _write(repo / "tests/test_example.py", f"import pytest\n\n{fuente}\n")

    assert _errores(check_agent_docs.check_manual_test_markers) == [
        f"tests/test_example.py: {donde} introduce `pytest.mark.{marker}` manual; "
        "renombrá el test para usar auto-marking"
        for donde, marker in introducidos
    ]


def test_manual_markers_accept_frozen_exception(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(
        repo / "tests/test_integration_e2e.py",
        "import pytest\n\n@pytest.mark.integration\nclass TestLegacy:\n    pass\n",
    )
    allowlist = frozenset({("tests/test_integration_e2e.py", "integration", "TestLegacy")})
    monkeypatch.setattr(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", allowlist)

    assert _errores(check_agent_docs.check_manual_test_markers) == []


def test_wikilinks_reject_body_wikilink_with_its_line(repo: Path) -> None:
    _write(
        repo / "docs/adr/ADR-001.md",
        "# ADR-001\n\nVer [[ADR-002-otra|ADR-002]].\n\n![[diagrama]]\n",
    )

    enlace, imagen = _errores(check_agent_docs.check_wikilinks)
    assert enlace.startswith(
        "docs/adr/ADR-001.md:3: wikilink en el cuerpo: [[ADR-002-otra|ADR-002]]"
    )
    assert imagen.startswith("docs/adr/ADR-001.md:5: wikilink en el cuerpo")


def test_wikilinks_accept_frontmatter_code_and_python_lists(repo: Path) -> None:
    _write(
        repo / "docs/adr/ADR-001.md",
        '---\nrelated:\n  - "[[ADR-002-otra]]"\n---\n\n# ADR-001\n\n'
        "```md\n[[ejemplo]]\n```\n\n"
        "Inline: `[[ejemplo]]`.\n\n"
        "    assert r.filas == [[1]]\n"
        '    assert r.filas == [["a", "b"]]\n',
    )

    assert _errores(check_agent_docs.check_wikilinks) == []


def test_wikilinks_reject_nested_wikilink(repo: Path) -> None:
    _write(repo / "docs/nota.md", "[ADR-001]([[ADR-001]].md)\n")

    assert "docs/nota.md: wikilink anidado dentro de un link markdown: [[ADR-001]].md" in _errores(
        check_agent_docs.check_wikilinks
    )


def test_wikilinks_skip_gitignored_docs(repo: Path) -> None:
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _write(repo / ".gitignore", "docs/codegraph/\n")
    _write(repo / "docs/codegraph/modulo.md", "Importa [[otro_modulo]].\n")
    _write(repo / "docs/nota.md", "# Nota\n")

    assert _errores(check_agent_docs.check_wikilinks) == []
    assert check_agent_docs.docs_markdown() == [repo / "docs/nota.md"]


# ── Hooks de grafo (pretooluse_*) ───────────────────────────────────────────


def _ejecutar(hook: Path, payload: dict[str, object] | None = None) -> str:
    """El `additionalContext` que emite el hook, o «» si calla."""
    salida = StringIO()
    with patch("sys.stdin", StringIO(json.dumps(payload or {}))), redirect_stdout(salida):
        runpy.run_path(str(hook), run_name="__main__")
    if not salida.getvalue():
        return ""
    return str(json.loads(salida.getvalue())["hookSpecificOutput"]["additionalContext"])


def _copiar_hook(raiz: Path, nombre: str) -> Path:
    copia = raiz / ".claude/hooks" / nombre
    _write(copia, (HOOKS / nombre).read_text(encoding="utf-8"))
    return copia


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un checkout con grafo; el hook se lanza desde otro directorio."""
    _write(tmp_path / "graphify-out/graph.json", "{}")
    (tmp_path / "nested/cwd").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "nested/cwd")
    # Sin CLI, como en CI: un graphify instalado (o bloqueado) cambiaría el aviso.
    monkeypatch.setattr("shutil.which", lambda *_a, **_k: None)
    return tmp_path


def _buscar(raiz: Path, comando: str, **payload: object) -> str:
    hook = _copiar_hook(raiz, "pretooluse_bash_grep_hint.py")
    return _ejecutar(hook, {"tool_input": {"command": comando}, **payload})


def _otro_checkout(raiz: Path) -> Path:
    """Un segundo checkout, como el worktree desde el que trabaja la sesión."""
    otro = raiz / "worktrees/otro"
    _write(otro / ".git", "gitdir: en-otra-parte\n")
    return otro


def test_edit_hook_marks_repository_graph_from_foreign_cwd(checkout: Path) -> None:
    hook = _copiar_hook(checkout, "pretooluse_edit_stale.py")

    _ejecutar(hook, {"tool_input": {"file_path": "services/example.py"}})

    assert (checkout / "graphify-out/.graph_stale").is_file()
    assert not (checkout / "nested/cwd/graphify-out/.graph_stale").exists()


def test_edit_hook_marca_el_checkout_del_fichero_editado(checkout: Path) -> None:
    hook = _copiar_hook(checkout, "pretooluse_edit_stale.py")
    otro = _otro_checkout(checkout)
    (otro / "graphify-out").mkdir()

    _ejecutar(hook, {"tool_input": {"file_path": str(otro / "services/example.py")}})

    assert (otro / "graphify-out/.graph_stale").is_file()
    assert not (checkout / "graphify-out/.graph_stale").exists()


@pytest.mark.parametrize(
    "comando",
    ["rg TODO", "cd web && grep -rn foo src", "git grep -n foo", "FOO=1 find . -name x"],
)
def test_search_hook_avisa_ante_una_busqueda(checkout: Path, comando: str) -> None:
    assert "graphify query" in _buscar(checkout, comando)


@pytest.mark.parametrize(
    "comando", ["git ls-files | grep py", "ls -la && cat x | grep -c foo", "echo listo"]
)
def test_search_hook_calla_ante_un_filtro_de_tuberia(checkout: Path, comando: str) -> None:
    assert _buscar(checkout, comando) == ""


def test_search_hook_avisa_una_sola_vez_por_sesion(checkout: Path) -> None:
    sesion = f"test-{uuid.uuid4().hex}"
    try:
        assert "graphify query" in _buscar(checkout, "rg TODO", session_id=sesion)
        assert _buscar(checkout, "rg TODO", session_id=sesion) == ""
    finally:
        (Path(tempfile.gettempdir()) / f"tf-pista-busqueda-{sesion}").unlink(missing_ok=True)


def test_search_hook_sin_grafo_propone_el_mapa_del_checkout_de_la_sesion(checkout: Path) -> None:
    """Manda el `cwd` de la sesión (sin grafo), no el checkout del script (con grafo)."""
    otro = _otro_checkout(checkout)
    _write(otro / "scripts/code_map.py", "")

    contexto = _buscar(checkout, "rg TODO", cwd=str(otro / "scripts"))

    assert "scripts/code_map.py" in contexto
    assert "graphify query" not in contexto


# ── session_start_pg.py ─────────────────────────────────────────────────────


def _proceso(cmd: list[str], salida: str = "", codigo: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(cmd, codigo, stdout=salida, stderr="")


def _arrancar_postgres(
    raiz: Path, red: list[int | type[BaseException]], *, en_marcha: str = ""
) -> SimpleNamespace:
    """Lanza `session_start_pg.py` en una imagen con la 16.

    ``red`` es lo que responden, por orden, el alta de PGDG y el `apt-get`;
    ``en_marcha``, la mayor que ya estaba sirviendo. Devuelve el aviso, las órdenes
    sobre los clusters, los paquetes instalados y los plazos de red.
    """
    respuestas = iter(red)
    visto = SimpleNamespace(ordenes=[], paquetes=[], plazos_red=[])
    instaladas, sirviendo = ["16"], [en_marcha] if en_marcha else []

    def run(cmd: list[str], timeout: float = 0, **_: object) -> subprocess.CompletedProcess[str]:
        codigo, texto = 0, "1"
        if cmd[0] == "apt-get" or cmd[0].endswith("apt.postgresql.org.sh"):
            visto.plazos_red.append(timeout)
            respuesta = next(respuestas)
            if not isinstance(respuesta, int):
                raise respuesta(cmd, 300)
            codigo = respuesta
            if codigo == 0:
                visto.paquetes += cmd[3:]
            if "postgresql-17" in cmd and codigo == 0:
                instaladas.append("17")
        elif cmd[0] == "pg_isready":
            codigo = 0 if sirviendo else 2
        elif cmd[0] == "pg_lsclusters":
            texto = "\n".join(f"{m} main 5432 down postgres /d /l" for m in instaladas)
        elif cmd[0] in ("pg_conftool", "pg_ctlcluster"):
            visto.ordenes.append(" ".join(cmd))
            if cmd[-1] == "start":
                sirviendo.append(cmd[1])
        elif "server_version" in cmd[-1]:
            texto = f"{sirviendo[-1]}.9"
        return _proceso(cmd, texto, codigo)

    def existe(ruta: Path) -> bool:
        # `vector.control`: está si se instaló el pgvector de esa mayor.
        return f"postgresql-{ruta.parts[-3]}-pgvector" in visto.paquetes

    hook = _copiar_hook(raiz, "session_start_pg.py")
    with (
        patch("subprocess.run", run),
        patch("shutil.which", return_value="/usr/bin/x"),
        patch("pathlib.Path.exists", existe),
    ):
        visto.contexto = _ejecutar(hook)
    return visto


def test_la_sesion_remota_arranca_la_mayor_de_produccion_en_el_5432(tmp_path: Path) -> None:
    visto = _arrancar_postgres(tmp_path, [0, 0])

    assert visto.ordenes == [
        "pg_conftool 16 main set port 5433",
        "pg_conftool 17 main set port 5432",
        "pg_ctlcluster 17 main start",
    ]
    assert visto.contexto
    assert "Avisos" not in visto.contexto


def test_sin_red_sirve_la_instalada_y_lo_dice(tmp_path: Path) -> None:
    colgado = subprocess.TimeoutExpired
    visto = _arrancar_postgres(tmp_path, [0, colgado, colgado])

    assert visto.ordenes[-1] == "pg_ctlcluster 16 main start"
    assert "no se pudo instalar postgresql-17" in visto.contexto
    assert "no se pudo instalar postgresql-16-pgvector" in visto.contexto
    assert "el servidor es Postgres 16.9, no el 17" in visto.contexto
    assert "TEST_DATABASE_URL=" in (tmp_path / ".env").read_text(encoding="utf-8")
    # Claude Code cancela a los 600 s un hook sin `timeout` y descarta su
    # salida: el peor caso de red tiene que caber con margen para el resto.
    assert sum(visto.plazos_red) < 450


def test_sin_pgdg_la_16_recibe_su_pgvector_del_mirror_de_ubuntu(tmp_path: Path) -> None:
    assert _arrancar_postgres(tmp_path, [1, 0]).paquetes == ["postgresql-16-pgvector"]


def test_un_servidor_en_marcha_no_se_toca(tmp_path: Path) -> None:
    """El hook corre también al compactar, con una suite quizá a medias."""
    visto = _arrancar_postgres(tmp_path, [0], en_marcha="16")

    assert visto.ordenes == []
    assert visto.paquetes == ["postgresql-16-pgvector"]
    assert "no el 17 de CI y producción" in visto.contexto


# ── session_start_contexto.py ───────────────────────────────────────────────


class _Sesion:
    """Qué le falta al checkout y qué hay en curso, con git y gh simulados."""

    def __init__(self, base: Path) -> None:
        self.principal = base / "principal"
        self.worktree = self.principal / ".claude/worktrees/tarea"
        (self.principal / ".git").mkdir(parents=True)
        _write(self.worktree / ".git", "gitdir: ../../../.git/worktrees/tarea\n")
        _write(self.worktree / "web/package.json", "{}")
        self.prs: list[dict[str, object]] = []
        self.ramas = ""
        self.cli_graphify: str | None = None
        self.entorno: dict[str, str] = {}
        self.comandos: list[list[str]] = []
        self.codigo_fetch: int | None = 0  # None: el fetch se cuelga
        self.hay_remoto = True
        self.recortado = False
        self.hay_gh = True
        # Respuestas de `gh api` por sufijo de ruta (sin la query).
        self.api: dict[str, object] = {}
        # En un worktree enlazado git da la ruta absoluta del checkout principal,
        # exista o no el fichero. `None`: git falla.
        self.ruta_hook: str | None = str(self.principal / ".git/hooks/pre-commit")

    def _run(self, cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.comandos.append(cmd)
        if "fetch" in cmd:
            if self.codigo_fetch is None:
                raise subprocess.TimeoutExpired(cmd, 10)
            return _proceso(cmd, codigo=self.codigo_fetch)
        if cmd[:2] == ["git", "remote"] and not self.hay_remoto:
            return _proceso(cmd, codigo=2)
        if "--git-path" in cmd:
            return _proceso(cmd, self.ruta_hook or "", 128 if self.ruta_hook is None else 0)
        if "--git-common-dir" in cmd:
            return _proceso(cmd, str(self.principal / ".git"))
        if cmd[:2] == ["gh", "api"] and "/pulls?" in cmd[2]:
            return _proceso(cmd, json.dumps(self.prs))
        if cmd[:2] == ["gh", "api"]:
            ruta = cmd[2].split("?")[0]
            dato = next((v for k, v in self.api.items() if ruta.endswith(k)), None)
            if isinstance(dato, dict) and "workflow_runs" in dato:
                dato = runs_de_github(cmd[2], dato["workflow_runs"])
            return _proceso(cmd, "" if dato is None else json.dumps(dato))
        if "for-each-ref" in cmd:
            return _proceso(cmd, self.ramas)
        if "--is-shallow-repository" in cmd:
            return _proceso(cmd, "true" if self.recortado else "false")
        return _proceso(cmd, "mi-rama" if "--abbrev-ref" in cmd else "ok")

    def contexto(self) -> str:
        programas = {"gh": "/usr/bin/gh" if self.hay_gh else None, "graphify": self.cli_graphify}
        with (
            patch("subprocess.run", self._run),
            patch("shutil.which", programas.get),
            patch.dict(os.environ),
        ):
            # La suite corre con `ENV=dev` en el entorno; el hook lo vería y callaría.
            os.environ.pop("ENV", None)
            os.environ.pop("DATABASE_URL", None)  # CI la exporta en algunos jobs
            os.environ.update(self.entorno)
            return _ejecutar(
                HOOKS / "session_start_contexto.py", {"cwd": str(self.worktree / "web")}
            )


@pytest.fixture
def sesion(tmp_path: Path) -> _Sesion:
    return _Sesion(tmp_path)


def test_dice_lo_que_le_falta_al_worktree_y_no_al_checkout_del_script(sesion: _Sesion) -> None:
    _write(sesion.principal / ".venv/bin/python", "")

    contexto = sesion.contexto()

    assert "no tiene `.venv`" in contexto
    assert (sesion.principal / ".venv/bin/python").as_posix() in contexto
    assert "ENV=dev" in contexto
    assert "npm ci" in contexto


def _pasada(numero: int, conclusion: str, fecha: str = "x") -> dict[str, object]:
    return {
        "id": numero,
        "status": "completed",
        "conclusion": conclusion,
        "created_at": fecha,
        "html_url": f"u{numero}",
    }


def test_dice_el_plano_de_datos_en_rojo_con_su_causa(sesion: _Sesion) -> None:
    """Del 2026-11-26 al 12-01 la ingesta falló en cada pasada y solo lo decía el correo."""
    sesion.api = {
        "scrape-daily.yml/runs": {
            "workflow_runs": [
                # Los runs de un PR no cuentan para la racha; uno a mano, sí.
                *[_pasada(9, "success", "2026-11-28") | {"event": "pull_request"}] * 30,
                _pasada(3, "failure", "2026-11-27") | {"event": "workflow_dispatch"},
                _pasada(2, "failure", "2026-11-26"),
                _pasada(1, "success", "2026-11-25"),
            ]
        },
        "ml-scoring.yml/runs": {"workflow_runs": [_pasada(9, "success")]},
        "runs/3/jobs": {"jobs": [{"id": 30, "conclusion": "failure"}]},
        "check-runs/30/annotations": [
            {"annotation_level": "failure", "title": "", "message": "exit code 1"},
            {
                "annotation_level": "failure",
                "title": "Schema por detrás del código",
                "message": "schema_revision = behind (v191 < v195)",
            },
        ],
    }

    contexto = sesion.contexto()

    assert "Producción en rojo" in contexto
    assert "`scrape-daily.yml`: 2 pasada(s) seguidas en rojo desde 2026-11-26" in contexto
    assert "Schema por detrás del código: schema_revision = behind" in contexto
    assert "Última: u3" in contexto
    assert "ml-scoring" not in contexto


def test_el_hook_pide_los_eventos_con_los_que_corre_cada_workflow() -> None:
    hook = runpy.run_path(str(HOOKS / "session_start_contexto.py"))
    for workflow, eventos in hook["WORKFLOWS_DE_DATOS"].items():
        assert set(eventos) == set(leer(workflow)[True]), workflow


def test_lo_que_escribe_un_fork_no_entra_en_el_contexto(sesion: _Sesion) -> None:
    propio, ajeno = {"id": 1}, {"id": 2}
    sesion.prs = [
        {
            "number": numero,
            "title": titulo,
            "user": {"login": "x"},
            "author_association": autor,
            "head": {"ref": f"rama-{numero}", "repo": origen},
            "base": {"repo": propio},
        }
        for numero, titulo, origen, autor in [
            *((100 + i, "texto de fuera", ajeno, "NONE") for i in range(20)),
            (9, "fork borrado", None, "OWNER"),
            # Sin permiso de escritura es de fuera, sea de quien sea la rama.
            (8, "autor de fuera", propio, "CONTRIBUTOR"),
            (7, "feat: propio", propio, "OWNER"),
        ]
    ]
    pasada = _pasada(3, "failure") | {"event": "pull_request"}
    sesion.api = {
        "scrape-daily.yml/runs": {"workflow_runs": [pasada]},
        "runs/3/jobs": {"jobs": [{"id": 30, "conclusion": "failure"}]},
        "check-runs/30/annotations": [
            {"annotation_level": "failure", "title": "anotación de fuera", "message": "m"}
        ],
    }

    contexto = sesion.contexto()

    assert "#7 feat: propio (rama-7)" in contexto
    assert "22 de fuera, sin leer su título" in contexto
    for texto in ("de fuera (", "fork borrado", "rama-8", "rama-9", "anotación de fuera"):
        assert texto not in contexto
    assert "Producción en rojo" not in contexto


def test_una_racha_que_llena_la_pagina_se_dice_al_menos(sesion: _Sesion) -> None:
    pasadas = [_pasada(1, "failure"), _pasada(2, "cancelled")] * 15
    sesion.api = {"healthcheck.yml/runs": {"workflow_runs": pasadas}}

    assert "`healthcheck.yml`: al menos 15 pasada(s) seguidas" in sesion.contexto()


def test_lo_que_no_se_sabe_o_no_hace_falta_no_se_dice(sesion: _Sesion) -> None:
    contexto = sesion.contexto()

    # La API no respondió: nada que decir del plano de datos.
    assert "Producción en rojo" not in contexto
    # Sin `.venv` pero con las dependencias en el Python que lanza el hook
    # (sesión remota, y esta suite) no se pide instalarlas.
    assert "Python:" not in contexto
    # `origin/master` se trae antes de comparar ramas: iba 8 commits por detrás y
    # el aviso de revisión visual saltaba sin tocar `web/src/`.
    assert ["git", "fetch", "--quiet", "origin", "master"] in sesion.comandos
    assert "origin/master" not in contexto


def test_un_clon_recortado_se_completa(sesion: _Sesion) -> None:
    """Con 50 commits de historial, `git log -- fichero` decía que nadie lo había tocado."""
    sesion.recortado = True

    sesion.contexto()

    assert ["git", "fetch", "--quiet", "--unshallow", "origin", "master"] in sesion.comandos


def test_dice_las_issues_de_workflows_en_rojo(sesion: _Sesion) -> None:
    issue = {"title": "En rojo: Smoke", "created_at": "2026-12-20T01:00:00Z", "html_url": "u"}
    sesion.api = {"/issues": [issue]}

    assert "En rojo: Smoke (desde 2026-12-20): u" in sesion.contexto()
    pedidas = [c[2] for c in sesion.comandos if c[:2] == ["gh", "api"] and "/issues?" in c[2]]
    assert pedidas and all("labels=fallo-automatico" in p for p in pedidas)


def test_un_env_sin_la_variable_de_entorno_sigue_avisando(sesion: _Sesion) -> None:
    """`session_start_pg.py` deja un `.env` con solo la URL de tests: sigue en `prod`."""
    _write(sesion.worktree / ".env", "TEST_DATABASE_URL=postgresql://localhost/x\n")

    assert "ENV=dev" in sesion.contexto()


@pytest.mark.parametrize("codigo", [128, None])
def test_si_no_puede_traer_origin_master_lo_dice(sesion: _Sesion, codigo: int | None) -> None:
    sesion.codigo_fetch = codigo

    assert "No se pudo traer `origin/master`" in sesion.contexto()


def test_sin_remoto_origin_ni_trae_ni_avisa(sesion: _Sesion) -> None:
    sesion.hay_remoto = False

    assert "origin/master" not in sesion.contexto()
    assert not [cmd for cmd in sesion.comandos if "fetch" in cmd]


def test_una_database_url_heredada_del_entorno_se_avisa(sesion: _Sesion) -> None:
    """Gana sobre `.env`: la suite unitaria daba 97 fallos por ella (2026-11-12)."""
    _write(sesion.worktree / ".venv/bin/python", "")
    (sesion.worktree / "web/node_modules").mkdir()
    sesion.entorno = {"ENV": "prod", "DATABASE_URL": "postgresql://otra-maquina/x"}

    assert "env -i " in sesion.contexto()


def test_un_checkout_completo_no_anade_ruido(sesion: _Sesion) -> None:
    _write(sesion.worktree / ".venv/bin/python", "")
    _write(sesion.worktree / ".env", "ENV=dev\n")
    (sesion.worktree / "web/node_modules").mkdir()

    assert sesion.contexto() == ""


def test_sin_el_hook_de_git_de_precommit_lo_avisa(sesion: _Sesion) -> None:
    """Sesión del 2026-11-13: los commits no pasaban detect-secrets y falló el CI."""
    _write(sesion.worktree / ".pre-commit-config.yaml", "repos: []\n")

    assert "pre-commit install" in sesion.contexto()


@pytest.mark.parametrize(
    ("instalado", "ruta_de_git"),
    [
        # En un worktree el hook vive en el `.git` del checkout principal.
        ("principal/.git/hooks/pre-commit", "{principal}/.git/hooks/pre-commit"),
        # En un checkout normal git da la ruta relativa a la raíz, no al cwd del hook.
        ("principal/.claude/worktrees/tarea/ganchos/pre-commit", "ganchos/pre-commit"),
        # Si git no dice dónde van los hooks no se avisa en falso.
        (None, None),
    ],
    ids=["worktree", "ruta-relativa", "git-falla"],
)
def test_con_el_hook_de_precommit_o_sin_saberlo_no_avisa(
    sesion: _Sesion, tmp_path: Path, instalado: str | None, ruta_de_git: str | None
) -> None:
    _write(sesion.worktree / ".pre-commit-config.yaml", "repos: []\n")
    if instalado:
        _write(tmp_path / instalado, "#!/bin/sh\n")
    sesion.ruta_hook = ruta_de_git and ruta_de_git.format(principal=sesion.principal)

    assert "Pre-commit" not in sesion.contexto()


def test_sin_gh_remite_tambien_a_la_herramienta_mcp_de_github(sesion: _Sesion) -> None:
    sesion.hay_gh = False

    contexto = sesion.contexto()

    assert "PR abiertos: no se pudieron consultar" in contexto
    assert "herramienta MCP de GitHub" in contexto


def test_lista_los_pr_de_personas_y_las_ramas_recientes(sesion: _Sesion) -> None:
    sesion.prs = [
        {
            "number": 12,
            "title": "feat: cosa",
            "author_association": "OWNER",
            "head": {"ref": "feat/cosa", "repo": {"id": 1}},
            "base": {"repo": {"id": 1}},
            "user": {},
        },
        {
            "number": 13,
            "title": "chore(deps): bump x",
            "head": {"ref": "dependabot/pip/x"},
            "user": {"login": "dependabot[bot]"},
        },
    ]
    ahora = int(time.time())
    sesion.ramas = (
        f"feat/viva\t{ahora}\tfeat: en curso\n"
        f"mi-rama\t{ahora}\tfeat: la propia\n"
        f"feat/vieja\t{ahora - 30 * 24 * 3600}\tfeat: abandonada"
    )

    contexto = sesion.contexto()

    assert "#12 feat: cosa (feat/cosa)" in contexto
    assert "#13" not in contexto
    assert "feat/viva: feat: en curso" in contexto
    assert "feat/vieja" not in contexto
    assert "la propia" not in contexto


def test_siembra_el_grafo_del_checkout_principal_si_hay_cli(sesion: _Sesion) -> None:
    _write(sesion.principal / "graphify-out/graph.json", '{"nodes": []}')
    sesion.cli_graphify = "/usr/bin/graphify"

    assert "copiado del checkout principal" in sesion.contexto()
    copia = sesion.worktree / "graphify-out/graph.json"
    assert copia.read_text(encoding="utf-8") == '{"nodes": []}'


def test_sin_cli_no_copia_un_grafo_que_nadie_va_a_consultar(sesion: _Sesion) -> None:
    _write(sesion.principal / "graphify-out/graph.json", "{}")

    sesion.contexto()

    assert not (sesion.worktree / "graphify-out").exists()
