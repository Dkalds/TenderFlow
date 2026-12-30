"""``check_docs_codigo``: cada clase de cita falsa se detecta, y lo legítimo pasa."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import check_docs_codigo as gate


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for ruta, texto in {
        "db/dlq.py": "def abiertas(): ...\n\n\nclass Cola:\n    def vaciar(self): ...\n",
        "api/auth.py": "def require_api_key(): ...\n",
        "scheduler/avisos.py": 'log.warning("cola_llena")\n',
        "Makefile": "gates:\n\ttrue\n",
        "docs/guia.md": "",
    }.items():
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text(texto, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ('```bash\npython -c "from db.dlq import cerradas"\n```', "cerradas"),
        ("`db/dlq.py::cerradas`", "no define"),
        ("`db.dlq.cerradas`", "no se resuelve"),
        ("`db/colas.py`", "no existe"),
        ("Usá `Depends(get_api_key)`.", "nadie define"),
        ("Corré `make puertas`.", "Makefile"),
        ("**Trigger**: Alerta `cola_vacia`.", "nada emite"),
        ('```python\nc.execute("DELETE FROM x WHERE id = ?", (1,))\n```', "psycopg"),
        ("| `db/a.py` | se retiró |\n| `db/no_existe.py` | en uso |", "db/no_existe.py"),
    ],
)
def test_una_cita_falsa_se_dice(repo: Path, texto: str, esperado: str) -> None:
    (repo / "docs/guia.md").write_text(texto, encoding="utf-8")
    (fallo,) = gate.fallos_de_documento(repo, "docs/guia.md", gate._codigo(repo), {"gates"})
    assert esperado in fallo


@pytest.mark.parametrize(
    "texto",
    [
        '```bash\npython -c "from db.dlq import abiertas, Cola"\n```',
        "`db/dlq.py::Cola.vaciar`, `db/dlq.py::vaciar`, `db.dlq.Cola.vaciar` y `db/dlq.py`",
        "`Depends(require_api_key)` y `make gates`",
        "Alerta `cola_llena`",
        "`db/colas.py` se retiró en septiembre.",
        "```sql\nSELECT 1 FROM t WHERE detail::jsonb ? 'ms'\n```",
    ],
)
def test_lo_que_existe_pasa(repo: Path, texto: str) -> None:
    (repo / "docs/guia.md").write_text(texto, encoding="utf-8")
    assert gate.fallos_de_documento(repo, "docs/guia.md", gate._codigo(repo), {"gates"}) == []


def test_un_comentario_que_manda_a_un_documento_borrado(repo: Path) -> None:
    (repo / "db/otro.py").write_text("# Ver docs/guia.md y docs/borrado.md\n", encoding="utf-8")
    (fallo,) = gate.documentos_perdidos(repo)
    assert "docs/borrado.md" in fallo


@pytest.mark.parametrize(
    ("comentario", "esperado"),
    [
        ("# Ver `db/colas.py`", "no existe"),
        ("# Ver ``db/dlq.py::cerradas``", "no lo define"),
        ("# Ver ``db/dlq.py::abiertas``", None),
        ("# `db/colas.py` se retiró en septiembre", None),
        # Partido: el gate mira también este fichero.
        ("# Contrato por lote (S9" + ".1)", "S9" + ".1"),
        ("# `db/dlq/cola.py` ahora es paquete: `db/dlq/cola.py::Cola`", None),
        ("# Contrato por lote (S2.1, D16); F1 0.87", None),
    ],
)
def test_lo_que_cita_un_comentario(repo: Path, comentario: str, esperado: str | None) -> None:
    (repo / gate.GLOSARIO).write_text("| `S2.1` | x |\n| `D16` | y |\n", encoding="utf-8")
    (repo / "db/dlq/cola").mkdir(parents=True)
    (repo / "db/dlq/cola/base.py").write_text("class Cola: ...\n", encoding="utf-8")
    (repo / "db/otro.py").write_text(comentario + "\n", encoding="utf-8")
    fallos = gate.comentarios_falsos(repo)
    assert len(fallos) == (esperado is not None)
    assert esperado is None or esperado in fallos[0]


def test_el_repo_no_tiene_citas_falsas() -> None:
    assert gate.main() == 0
