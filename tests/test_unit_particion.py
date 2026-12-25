"""``tests/particion.py``: cómo se reparte la suite entre las máquinas de CI."""

from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import particion
from tests.particion import leer_parte, pesar, repartir

# Con la forma de la suite: muchos ficheros ligeros y unos pocos que pesan cientos.
_AZAR = random.Random(20261119)
PESOS = {
    f"tests/test_{n:03d}.py": _AZAR.choice([1, 5, 40]) * _AZAR.randint(1, 30) for n in range(200)
}


@pytest.mark.parametrize("partes", [1, 2, 3, 7])
def test_las_partes_son_disjuntas_y_cubren_todos_los_ficheros(partes: int) -> None:
    grupos = repartir(PESOS, partes)

    assert len(grupos) == partes
    assert sum(len(grupo) for grupo in grupos) == len(PESOS)
    assert set().union(*grupos) == set(PESOS)


def test_el_reparto_no_depende_del_orden_de_entrada() -> None:
    # Cada worker de xdist colecciona por su cuenta: el orden no puede decidir.
    claves = list(PESOS)
    random.Random(1).shuffle(claves)

    assert repartir({clave: PESOS[clave] for clave in claves}, 2) == repartir(PESOS, 2)


@pytest.mark.parametrize("partes", [2, 3])
def test_las_cargas_difieren_como_mucho_en_el_fichero_mas_pesado(partes: int) -> None:
    cargas = [sum(PESOS[fichero] for fichero in grupo) for grupo in repartir(PESOS, partes)]

    assert max(cargas) - min(cargas) <= max(PESOS.values())


@pytest.mark.parametrize(("valor", "esperado"), [("1/2", (1, 2)), ("2/2", (2, 2)), ("1/1", (1, 1))])
def test_leer_parte_acepta_i_de_n(valor: str, esperado: tuple[int, int]) -> None:
    assert leer_parte(valor) == esperado


@pytest.mark.parametrize("valor", ["", "2", "0/2", "3/2", "1/0", "-1/2", "a/b", "1/2/3", " 1/2"])
def test_leer_parte_rechaza_lo_mal_formado(valor: str) -> None:
    with pytest.raises(pytest.UsageError, match="TF_PARTE"):
        leer_parte(valor)


@pytest.mark.parametrize(
    ("codigo", "peso"),
    [
        ("def test_a(): ...\ndef test_b(): ...\n", 2),
        ("class TestX:\n    async def test_a(self): ...\n", 1),
        ("def test_a(client): ...\ndef test_b(): ...\n", 60),
        ("def test_a(authority): ...\n", 1),
        ("# sin tests a la vista\n", 1),
    ],
)
def test_pesar_cuenta_tests_y_encarece_los_ficheros_con_bd(codigo: str, peso: int) -> None:
    assert pesar(codigo) == peso


# a: un test con BD (peso 30); b: 29 unitarios (29); c: uno unitario (1).
# Si no se mirara el fixture, b pesaría más que nadie y se quedaría solo en la parte 1.
_SUITE = {
    "tests/test_a.py": "def test_bd(tmp_db): ...\n",
    "tests/test_b.py": "".join(f"def test_{n}(): ...\n" for n in range(29)),
    "tests/eval/test_c.py": "def test_solo(): ...\n",
}


def _coleccionados(monkeypatch: pytest.MonkeyPatch, raiz: Path, valor: str | None) -> set[str]:
    """Los ficheros de ``raiz`` que el plugin deja coleccionar con ``TF_PARTE=valor``."""
    if valor is None:
        monkeypatch.delenv(particion.VARIABLE, raising=False)
    else:
        monkeypatch.setenv(particion.VARIABLE, valor)
    config = SimpleNamespace(stash=pytest.Stash(), rootpath=raiz)
    particion.pytest_configure(config)
    return {
        fichero.relative_to(raiz).as_posix()
        for fichero in raiz.rglob("*.py")
        if not particion.pytest_ignore_collect(fichero, config)
    }


@pytest.fixture
def suite(tmp_path: Path) -> Path:
    for ruta, codigo in _SUITE.items():
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text(codigo, encoding="utf-8")
    return tmp_path


def test_cada_parte_ignora_los_ficheros_de_las_demas(
    monkeypatch: pytest.MonkeyPatch, suite: Path
) -> None:
    assert _coleccionados(monkeypatch, suite, "1/2") == {"tests/test_a.py"}
    assert _coleccionados(monkeypatch, suite, "2/2") == {"tests/test_b.py", "tests/eval/test_c.py"}


def test_un_fichero_que_el_reparto_no_conoce_corre_en_todas_las_partes(
    monkeypatch: pytest.MonkeyPatch, suite: Path
) -> None:
    (suite / "tests" / "otro_test.py").write_text("def test_x(): ...\n", encoding="utf-8")

    for parte in ("1/2", "2/2"):
        assert "tests/otro_test.py" in _coleccionados(monkeypatch, suite, parte)


def test_sin_tf_parte_no_se_ignora_ningun_fichero(
    monkeypatch: pytest.MonkeyPatch, suite: Path
) -> None:
    assert _coleccionados(monkeypatch, suite, None) == set(_SUITE)
