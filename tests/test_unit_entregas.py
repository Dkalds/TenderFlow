"""Lo que ya decidió alguien no lo deshace la entrega siguiente (ADR-042).

GitHub y la API son dobles; el historial de git es uno de verdad, en ``tmp_path``.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from db import schema_revision
from scripts import avisar_entrega, entregas, esperar_plano_de_datos, plan_entrega

_PLAN = "2026-01-10T12:00:00+00:00"
_TRAS_EL_PLAN = "2026-01-10T12:30:00Z"


class _GitHub:
    """La parte de la API de Actions que se lee, servida por ``entregas.salida``."""

    def __init__(self) -> None:
        self.runs: dict[str, list[dict[str, Any]]] = {"entrega.yml": [], "deploy.yml": []}
        self.jobs: dict[int, list[dict[str, Any]]] = {}
        self.anotaciones: dict[int, list[str]] = {}
        self.punta = ""
        self.webs: list[tuple[str, str]] = []

    def web(self, commit: str, estado: str = "success") -> None:
        """Un despliegue de producción de Vercel, más nuevo que los anteriores."""
        self.webs.insert(0, (commit, estado))

    def run(self, workflow: str, commit: str, jobs: list[dict[str, Any]], **campos: Any) -> int:
        """Añade un run más nuevo que los anteriores; devuelve su id."""
        numero = len(self.jobs) + 1
        hora = f"2026-01-10T{numero:02d}:00:00Z"
        base = {
            "id": numero,
            "name": workflow,
            "status": "completed",
            "conclusion": "success",
            "display_title": "Entrega",
            "head_sha": commit,
            "run_started_at": hora,
            "created_at": hora,
            "html_url": f"https://github.example/{numero}",
            "event": "workflow_run" if workflow == "entrega.yml" else "workflow_dispatch",
        }
        self.runs[workflow].insert(0, base | campos)
        self.jobs[numero] = [{"id": numero * 100 + i, **j} for i, j in enumerate(jobs)]
        return numero

    def salida(self, *orden: str) -> str:
        if orden[0] == "git":
            return f"{self.punta}\trefs/heads/master\n"
        partes = orden[2].split("?")[0].split("/")
        if partes[3:] == ["deployments"]:
            return json.dumps([{"id": i, "sha": sha} for i, (sha, _) in enumerate(self.webs)])
        if partes[3] == "deployments":
            return json.dumps([{"state": self.webs[int(partes[4])][1]}])
        if partes[4] == "workflows":
            pedido = re.search(r"&event=(\w+)", orden[2])
            runs = [
                r for r in self.runs.get(partes[5], []) if pedido is None or r["event"] == pedido[1]
            ]
            return json.dumps({"workflow_runs": runs})
        if partes[3] == "check-runs":
            return json.dumps([{"message": m} for m in self.anotaciones.get(int(partes[4]), [])])
        return json.dumps({"jobs": self.jobs[int(partes[5])]})


def _sin_github(*_orden: str) -> Any:
    raise subprocess.CalledProcessError(1, "gh")


def _job(nombre: str, conclusion: str, *, deploy: str = "success", smoke: str = "success") -> Any:
    pasos = {entregas.PASO_DEPLOY: deploy, entregas.PASO_SMOKE: smoke}
    return {
        "name": f"{nombre} / Disparar deploy y verificar",
        "conclusion": conclusion,
        "steps": [{"name": n, "conclusion": c} for n, c in pasos.items()],
    }


_VERIFICADO = [_job("Desplegar", "success")]
_DESHECHO = [
    _job("Desplegar", "failure", smoke="failure"),
    _job(entregas.JOB_VOLVER, "success"),
]
_PARADO = [{"name": entregas.JOB_PLAN, "conclusion": "failure", "steps": []}]


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> _GitHub:
    doble = _GitHub()
    monkeypatch.setattr(entregas, "salida", doble.salida)
    monkeypatch.setattr(esperar_plano_de_datos, "salida", doble.salida)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    return doble


@pytest.fixture
def commits(tmp_path: Path) -> Callable[..., list[str]]:
    """Un commit por ruta, en un repositorio de verdad."""

    def git(*orden: str) -> str:
        identidad = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        return subprocess.run(
            ["git", "-C", str(tmp_path), *identidad, "-c", "commit.gpgsign=false", *orden],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(ruta: str) -> str:
        fichero = tmp_path / ruta
        fichero.parent.mkdir(exist_ok=True)
        fichero.write_text("cambio\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "--no-gpg-sign", "-m", ruta)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return lambda *rutas: [commit(ruta) for ruta in rutas]


@pytest.fixture
def planificar(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, tmp_path: Path
) -> Callable[..., plan_entrega.Plan]:
    """El plan de entregar ``commit``, la punta de master, con la API sirviendo ``servido``."""
    for nombre in ("rutas_cambiadas", "es_anterior"):
        original = getattr(plan_entrega, nombre)
        monkeypatch.setattr(plan_entrega, nombre, partial(original, raiz=tmp_path))
    cabezas = schema_revision.revisiones_repo()[0]
    monkeypatch.setattr(schema_revision, "revisiones_aplicadas", lambda: cabezas)

    def _planificar(commit: str, servido: str) -> plan_entrega.Plan:
        github.punta = commit
        monkeypatch.setattr(plan_entrega, "commit_servido", lambda _b: servido)
        monkeypatch.setattr(plan_entrega, "commit_del_checkout", lambda: commit)
        return plan_entrega.planificar(commit, "https://api.example.com")[0]

    return _planificar


def test_tras_una_vuelta_atras_un_push_de_docs_no_redespliega_lo_malo(github, commits, planificar):
    a, b, c = commits("services/a.py", "services/malo.py", "docs/x.md")
    github.run("entrega.yml", a, _VERIFICADO)
    github.run("entrega.yml", b, _DESHECHO, conclusion="failure")

    plan = planificar(c, servido=a)
    assert plan.accion == "nada"
    assert b[:12] in plan.motivo


def test_tras_una_vuelta_atras_automatica_un_cambio_de_codigo_se_intenta(
    github, commits, planificar
):
    """Puede ser el arreglo, y si no lo es el smoke que echó a B lo vuelve a echar."""
    a, b, c = commits("services/a.py", "services/malo.py", "services/b.py")
    github.run("entrega.yml", b, _DESHECHO, conclusion="failure")

    plan = planificar(c, servido=a)
    assert (plan.accion, plan.anterior, plan.servido) == ("entregar", a, a)


def test_tras_una_vuelta_atras_a_mano_la_entrega_espera_a_una_persona(github, commits, planificar):
    a, b, c = commits("services/a.py", "services/malo.py", "services/b.py")
    github.run("entrega.yml", b, _VERIFICADO)
    github.run("deploy.yml", c, _VERIFICADO, display_title=f"Deploy de {a} (vuelta atrás)")
    # Una entrega posterior que ya se paró no tapa lo que pasó.
    github.run("entrega.yml", c, _PARADO, conclusion="failure")

    plan = planificar(c, servido=a)
    assert plan.accion == "parar"
    assert "a mano" in plan.motivo


def test_un_deploy_a_mano_del_arreglo_reanuda_la_entrega(github, commits, planificar):
    _a, b, arreglo, d = commits(
        "services/a.py", "services/malo.py", "services/arreglo.py", "services/b.py"
    )
    github.run("entrega.yml", b, _VERIFICADO)
    github.run("deploy.yml", d, _VERIFICADO, display_title=f"Deploy de {arreglo}")

    assert planificar(d, servido=arreglo).accion == "entregar"


def test_un_deploy_que_render_no_acepto_no_cuenta_como_retirado(github, commits, planificar):
    a, b, c = commits("services/a.py", "services/b.py", "docs/x.md")
    github.run("entrega.yml", a, _VERIFICADO)
    rechazado = [_job("Desplegar", "failure", deploy="failure", smoke="skipped")]
    github.run("entrega.yml", b, rechazado, conclusion="failure")

    assert planificar(c, servido=a).accion == "entregar"


def test_el_run_de_un_pr_no_cuenta_como_entrega(github, commits, planificar):
    """Una entrega es del evento con el que despliega su workflow."""
    a, b = commits("services/a.py", "services/b.py")
    github.run("entrega.yml", a, _VERIFICADO)
    falso = {"event": "pull_request", "display_title": f"Deploy de {b}"}
    github.run("entrega.yml", b, _VERIFICADO, **falso)

    assert planificar(b, servido=a).accion == "entregar"


# Pedir la web a Vercel


@pytest.fixture
def pide_web(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., bool]:
    """Si entregar ``commit`` pide la web, con el plan que se le diga."""
    original = plan_entrega.rutas_cambiadas
    monkeypatch.setattr(plan_entrega, "rutas_cambiadas", partial(original, raiz=tmp_path))
    monkeypatch.setattr(plan_entrega, "sin_configurar", lambda _e: [])
    monkeypatch.setenv("SMOKE_BASE_URL", "https://api.example.com")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def _pide(capsys: Any, commit: str, accion: str = "nada", web: bool = True) -> bool:
        plan = plan_entrega.Plan(accion, "motivo", web=web)
        monkeypatch.setattr(plan_entrega, "planificar", lambda _c, _b: (plan, []))
        plan_entrega.main(["--commit", commit])
        salida = dict(linea.split("=", 1) for linea in capsys.readouterr().out.splitlines())
        return {"true": True, "false": False}[salida["pedir_web"]]

    return _pide


def test_la_web_se_pide_solo_si_cambio_desde_la_publicada(github, commits, pide_web, capsys):
    a, b, c, d = commits("web/a.ts", "services/b.py", "web/ñ.ts", "docs/x.md")
    github.web(a)
    assert pide_web(capsys, a) is False
    assert pide_web(capsys, b) is False
    assert pide_web(capsys, c) is True
    # La de C no llegó a publicarse: la pide el siguiente, aunque no toque la web.
    github.web(c, "failure")
    assert pide_web(capsys, d) is True
    github.web(c)
    assert pide_web(capsys, d) is False


def test_la_web_se_pide_mientras_se_despliega_la_api_y_no_si_no_va_a_publicarse(
    github, commits, pide_web, capsys
):
    a, b = commits("services/a.py", "web/b.ts")
    github.web(a)
    assert pide_web(capsys, b, "entregar", web=False) is True
    # Parada, superada o tras una vuelta atrás: gastaría un despliegue que nadie vería.
    assert pide_web(capsys, b, "parar", web=False) is False
    assert pide_web(capsys, b, "nada", web=False) is False


def test_sin_saber_que_web_esta_publicada_se_pide(monkeypatch, github, commits, pide_web, capsys):
    (a,) = commits("services/a.py")
    assert pide_web(capsys, a) is True  # ninguna publicada
    monkeypatch.setattr(entregas, "salida", _sin_github)
    assert pide_web(capsys, a) is True


def test_sin_poder_leer_el_historial_no_se_despliega(monkeypatch, commits, planificar):
    a, b = commits("services/a.py", "services/b.py")
    monkeypatch.setattr(plan_entrega, "ultimo_intento", _sin_github)
    assert planificar(b, servido=a).accion == "parar"


# Justo antes de migrar y de desplegar.
_COMMIT = "a" * 40
_SERVIDO = "b" * 40
_OTRO = "c" * 40
_DEL_PLAN = ("--commit", _COMMIT, "--servido", _SERVIDO)


@pytest.fixture
def comprobar(monkeypatch, github, capsys) -> Callable[..., str]:
    """Lo que escribe la comprobación previa al deploy, que nunca falla."""
    github.punta = _COMMIT

    def _comprobar(servido: str, *extra: str) -> str:
        monkeypatch.setattr(entregas, "commit_servido", lambda _b: servido)
        assert entregas.main(["--desde", _PLAN, *extra]) == 0
        return str(capsys.readouterr().out)

    return _comprobar


def test_si_nada_cambio_se_despliega(github, comprobar):
    github.run("deploy.yml", _COMMIT, _VERIFICADO, created_at="2026-01-10T11:59:59Z")
    assert comprobar(_SERVIDO, *_DEL_PLAN) == ""


@pytest.mark.parametrize(
    ("punta", "servido", "a_mano"),
    [(_OTRO, _SERVIDO, False), (_COMMIT, _OTRO, False), (_COMMIT, _SERVIDO, True)],
    ids=["master avanzó", "la API ya sirve otro commit", "alguien desplegó a mano"],
)
def test_la_entrega_se_retira_si_lo_planeado_ya_no_vale(github, comprobar, punta, servido, a_mano):
    github.punta = punta
    if a_mano:
        en_cola = {"status": "queued", "conclusion": None, "created_at": _TRAS_EL_PLAN}
        github.run("deploy.yml", _COMMIT, [], **en_cola)
    assert comprobar(servido, *_DEL_PLAN) == "retirada=true\n"


def test_una_vuelta_atras_solo_cede_ante_un_deploy_a_mano(github, comprobar):
    github.punta = _OTRO  # master avanzó: hay que volver igual
    assert comprobar(_OTRO) == ""
    github.run("deploy.yml", _COMMIT, [], created_at=_TRAS_EL_PLAN)
    assert comprobar(_OTRO) == "retirada=true\n"


def test_no_se_migra_si_alguien_desplego_a_mano_durante_la_espera(github, capsys):
    github.punta = _COMMIT
    orden = ["--minutos", "0", "--commit", _COMMIT, "--desde", _PLAN]
    assert esperar_plano_de_datos.main(orden) == 0
    assert capsys.readouterr().out == ""
    github.run("deploy.yml", _COMMIT, [], created_at=_TRAS_EL_PLAN)
    assert esperar_plano_de_datos.main(orden) == 0
    assert capsys.readouterr().out == "superada=true\n"


def test_que_ha_servido_produccion_en_los_ultimos_dias(github):
    """Desde cuándo está algo en producción (ADR-047)."""
    ahora = datetime(2026, 1, 20, tzinfo=UTC)  # el límite de 7 días es el día 13

    def desplegar(workflow: str, commit: str, dia: int, job: Any, **campos: Any) -> None:
        hora = f"2026-01-{dia}T10:00:00Z"
        jobs = [job | {"completed_at": hora}]
        github.run(workflow, commit, jobs, run_started_at=hora, created_at=hora, **campos)

    def servidos() -> list[str] | None:
        return entregas.en_produccion_desde("o/r", 7, ahora)

    assert servidos() is None
    viejo, malo, vuelta = _COMMIT, _SERVIDO, _OTRO
    desplegar("entrega.yml", viejo, 11, _VERIFICADO[0])
    desplegar("entrega.yml", malo, 12, _DESHECHO[0], conclusion="failure")
    assert servidos() == [viejo]
    # Una entrega de esta semana desciende de lo que servía; una vuelta a mano, no.
    desplegar("entrega.yml", malo, 15, _VERIFICADO[0])
    a_mano = f"Deploy de {vuelta} (vuelta atrás)"
    desplegar("deploy.yml", malo, 16, _VERIFICADO[0], display_title=a_mano)
    assert servidos() == [viejo, vuelta]


# Un correo por motivo.
_MOTIVO = "migración que no puede aplicarse sola: v3_borrado (borra: drop table t)"


@pytest.fixture
def correos(monkeypatch: pytest.MonkeyPatch, github: _GitHub) -> list[str]:
    enviados: list[str] = []
    monkeypatch.setattr(
        "observability.alerts.notify", lambda _nivel, titulo, **_k: enviados.append(titulo)
    )
    plan = {"result": "failure", "outputs": {"accion": "parar", "motivo": _MOTIVO}}
    monkeypatch.setenv("RESULTADOS", json.dumps({"plan": plan}))
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    return enviados


def _parada(github: _GitHub, motivo: str, **campos: Any) -> None:
    run = github.run("entrega.yml", _COMMIT, _PARADO, conclusion="failure", **campos)
    github.anotaciones[run * 100] = ["otra cosa", f"{motivo}. A mano:\ngh workflow run"]


def test_la_segunda_parada_por_lo_mismo_no_manda_correo(github, correos):
    assert avisar_entrega.main() == 0
    assert len(correos) == 1
    _parada(github, _MOTIVO)
    # Un push de docs en medio, que no entregó nada, no reinicia la cuenta.
    github.run("entrega.yml", _COMMIT, [{"name": entregas.JOB_PLAN, "conclusion": "success"}])
    assert avisar_entrega.main() == 0
    assert len(correos) == 1


def test_se_vuelve_a_avisar_si_cambia_el_motivo_o_hubo_una_entrega(github, correos):
    _parada(github, "la BD tiene migraciones que este commit no conoce")
    avisar_entrega.main()
    _parada(github, _MOTIVO)
    github.run("entrega.yml", _COMMIT, _VERIFICADO)
    avisar_entrega.main()
    assert len(correos) == 2


def test_el_run_de_un_pr_no_calla_el_correo(github, correos):
    _parada(github, _MOTIVO, event="pull_request")
    avisar_entrega.main()
    assert len(correos) == 1


def test_si_no_se_sabe_si_se_aviso_se_avisa(monkeypatch, correos):
    monkeypatch.setattr(entregas, "salida", _sin_github)
    avisar_entrega.main()
    assert len(correos) == 1
