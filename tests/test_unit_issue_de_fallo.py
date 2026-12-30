"""Un workflow en rojo deja una sola issue, y se cierra al volver a verde."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from scripts import issue_de_fallo as gate

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
#: No corren sobre `master`: una etiqueta, un PR, o este mismo.
_SIN_ISSUE = {"fallos.yml", "pr-title.yml", "release.yml", "release-sdk.yml"}


class _GitHub:
    """La parte de la API que usa el script, en memoria."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.comentarios: list[str] = []

    def __call__(self, metodo: str, ruta: str, cuerpo: Mapping[str, object] | None) -> Any:
        if ruta.startswith("actions/runs/"):
            pasos = [{"name": "Migrar", "conclusion": "failure"}]
            return {
                "jobs": [{"id": 7, "name": "bd", "conclusion": "failure", "steps": pasos}],
            }
        if ruta.startswith("check-runs/7/"):
            return [
                {"annotation_level": "failure", "title": "", "message": "exit code 1"},
                {"annotation_level": "failure", "title": "Schema", "message": "v191 < v195"},
            ]
        if metodo == "GET":
            return [i for i in self.issues if i["state"] == "open"]
        assert cuerpo is not None
        if ruta == "issues":
            self.issues.append({"number": len(self.issues) + 1, "state": "open", **cuerpo})
            return self.issues[-1]
        if ruta.endswith("/comments"):
            self.comentarios.append(str(cuerpo["body"]))
            return {}
        self.issues[int(ruta.rpartition("/")[2]) - 1].update(cuerpo)
        return {}


def _run(numero: int, conclusion: str, nombre: str = "Healthcheck") -> dict[str, Any]:
    return {
        "id": numero,
        "name": nombre,
        "path": ".github/workflows/healthcheck.yml",
        "conclusion": conclusion,
        "created_at": f"2026-12-0{numero}",
        "html_url": f"https://x/{numero}",
        "head_sha": "commit-de-prueba",
    }


def test_una_racha_es_una_issue_que_conserva_el_primer_rojo() -> None:
    api = _GitHub()

    gate.sincronizar(api, _run(1, "failure"))
    gate.sincronizar(api, _run(2, "timed_out"))

    (issue,) = api.issues
    assert "Primer rojo: 2026-12-01 · https://x/1" in issue["body"]
    assert "Último rojo: 2026-12-02 · https://x/2" in issue["body"]
    assert "`bd` → `Migrar`: Schema v191 < v195" in issue["body"]
    assert issue["labels"] == [gate.ETIQUETA]


def test_el_verde_cierra_solo_la_suya_y_una_cancelada_no_la_toca() -> None:
    api = _GitHub()
    gate.sincronizar(api, _run(1, "failure"))
    gate.sincronizar(api, _run(1, "failure", "CI"))

    gate.sincronizar(api, _run(2, "cancelled"))
    assert [i["state"] for i in api.issues] == ["open", "open"]

    gate.sincronizar(api, _run(3, "success"))
    assert [i["state"] for i in api.issues] == ["closed", "open"]
    assert "https://x/3" in api.comentarios[0]


def test_todo_workflow_que_corre_en_master_abre_issue() -> None:
    documentos = {
        f.name: yaml.safe_load(f.read_text(encoding="utf-8")) for f in _WORKFLOWS.glob("*.yml")
    }
    # YAML 1.1 lee la clave `on` como True.
    vigilados = documentos["fallos.yml"][True]["workflow_run"]["workflows"]

    assert {v.replace("\\", "") for v in vigilados} == {
        d["name"] for nombre, d in documentos.items() if nombre not in _SIN_ISSUE
    }
    assert all("+" not in v.replace("\\+", "") for v in vigilados), "un `+` sin escapar es patrón"
