"""``scripts/gen_status.py``: la línea «Último descenso» de cada ratchet.

Un ratchet que solo impide crecer no dice si baja. ``docs/STATUS.md`` enseña,
bajo cada uno, la fecha del último descenso y el valor de antes, leídos del
propio STATUS.md que se sobrescribe; ``--check`` tiene que seguir dando lo
mismo mientras el valor no cambie.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import gen_status
from scripts.gen_status import _tendencia

_TITULO = "## Ratchet de capas — imports contra el orden de paquetes"
_HOY = "2026-11-14"


def _status(valor: int, descenso: str | None = None) -> str:
    linea = f"\n{descenso}\n" if descenso else ""
    return (
        f"# Estado\n\n{_TITULO}\n\n**{valor} imports** van de una capa a otra superior.\n"
        f"{linea}\n- `a -> b`\n\n## Motor de la suite de tests (ADR-018)\n\n**3 cosas**\n"
    )


def test_sin_status_previo_queda_sin_registrar() -> None:
    assert _tendencia("", _TITULO, 10, _HOY) == "Último descenso: sin registrar"


def test_si_el_valor_baja_el_descenso_es_de_hoy_y_dice_desde_cuanto() -> None:
    previo = _status(12, "Último descenso: 2026-10-25 (desde 21)")

    assert _tendencia(previo, _TITULO, 10, _HOY) == "Último descenso: 2026-11-14 (desde 12)"


def test_si_el_valor_no_cambia_se_conserva_la_linea() -> None:
    previo = _status(10, "Último descenso: 2026-11-05 (desde 12)")

    assert _tendencia(previo, _TITULO, 10, _HOY) == "Último descenso: 2026-11-05 (desde 12)"


def test_si_el_valor_sube_tampoco_cuenta_como_descenso() -> None:
    previo = _status(10, "Último descenso: 2026-11-05 (desde 12)")

    assert _tendencia(previo, _TITULO, 11, _HOY) == "Último descenso: 2026-11-05 (desde 12)"


def test_sin_linea_previa_y_sin_descenso_queda_sin_registrar() -> None:
    assert _tendencia(_status(10), _TITULO, 10, _HOY) == "Último descenso: sin registrar"


def test_regenerar_el_mismo_dia_tras_un_descenso_es_estable() -> None:
    """Lo que ``--check`` necesita: la segunda pasada reproduce la primera."""
    primera = _tendencia(_status(12), _TITULO, 10, _HOY)

    assert _tendencia(_status(10, primera), _TITULO, 10, "2026-12-01") == primera


def test_no_lee_el_valor_de_otra_seccion() -> None:
    """El ``**3 cosas**`` de la sección siguiente no es el valor previo del ratchet."""
    previo = f"# Estado\n\n{_TITULO}\n\nsin cifra\n\n## Otra\n\n**3 cosas**\n"

    assert _tendencia(previo, _TITULO, 2, _HOY) == "Último descenso: sin registrar"


# --- De dónde sale el STATUS previo -----------------------------------------

_COMMITEADO = _status(5, "Último descenso: 2026-11-16 (desde 10)")


@pytest.fixture()
def git_show(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """``git show`` falso que devuelve el STATUS del último commit y anota la llamada."""
    llamadas: list[list[str]] = []

    def run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        llamadas.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=_COMMITEADO)

    monkeypatch.setattr(gen_status.subprocess, "run", run)
    return llamadas


def test_el_status_con_tendencia_se_lee_tal_cual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git_show: list[list[str]]
) -> None:
    status = tmp_path / "STATUS.md"
    status.write_text(_status(5, "Último descenso: 2026-11-20 (desde 6)"), encoding="utf-8")
    monkeypatch.setattr(gen_status, "_OUT", status)

    assert "2026-11-20 (desde 6)" in gen_status._status_previo()
    assert git_show == []


def test_un_status_borrado_recupera_la_tendencia_del_ultimo_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git_show: list[list[str]]
) -> None:
    """Lo que pasó en #832: regenerado sin fichero previo, las tres líneas se perdieron."""
    monkeypatch.setattr(gen_status, "_OUT", tmp_path / "STATUS.md")

    previo = gen_status._status_previo()

    assert _tendencia(previo, _TITULO, 0, _HOY) == "Último descenso: 2026-11-14 (desde 5)"
    assert git_show[0][1:] == ["show", "HEAD:docs/STATUS.md"]


def test_un_status_regenerado_ya_sin_fechas_tambien_recupera_las_del_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git_show: list[list[str]]
) -> None:
    """Si se regeneró una vez sin el previo, el fichero trae «sin registrar», no un hueco."""
    status = tmp_path / "STATUS.md"
    status.write_text(_status(0, "Último descenso: sin registrar"), encoding="utf-8")
    monkeypatch.setattr(gen_status, "_OUT", status)

    previo = gen_status._status_previo()

    assert _tendencia(previo, _TITULO, 0, _HOY) == "Último descenso: 2026-11-14 (desde 5)"
    assert len(git_show) == 1
