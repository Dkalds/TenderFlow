"""Tests de scheduler/jobs/daily_atom.py — el carril diario completo (ADR-012, ADR-033).

Lo que se fija es lo que el plano de cron del worker promete al sustituir a
``scrape-daily.yml``: la misma pasada, en el mismo orden y con el mismo
aislamiento entre fuentes.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import textwrap
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import pytest
import yaml

from scheduler import dlq_retry, respaldo_zip_placsp
from scheduler.jobs import daily_atom
from scheduler.jobs.daily_atom import CONECTORES, Conector
from scraper import atom_live
from scraper.connectors import sindicacion_placsp, watched_company_awards

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "scrape-daily.yml"
_INGESTA = "scheduler.pipeline_runs.run_daily_pipeline"
_CIERRE = "scheduler.pipeline_runs.run_post_ingestion_only"
_SALUD = "scheduler.healthcheck.comprobar_y_alertar"


@dataclass(frozen=True)
class _Falso(Conector):
    """Conector de mentira: en vez de importar un módulo, ejecuta ``accion``."""

    accion: Callable[[], object]

    def ejecutar(self) -> object:
        return self.accion()


def _falso(nombre: str, accion: Callable[[], object], presupuesto_s: float = 5) -> _Falso:
    return _Falso(nombre, f"tests.{nombre}", presupuesto_s, accion)


def _revienta(**_: object) -> NoReturn:
    raise RuntimeError("roto a propósito")


@pytest.fixture
def orden(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sustituye ingesta, cierre y healthcheck por apuntes en orden de llamada."""
    orden: list[str] = []

    def _ingesta(*, con_cierre: bool) -> dict[str, Any]:
        orden.append(f"ingesta(con_cierre={con_cierre})")
        return {"ingestion_result": {"status": "ok"}, "steps": {}}

    def _cierre(*, lane: str) -> dict[str, Any]:
        orden.append(f"cierre({lane})")
        return {"status": "ok", "steps": {}}

    def _salud() -> dict[str, Any]:
        orden.append("healthcheck")
        return {"status": "healthy"}

    monkeypatch.setattr(_INGESTA, _ingesta)
    monkeypatch.setattr(_CIERRE, _cierre)
    monkeypatch.setattr(_SALUD, _salud)
    daily_atom._hilos.clear()
    return orden


# ── La pasada ───────────────────────────────────────────────────────────────


def test_la_pasada_sigue_el_orden_del_workflow_aunque_falle_un_conector(orden: list[str]) -> None:
    """El cierre va detrás de los conectores para que la vista pública, los
    agregados y las alertas incluyan su corpus del ciclo."""
    resumen = daily_atom.run(
        conectores=[
            _falso("uno", lambda: orden.append("uno")),
            _falso("roto", _revienta),
            _falso("dos", lambda: orden.append("dos")),
        ]
    )

    assert orden == ["ingesta(con_cierre=False)", "uno", "dos", "cierre(daily)", "healthcheck"]
    assert resumen == {
        "ingesta": "ok",
        "conectores": {"uno": "success", "roto": "error", "dos": "success"},
        "cierre": "ok",
        "healthcheck": "healthy",
    }


@pytest.mark.parametrize(
    ("resultado", "esperado"),
    [
        (SimpleNamespace(errores=3), "error"),  # ConnectorRunResult con errores
        (SimpleNamespace(errores=0), "success"),
        ({"errores": 2}, "error"),  # una pasada que suma otras devuelve un dict
        ({"errores": 0}, "success"),
        (None, "success"),  # fuente apagada, o sin NIF vigilados
    ],
)
def test_el_estado_sale_de_los_errores_que_declara_la_pasada(
    orden: list[str], resultado: object, esperado: str
) -> None:
    """Es el código de salida de cada CLI: 1 en cuanto hay un error."""
    resumen = daily_atom.run(conectores=[_falso("fuente", lambda: resultado)])
    assert resumen["conectores"] == {"fuente": esperado}


@pytest.mark.parametrize(
    ("roto", "corren"),
    [
        (_INGESTA, ["ted", "cierre(daily)", "healthcheck"]),
        (_CIERRE, ["ingesta(con_cierre=False)", "ted", "healthcheck"]),
    ],
    ids=["ingesta", "cierre"],
)
def test_si_la_ingesta_o_el_cierre_lanzan_corre_el_resto_y_se_relanza_al_final(
    orden: list[str], monkeypatch: pytest.MonkeyPatch, roto: str, corren: list[str]
) -> None:
    """``!cancelled()`` en el workflow."""
    monkeypatch.setattr(roto, _revienta)

    with pytest.raises(RuntimeError, match="roto a propósito"):
        daily_atom.run(conectores=[_falso("ted", lambda: orden.append("ted"))])

    assert orden == corren


def test_una_ingesta_con_status_de_error_no_se_relanza(
    orden: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La pipeline ya avisó; relanzar duplicaría el correo y activaría el backoff."""
    monkeypatch.setattr(
        _INGESTA, lambda *, con_cierre: {"ingestion_result": {"status": "error_fetch"}}
    )

    assert daily_atom.run(conectores=[])["ingesta"] == "error_fetch"
    assert orden == ["cierre(daily)", "healthcheck"]


def test_un_healthcheck_roto_no_tapa_el_resultado(
    orden: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_SALUD, _revienta)

    assert daily_atom.run(conectores=[])["healthcheck"] == "error"


# ── Presupuesto y solape ────────────────────────────────────────────────────


def test_un_conector_colgado_agota_su_presupuesto_y_el_cierre_no_lo_espera(
    orden: list[str],
) -> None:
    suelta = threading.Event()
    colgado = _falso("colgado", lambda: suelta.wait(5), presupuesto_s=0.05)
    try:
        assert daily_atom.run(conectores=[colgado])["conectores"] == {"colgado": "timeout"}
        assert orden[-2:] == ["cierre(daily)", "healthcheck"]
        # La pasada siguiente no le apila otro hilo encima mientras siga vivo.
        assert daily_atom.run(conectores=[colgado])["conectores"] == {"colgado": "skipped"}
    finally:
        suelta.set()
        daily_atom._hilos["colgado"].join(5)


def test_un_conector_que_termino_vuelve_a_correr(orden: list[str]) -> None:
    sano = _falso("sano", lambda: orden.append("sano"))
    daily_atom.run(conectores=[sano])
    daily_atom.run(conectores=[sano])
    assert orden.count("sano") == 2


# ── Paridad con scrape-daily.yml ────────────────────────────────────────────


@pytest.fixture(scope="module")
def steps() -> list[dict[str, Any]]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return list(workflow["jobs"]["scrape"]["steps"])


def test_los_conectores_son_los_del_workflow(steps: list[dict[str, Any]]) -> None:
    """Mismos conectores, mismo orden y mismo presupuesto que ``scrape-daily.yml``.

    Si alguien añade un conector al workflow y no aquí, el cutover lo apagaría
    en silencio: es exactamente el fallo que este job vino a corregir.
    """
    prefijo = "python -m "
    del_workflow = [
        (s["id"], s["run"].strip().removeprefix(prefijo), int(s["timeout-minutes"]) * 60)
        for s in steps
        if str(s.get("run", "")).strip().startswith(f"{prefijo}scraper.connectors.")
    ]
    assert [(c.nombre, c.modulo, c.presupuesto_s) for c in CONECTORES] == del_workflow


def test_el_recorrido_del_atom_acaba_antes_que_su_step(steps: list[dict[str, Any]]) -> None:
    """Cada lector del ATOM para solo, con tiempo para escribir, antes de que GitHub lo mate.

    Un step muerto no guarda cursor ni escribe lo leído, así que la pasada
    siguiente vuelve a empezar. Los márgenes son lo medido en los logs: 5 min de
    escritura y cierre del pool, 15 del ZIP de dos meses, 3 de escritura en
    agregadas y 18 de cierre sin reintentos, más 9 de los pasos que deciden solos.
    El cierre puede reintentar los tres lectores seguidos.
    """
    tope = {s.get("name"): int(s.get("timeout-minutes", 0)) * 60 for s in steps}
    placsp = tope["Run daily scraper"]
    por_conector = {c.nombre: c.presupuesto_s for c in CONECTORES}

    assert placsp > atom_live.PRESUPUESTO_S + 5 * 60
    assert placsp > respaldo_zip_placsp.PRESUPUESTO_ATOM_CON_RESPALDO_S + (5 + 15) * 60
    reintentos = (
        dlq_retry.PRESUPUESTO_ATOM_S
        + watched_company_awards.PRESUPUESTO_ATOM_S
        + sindicacion_placsp.PRESUPUESTO_ATOM_S
    )
    assert tope["Cierre de la pasada (pasos post-ingesta)"] > reintentos + (18 + 9) * 60
    assert por_conector["watched_awards"] > watched_company_awards.PRESUPUESTO_ATOM_S + 60
    for nombre in ("placsp_agregadas", "placsp_menores", "placsp_consultas"):
        assert por_conector[nombre] > sindicacion_placsp.PRESUPUESTO_ATOM_S + 3 * 60


def test_ted_corre_despues_de_las_plataformas_del_comprador() -> None:
    """Solo la pasada de TED empareja TED↔PLACSP/PSCP: la gemela tiene que estar ya en BD."""
    assert CONECTORES[-1].nombre == "ted"


@pytest.mark.parametrize("conector", CONECTORES, ids=lambda c: c.nombre)
def test_ejecutar_corre_sin_argumentos_y_no_cierra_el_pool(
    conector: Conector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El worker comparte el pool con la cola: ``close_pool()`` se la llevaría."""
    modulo = importlib.import_module(conector.modulo)
    ejecutar = modulo.ejecutar
    inspect.signature(ejecutar).bind()
    # ``Conector`` devuelve lo que devuelva el módulo: la pasada lo mira.
    resultado = object()
    monkeypatch.setattr(modulo, "ejecutar", lambda: resultado)
    assert conector.ejecutar() is resultado

    nodos = list(ast.walk(ast.parse(textwrap.dedent(inspect.getsource(ejecutar)))))
    usados = {n.id for n in nodos if isinstance(n, ast.Name)}
    usados |= {n.attr for n in nodos if isinstance(n, ast.Attribute)}
    usados |= {alias.name for n in nodos if isinstance(n, ast.ImportFrom) for alias in n.names}
    assert not usados & {"close_pool", "init_db"}
