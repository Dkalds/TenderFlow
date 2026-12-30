"""Lo que ya decidió alguien no lo deshace la entrega siguiente (ADR-042).

GitHub y la API son dobles; el historial de git es uno de verdad, en ``tmp_path``.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from db import schema_revision
from scripts import avisar_entrega, entregas, esperar_plano_de_datos, plan_entrega

_REPO = "o/r"
_PLAN = "2026-01-10T12:00:00+00:00"


class _GitHub:
    """La parte de la API de Actions que se lee, servida por ``entregas.salida``."""

    def __init__(self) -> None:
        self.runs: dict[str, list[dict[str, Any]]] = {"entrega.yml": [], "deploy.yml": []}
        self.jobs: dict[int, list[dict[str, Any]]] = {}
        self.anotaciones: dict[int, list[str]] = {}
        self.punta = ""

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
        }
        self.runs[workflow].insert(0, base | campos)
        self.jobs[numero] = [{"id": numero * 100 + i, **j} for i, j in enumerate(jobs)]
        return numero

    def salida(self, *orden: str) -> str:
        if orden[0] == "git":
            return f"{self.punta}\trefs/heads/master\n"
        partes = orden[2].split("?")[0].split("/")
        if partes[4] == "workflows":
            return json.dumps({"workflow_runs": self.runs.get(partes[5], [])})
        if partes[3] == "check-runs":
            return json.dumps([{"message": m} for m in self.anotaciones.get(int(partes[4]), [])])
        return json.dumps({"jobs": self.jobs[int(partes[5])]})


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


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> _GitHub:
    doble = _GitHub()
    monkeypatch.setattr(entregas, "salida", doble.salida)
    monkeypatch.setattr(esperar_plano_de_datos, "salida", doble.salida)
    monkeypatch.setenv("GITHUB_REPOSITORY", _REPO)
    return doble


# ── El plan tras una vuelta atrás ────────────────────────────────────────────


class _Historia:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz
        self._git("init", "-q")

    def _git(self, *orden: str) -> str:
        identidad = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        return subprocess.run(
            ["git", "-C", str(self.raiz), *identidad, "-c", "commit.gpgsign=false", *orden],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(self, ruta: str) -> str:
        fichero = self.raiz / ruta
        fichero.parent.mkdir(exist_ok=True)
        with fichero.open("a", encoding="utf-8") as f:
            f.write("cambio\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--no-gpg-sign", "-m", ruta)
        return self._git("rev-parse", "HEAD")


@pytest.fixture
def historia(tmp_path: Path) -> _Historia:
    return _Historia(tmp_path)


def _planificar(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, raiz: Path, commit: str, servido: str
) -> plan_entrega.Plan:
    github.punta = commit
    monkeypatch.setattr(plan_entrega, "commit_servido", lambda _b: servido)
    monkeypatch.setattr(plan_entrega, "commit_del_checkout", lambda: commit)
    for nombre in ("rutas_cambiadas", "es_anterior"):
        original = getattr(plan_entrega, nombre)
        monkeypatch.setattr(plan_entrega, nombre, partial(original, raiz=raiz))
    cabezas = schema_revision.revisiones_repo()[0]
    monkeypatch.setattr(schema_revision, "revisiones_aplicadas", lambda: cabezas)
    return plan_entrega.planificar(commit, "https://api.example.com")[0]


def test_tras_una_vuelta_atras_un_push_de_docs_no_redespliega_lo_malo(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    a, b, c = (historia.commit(r) for r in ("services/a.py", "services/malo.py", "docs/x.md"))
    github.run("entrega.yml", a, _VERIFICADO)
    github.run("entrega.yml", b, _DESHECHO, conclusion="failure")

    plan = _planificar(monkeypatch, github, historia.raiz, c, servido=a)
    assert plan.accion == "nada"
    assert b[:12] in plan.motivo


def test_tras_una_vuelta_atras_automatica_un_cambio_de_codigo_se_intenta(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    """Puede ser el arreglo, y si no lo es el smoke que echó a B lo vuelve a echar."""
    a, b, c = (historia.commit(r) for r in ("services/a.py", "services/malo.py", "services/b.py"))
    github.run("entrega.yml", b, _DESHECHO, conclusion="failure")

    plan = _planificar(monkeypatch, github, historia.raiz, c, servido=a)
    assert (plan.accion, plan.anterior, plan.servido) == ("entregar", a, a)


def test_tras_una_vuelta_atras_a_mano_la_entrega_espera_a_una_persona(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    a, b, c = (historia.commit(r) for r in ("services/a.py", "services/malo.py", "services/b.py"))
    github.run("entrega.yml", b, _VERIFICADO)
    github.run("deploy.yml", c, _VERIFICADO, display_title=f"Deploy de {a} (vuelta atrás)")
    # Una entrega posterior que ya se paró no tapa lo que pasó.
    parada = [{"name": entregas.JOB_PLAN, "conclusion": "failure", "steps": []}]
    github.run("entrega.yml", c, parada, conclusion="failure")

    plan = _planificar(monkeypatch, github, historia.raiz, c, servido=a)
    assert plan.accion == "parar"
    assert "a mano" in plan.motivo


def test_un_deploy_a_mano_del_arreglo_reanuda_la_entrega(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    rutas = ("services/a.py", "services/malo.py", "services/arreglo.py", "services/b.py")
    _a, b, arreglo, d = (historia.commit(r) for r in rutas)
    github.run("entrega.yml", b, _VERIFICADO)
    github.run("deploy.yml", d, _VERIFICADO, display_title=f"Deploy de {arreglo}")

    assert _planificar(monkeypatch, github, historia.raiz, d, servido=arreglo).accion == "entregar"


def test_un_deploy_que_render_no_acepto_no_cuenta_como_retirado(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    a, b, c = (historia.commit(r) for r in ("services/a.py", "services/b.py", "docs/x.md"))
    github.run("entrega.yml", a, _VERIFICADO)
    rechazado = [_job("Desplegar", "failure", deploy="failure", smoke="skipped")]
    github.run("entrega.yml", b, rechazado, conclusion="failure")

    assert _planificar(monkeypatch, github, historia.raiz, c, servido=a).accion == "entregar"


def test_sin_poder_leer_el_historial_no_se_despliega(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, historia: _Historia
) -> None:
    a, b = (historia.commit(r) for r in ("services/a.py", "services/b.py"))

    def sin_github(_repo: str) -> None:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(plan_entrega, "ultimo_intento", sin_github)
    assert _planificar(monkeypatch, github, historia.raiz, b, servido=a).accion == "parar"


# ── Justo antes de migrar y de desplegar ─────────────────────────────────────

_COMMIT = "a" * 40
_SERVIDO = "b" * 40


def _cli(monkeypatch: pytest.MonkeyPatch, github: _GitHub, servido: str, *extra: str) -> int:
    github.punta = github.punta or _COMMIT
    monkeypatch.setattr(entregas, "commit_servido", lambda _b: servido)
    return entregas.main(["--desde", _PLAN, *extra])


_DEL_PLAN = ("--commit", _COMMIT, "--servido", _SERVIDO)


def test_si_nada_cambio_se_despliega(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.run("deploy.yml", _COMMIT, _VERIFICADO, created_at="2026-01-10T11:59:59Z")
    assert _cli(monkeypatch, github, _SERVIDO, *_DEL_PLAN) == 0
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("punta", "servido", "a_mano"),
    [("c" * 40, _SERVIDO, False), (_COMMIT, "c" * 40, False), (_COMMIT, _SERVIDO, True)],
    ids=["master avanzó", "la API ya sirve otro commit", "alguien desplegó a mano"],
)
def test_la_entrega_se_retira_si_lo_planeado_ya_no_vale(
    monkeypatch: pytest.MonkeyPatch,
    github: _GitHub,
    capsys: pytest.CaptureFixture[str],
    punta: str,
    servido: str,
    a_mano: bool,
) -> None:
    github.punta = punta
    if a_mano:
        en_cola = {"status": "queued", "conclusion": None, "created_at": "2026-01-10T12:30:00Z"}
        github.run("deploy.yml", _COMMIT, [], **en_cola)
    assert _cli(monkeypatch, github, servido, *_DEL_PLAN) == 0
    assert capsys.readouterr().out == "retirada=true\n"


def test_una_vuelta_atras_solo_cede_ante_un_deploy_a_mano(
    monkeypatch: pytest.MonkeyPatch, github: _GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.punta = "c" * 40  # master avanzó: hay que volver igual
    _cli(monkeypatch, github, "c" * 40)
    assert capsys.readouterr().out == ""
    github.run("deploy.yml", _COMMIT, [], created_at="2026-01-10T12:30:00Z")
    _cli(monkeypatch, github, "c" * 40)
    assert capsys.readouterr().out == "retirada=true\n"


def test_no_se_migra_si_alguien_desplego_a_mano_durante_la_espera(
    github: _GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.punta = _COMMIT
    orden = ["--minutos", "0", "--commit", _COMMIT, "--desde", _PLAN]
    assert esperar_plano_de_datos.main(orden) == 0
    assert capsys.readouterr().out == ""
    github.run("deploy.yml", _COMMIT, [], created_at="2026-01-10T12:30:00Z")
    assert esperar_plano_de_datos.main(orden) == 0
    assert capsys.readouterr().out == "superada=true\n"


# ── Un correo por motivo ─────────────────────────────────────────────────────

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


def _parada(github: _GitHub, motivo: str) -> None:
    plan = {"name": entregas.JOB_PLAN, "conclusion": "failure", "steps": []}
    run = github.run("entrega.yml", _COMMIT, [plan], conclusion="failure")
    github.anotaciones[run * 100] = ["otra cosa", f"{motivo}. A mano:\ngh workflow run"]


def test_la_segunda_parada_por_lo_mismo_no_manda_correo(
    github: _GitHub, correos: list[str]
) -> None:
    assert avisar_entrega.main() == 0
    assert len(correos) == 1
    _parada(github, _MOTIVO)
    # Un push de docs en medio, que no entregó nada, no reinicia la cuenta.
    github.run("entrega.yml", _COMMIT, [{"name": entregas.JOB_PLAN, "conclusion": "success"}])
    assert avisar_entrega.main() == 0
    assert len(correos) == 1


def test_se_vuelve_a_avisar_si_cambia_el_motivo_o_hubo_una_entrega(
    github: _GitHub, correos: list[str]
) -> None:
    _parada(github, "la BD tiene migraciones que este commit no conoce")
    avisar_entrega.main()
    _parada(github, _MOTIVO)
    github.run("entrega.yml", _COMMIT, _VERIFICADO)
    avisar_entrega.main()
    assert len(correos) == 2


# ── Desde cuándo está algo en producción (ADR-047) ───────────────────────────


def test_que_ha_servido_produccion_en_los_ultimos_dias(github: _GitHub) -> None:
    ahora = datetime(2026, 1, 20, tzinfo=UTC)  # el límite de 7 días es el día 13

    def desplegar(workflow: str, commit: str, dia: int, job: Any, **campos: Any) -> None:
        hora = f"2026-01-{dia}T10:00:00Z"
        github.run(
            workflow, commit, [job | {"completed_at": hora}],
            run_started_at=hora, created_at=hora, **campos,
        )  # fmt: skip

    assert entregas.en_produccion_desde(_REPO, 7, ahora) is None
    viejo, malo, vuelta = "a" * 40, "b" * 40, "c" * 40
    desplegar("entrega.yml", viejo, 11, _VERIFICADO[0])
    desplegar("entrega.yml", malo, 12, _DESHECHO[0], conclusion="failure")
    assert entregas.en_produccion_desde(_REPO, 7, ahora) == [viejo]
    # Una entrega de esta semana desciende de lo que servía; una vuelta a mano, no.
    desplegar("entrega.yml", malo, 15, _VERIFICADO[0])
    desplegar(
        "deploy.yml", malo, 16, _VERIFICADO[0], display_title=f"Deploy de {vuelta} (vuelta atrás)"
    )
    assert entregas.en_produccion_desde(_REPO, 7, ahora) == [viejo, vuelta]


def test_si_no_se_sabe_si_se_aviso_se_avisa(
    monkeypatch: pytest.MonkeyPatch, correos: list[str]
) -> None:
    def sin_github(*_orden: str) -> str:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(entregas, "salida", sin_github)
    avisar_entrega.main()
    assert len(correos) == 1
