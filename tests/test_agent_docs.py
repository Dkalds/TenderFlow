"""Tests for deterministic agent-customization validation."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import tempfile
import time
import unittest
import uuid
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import check_agent_docs


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _install_locked_skill(root: Path) -> None:
    content = "---\nname: demo\ndescription: Demo skill\n---\n\n# Demo\n"
    _write(root / ".claude/skills/demo/SKILL.md", content)
    verified_hash = check_agent_docs.combined_hash(
        check_agent_docs.tree_hashes(root / ".claude/skills/demo")
    )
    _write(
        root / "skills-lock.json",
        json.dumps({"skills": {"demo": {"verifiedHash": verified_hash, "trust": "community"}}}),
    )


class AgentDocsCheckerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.patchers = [
            patch.object(check_agent_docs, "ROOT", self.root),
            patch.object(check_agent_docs, "COMMANDS_DIR", self.root / ".claude/commands"),
            patch.object(check_agent_docs, "CLAUDE_SKILLS", self.root / ".claude/skills"),
        ]
        for patcher in self.patchers:
            patcher.start()
        check_agent_docs.errors.clear()
        check_agent_docs.warnings.clear()

    def tearDown(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()
        check_agent_docs.errors.clear()
        check_agent_docs.warnings.clear()
        self.temp_dir.cleanup()

    def test_skill_trees_accept_locked_package(self) -> None:
        _install_locked_skill(self.root)

        check_agent_docs.check_skill_trees()

        self.assertEqual(check_agent_docs.errors, [])

    def test_skill_trees_reject_auxiliary_file_drift(self) -> None:
        _install_locked_skill(self.root)
        _write(self.root / ".claude/skills/demo/reference.md", "nuevo\n")

        check_agent_docs.check_skill_trees()

        self.assertTrue(
            any("cambió de contenido sin actualizar" in error for error in check_agent_docs.errors)
        )

    def test_skill_trees_reject_locked_skill_not_installed(self) -> None:
        _install_locked_skill(self.root)
        (self.root / ".claude/skills/demo/SKILL.md").unlink()

        check_agent_docs.check_skill_trees()

        self.assertEqual(
            check_agent_docs.errors,
            ["skills-lock.json: declara `demo` pero falta en .claude/skills/"],
        )

    def test_skill_trees_reject_unlocked_claude_skill(self) -> None:
        _install_locked_skill(self.root)
        _write(
            self.root / ".claude/skills/unlocked/SKILL.md",
            "---\nname: unlocked\ndescription: Unlocked\n---\n",
        )

        check_agent_docs.check_skill_trees()

        self.assertTrue(
            any("unlocked no está declarado" in error for error in check_agent_docs.errors)
        )

    def test_skill_trees_reject_missing_verified_hash(self) -> None:
        content = "---\nname: demo\ndescription: Demo skill\n---\n\n# Demo\n"
        _write(self.root / ".claude/skills/demo/SKILL.md", content)
        _write(self.root / "skills-lock.json", json.dumps({"skills": {"demo": {}}}))

        check_agent_docs.check_skill_trees()

        self.assertTrue(
            any("no tiene `verifiedHash`" in error for error in check_agent_docs.errors)
        )

    def test_skill_trees_reject_missing_trust(self) -> None:
        _install_locked_skill(self.root)
        lock_path = self.root / "skills-lock.json"
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        del lock["skills"]["demo"]["trust"]
        _write(lock_path, json.dumps(lock))

        check_agent_docs.check_skill_trees()

        self.assertTrue(any("no tiene `trust`" in error for error in check_agent_docs.errors))

    def test_skill_trees_reject_invalid_trust(self) -> None:
        _install_locked_skill(self.root)
        lock_path = self.root / "skills-lock.json"
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        lock["skills"]["demo"]["trust"] = "totally-trustworthy"
        _write(lock_path, json.dumps(lock))

        check_agent_docs.check_skill_trees()

        self.assertTrue(any("`trust` inválido" in error for error in check_agent_docs.errors))

    def test_skill_trees_reject_stale_verified_hash(self) -> None:
        _install_locked_skill(self.root)
        updated_content = "---\nname: demo\ndescription: Demo skill\n---\n\n# Demo v2\n"
        _write(self.root / ".claude/skills/demo/SKILL.md", updated_content)

        check_agent_docs.check_skill_trees()

        self.assertTrue(
            any("cambió de contenido sin actualizar" in error for error in check_agent_docs.errors)
        )

    def test_tree_hashes_skip_git_ignored_files(self) -> None:
        skill = self.root / "skill"
        _write(skill / "SKILL.md", "demo\n")
        _write(skill / ".gitignore", "bin/\n")
        before = check_agent_docs.tree_hashes(skill)
        subprocess.run(["git", "init", "-q"], cwd=skill, check=True)
        _write(skill / "bin/tool.exe", "binario descargado\n")

        after = check_agent_docs.tree_hashes(skill)

        self.assertNotIn("bin/tool.exe", after)
        self.assertEqual(set(after), set(before))

    def test_un_skill_que_claude_md_exige_no_puede_estar_oculto_al_modelo(self) -> None:
        _install_locked_skill(self.root)
        _write(self.root / "CLAUDE.md", "Cargá el skill `demo`.\n")
        settings = self.root / ".claude/settings.json"

        _write(settings, json.dumps({"skillOverrides": {"demo": "name-only"}}))
        check_agent_docs.check_claude_skills()
        self.assertEqual(check_agent_docs.errors, [])

        _write(settings, json.dumps({"skillOverrides": {"demo": "user-invocable-only"}}))
        check_agent_docs.check_claude_skills()
        self.assertEqual(len(check_agent_docs.errors), 1)
        self.assertIn("se lo oculta al modelo", check_agent_docs.errors[0])

    def test_skill_overrides_rechaza_un_skill_no_instalado(self) -> None:
        _write(
            self.root / ".claude/settings.json",
            json.dumps({"skillOverrides": {"fantasma": "name-only"}}),
        )

        check_agent_docs.check_skill_overrides()

        self.assertIn("`fantasma`, que no está instalado", check_agent_docs.errors[0])

    def test_skill_overrides_rechaza_una_visibilidad_mal_escrita(self) -> None:
        _install_locked_skill(self.root)
        _write(
            self.root / ".claude/settings.json",
            json.dumps({"skillOverrides": {"demo": "user-invocable"}}),
        )

        check_agent_docs.check_skill_overrides()

        self.assertEqual(len(check_agent_docs.errors), 1)
        self.assertIn("inválido: 'user-invocable'", check_agent_docs.errors[0])

    def test_las_reglas_declaran_patrones_que_casan(self) -> None:
        _write(self.root / "db/upsert.py", "")
        _write(self.root / ".claude/rules/db.md", '---\npaths:\n  - "db/**"\n---\n\n# DB\n')
        check_agent_docs.check_rules()
        self.assertEqual(check_agent_docs.errors, [])

        _write(self.root / ".claude/rules/muerta.md", '---\npaths:\n  - "nada/**"\n---\n\n# X\n')
        _write(self.root / ".claude/rules/siempre.md", "# Sin paths\n")
        check_agent_docs.check_rules()
        self.assertEqual(len(check_agent_docs.errors), 2)
        self.assertIn("`nada/**`", check_agent_docs.errors[0])
        self.assertIn("no declara `paths:`", check_agent_docs.errors[1])

    def test_lo_que_se_carga_siempre_tiene_tope(self) -> None:
        mitad = "x" * (check_agent_docs.TOPE_SIEMPRE_CARGADO // 2)
        _write(self.root / "AGENTS.md", mitad)
        _write(self.root / "CLAUDE.md", mitad)
        check_agent_docs.check_always_loaded_size()
        self.assertEqual(check_agent_docs.errors, [])

        _write(self.root / "CLAUDE.md", mitad + "x")
        check_agent_docs.check_always_loaded_size()
        self.assertEqual(len(check_agent_docs.errors), 1)

    def test_la_configuracion_de_otra_herramienta_se_rechaza(self) -> None:
        for fichero, arbol in (
            (".agents/skills/demo/SKILL.md", ".agents"),
            (".codex/hooks/demo.py", ".codex"),
            (".opencode/opencode.json", ".opencode"),
            (".github/skills/demo/SKILL.md", ".github/skills"),
            (".github/copilot-instructions.md", ".github/copilot-instructions.md"),
        ):
            with self.subTest(arbol):
                check_agent_docs.errors.clear()
                _write(self.root / fichero, "x\n")

                check_agent_docs.check_arboles_retirados()

                self.assertEqual(len(check_agent_docs.errors), 1)
                self.assertTrue(check_agent_docs.errors[0].startswith(f"{arbol}: "))
                (self.root / fichero).unlink()

    def test_el_binario_que_queda_en_un_checkout_viejo_no_cuenta(self) -> None:
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        _write(self.root / ".gitignore", ".agents/skills/demo/bin/\n")
        _write(self.root / ".agents/skills/demo/bin/tool.exe", "binario descargado\n")

        check_agent_docs.check_arboles_retirados()

        self.assertEqual(check_agent_docs.errors, [])

    def test_manual_markers_accept_frozen_exception(self) -> None:
        _write(
            self.root / "tests/test_integration_e2e.py",
            "import pytest\n\n@pytest.mark.integration\nclass TestLegacy:\n    pass\n",
        )
        allowlist = frozenset({("tests/test_integration_e2e.py", "integration", "TestLegacy")})

        with patch.object(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", allowlist):
            check_agent_docs.check_manual_test_markers()

        self.assertEqual(check_agent_docs.errors, [])

    def test_manual_markers_reject_new_category_marker(self) -> None:
        _write(
            self.root / "tests/test_example.py",
            "import pytest\n\n@pytest.mark.unit\ndef test_example():\n    pass\n",
        )

        with patch.object(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", frozenset()):
            check_agent_docs.check_manual_test_markers()

        self.assertEqual(
            check_agent_docs.errors,
            [
                "tests/test_example.py: test_example introduce `pytest.mark.unit` manual; "
                "renombrá el test para usar auto-marking"
            ],
        )

    def test_manual_markers_reject_pytestmark_in_module_and_class(self) -> None:
        _write(
            self.root / "tests/test_example.py",
            "import pytest\n\n"
            "pytestmark = pytest.mark.unit\n\n\n"
            "class TestExample:\n"
            "    pytestmark = [pytest.mark.slow, pytest.mark.integration]\n\n"
            "    def test_example(self):\n"
            "        pass\n",
        )

        with patch.object(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", frozenset()):
            check_agent_docs.check_manual_test_markers()

        self.assertEqual(
            check_agent_docs.errors,
            [
                "tests/test_example.py: TestExample introduce `pytest.mark.integration` manual; "
                "renombrá el test para usar auto-marking",
                "tests/test_example.py: <module> introduce `pytest.mark.unit` manual; "
                "renombrá el test para usar auto-marking",
            ],
        )

    def test_manual_markers_reject_every_way_of_assigning_pytestmark(self) -> None:
        assignments = {
            "tuple": "pytestmark = (pytest.mark.unit,)",
            "annotated": "pytestmark: list[pytest.MarkDecorator] = [pytest.mark.unit]",
            "augmented": "pytestmark = []\npytestmark += [pytest.mark.unit]",
            "concatenated": "pytestmark = [pytest.mark.unit] + COMMON",
            "unpacked": "pytestmark = [*COMMON, pytest.mark.unit]",
            "called": "pytestmark = pytest.mark.unit()",
            "conditional": "if CONDITION:\n    pytestmark = pytest.mark.unit",
        }

        with patch.object(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", frozenset()):
            for label, assignment in assignments.items():
                with self.subTest(label):
                    check_agent_docs.errors.clear()
                    _write(self.root / "tests/test_example.py", f"import pytest\n\n{assignment}\n")

                    check_agent_docs.check_manual_test_markers()

                    self.assertEqual(
                        check_agent_docs.errors,
                        [
                            "tests/test_example.py: <module> introduce `pytest.mark.unit` manual; "
                            "renombrá el test para usar auto-marking"
                        ],
                    )

    def test_manual_markers_accept_pytestmark_without_category(self) -> None:
        _write(
            self.root / "tests/test_example.py",
            "import pytest\n\n"
            'pytestmark = [pytest.mark.usefixtures("tmp_db"), pytest.mark.slow]\n\n\n'
            "def test_example():\n"
            # Variable local: pytest solo lee el `pytestmark` del módulo y de las clases.
            "    pytestmark = pytest.mark.unit\n",
        )

        with patch.object(check_agent_docs, "MANUAL_CATEGORY_MARKER_ALLOWLIST", frozenset()):
            check_agent_docs.check_manual_test_markers()

        self.assertEqual(check_agent_docs.errors, [])

    def test_wikilinks_reject_body_wikilink_with_its_line(self) -> None:
        _write(
            self.root / "docs/adr/ADR-001.md",
            "# ADR-001\n\nVer [[ADR-002-otra|ADR-002]].\n\n![[diagrama]]\n",
        )

        check_agent_docs.check_wikilinks()

        self.assertEqual(len(check_agent_docs.errors), 2)
        self.assertTrue(
            check_agent_docs.errors[0].startswith(
                "docs/adr/ADR-001.md:3: wikilink en el cuerpo: [[ADR-002-otra|ADR-002]]"
            )
        )
        self.assertTrue(
            check_agent_docs.errors[1].startswith("docs/adr/ADR-001.md:5: wikilink en el cuerpo")
        )

    def test_wikilinks_accept_frontmatter_code_and_python_lists(self) -> None:
        _write(
            self.root / "docs/adr/ADR-001.md",
            '---\nrelated:\n  - "[[ADR-002-otra]]"\n---\n\n# ADR-001\n\n'
            "```md\n[[ejemplo]]\n```\n\n"
            "Inline: `[[ejemplo]]`.\n\n"
            "    assert r.filas == [[1]]\n"
            '    assert r.filas == [["a", "b"]]\n',
        )

        check_agent_docs.check_wikilinks()

        self.assertEqual(check_agent_docs.errors, [])

    def test_wikilinks_reject_nested_wikilink(self) -> None:
        _write(self.root / "docs/nota.md", "[ADR-001]([[ADR-001]].md)\n")

        check_agent_docs.check_wikilinks()

        self.assertIn(
            "docs/nota.md: wikilink anidado dentro de un link markdown: [[ADR-001]].md",
            check_agent_docs.errors,
        )

    def test_wikilinks_skip_gitignored_docs(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        _write(self.root / ".gitignore", "docs/codegraph/\n")
        _write(self.root / "docs/codegraph/modulo.md", "Importa [[otro_modulo]].\n")
        _write(self.root / "docs/nota.md", "# Nota\n")

        check_agent_docs.check_wikilinks()

        self.assertEqual(check_agent_docs.errors, [])
        self.assertEqual(
            [p.relative_to(self.root).as_posix() for p in check_agent_docs.docs_markdown()],
            ["docs/nota.md"],
        )


class AgentHookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.foreign_cwd = self.root / "nested/cwd"
        self.foreign_cwd.mkdir(parents=True)
        (self.root / "graphify-out").mkdir()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _copy_hook(self, name: str) -> Path:
        source = Path(__file__).resolve().parents[1] / ".claude/hooks" / name
        target = self.root / ".claude/hooks" / name
        _write(target, source.read_text(encoding="utf-8"))
        return target

    def _run_hook(self, hook: Path, payload: dict[str, object]) -> str:
        previous_cwd = Path.cwd()
        output = StringIO()
        try:
            os.chdir(self.foreign_cwd)
            # Sin CLI, como en CI: un graphify instalado (o bloqueado) cambiaría el aviso.
            with (
                patch("sys.stdin", StringIO(json.dumps(payload))),
                patch("shutil.which", return_value=None),
                redirect_stdout(output),
            ):
                runpy.run_path(str(hook), run_name="__main__")
        finally:
            os.chdir(previous_cwd)
        return output.getvalue()

    def test_edit_hook_marks_repository_graph_from_foreign_cwd(self) -> None:
        hook = self._copy_hook("pretooluse_edit_stale.py")

        self._run_hook(hook, {"tool_input": {"file_path": "services/example.py"}})

        self.assertTrue((self.root / "graphify-out/.graph_stale").is_file())
        self.assertFalse((self.foreign_cwd / "graphify-out/.graph_stale").exists())

    def test_search_hook_finds_repository_graph_from_foreign_cwd(self) -> None:
        hook = self._copy_hook("pretooluse_bash_grep_hint.py")
        _write(self.root / "graphify-out/graph.json", "{}")

        output = self._run_hook(hook, {"tool_input": {"command": "rg TODO"}})

        payload = json.loads(output)
        context = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("graphify query", context)

    def _arrancar_postgres(
        self, red: list[int | type[BaseException]], *, en_marcha: str = ""
    ) -> tuple[str, list[str]]:
        """Lanza `session_start_pg.py` en una imagen con la 16.

        ``red`` es lo que responden, por orden, el alta de PGDG y el `apt-get`;
        ``en_marcha``, la mayor que ya estaba sirviendo. Devuelve el aviso y las
        órdenes sobre los clusters.
        """
        hook = self._copy_hook("session_start_pg.py")
        respuestas = iter(red)
        ordenes: list[str] = []
        self.plazos_red: list[float] = []
        self.paquetes: list[str] = []
        instaladas, sirviendo = ["16"], [en_marcha] if en_marcha else []

        def run(
            cmd: list[str], timeout: float = 0, **_: object
        ) -> subprocess.CompletedProcess[str]:
            codigo, texto = 0, "1"
            if cmd[0] == "apt-get" or cmd[0].endswith("apt.postgresql.org.sh"):
                self.plazos_red.append(timeout)
                respuesta = next(respuestas)
                if not isinstance(respuesta, int):
                    raise respuesta(cmd, 300)
                codigo = respuesta
                if codigo == 0:
                    self.paquetes += cmd[3:]
                if "postgresql-17" in cmd and codigo == 0:
                    instaladas.append("17")
            elif cmd[0] == "pg_isready":
                codigo = 0 if sirviendo else 2
            elif cmd[0] == "pg_lsclusters":
                texto = "\n".join(f"{m} main 5432 down postgres /d /l" for m in instaladas)
            elif cmd[0] in ("pg_conftool", "pg_ctlcluster"):
                ordenes.append(" ".join(cmd))
                if cmd[-1] == "start":
                    sirviendo.append(cmd[1])
            elif "server_version" in cmd[-1]:
                texto = f"{sirviendo[-1]}.9"
            return subprocess.CompletedProcess(cmd, codigo, stdout=texto, stderr="")

        salida = StringIO()
        with (
            patch("subprocess.run", run),
            patch("shutil.which", return_value="/usr/bin/x"),
            # `vector.control`: está si se instaló el pgvector de esa mayor.
            patch(
                "pathlib.Path.exists",
                lambda ruta: f"postgresql-{ruta.parts[-3]}-pgvector" in self.paquetes,
            ),
            redirect_stdout(salida),
        ):
            runpy.run_path(str(hook), run_name="__main__")
        contexto = json.loads(salida.getvalue())["hookSpecificOutput"]["additionalContext"]
        return str(contexto), ordenes

    def test_la_sesion_remota_arranca_la_mayor_de_produccion_en_el_5432(self) -> None:
        contexto, ordenes = self._arrancar_postgres([0, 0])

        self.assertEqual(
            ordenes,
            [
                "pg_conftool 16 main set port 5433",
                "pg_conftool 17 main set port 5432",
                "pg_ctlcluster 17 main start",
            ],
        )
        self.assertNotIn("Avisos", contexto)

    def test_sin_red_sirve_la_instalada_y_lo_dice(self) -> None:
        colgado = subprocess.TimeoutExpired
        contexto, ordenes = self._arrancar_postgres([0, colgado, colgado])

        self.assertEqual(ordenes[-1], "pg_ctlcluster 16 main start")
        self.assertIn("no se pudo instalar postgresql-17", contexto)
        self.assertIn("no se pudo instalar postgresql-16-pgvector", contexto)
        self.assertIn("el servidor es Postgres 16.9, no el 17", contexto)
        self.assertIn("TEST_DATABASE_URL=", (self.root / ".env").read_text(encoding="utf-8"))
        # Claude Code cancela a los 600 s un hook sin `timeout` y descarta su
        # salida: el peor caso de red tiene que caber con margen para el resto.
        self.assertLess(sum(self.plazos_red), 450)

    def test_sin_pgdg_la_16_recibe_su_pgvector_del_mirror_de_ubuntu(self) -> None:
        self._arrancar_postgres([1, 0])

        self.assertEqual(self.paquetes, ["postgresql-16-pgvector"])

    def test_un_servidor_en_marcha_no_se_toca(self) -> None:
        # El hook corre también al compactar, con una suite quizá a medias.
        contexto, ordenes = self._arrancar_postgres([0], en_marcha="16")

        self.assertEqual(ordenes, [])
        self.assertEqual(self.paquetes, ["postgresql-16-pgvector"])
        self.assertIn("no el 17 de CI y producción", contexto)

    def _otro_checkout(self) -> Path:
        """Un segundo checkout, como el worktree desde el que trabaja la sesión."""
        otro = self.root / "worktrees/otro"
        _write(otro / ".git", "gitdir: en-otra-parte\n")
        return otro

    def test_search_hook_calla_ante_un_filtro_de_tuberia(self) -> None:
        hook = self._copy_hook("pretooluse_bash_grep_hint.py")
        _write(self.root / "graphify-out/graph.json", "{}")

        for comando in ("git ls-files | grep py", "ls -la && cat x | grep -c foo", "echo listo"):
            with self.subTest(comando=comando):
                self.assertEqual(self._run_hook(hook, {"tool_input": {"command": comando}}), "")

    def test_search_hook_avisa_cuando_la_busqueda_va_tras_otro_comando(self) -> None:
        hook = self._copy_hook("pretooluse_bash_grep_hint.py")
        _write(self.root / "graphify-out/graph.json", "{}")

        for comando in ("cd web && grep -rn foo src", "git grep -n foo", "FOO=1 find . -name x"):
            with self.subTest(comando=comando):
                self.assertIn(
                    "graphify query", self._run_hook(hook, {"tool_input": {"command": comando}})
                )

    def test_search_hook_avisa_una_sola_vez_por_sesion(self) -> None:
        hook = self._copy_hook("pretooluse_bash_grep_hint.py")
        _write(self.root / "graphify-out/graph.json", "{}")
        sesion = f"test-{uuid.uuid4().hex}"
        marca = Path(tempfile.gettempdir()) / f"tf-pista-busqueda-{sesion}"
        self.addCleanup(marca.unlink, missing_ok=True)
        payload = {"tool_input": {"command": "rg TODO"}, "session_id": sesion}

        self.assertIn("graphify query", self._run_hook(hook, payload))
        self.assertEqual(self._run_hook(hook, payload), "")

    def test_search_hook_sin_grafo_propone_el_mapa_del_checkout_de_la_sesion(self) -> None:
        # El script vive en un checkout que sí tiene grafo; la sesión trabaja en
        # otro que no: manda el `cwd`, no la ubicación del fichero.
        hook = self._copy_hook("pretooluse_bash_grep_hint.py")
        _write(self.root / "graphify-out/graph.json", "{}")
        otro = self._otro_checkout()
        _write(otro / "scripts/code_map.py", "")

        output = self._run_hook(
            hook, {"tool_input": {"command": "rg TODO"}, "cwd": str(otro / "scripts")}
        )

        context = json.loads(output)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("scripts/code_map.py", context)
        self.assertNotIn("graphify query", context)

    def test_edit_hook_marca_el_checkout_del_fichero_editado(self) -> None:
        hook = self._copy_hook("pretooluse_edit_stale.py")
        otro = self._otro_checkout()
        (otro / "graphify-out").mkdir()

        self._run_hook(hook, {"tool_input": {"file_path": str(otro / "services/example.py")}})

        self.assertTrue((otro / "graphify-out/.graph_stale").is_file())
        self.assertFalse((self.root / "graphify-out/.graph_stale").exists())


class SessionStartContextoTests(unittest.TestCase):
    """`session_start_contexto.py`: qué le falta al checkout y qué hay en curso."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        base = Path(self.temp_dir.name)
        self.principal = base / "principal"
        self.worktree = base / "principal/.claude/worktrees/tarea"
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
        # En un worktree enlazado git da la ruta absoluta del checkout principal.
        self.ruta_hook: str | None = str(self.principal / ".git/hooks/pre-commit")

    def _fake_run(self, cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.comandos.append(cmd)
        if "fetch" in cmd:
            if self.codigo_fetch is None:
                raise subprocess.TimeoutExpired(cmd, 10)
            return subprocess.CompletedProcess(cmd, self.codigo_fetch, stdout="", stderr="")
        if cmd[:2] == ["git", "remote"] and not self.hay_remoto:
            return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="")
        if "--git-path" in cmd:
            # Como git: la ruta del hook, exista o no el fichero. `None`: git falla.
            if self.ruta_hook is None:
                return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout=self.ruta_hook, stderr="")
        if "--git-common-dir" in cmd:
            salida = str(self.principal / ".git")
        elif cmd[:2] == ["gh", "api"] and "/pulls?" in cmd[2]:
            salida = json.dumps(self.prs)
        elif cmd[:2] == ["gh", "api"]:
            ruta = cmd[2].split("?")[0]
            salida = next((json.dumps(v) for k, v in self.api.items() if ruta.endswith(k)), "")
        elif "for-each-ref" in cmd:
            salida = self.ramas
        elif "--is-shallow-repository" in cmd:
            salida = "true" if self.recortado else "false"
        elif "--abbrev-ref" in cmd:
            salida = "mi-rama"
        else:
            salida = "ok"
        return subprocess.CompletedProcess(cmd, 0, stdout=salida, stderr="")

    def _which(self, nombre: str) -> str | None:
        gh = "/usr/bin/gh" if self.hay_gh else None
        return {"gh": gh, "graphify": self.cli_graphify}.get(nombre)

    def _contexto(self) -> str:
        hook = Path(__file__).resolve().parents[1] / ".claude/hooks/session_start_contexto.py"
        output = StringIO()
        with (
            patch("sys.stdin", StringIO(json.dumps({"cwd": str(self.worktree / "web")}))),
            patch("subprocess.run", self._fake_run),
            patch("shutil.which", self._which),
            patch.dict(os.environ),
            redirect_stdout(output),
        ):
            # La suite corre con `ENV=dev` en el entorno; el hook lo vería y callaría.
            os.environ.pop("ENV", None)
            os.environ.pop("DATABASE_URL", None)  # CI la exporta en algunos jobs
            os.environ.update(self.entorno)
            runpy.run_path(str(hook), run_name="__main__")
        if not output.getvalue():
            return ""
        return str(json.loads(output.getvalue())["hookSpecificOutput"]["additionalContext"])

    def test_dice_lo_que_le_falta_al_worktree_y_no_al_checkout_del_script(self) -> None:
        _write(self.principal / ".venv/bin/python", "")

        contexto = self._contexto()

        self.assertIn("no tiene `.venv`", contexto)
        self.assertIn((self.principal / ".venv/bin/python").as_posix(), contexto)
        self.assertIn("ENV=dev", contexto)
        self.assertIn("npm ci", contexto)

    def test_dice_el_plano_de_datos_en_rojo_con_su_causa(self) -> None:
        """Del 2026-11-26 al 12-01 la ingesta falló en cada pasada y solo lo decía el correo."""
        self.api = {
            "scrape-daily.yml/runs": {
                "workflow_runs": [
                    {
                        "id": 3,
                        "conclusion": "failure",
                        "created_at": "2026-11-27",
                        "html_url": "u3",
                    },
                    {
                        "id": 2,
                        "conclusion": "failure",
                        "created_at": "2026-11-26",
                        "html_url": "u2",
                    },
                    {
                        "id": 1,
                        "conclusion": "success",
                        "created_at": "2026-11-25",
                        "html_url": "u1",
                    },
                ]
            },
            "ml-scoring.yml/runs": {"workflow_runs": [{"id": 9, "conclusion": "success"}]},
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

        contexto = self._contexto()

        self.assertIn("Producción en rojo", contexto)
        self.assertIn("`scrape-daily.yml`: 2 pasada(s) seguidas en rojo desde 2026-11-26", contexto)
        self.assertIn("Schema por detrás del código: schema_revision = behind", contexto)
        self.assertIn("Última: u3", contexto)
        self.assertNotIn("ml-scoring", contexto)

    def test_una_racha_que_llena_la_pagina_se_dice_al_menos(self) -> None:
        rojo = {"id": 1, "conclusion": "failure", "created_at": "x", "html_url": "u"}
        cancelada = {"id": 2, "conclusion": "cancelled"}
        self.api = {"healthcheck.yml/runs": {"workflow_runs": [rojo, cancelada] * 15}}

        self.assertIn("`healthcheck.yml`: al menos 15 pasada(s) seguidas", self._contexto())

    def test_sin_respuesta_de_la_api_no_dice_nada_del_plano_de_datos(self) -> None:
        self.assertNotIn("Producción en rojo", self._contexto())

    def test_un_env_sin_la_variable_de_entorno_sigue_avisando(self) -> None:
        # El caso de una sesión remota: `session_start_pg.py` deja un `.env` con
        # solo la URL de tests, y `settings` sigue arrancando en `prod`.
        _write(self.worktree / ".env", "TEST_DATABASE_URL=postgresql://localhost/x\n")

        self.assertIn("ENV=dev", self._contexto())

    def test_sin_venv_pero_con_las_dependencias_instaladas_no_pide_instalarlas(self) -> None:
        # Sesión remota: `pip install` contra el Python del sistema, que es el
        # que lanza el hook (y esta suite: fastapi y pytest están).
        self.assertNotIn("Python:", self._contexto())

    def test_trae_origin_master_antes_de_comparar_ramas(self) -> None:
        # En el clon de una sesión remota `origin/master` iba 8 commits por
        # detrás y el aviso de revisión visual saltaba sin tocar `web/src/`.
        contexto = self._contexto()

        self.assertIn(["git", "fetch", "--quiet", "origin", "master"], self.comandos)
        self.assertNotIn("origin/master", contexto)

    def test_un_clon_recortado_se_completa(self) -> None:
        # Con 50 commits de historial, `git log -- fichero` decía que nadie lo había tocado.
        self.recortado = True

        self._contexto()

        completo = ["git", "fetch", "--quiet", "--unshallow", "origin", "master"]
        self.assertIn(completo, self.comandos)

    def test_dice_las_issues_de_workflows_en_rojo(self) -> None:
        self.api = {
            "/issues": [
                {"title": "En rojo: Smoke", "created_at": "2026-12-20T01:00:00Z", "html_url": "u"}
            ]
        }

        contexto = self._contexto()

        self.assertIn("En rojo: Smoke (desde 2026-12-20): u", contexto)
        pedidas = [c[2] for c in self.comandos if c[:2] == ["gh", "api"] and "/issues?" in c[2]]
        self.assertTrue(all("labels=fallo-automatico" in p for p in pedidas))

    def test_si_no_puede_traer_origin_master_lo_dice(self) -> None:
        for codigo in (128, None):
            with self.subTest(codigo=codigo):
                self.codigo_fetch = codigo

                self.assertIn("No se pudo traer `origin/master`", self._contexto())

    def test_sin_remoto_origin_ni_trae_ni_avisa(self) -> None:
        self.hay_remoto = False

        contexto = self._contexto()

        self.assertNotIn("origin/master", contexto)
        self.assertFalse([cmd for cmd in self.comandos if "fetch" in cmd])

    def test_una_database_url_heredada_del_entorno_se_avisa(self) -> None:
        # Sesión remota cuyo entorno exporta la configuración de producción: gana
        # sobre `.env` y la suite unitaria daba 97 fallos por ella (2026-11-12).
        _write(self.worktree / ".venv/bin/python", "")
        (self.worktree / "web/node_modules").mkdir()
        self.entorno = {"ENV": "prod", "DATABASE_URL": "postgresql://otra-maquina/x"}

        self.assertIn("env -i ", self._contexto())

    def test_un_checkout_completo_no_anade_ruido(self) -> None:
        _write(self.worktree / ".venv/bin/python", "")
        _write(self.worktree / ".env", "ENV=dev\n")
        (self.worktree / "web/node_modules").mkdir()

        self.assertEqual(self._contexto(), "")

    def test_sin_el_hook_de_git_de_precommit_lo_avisa(self) -> None:
        # Sesión remota del 2026-11-13: nadie había corrido `pre-commit install`,
        # los commits no pasaban detect-secrets y el fallo llegó por el CI.
        _write(self.worktree / ".pre-commit-config.yaml", "repos: []\n")

        self.assertIn("pre-commit install", self._contexto())

    def test_con_el_hook_de_git_de_precommit_no_avisa(self) -> None:
        # En un worktree el hook vive en el `.git` del checkout principal.
        _write(self.worktree / ".pre-commit-config.yaml", "repos: []\n")
        _write(self.principal / ".git/hooks/pre-commit", "#!/bin/sh\n")

        self.assertNotIn("Pre-commit", self._contexto())

    def test_la_ruta_relativa_del_hook_se_resuelve_contra_el_checkout(self) -> None:
        # En un checkout que no es worktree —el de una sesión remota— git da la
        # ruta relativa a la raíz, y el hook se lanza desde otro directorio.
        _write(self.worktree / ".pre-commit-config.yaml", "repos: []\n")
        _write(self.worktree / "ganchos/pre-commit", "#!/bin/sh\n")
        self.ruta_hook = "ganchos/pre-commit"

        self.assertNotIn("Pre-commit", self._contexto())

    def test_si_git_no_dice_donde_van_los_hooks_no_avisa_en_falso(self) -> None:
        _write(self.worktree / ".pre-commit-config.yaml", "repos: []\n")
        self.ruta_hook = None

        self.assertNotIn("Pre-commit", self._contexto())

    def test_sin_gh_remite_tambien_a_la_herramienta_mcp_de_github(self) -> None:
        self.hay_gh = False

        contexto = self._contexto()

        self.assertIn("PR abiertos: no se pudieron consultar", contexto)
        self.assertIn("herramienta MCP de GitHub", contexto)

    def test_lista_los_pr_de_personas_y_las_ramas_recientes(self) -> None:
        self.prs = [
            {"number": 12, "title": "feat: cosa", "head": {"ref": "feat/cosa"}, "user": {}},
            {
                "number": 13,
                "title": "chore(deps): bump x",
                "head": {"ref": "dependabot/pip/x"},
                "user": {"login": "dependabot[bot]"},
            },
        ]
        ahora = int(time.time())
        self.ramas = (
            f"feat/viva\t{ahora}\tfeat: en curso\n"
            f"mi-rama\t{ahora}\tfeat: la propia\n"
            f"feat/vieja\t{ahora - 30 * 24 * 3600}\tfeat: abandonada"
        )

        contexto = self._contexto()

        self.assertIn("#12 feat: cosa (feat/cosa)", contexto)
        self.assertNotIn("#13", contexto)
        self.assertIn("feat/viva: feat: en curso", contexto)
        self.assertNotIn("feat/vieja", contexto)
        self.assertNotIn("la propia", contexto)

    def test_siembra_el_grafo_del_checkout_principal_si_hay_cli(self) -> None:
        _write(self.principal / "graphify-out/graph.json", '{"nodes": []}')
        self.cli_graphify = "/usr/bin/graphify"

        contexto = self._contexto()

        self.assertEqual(
            (self.worktree / "graphify-out/graph.json").read_text(encoding="utf-8"),
            '{"nodes": []}',
        )
        self.assertIn("copiado del checkout principal", contexto)

    def test_sin_cli_no_copia_un_grafo_que_nadie_va_a_consultar(self) -> None:
        _write(self.principal / "graphify-out/graph.json", "{}")

        self._contexto()

        self.assertFalse((self.worktree / "graphify-out").exists())
