"""Un workflow en rojo deja una sola issue, y se cierra al volver a verde."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from scripts import issue_de_fallo as gate

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
#: No corren sobre `master`: un PR, o este mismo.
_SIN_ISSUE = {"fallos.yml", "pr-title.yml"}


class _GitHub:
    """La parte de la API que usa el script, en memoria."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.comentarios: list[str] = []
        #: Cómo acabó el paso `Migrar` en la pasada que se consulta.
        self.migrar = "failure"
        #: Cómo se llama su job; dentro de otro workflow lleva delante el que lo llama.
        self.job = "bd"
        #: Título del aviso que dejó ese job.
        self.aviso = ""
        #: Jobs de más en esa pasada: nombre y cómo acabaron, ellos y su paso `Migrar`.
        self.otros: dict[str, str] = {}

    def __call__(self, metodo: str, ruta: str, cuerpo: Mapping[str, object] | None) -> Any:
        if ruta.startswith("actions/runs/"):
            jobs = {self.job: self.migrar, **self.otros}
            return {
                "jobs": [
                    {
                        "id": 7,
                        "name": nombre,
                        "conclusion": "failure" if fin == "failure" else "success",
                        "started_at": f"2026-12-0{ruta.split('/')[2]}",
                        "steps": [{"name": "Migrar", "conclusion": fin}],
                    }
                    for nombre, fin in jobs.items()
                ]
            }
        if ruta.startswith("check-runs/7/"):
            return [
                {"annotation_level": "failure", "title": "", "message": "exit code 1"},
                {"annotation_level": "failure", "title": "Schema", "message": "v191 < v195"},
                {"annotation_level": "warning", "title": self.aviso, "message": "aviso"},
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


def _run(numero: int, conclusion: str) -> dict[str, Any]:
    return {
        "id": numero,
        "name": f"Deploy de {numero}",  # con `run-name` cada pasada trae un nombre
        "path": ".github/workflows/healthcheck.yml",
        "conclusion": conclusion,
        "created_at": f"2026-12-0{numero}",
        "run_started_at": f"2026-12-0{numero}",
        "html_url": f"https://x/{numero}",
        "head_sha": "commit-de-prueba",
    }


def test_una_racha_es_una_issue_que_conserva_el_primer_rojo() -> None:
    api = _GitHub()

    gate.sincronizar(api, "Deploy", _run(1, "failure"))
    gate.sincronizar(api, "Deploy", _run(2, "timed_out"))

    (issue,) = api.issues
    assert issue["title"] == "En rojo: Deploy"
    assert "Primer rojo: 2026-12-01 · https://x/1" in issue["body"]
    assert "Último rojo: 2026-12-02 · https://x/2" in issue["body"]
    assert "`bd` → `Migrar`: Schema v191 < v195" in issue["body"]
    assert issue["labels"] == [gate.ETIQUETA]


def test_el_verde_cierra_solo_la_suya_y_una_cancelada_no_la_toca() -> None:
    api = _GitHub()
    gate.sincronizar(api, "Deploy", _run(1, "failure"))
    gate.sincronizar(api, "CI", _run(1, "failure"))

    gate.sincronizar(api, "Deploy", _run(2, "cancelled"))
    assert [i["state"] for i in api.issues] == ["open", "open"]

    api.migrar = "success"
    gate.sincronizar(api, "Deploy", _run(3, "success"))
    assert [i["state"] for i in api.issues] == ["closed", "open"]
    assert "https://x/3" in api.comentarios[0]


def test_un_verde_que_no_corrio_el_paso_roto_no_cierra() -> None:
    """`migrate.yml` en modo `plan` sale en verde sin haber migrado nada."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.migrar = "skipped"
    gate.sincronizar(api, "Migrar", _run(2, "success"))

    assert [i["state"] for i in api.issues] == ["open"]


def _entrega(api: _GitHub, *llamados: str) -> dict[str, Any]:
    """Una entrega en verde que corre dentro los workflows ``llamados``."""
    api.job = "Migrar / bd"
    rutas = [{"path": f"o/r/.github/workflows/{w}@abc", "sha": "abc"} for w in llamados]
    return {**_run(2, "success"), "referenced_workflows": rutas}


def test_la_entrega_cierra_la_del_workflow_que_corre_dentro() -> None:
    """`entrega.yml` llama a `migrate.yml`: si migra ella, lo que falló a mano ya está."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.migrar = "success"
    gate.sincronizar(api, "Entrega", _entrega(api, "deploy.yml", "healthcheck.yml"))

    assert [i["state"] for i in api.issues] == ["closed"]
    assert "https://x/2" in api.comentarios[0]


def test_la_entrega_no_cierra_lo_que_no_corrio() -> None:
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.migrar = "skipped"  # no había nada que migrar
    gate.sincronizar(api, "Entrega", _entrega(api, "healthcheck.yml"))
    api.migrar = "success"  # el paso se llama igual, pero es de otro workflow
    gate.sincronizar(api, "Entrega", _entrega(api, "deploy.yml"))

    assert [i["state"] for i in api.issues] == ["open"]


def test_una_entrega_en_rojo_por_otra_cosa_cierra_lo_que_si_migro() -> None:
    """La siguiente ya no tiene nada que migrar: si no la cierra esta, no la cierra nadie."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.migrar = "success"
    api.otros = {"Pedir la web": "failure"}
    run = {**_entrega(api, "healthcheck.yml"), "conclusion": "failure"}
    gate.sincronizar(api, "Entrega", run)

    estados = {i["title"]: i["state"] for i in api.issues}
    assert estados == {"En rojo: Migrar": "closed", "En rojo: Entrega": "open"}


def test_la_vuelta_atras_en_verde_no_cierra_el_despliegue_que_fallo() -> None:
    """`volver` corre el mismo `deploy.yml` que acaba de fallar, con el commit anterior."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.otros = {"Volver / bd": "success"}
    run = {**_entrega(api, "healthcheck.yml"), "conclusion": "failure"}
    gate.sincronizar(api, "Entrega", run)

    assert [i["state"] for i in api.issues] == ["open", "open"]


def test_un_verde_anterior_al_ultimo_rojo_no_cierra() -> None:
    """La entrega migró, sigue desplegando y mientras tanto alguien falla a mano."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(3, "failure"))

    api.migrar = "success"
    gate.sincronizar(api, "Entrega", _entrega(api, "healthcheck.yml"))

    assert [i["state"] for i in api.issues] == ["open"]


def test_el_ultimo_rojo_es_el_de_la_repeticion() -> None:
    """Al repetir un run, `created_at` sigue siendo el del primer intento."""
    api = _GitHub()
    repetido = {**_run(1, "failure"), "run_started_at": "2026-12-03"}
    gate.sincronizar(api, "Migrar", repetido)

    api.migrar = "success"
    gate.sincronizar(api, "Entrega", _entrega(api, "healthcheck.yml"))

    assert [i["state"] for i in api.issues] == ["open"]


def test_una_entrega_retirada_no_cierra_aunque_el_paso_acabe_en_verde() -> None:
    """Deja de esperar porque entró otro commit, no porque hubiera hueco: no migró."""
    api = _GitHub()
    gate.sincronizar(api, "Migrar", _run(1, "failure"))

    api.migrar = "success"
    api.aviso = "Entrega retirada sin migrar"
    gate.sincronizar(api, "Entrega", _entrega(api, "healthcheck.yml"))

    assert [i["state"] for i in api.issues] == ["open"]


def test_el_titulo_de_una_entrega_retirada_es_el_que_escriben_los_scripts() -> None:
    for nombre in ("esperar_plano_de_datos.py", "entregas.py"):
        fuente = (_WORKFLOWS.parents[1] / "scripts" / nombre).read_text(encoding="utf-8")
        assert f'"{gate.RETIRADA} sin ' in fuente, nombre


def test_un_rojo_sin_jobs_se_cierra_con_cualquier_verde_posterior() -> None:
    cuerpo = "- Último rojo: 2026-12-02 · https://x/2\n\n- Sin anotación de error."

    assert gate.paso_en_verde(_GitHub(), 3, cuerpo)
    assert not gate.paso_en_verde(_GitHub(), 1, cuerpo)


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
