"""Cada ítem abierto del backlog empieza por su «Estado actual» (AGENTS.md §0).

El «Problema» se queda en el día en que se abrió el ítem: quien solo lee eso
propone como pendientes cosas ya hechas.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path

import pytest

from scripts import check_backlog_freshness as chequeo

_CABECERA = "# Improvement Backlog\n\n## P1 — Alta\n\n"
_PLANTILLA = "\n## Plantilla nueva entrada\n\n### [P0|P1|P2|P3] Título\n- **Área:** x\n"
_ESTADO = "- **Estado actual (2026-11-08):** `medir` — queda mirar el log.\n"
_CITA_V901 = "### [P2] Algo\n- **Estado actual (2026-11-08):** `propietario` — aplicar v901.\n"

Correr = Callable[..., int]


@pytest.fixture()
def correr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Correr:
    def _correr(items: str, *flags: str) -> int:
        backlog = tmp_path / "IMPROVEMENT_BACKLOG.md"
        backlog.write_text(_CABECERA + items + _PLANTILLA, encoding="utf-8")
        monkeypatch.setattr(chequeo, "_BACKLOG", backlog)
        monkeypatch.setattr(chequeo.sys, "argv", ["check_backlog_freshness.py", *flags])
        return chequeo.main()

    return _correr


@pytest.mark.parametrize(
    "items",
    [
        pytest.param("", id="la-plantilla-no-cuenta"),
        *(
            pytest.param(
                f"### [P1] Algo\n- **Estado actual (2026-11-08):** `{clase}` — queda X.\n", id=clase
            )
            for clase in ("código", "propietario", "medir", "mixto")
        ),
        pytest.param(
            f"### [P2] Algo\n{_ESTADO}- **Progreso (2026-11-08):** del mismo día que el estado.\n",
            id="nota-del-mismo-dia",
        ),
        pytest.param(
            f"### [P2] Algo\n{_ESTADO}- **Progreso (2026-10-01):** anterior.\n", id="nota-anterior"
        ),
        pytest.param(
            f"### [P2] Algo\n{_ESTADO}"
            "- **Hecho:** la v2 se desactivó en producción (2026-12-01), fecha en la prosa.\n",
            id="fecha-en-la-prosa",
        ),
        pytest.param(
            "### [P2] Algo\n- **Estado actual (2026-11-08):** `código` — tocar "
            "`scripts/check_backlog_freshness.py`.\n",
            id="cita-un-fichero-que-existe",
        ),
        pytest.param(
            "- Hacer X — [Ver](#p1-identidad-y-equipo-el-ratchet-de-user_key)\n\n"
            "### [P1] Identidad y equipo: el ratchet de `user_key`\n"
            "- **Estado actual (2026-11-08):** `mixto` — queda X.\n",
            id="enlace-a-un-item-abierto",
        ),
    ],
)
def test_un_backlog_al_dia_pasa(correr: Correr, items: str) -> None:
    assert correr(items) == 0


@pytest.mark.parametrize(
    ("items", "aviso"),
    [
        pytest.param(
            "### [P1] Algo\n- **Problema:** está roto.\n",
            "'Algo' no empieza por",
            id="empieza-por-el-problema",
        ),
        pytest.param(
            "### [P2] Algo\n- **Estado actual:** `código` — sin fecha.\n", "Algo", id="sin-fecha"
        ),
        pytest.param(
            "### [P2] Algo\n- **Estado actual (2026-11-08):** `pendiente` — fuera del vocabulario.\n",
            "Algo",
            id="clase-desconocida",
        ),
        pytest.param(
            "### [P2] Algo\n- **Área:** x\n"
            "- **Estado actual (2026-11-08):** `código` — no es la primera.\n",
            "Algo",
            id="no-es-la-primera-linea",
        ),
        *(
            pytest.param(
                f"### [P2] Algo\n{_ESTADO}- **Problema:** x.\n{nota}\n",
                "Reescribe el Estado actual",
                id=id_,
            )
            for id_, nota in (
                ("progreso-posterior", "- **Progreso (2026-11-09):** hecho el arreglo."),
                ("estado-posterior", "- *Estado (2026-11-10):* ya está en producción."),
                ("medido-posterior", "  **Medido 2026-11-12 (log de Render):** sale bien."),
            )
        ),
        pytest.param(
            "### [P2] Algo\n- **Estado actual (2026-11-08):** `código` — retirar "
            "`scheduler/no_existe_este_job.py`.\n",
            "scheduler/no_existe_este_job.py",
            id="cita-un-fichero-que-no-existe",
        ),
        pytest.param(
            "- Revocar las claves — [Claves sin dueño](#p2-claves-sin-dueño)\n\n"
            "### [P1] Algo\n- **Estado actual (2026-11-08):** `mixto` — queda X.\n",
            "#p2-claves-sin-dueño",
            id="enlace-a-un-item-que-ya-no-esta",
        ),
    ],
)
def test_un_backlog_desactualizado_falla_y_dice_por_que(
    correr: Correr, capsys: pytest.CaptureFixture[str], items: str, aviso: str
) -> None:
    assert correr(items) == 1
    assert aviso in capsys.readouterr().out


def test_el_resumen_da_clase_y_estado_sin_el_resto(
    correr: Correr, capsys: pytest.CaptureFixture[str]
) -> None:
    item = f"### [P2] Algo\n{_ESTADO}- **Problema:** texto largo que no debe salir.\n"

    assert correr(item, "--estado") == 0
    salida = capsys.readouterr().out
    assert "[P2] `medir` Algo\n    queda mirar el log." in salida
    assert "Problema" not in salida


def test_el_resumen_no_falla_con_una_salida_cp1252(
    correr: Correr, monkeypatch: pytest.MonkeyPatch
) -> None:
    """En Windows, stdout en tubería es cp1252, que no tiene «≥»."""
    salida = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(chequeo.sys, "stdout", salida)
    item = "### [P2] Algo\n- **Estado actual (2026-11-08):** `medir` — con ≥ 30 pares.\n"

    assert correr(item, "--estado") == 0
    salida.flush()
    assert "con ≥ 30 pares.".encode() in salida.buffer.getvalue()


@pytest.mark.parametrize(
    ("cabecera", "avisa"),
    [
        ("Revision ID: v901\nCreate Date: 2026-11-10", True),
        ("Revision ID: v901\nCreate Date: 2026-11-08", False),
        ("Revision ID: v901\nCreate Date: 2026-10-01", False),
        ("Revision ID: v901", False),
        (None, False),
    ],
    ids=["posterior", "mismo-dia", "anterior", "sin-fecha", "no-esta-en-el-arbol"],
)
def test_solo_avisa_de_una_revision_creada_despues_del_estado_actual(
    correr: Correr,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    cabecera: str | None,
    avisa: bool,
) -> None:
    """Una revisión anterior al Estado actual ya la contó quien lo escribió."""
    versiones = tmp_path / "versions"
    if cabecera:
        versiones.mkdir()
        (versiones / "v901_algo.py").write_text(
            f'"""v901_algo.py\n\n{cabecera}\n"""\n', encoding="utf-8"
        )
    monkeypatch.setattr(chequeo, "_VERSIONS", versiones)

    assert correr(_CITA_V901, "--strict") == (1 if avisa else 0)
    assert ("WARN" in capsys.readouterr().out) is avisa


@pytest.mark.parametrize("tope", ["TOPE_ITEMS", "TOPE_LINEAS"])
def test_un_backlog_por_encima_de_su_tope_falla(
    correr: Correr, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tope: str
) -> None:
    monkeypatch.setattr(chequeo, tope, 0)

    assert correr(_CITA_V901) == 1
    assert "y el tope es 0" in capsys.readouterr().out


def test_un_backlog_por_debajo_del_tope_pide_apretarlo_sin_fallar(
    correr: Correr, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Como `check_any_count.py`: quedarse corto no rompe, pero el cambio debe bajar el tope."""
    monkeypatch.setattr(chequeo, "TOPE_ITEMS", 5)

    assert correr(_CITA_V901, "--strict") == 0
    assert "TOPE_ITEMS puede bajar de 5 a 1" in capsys.readouterr().out
