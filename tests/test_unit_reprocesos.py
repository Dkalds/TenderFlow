"""Registro de reprocesos y su workflow, sin BD (scheduler/reprocesos.py)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scheduler import reprocesos
from shared.github_actions import eventos_de
from shared.reparaciones import REPARACIONES
from tests.workflows_comun import leer, runs_de_github, todos


@pytest.fixture()
def workflow() -> dict[Any, Any]:
    return leer("reprocesos.yml")


@pytest.mark.parametrize("reproceso", reprocesos.REPROCESOS, ids=lambda r: r.nombre)
def test_quien_cambia_una_regla_decide_si_sube_la_version(reproceso: reprocesos.Reproceso) -> None:
    actual = reprocesos.huella_de(reproceso)
    assert actual == reproceso.huella, (
        f"Cambió la regla de «{reproceso.nombre}» ({', '.join(reproceso.regla)}).\n"
        f'En scheduler/reprocesos.py, poné huella="{actual}". Si el cambio altera lo que '
        f"se escribe, subí además version a {reproceso.version + 1}: el workflow nocturno "
        "aplicará la regla nueva a lo ya guardado. Si no lo altera (un renombrado, por "
        "ejemplo), dejá la versión."
    )


def _una_regla(x: int) -> int:
    return x + 1


def _la_misma_regla_comentada(x: int) -> int:
    """Con docstring."""
    # y con un comentario
    return x + 1


def _otra_regla(x: int) -> int:
    return x + 2


def test_la_huella_ignora_comentarios_y_ve_el_codigo() -> None:
    def texto(nombre: str) -> str:
        return reprocesos._texto_de(f"{__name__}:{nombre}").replace(nombre, "f")

    assert texto("_una_regla") == texto("_la_misma_regla_comentada")
    assert texto("_una_regla") != texto("_otra_regla")


@pytest.mark.parametrize(
    ("nombre", "pieza", "nuevo"),
    [
        ("empresas", "shared.normalization._normalize_company", _una_regla),
        ("empresas", "shared.normalization.clasificar_nif", _una_regla),
        ("empresas", "shared.normalization.NIF_TEXTOS_DE_RELLENO", frozenset({"X"})),
        ("empresas", "shared.normalization._UTE_SPLIT_RE", re.compile("x")),
        ("criterio-precio", "scraper.codice_parser._SUBTIPO_CRITERIO_PRECIO", "9"),
        ("criterio-precio", "scraper.codice_parser._sin_acentos", _una_regla),
        ("reetiquetar-sap", "scraper.puerta_tecnologica.CPV_PREFIXES_TI", ("99",)),
        ("reetiquetar-sap", "config.keywords.es_ambigua", _una_regla),
        ("reetiquetar-sap", "services.tecnologias_diccionario.matches_technology", _una_regla),
    ],
)
def test_la_huella_ve_lo_que_la_regla_usa_por_dentro(
    monkeypatch: pytest.MonkeyPatch, nombre: str, pieza: str, nuevo: object
) -> None:
    (reproceso,) = (r for r in reprocesos.REPROCESOS if r.nombre == nombre)
    modulo, _, objeto = pieza.rpartition(".")
    assert f"{modulo}:{objeto}" in reprocesos.piezas_de(reproceso)
    monkeypatch.setattr(pieza, nuevo)
    assert reprocesos.huella_de(reproceso) != reproceso.huella


def test_los_reprocesos_no_repiten_nombre_y_se_estrenan_hechos() -> None:
    nombres = [r.nombre for r in reprocesos.REPROCESOS]
    assert len(nombres) == len(set(nombres))
    assert all(r.hecha_al_estrenar <= r.version for r in reprocesos.REPROCESOS)


def test_el_desplegable_del_workflow_ofrece_todos_los_reprocesos(workflow) -> None:
    entradas = workflow[True]["workflow_dispatch"]["inputs"]
    assert entradas["rehacer"]["options"] == ["", *(r.nombre for r in reprocesos.REPROCESOS)]


def test_el_workflow_deshace_solo_lo_que_guarda_un_diario(workflow) -> None:
    entradas = workflow[True]["workflow_dispatch"]["inputs"]
    assert entradas["deshacer"]["options"] == ["", *reprocesos.protegidas()]
    # Deshacer y seguir reparando en la misma pasada no tendría sentido.
    pasos = workflow["jobs"]["reprocesos"]["steps"]
    paso = next(s for s in pasos if "--presupuesto" in str(s.get("run", "")))
    deshacer, reparar = paso["run"].index("--deshacer"), paso["run"].index("--presupuesto")
    assert "exit 0" in paso["run"][deshacer:reparar]


def test_apagar_los_reprocesos_no_impide_deshacer(workflow) -> None:
    """Quien ve el daño los apaga primero, y entonces tiene que poder revertirlo."""
    jobs = workflow["jobs"]
    assert "(vars.REPROCESOS_ENABLED != 'false' || inputs.deshacer)" in jobs["puerta"]["if"]
    # Lanzado a mano, `turno` se omite, y el `success()` implícito saltaría también este.
    assert "!cancelled()" in jobs["reprocesos"]["if"]
    # Apagados o no, la pasada que deshace no relee meses: volvería a enlazar empresas.
    (relectura,) = [s for s in jobs["reprocesos"]["steps"] if "dlq_retry" in str(s.get("run", ""))]
    assert "!inputs.deshacer" in relectura["if"]


def test_una_reparacion_protegida_lleva_la_version_de_su_reproceso() -> None:
    versiones = {r.nombre: r.version for r in reprocesos.REPROCESOS}
    for nombre, protegida in reprocesos.protegidas().items():
        assert protegida.clave == f"{nombre}:v{versiones[nombre]}"


def test_la_puerta_mira_todos_los_workflows_del_grupo_scrape() -> None:
    """Uno que falte en la lista perdería su turno en cola cuando entre este."""

    def grupos(nodo: Any) -> list[str]:
        if isinstance(nodo, dict):
            propio = nodo.get("concurrency")
            grupo = propio.get("group", "") if isinstance(propio, dict) else propio or ""
            return [str(grupo), *(g for v in nodo.values() for g in grupos(v))]
        return []

    del_grupo = {
        nombre
        for nombre, doc in todos().items()
        if any(re.search(r"(?<![\w-])scrape(?![\w-])", g) for g in grupos(doc))
    }
    assert del_grupo - {"reprocesos.yml"} == set(reprocesos.WORKFLOWS_DE_INGESTA)

    for propio in ("reprocesos.yml", "relectura-pscp.yml"):
        puerta = leer(propio)["jobs"]["puerta"]
        (bucle,) = re.findall(r"for wf in (.+?); do", puerta["steps"][0]["run"])
        assert set(bucle.split()) == del_grupo - {propio}
        (eventos,) = re.findall(r"for evento in (.+?); do", puerta["steps"][0]["run"])
        assert set(eventos.split()) == {e for w in bucle.split() for e in eventos_de(w)}


@pytest.mark.skipif(shutil.which("jq") is None, reason="el paso filtra con jq")
@pytest.mark.parametrize("nombre", ["reprocesos.yml", "relectura-pscp.yml"])
@pytest.mark.parametrize(
    ("evento", "estado", "libre"),
    [
        ("schedule", "pending", "false"),
        ("workflow_dispatch", "in_progress", "false"),
        ("schedule", "completed", "true"),
        ("pull_request", "in_progress", "true"),
    ],
)
def test_la_puerta_cede_solo_a_una_ingesta_propia(
    tmp_path: Path, nombre: str, evento: str, estado: str, libre: str
) -> None:
    """Corre el paso de verdad: solo cuentan los runs por cron o a mano."""
    runs = [{"event": "pull_request", "status": "completed"}] * 100
    runs.append({"event": evento, "status": estado})
    for tipo in ("schedule", "workflow_dispatch", "todos"):
        ruta = "x?per_page=20" + ("" if tipo == "todos" else f"&event={tipo}")
        (tmp_path / tipo).write_text(json.dumps(runs_de_github(ruta, runs)), encoding="utf-8")
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\ncase "$2" in *event=*) f=${2##*event=};; *) f=todos;; esac\n'
        f'jq "$4" "{tmp_path}/$f"\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    (paso,) = leer(nombre)["jobs"]["puerta"]["steps"]
    subprocess.run(
        ["bash", "-c", paso["run"]],
        check=True,
        capture_output=True,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "REPO": "o/r",
            "GITHUB_OUTPUT": str(tmp_path / "salida"),
        },
    )
    assert (tmp_path / "salida").read_text(encoding="utf-8") == f"libre={libre}\n"


@pytest.mark.parametrize(
    ("nombre", "job_id", "condicion"),
    [
        (
            "reprocesos.yml",
            "reprocesos",
            "${{ !cancelled() && needs.puerta.outputs.libre == 'true' }}",
        ),
        ("relectura-pscp.yml", "relectura", "needs.puerta.outputs.libre == 'true'"),
    ],
)
def test_solo_entra_en_el_grupo_de_la_ingesta_despues_de_la_puerta(
    nombre: str, job_id: str, condicion: str
) -> None:
    doc = leer(nombre)
    assert "concurrency" not in doc
    assert "concurrency" not in doc["jobs"]["puerta"]
    job = doc["jobs"][job_id]
    assert job["needs"] == "puerta"
    assert job["if"] == condicion
    assert job["concurrency"] == {"group": "scrape", "cancel-in-progress": False}


def test_con_el_techo_entero_acaba_antes_de_la_pasada_siguiente(workflow) -> None:
    (entrada,) = workflow[True]["schedule"]
    minuto, hora = (int(x) for x in entrada["cron"].split()[:2])
    assert minuto % 30 >= 5  # lejos del pico de carga de GitHub
    inicio = hora * 60 + minuto
    job = workflow["jobs"]["reprocesos"]
    pasadas = [h * 60 + 23 for h in range(0, 24, 4)]
    assert all((p - inicio) % 1440 > job["timeout-minutes"] for p in pasadas)
    # El tope del paso deja margen sobre el presupuesto que recibe el módulo.
    paso = next(s for s in job["steps"] if "scheduler.reprocesos" in str(s.get("run", "")))
    presupuesto = int(re.search(r"--presupuesto (\d+)", paso["run"])[1])
    assert presupuesto < paso["timeout-minutes"] * 60


def test_la_relectura_de_pscp_no_coincide_con_dos_pasadas_aunque_arranque_tarde() -> None:
    """En el grupo solo espera una: la segunda cancelaría a la que ya esperaba."""
    (pasada,) = leer("scrape-daily.yml")[True]["schedule"]
    cada_h = int(re.fullmatch(r"\d+ \*/(\d+) \* \* \*", pasada["cron"])[1])
    job = leer("relectura-pscp.yml")["jobs"]["relectura"]
    assert job["timeout-minutes"] < cada_h * 60


@pytest.mark.parametrize(
    ("pendientes", "cede"),
    [({}, False), ({"scrape-daily.yml": 1}, True), ({"scrape-bulk.yml": None}, True)],
)
def test_cede_si_hay_ingesta_o_no_se_puede_saber(
    monkeypatch: pytest.MonkeyPatch, pendientes: dict[str, int | None], cede: bool
) -> None:
    monkeypatch.setattr(
        reprocesos, "runs_sin_terminar", lambda _repo, wf, token: pendientes.get(wf, 0)
    )
    assert reprocesos.ingesta_a_la_espera() is cede


def test_la_relectura_de_pscp_no_se_cede_el_turno_a_si_misma(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        reprocesos, "runs_sin_terminar", lambda _repo, wf, token: int(wf == "relectura-pscp.yml")
    )
    assert reprocesos.ingesta_a_la_espera()
    monkeypatch.setenv(
        "GITHUB_WORKFLOW_REF", "o/r/.github/workflows/relectura-pscp.yml@refs/heads/master"
    )
    assert not reprocesos.ingesta_a_la_espera()


def test_cada_carril_tiene_quien_lo_corra(workflow) -> None:
    """Un reproceso en un carril que nadie lanza se quedaría pendiente para siempre."""

    def ordenes(job: dict[str, Any]) -> str:
        return "\n".join(str(s.get("run", "")) for s in job["steps"])

    assert {r.carril for r in reprocesos.REPROCESOS} == {"noche", "mes", "sabado"}
    assert "--carril sabado" in ordenes(leer("relectura-pscp.yml")["jobs"]["relectura"])
    assert "-m scheduler.dlq_retry" in ordenes(workflow["jobs"]["reprocesos"])


def test_los_nombres_citables_son_reprocesos() -> None:
    """``shared.reparaciones`` no puede importar el registro para comprobarlo solo."""
    assert set(REPARACIONES) <= {r.nombre for r in reprocesos.REPROCESOS}
    assert set(reprocesos.protegidas()) <= set(REPARACIONES)


@pytest.mark.parametrize(
    ("mes", "suma", "esperado"),
    [("2025-12", 1, "2026-01"), ("2026-01", -1, "2025-12"), ("2026-03", -6, "2025-09")],
)
def test_sumar_meses(mes: str, suma: int, esperado: str) -> None:
    assert reprocesos.mes_mas(mes, suma) == esperado
