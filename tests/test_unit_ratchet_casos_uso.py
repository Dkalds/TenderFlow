"""Trazabilidad de los casos de uso (``scripts/check_casos_uso.py``).

Un caso del catálogo necesita un recorrido —escenario por la API o E2E— y un
test no puede citar un caso que no existe. El primer test corre el gate de
verdad sobre el repo; el resto mueven una pieza cada uno sobre un árbol mínimo.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import check_casos_uso as gate


def _escribir(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")


@pytest.fixture()
def arbol(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un repo de dos casos, cada uno con su recorrido, y la tabla al día."""
    catalogo = tmp_path / "docs" / "casos-de-uso.md"
    _escribir(
        catalogo,
        "# Casos de uso\n\n### CU-90 — Hacer una cosa\n\n### CU-91 — Hacer otra\n\n"
        f"## Trazabilidad\n\n{gate._INICIO}\n\n{gate._FIN}\n",
    )
    _escribir(
        tmp_path / "tests" / "test_escenario_cosa.py",
        'def test_una_cosa():\n    """CU-90 — de punta a punta."""\n',
    )
    _escribir(
        tmp_path / "web" / "e2e" / "otra.spec.ts",
        'test("hace otra", async () => {\n  // CU-91\n});\n',
    )
    monkeypatch.setattr(gate, "_ROOT", tmp_path)
    monkeypatch.setattr(gate, "_CATALOGO", catalogo)
    monkeypatch.setattr(gate, "SIN_RECORRIDO", {})
    assert gate.main(["--write"]) == 0
    return tmp_path


@pytest.fixture()
def sin_recorrido(arbol: Path) -> Path:
    """El mismo árbol, con CU-91 huérfano."""
    (arbol / "web" / "e2e" / "otra.spec.ts").unlink()
    return arbol


def test_el_catalogo_de_hoy_pasa_el_gate(capsys):
    """El check corrido de verdad sobre el repo: es lo que vigila CI."""
    codigo = gate.main([])
    salida = capsys.readouterr()
    assert codigo == 0, salida.err
    assert "Casos de uso OK" in salida.out


def test_pasa_con_cada_caso_recorrido_y_la_tabla_al_dia(arbol, capsys):
    assert gate.main([]) == 0
    assert "2 casos, 2 con recorrido" in capsys.readouterr().out


def test_un_caso_sin_recorrido_falla(sin_recorrido, capsys):
    assert gate.main([]) == 1
    error = capsys.readouterr().err
    assert "CU-91" in error
    assert "no tiene ningún recorrido" in error


def test_un_test_de_una_sola_ruta_no_cuenta_como_recorrido(sin_recorrido):
    """Citar el caso desde un test cualquiera lo lista, pero no lo recorre."""
    _escribir(
        sin_recorrido / "tests" / "test_ruta_suelta.py", 'def test_responde():\n    """CU-91"""\n'
    )

    estado, _ = gate.calcular(sin_recorrido, sin_recorrido / "docs" / "casos-de-uso.md")
    assert [c.ruta for c in estado.citas["CU-91"]] == ["tests/test_ruta_suelta.py"]
    assert estado.recorridos("CU-91") == []
    assert gate.main([]) == 1


def test_una_excepcion_con_motivo_deja_pasar_el_caso(sin_recorrido, monkeypatch):
    motivo = "Depende de un servicio externo que la suite no puede levantar todavía."
    monkeypatch.setattr(gate, "SIN_RECORRIDO", {"CU-91": motivo})

    assert gate.main(["--write"]) == 0
    assert gate.main([]) == 0


def test_un_motivo_de_compromiso_no_vale(sin_recorrido, monkeypatch, capsys):
    monkeypatch.setattr(gate, "SIN_RECORRIDO", {"CU-91": "pendiente"})

    assert gate.main(["--write"]) == 1
    assert "no dice qué impide" in capsys.readouterr().err


def test_la_excepcion_de_un_caso_ya_recorrido_sobra(arbol, monkeypatch, capsys):
    """Así la lista solo encoge: quien añade el recorrido borra la entrada."""
    motivo = "Ya no aplica, pero nadie borró esta línea del script."
    monkeypatch.setattr(gate, "SIN_RECORRIDO", {"CU-90": motivo})

    assert gate.main([]) == 1
    assert "solo puede encoger" in capsys.readouterr().err


def test_citar_un_caso_que_no_existe_falla(arbol, capsys):
    """Una errata, o un caso retirado que un test sigue diciendo que cubre."""
    _escribir(
        arbol / "tests" / "test_escenario_cosa.py",
        'def test_una_cosa():\n    """CU-90 y CU-99."""\n',
    )

    assert gate.main([]) == 1
    error = capsys.readouterr().err
    assert "CU-99" in error
    assert "tests/test_escenario_cosa.py" in error


def test_un_caso_declarado_dos_veces_falla(arbol, capsys):
    catalogo = arbol / "docs" / "casos-de-uso.md"
    _escribir(catalogo, catalogo.read_text("utf-8") + "\n### CU-91 — Repetido\n")

    assert gate.main([]) == 1
    assert "dos veces" in capsys.readouterr().err


def test_la_tabla_desfasada_falla_y_write_la_arregla(arbol, capsys):
    _escribir(
        arbol / "tests" / "test_escenario_nuevo.py", 'def test_otro_camino():\n    """CU-90"""\n'
    )

    assert gate.main([]) == 1
    assert "make casos-uso" in capsys.readouterr().err
    assert gate.main(["--write"]) == 0
    assert gate.main([]) == 0
    assert "test_escenario_nuevo.py" in (arbol / "docs" / "casos-de-uso.md").read_text("utf-8")


def test_la_cita_cuenta_tests_y_distingue_el_fichero_entero():
    texto = (
        '"""Fichero que recorre CU-90 entero."""\n'
        "def test_a():\n"
        '    """CU-91"""\n'
        "def test_b():\n"
        "    # CU-91 otra vez, y de nuevo CU-91 en el mismo test\n"
    )

    citas = gate.citas_de(texto, "tests/test_escenario_x.py")

    assert (citas["CU-90"].fichero_entero, citas["CU-90"].tests) == (True, 0)
    assert (citas["CU-91"].fichero_entero, citas["CU-91"].tests) == (False, 2)
    assert citas["CU-91"].nivel == "escenario"


def test_un_comentario_encima_del_test_se_atribuye_al_anterior():
    """Por eso la cita va dentro del test: encima, cuenta para el que no es."""
    texto = 'test("uno", async () => {\n});\n// CU-90\ntest("dos", async () => {\n});\n'

    cita = gate.citas_de(texto, "web/e2e/x.spec.ts")["CU-90"]

    assert (cita.tests, cita.nivel) == (1, "e2e")
