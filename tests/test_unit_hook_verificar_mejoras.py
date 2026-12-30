"""Hook UserPromptSubmit que recuerda verificar una mejora antes de proponerla (AGENTS.md §0)."""

import json

import pytest

from tests.hooks_comun import lanzar

HOOK = "userprompt_verificar_mejoras.py"


@pytest.mark.parametrize(
    "prompt",
    [
        "Que mejoras significativas harias a la app?",
        "Que queda?",
        "¿Qué falta del backlog?",
        "Implementa las mejoras pendientes",
    ],
)
def test_avisa_cuando_se_piden_mejoras(monkeypatch: pytest.MonkeyPatch, prompt: str) -> None:
    codigo, crudo, _ = lanzar(monkeypatch, HOOK, {"prompt": prompt})
    assert codigo == 0
    # ASCII puro: en Windows la consola no es UTF-8 y los acentos llegaban rotos.
    assert crudo.isascii()
    contexto = json.loads(crudo)["hookSpecificOutput"]
    assert contexto["hookEventName"] == "UserPromptSubmit"
    assert "make backlog-estado" in contexto["additionalContext"]
    # Llega junto al mensaje del usuario: no puede leerse como la tarea.
    assert contexto["additionalContext"].startswith("Nota sobre el mensaje del usuario")


@pytest.mark.parametrize(
    "entrada",
    [
        {"prompt": "Porque fallo el ultimo deploy de render?"},
        {"prompt": "Sigue"},
        {"prompt": "Ya las puse, revisa el log"},
        "",
        "no es json",
        [],
        {"prompt": 3},
    ],
)
def test_calla_en_lo_demas_y_una_entrada_rara_no_rompe_el_turno(
    monkeypatch: pytest.MonkeyPatch, entrada: object
) -> None:
    assert lanzar(monkeypatch, HOOK, entrada) == (0, "", "")
