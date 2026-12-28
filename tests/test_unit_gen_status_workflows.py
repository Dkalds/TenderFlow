"""``scripts/gen_status.py``: el mapa de workflows de ``docs/STATUS.md``."""

from __future__ import annotations

from pathlib import Path

from scripts.gen_status import _mapa_workflows


def test_cada_disparador_cae_en_su_columna(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text(
        "name: A\n"
        "on:\n"
        "  pull_request:\n"
        "  push: {branches: [master], tags: ['v*']}\n"
        "  schedule: [{cron: '0 5 * * 1'}]\n"
        "  workflow_dispatch:\n"
        # Dos jobs que llaman al mismo (deploy.yml: desplegar y volver) cuentan una vez.
        "jobs: {b: {uses: ./.github/workflows/b.yml}, c: {uses: ./.github/workflows/b.yml}}\n",
        encoding="utf-8",
    )
    (tmp_path / "b.yml").write_text(
        "name: B\n"
        "on:\n"
        "  workflow_call:\n"
        "  workflow_run: {workflows: ['A \\+ x'], types: [completed]}\n"
        "  release: {types: [published]}\n"
        "jobs: {j: {steps: []}}\n",
        encoding="utf-8",
    )

    assert _mapa_workflows(tmp_path) == [
        "| [`a.yml`](../.github/workflows/a.yml) | A | sí | master, tag `v*` "
        "| `0 5 * * 1` | sí |  |",
        "| [`b.yml`](../.github/workflows/b.yml) | B |  |  |  |  "
        "| lo llama `a.yml`; al terminar «A + x»; `release` |",
    ]


def test_disparadores_en_forma_corta(tmp_path: Path) -> None:
    (tmp_path / "c.yml").write_text(
        "name: C\non: [push, pull_request]\njobs: {j: {steps: []}}\n", encoding="utf-8"
    )

    assert _mapa_workflows(tmp_path) == [
        "| [`c.yml`](../.github/workflows/c.yml) | C | sí | sí |  |  |  |"
    ]
