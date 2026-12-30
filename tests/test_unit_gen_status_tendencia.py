"""``scripts/gen_status.py``: la línea «Último descenso» de cada ratchet.

La fecha y el valor de antes se leen del propio STATUS.md que se sobrescribe, y
``--check`` tiene que seguir dando lo mismo mientras el valor no cambie.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import gen_status
from scripts.gen_status import _tendencia

_TITULO = "## Ratchet de capas — imports contra el orden de paquetes"
_HOY = "2026-11-14"
_SIN_REGISTRAR = "Último descenso: sin registrar"
_ANTERIOR = "Último descenso: 2026-11-05 (desde 12)"


def _status(valor: int, descenso: str | None = None) -> str:
    linea = f"\n{descenso}\n" if descenso else ""
    return (
        f"# Estado\n\n{_TITULO}\n\n**{valor} imports** van de una capa a otra superior.\n"
        f"{linea}\n- `a -> b`\n\n## Motor de la suite de tests (ADR-018)\n\n**3 cosas**\n"
    )


@pytest.mark.parametrize(
    ("previo", "valor", "esperada"),
    [
        pytest.param("", 10, _SIN_REGISTRAR, id="sin_status_previo"),
        pytest.param(
            _status(12, "Último descenso: 2026-10-25 (desde 21)"),
            10,
            "Último descenso: 2026-11-14 (desde 12)",
            id="baja",
        ),
        pytest.param(_status(10, _ANTERIOR), 10, _ANTERIOR, id="no_cambia"),
        pytest.param(_status(10, _ANTERIOR), 11, _ANTERIOR, id="sube"),
        pytest.param(_status(10), 10, _SIN_REGISTRAR, id="sin_linea_previa_ni_descenso"),
        pytest.param(
            f"# Estado\n\n{_TITULO}\n\nsin cifra\n\n## Otra\n\n**3 cosas**\n",
            2,
            _SIN_REGISTRAR,
            id="no_lee_el_valor_de_otra_seccion",
        ),
    ],
)
def test_tendencia(previo: str, valor: int, esperada: str) -> None:
    assert _tendencia(previo, _TITULO, valor, _HOY) == esperada


def test_regenerar_tras_un_descenso_es_estable() -> None:
    """Lo que ``--check`` necesita: la segunda pasada reproduce la primera."""
    primera = _tendencia(_status(12), _TITULO, 10, _HOY)

    assert _tendencia(_status(10, primera), _TITULO, 10, "2026-12-01") == primera


@pytest.fixture()
def git_show(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MagicMock:
    """``git show`` falso con el STATUS del último commit; ``_OUT``, en ``tmp_path``."""
    commiteado = _status(5, "Último descenso: 2026-11-16 (desde 10)")
    run = MagicMock(return_value=MagicMock(returncode=0, stdout=commiteado))
    monkeypatch.setattr(gen_status.subprocess, "run", run)
    monkeypatch.setattr(gen_status, "_OUT", tmp_path / "STATUS.md")
    return run


def test_el_status_con_tendencia_se_lee_tal_cual(git_show: MagicMock) -> None:
    gen_status._OUT.write_text(
        _status(5, "Último descenso: 2026-11-20 (desde 6)"), encoding="utf-8"
    )

    assert "2026-11-20 (desde 6)" in gen_status._status_previo()
    git_show.assert_not_called()


@pytest.mark.parametrize("en_disco", [None, _status(0, _SIN_REGISTRAR)], ids=["borrado", "a_cero"])
def test_un_status_sin_fechas_recupera_la_tendencia_del_ultimo_commit(
    git_show: MagicMock, en_disco: str | None
) -> None:
    """Regenerado sin fichero previo, el STATUS trae «sin registrar», no un hueco."""
    if en_disco:
        gen_status._OUT.write_text(en_disco, encoding="utf-8")

    previo = gen_status._status_previo()

    assert _tendencia(previo, _TITULO, 0, _HOY) == "Último descenso: 2026-11-14 (desde 5)"
    git_show.assert_called_once()
    assert git_show.call_args.args[0][1:] == ["show", "HEAD:docs/STATUS.md"]
