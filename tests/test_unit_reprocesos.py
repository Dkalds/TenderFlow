"""Registro de reprocesos y su workflow, sin BD (scheduler/reprocesos.py)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from scheduler import reprocesos
from shared.reparaciones import REPARACIONES

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _doc(nombre: str) -> dict[Any, Any]:
    doc: dict[Any, Any] = yaml.safe_load((_WORKFLOWS / nombre).read_text(encoding="utf-8"))
    return doc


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


def test_el_desplegable_del_workflow_ofrece_todos_los_reprocesos() -> None:
    entradas = _doc("reprocesos.yml")[True]["workflow_dispatch"]["inputs"]
    assert entradas["rehacer"]["options"] == ["", *(r.nombre for r in reprocesos.REPROCESOS)]


def test_el_workflow_deshace_solo_lo_que_guarda_un_diario() -> None:
    doc = _doc("reprocesos.yml")
    entradas = doc[True]["workflow_dispatch"]["inputs"]
    assert entradas["deshacer"]["options"] == ["", *reprocesos.protegidas()]
    # Deshacer y seguir reparando en la misma pasada no tendría sentido.
    paso = next(
        s for s in doc["jobs"]["reprocesos"]["steps"] if "--presupuesto" in str(s.get("run", ""))
    )
    deshacer, reparar = paso["run"].index("--deshacer"), paso["run"].index("--presupuesto")
    assert "exit 0" in paso["run"][deshacer:reparar]


def test_apagar_los_reprocesos_no_impide_deshacer() -> None:
    """Quien ve el daño los apaga primero, y entonces tiene que poder revertirlo."""
    jobs = _doc("reprocesos.yml")["jobs"]
    assert jobs["puerta"]["if"] == "vars.REPROCESOS_ENABLED != 'false' || inputs.deshacer"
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
        f.name
        for f in _WORKFLOWS.glob("*.yml")
        if any(re.search(r"(?<![\w-])scrape(?![\w-])", g) for g in grupos(_doc(f.name)))
    }
    assert del_grupo - {"reprocesos.yml"} == set(reprocesos.WORKFLOWS_DE_INGESTA)

    for propio in ("reprocesos.yml", "relectura-pscp.yml"):
        puerta = _doc(propio)["jobs"]["puerta"]
        (bucle,) = re.findall(r"for wf in (.+?); do", puerta["steps"][0]["run"])
        assert set(bucle.split()) == del_grupo - {propio}


@pytest.mark.parametrize(
    ("workflow", "nombre"), [("reprocesos.yml", "reprocesos"), ("relectura-pscp.yml", "relectura")]
)
def test_solo_entra_en_el_grupo_de_la_ingesta_despues_de_la_puerta(
    workflow: str, nombre: str
) -> None:
    doc = _doc(workflow)
    assert "concurrency" not in doc
    assert "concurrency" not in doc["jobs"]["puerta"]
    job = doc["jobs"][nombre]
    assert job["needs"] == "puerta"
    assert job["if"] == "needs.puerta.outputs.libre == 'true'"
    assert job["concurrency"] == {"group": "scrape", "cancel-in-progress": False}


def test_con_el_techo_entero_acaba_antes_de_la_pasada_siguiente() -> None:
    (entrada,) = _doc("reprocesos.yml")[True]["schedule"]
    minuto, hora = (int(x) for x in entrada["cron"].split()[:2])
    assert minuto % 30 >= 5  # lejos del pico de carga de GitHub
    inicio = hora * 60 + minuto
    job = _doc("reprocesos.yml")["jobs"]["reprocesos"]
    pasadas = [h * 60 + 23 for h in range(0, 24, 4)]
    assert all((p - inicio) % 1440 > job["timeout-minutes"] for p in pasadas)
    # El tope del paso deja margen sobre el presupuesto que recibe el módulo.
    paso = next(s for s in job["steps"] if "scheduler.reprocesos" in str(s.get("run", "")))
    presupuesto = int(re.search(r"--presupuesto (\d+)", paso["run"])[1])
    assert presupuesto < paso["timeout-minutes"] * 60


def test_la_relectura_de_pscp_no_coincide_con_dos_pasadas_aunque_arranque_tarde() -> None:
    """En el grupo solo espera una: la segunda cancelaría a la que ya esperaba."""
    (pasada,) = _doc("scrape-daily.yml")[True]["schedule"]
    cada_h = int(re.fullmatch(r"\d+ \*/(\d+) \* \* \*", pasada["cron"])[1])
    job = _doc("relectura-pscp.yml")["jobs"]["relectura"]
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


def test_cada_carril_tiene_quien_lo_corra() -> None:
    """Un reproceso en un carril que nadie lanza se quedaría pendiente para siempre."""
    assert {r.carril for r in reprocesos.REPROCESOS} == {"noche", "mes", "sabado"}
    assert "--carril sabado" in (_WORKFLOWS / "relectura-pscp.yml").read_text(encoding="utf-8")
    assert "-m scheduler.dlq_retry" in (_WORKFLOWS / "reprocesos.yml").read_text(encoding="utf-8")


def test_los_nombres_citables_son_reprocesos() -> None:
    """``shared.reparaciones`` no puede importar el registro para comprobarlo solo."""
    assert set(REPARACIONES) <= {r.nombre for r in reprocesos.REPROCESOS}
    assert set(reprocesos.protegidas()) <= set(REPARACIONES)


def test_sumar_meses() -> None:
    assert reprocesos.mes_mas("2025-12", 1) == "2026-01"
    assert reprocesos.mes_mas("2026-01", -1) == "2025-12"
    assert reprocesos.mes_mas("2026-03", -6) == "2025-09"
