"""Tests de ``scheduler/rescate_turnos.py``: relanzar lo que GitHub no programó.

GitHub descarta ``schedule`` con carga; el rescate lee el último run de cada
workflow y lo encola por ``workflow_dispatch`` si supera su umbral. Lo que se
fija: cuándo relanza y cuándo no, y que el código de salida marca en rojo un
run que no pudo comprobar o relanzar algo.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from scheduler import rescate_turnos

_AHORA = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _rescatar(
    ultimos: dict[str, datetime | None],
    *,
    despacha: bool = True,
    activo: bool | None = True,
) -> tuple[bool, list[str]]:
    """Corre el rescate con 5 h de umbral por workflow; devuelve (ok, workflows relanzados)."""
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=activo),
        patch.object(rescate_turnos, "ultimo_run", side_effect=lambda _r, wf, token: ultimos[wf]),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=despacha) as dispatch,
    ):
        ok = rescate_turnos.rescatar(
            dict.fromkeys(ultimos, timedelta(hours=5)),
            repo="Dkalds/TenderFlow",
            ref="master",
            token="t0k3n",
            ahora=lambda: _AHORA,
        )
    return ok, [c.args[1] for c in dispatch.call_args_list]


def test_relanza_el_workflow_que_lleva_mas_del_umbral_sin_correr(capsys) -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=27.5)})

    assert ok is True
    assert relanzados == ["scrape-daily.yml"]
    assert "::warning title=Turno perdido relanzado::scrape-daily.yml" in capsys.readouterr().err


def test_no_relanza_lo_que_corrio_dentro_del_umbral() -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=4, minutes=59)})

    assert (ok, relanzados) == (True, [])


def test_el_umbral_justo_ya_relanza() -> None:
    _ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=5)})

    assert relanzados == ["scrape-daily.yml"]


def test_cada_workflow_se_decide_por_separado() -> None:
    ok, relanzados = _rescatar(
        {
            "scrape-daily.yml": _AHORA - timedelta(hours=1),
            "healthcheck.yml": _AHORA - timedelta(hours=9),
        }
    )

    assert (ok, relanzados) == (True, ["healthcheck.yml"])


def test_sin_poder_leer_el_ultimo_run_no_relanza_y_falla(capsys) -> None:
    """Relanzar a ciegas cada hora encolaría pasadas de más; mejor el run en rojo."""
    ok, relanzados = _rescatar({"scrape-daily.yml": None})

    assert (ok, relanzados) == (False, [])
    assert "::error title=Turno sin comprobar::" in capsys.readouterr().err


def test_no_relanza_un_workflow_deshabilitado() -> None:
    """El cutover al worker apaga ``scrape-daily.yml`` así: relanzarlo pondría dos planos a escribir."""
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=30)}, activo=False)

    assert (ok, relanzados) == (True, [])


def test_sin_saber_si_esta_habilitado_no_relanza_y_falla(capsys) -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=30)}, activo=None)

    assert (ok, relanzados) == (False, [])
    assert "::error title=Turno sin comprobar::" in capsys.readouterr().err


def test_solo_rescata_workflows_programados() -> None:
    """Sin ``schedule:`` no hay turno que GitHub pueda perder.

    El paso 7 del cutover al worker quita el de ``scrape-daily.yml``: si siguiera
    en el comando, el rescate lo encolaría cada pocas horas con el worker
    escribiendo (ADR-012).
    """
    raiz = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    rescate = yaml.safe_load((raiz / "rescate-turnos.yml").read_text(encoding="utf-8"))
    (job,) = rescate["jobs"].values()
    comando = next(s["run"] for s in job["steps"] if "rescate_turnos" in str(s.get("run", "")))
    rescatados = [argumento.partition("=")[0] for argumento in comando.split()[3:]]

    assert rescatados
    for nombre in rescatados:
        disparadores = yaml.safe_load((raiz / nombre).read_text(encoding="utf-8"))[True]  # `on:`
        assert "schedule" in disparadores, nombre


def test_un_dispatch_rechazado_deja_el_run_en_rojo() -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=8)}, despacha=False)

    assert (ok, relanzados) == (False, ["scrape-daily.yml"])


def test_main_lee_los_umbrales_y_el_entorno_de_actions(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "Dkalds/TenderFlow")
    monkeypatch.setenv("GITHUB_REF_NAME", "master")
    monkeypatch.setenv("GITHUB_TOKEN", "t0k3n")
    with patch.object(rescate_turnos, "rescatar", return_value=False) as rescatar:
        assert rescate_turnos.main(["scrape-daily.yml=5", "healthcheck.yml=7.5"]) == 1

    umbrales = rescatar.call_args.args[0]
    assert umbrales == {
        "scrape-daily.yml": timedelta(hours=5),
        "healthcheck.yml": timedelta(hours=7.5),
    }
    assert rescatar.call_args.kwargs == {
        "repo": "Dkalds/TenderFlow",
        "ref": "master",
        "token": "t0k3n",
    }


@pytest.mark.parametrize("argumento", ["scrape-daily.yml", "=5", "scrape-daily.yml="])
def test_un_argumento_sin_umbral_aborta(argumento: str) -> None:
    with pytest.raises(SystemExit):
        rescate_turnos.main([argumento])
