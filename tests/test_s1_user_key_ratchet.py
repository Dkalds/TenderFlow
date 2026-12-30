"""Ratchet de ``user_key`` (D18, fase 1): ``scripts/check_user_key_ratchet.py``."""

from __future__ import annotations

import pytest

from scripts import check_user_key_ratchet as ratchet

_LISTA = sorted(ratchet.CONGELADOS)


def test_ningun_fichero_nuevo_usa_user_key(capsys):
    """El check de CI contra el árbol de verdad: ni ficheros nuevos ni entradas fósiles."""
    assert ratchet.main([]) == 0, capsys.readouterr().err


@pytest.mark.parametrize(
    ("actuales", "codigo", "mensaje"),
    [
        (_LISTA, 0, "ninguno nuevo"),
        (sorted([*_LISTA, "api/routes/inventado.py"]), 1, "api/routes/inventado.py"),
        # Una lista que no encoge miente sobre el tamaño de la deuda.
        (_LISTA[1:], 1, _LISTA[0]),
    ],
    ids=["la_lista_exacta", "un_fichero_nuevo", "un_fosil"],
)
def test_solo_pasa_con_la_lista_exacta(monkeypatch, capsys, actuales, codigo, mensaje):
    monkeypatch.setattr(ratchet, "_ficheros_con_user_key", lambda: actuales)

    assert ratchet.main([]) == codigo
    salida = capsys.readouterr()
    assert mensaje in (salida.err if codigo else salida.out)


def test_no_cuenta_tests_ni_migraciones():
    """Ambos nombran ``user_key`` legítimamente."""
    excluidos = ("tests/", "db/alembic/versions/")
    assert not [r for r in ratchet._ficheros_con_user_key() if r.startswith(excluidos)]


def test_count_imprime_solo_el_numero(capsys):
    """`make status` consume esta salida; que no lleve texto alrededor."""
    assert ratchet.main(["--count"]) == 0
    assert capsys.readouterr().out.strip().isdigit()
