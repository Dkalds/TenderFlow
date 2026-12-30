"""El workflow que mide la búsqueda por significado y decide si sigue encendida."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

_RAIZ = Path(__file__).resolve().parents[1]
_JOBS = yaml.safe_load(
    (_RAIZ / ".github" / "workflows" / "busqueda-semantica.yml").read_text(encoding="utf-8")
)["jobs"]


def test_quien_mide_no_ve_secretos_y_quien_aplica_no_corre_tests() -> None:
    assert "secrets." not in str(_JOBS["medir"])
    assert "pytest" not in str(_JOBS["aplicar"])


def test_solo_decide_con_el_codigo_de_master() -> None:
    assert _JOBS["medir"]["if"] == "github.ref == 'refs/heads/master'"
    assert _JOBS["aplicar"]["needs"] == "medir"
    assert "if" not in _JOBS["aplicar"], "con `if` propio correría aunque medir se saltara"


def test_mide_el_modelo_que_sirve_la_api() -> None:
    runbook = (_RAIZ / "docs" / "runbooks" / "model-rollback.md").read_text(encoding="utf-8")
    sirve = set(re.findall(r"^\| `EMBEDDINGS_ONNX_\w+` \|.*`([0-9a-f]{40,64})` \|$", runbook, re.M))
    (descarga,) = [p["run"] for p in _JOBS["medir"]["steps"] if "Descargar" in p["name"]]
    assert len(sirve) == 4
    assert set(re.findall(r"[0-9a-f]{40,64}", descarga)) == sirve
