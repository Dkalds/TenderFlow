"""La resolución de empresas sin Postgres: el match fuzzy y la transacción del lote."""

from __future__ import annotations

import difflib
import random
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from db.empresas import EmpresaCaches
from services import entity_resolution
from services.entity_resolution import FUZZY_THRESHOLD, _cache_alias, _fuzzy_candidate

# El filtro de rapidfuzz no cambia qué empresa propone el match fuzzy: si se dejara
# fuera un alias que difflib acepta, se daría de alta una empresa duplicada.


def _caches(alias: list[str]) -> EmpresaCaches:
    caches = EmpresaCaches(nif={}, alias={}, alias_by_length={}, nif_canonico={})
    for empresa_id, nombre in enumerate(alias, start=1):
        _cache_alias(caches, nombre, empresa_id)
    return caches


def _solo_difflib(alias: str, caches: EmpresaCaches) -> tuple[int, float] | None:
    """La decisión sin filtro previo, sobre todos los alias."""
    mejores = difflib.get_close_matches(alias, caches.alias, n=1, cutoff=FUZZY_THRESHOLD)
    if not mejores:
        return None
    return caches.alias[mejores[0]], difflib.SequenceMatcher(None, alias, mejores[0]).ratio()


def test_un_par_justo_en_el_umbral_no_se_pierde() -> None:
    # 23 caracteres comunes de 25: ratio 0,92 exacto, donde un redondeo lo tiraría.
    comun = "ABCDEFGHIJKLMNOPQRSTUVW"
    caches = _caches([comun + "11"])

    assert _fuzzy_candidate(comun + "22", caches) == (1, FUZZY_THRESHOLD)
    assert _fuzzy_candidate(comun[:-1] + "222", caches) is None


@pytest.mark.parametrize("sufijos", ["AZ", "ZA"])
def test_un_empate_lo_decide_difflib_y_no_el_orden_de_los_alias(sufijos: str) -> None:
    # Quedarse con el primero de rapidfuzz (``limit=1``) propondría uno u otro.
    caches = _caches([f"SISTEMAS INFORMATICOS NORT{letra}" for letra in sufijos])
    propuesta = _fuzzy_candidate("SISTEMAS INFORMATICOS NORTE", caches)

    assert propuesta is not None
    assert propuesta[0] == caches.alias["SISTEMAS INFORMATICOS NORTZ"]


def test_propone_lo_mismo_que_difflib_sin_filtro() -> None:
    azar = random.Random(7)
    palabras = ["SISTEMAS", "SERVICIOS", "INGENIERIA", "CONSULTING", "GRUPO"]
    palabras += ["IBERICA", "NORTE", "DATOS", "REDES"]
    alias = [
        " ".join(["".join(azar.choices("ABCDEILMNORST", k=6)), *azar.sample(palabras, 3)])
        for _ in range(300)
    ]
    caches = _caches(alias)

    casados = 0
    for _ in range(100):
        letras = list(azar.choice(alias))
        for _ in range(azar.randint(1, 4)):
            letras[azar.randrange(len(letras))] = azar.choice("AEIOX")
        consulta = "".join(letras)
        esperado = _solo_difflib(consulta, caches)
        casados += esperado is not None
        assert _fuzzy_candidate(consulta, caches) == esperado

    # Con todo casado o nada casado, la comparación no probaría el umbral.
    assert 0 < casados < 100


class _Conexion:
    """Anota cada viaje a la BD (una llamada, un viaje) y cómo salió cada transacción."""

    def __init__(self) -> None:
        self.viajes: list[tuple[str, list[tuple[Any, ...]]]] = []
        self.salidas: list[BaseException | None] = []

    def executemany(self, sql: str, seq: list[Any]) -> None:
        self.viajes.append((" ".join(sql.split()), [tuple(p) for p in seq]))

    @contextmanager
    def connect(self) -> Iterator[_Conexion]:
        try:
            yield self
        except BaseException as exc:
            self.salidas.append(exc)
            raise
        self.salidas.append(None)


@pytest.fixture()
def conexion(monkeypatch: pytest.MonkeyPatch) -> _Conexion:
    """Un lote de cuatro adjudicaciones de dos empresas conocidas; las lecturas son dobles."""
    falsa = _Conexion()

    def lectura(valor: object) -> Callable[..., object]:
        def leer(conn: object, *_: object, **__: object) -> object:
            assert conn is falsa
            return valor

        return leer

    adjudicaciones = [
        (101, "ACME Consulting S.L.", "B12345674"),
        (102, "Indra Sistemas S.A.", "A28599033"),
        (103, "ACME CONSULTING SLU", "b-12345674"),
        (104, "ACME Consulting S.L.", "B12345674"),
    ]
    dobles = {
        "load_caches": EmpresaCaches(
            nif={"B12345674": 7, "A28599033": 9},
            alias={},
            alias_by_length={},
            nif_canonico={7: "B12345674", 9: "A28599033"},
        ),
        "pending_review_keys": set(),
        "fetch_unlinked": [
            {"id": id_, "nombre": nombre, "nif": nif, "es_pyme": None}
            for id_, nombre, nif in adjudicaciones
        ],
    }
    for nombre, valor in dobles.items():
        monkeypatch.setattr(entity_resolution, nombre, lectura(valor))
    # La transacción del lote la abre `db.connection.en_transaccion` (TID251).
    monkeypatch.setattr("db.connection.connect", falsa.connect)
    return falsa


def test_un_lote_escribe_alias_y_enlaces_en_dos_viajes_y_una_transaccion(
    conexion: _Conexion,
) -> None:
    stats = entity_resolution.resolve_unlinked_adjudicaciones(fuente="pscp", scope_fuente="pscp")

    assert (stats.linked_nif, stats.last_id) == (4, 104)
    assert conexion.salidas == [None]
    # Dos viajes para todo el lote, tenga cuatro filas o cinco mil.
    assert len(conexion.viajes) == 2
    enlaces = next(p for sql, p in conexion.viajes if sql.startswith("UPDATE adjudicaciones"))
    # Cada enlace lleva la hora del enlace como `primera_extraccion` (v185), la misma en el lote.
    assert [(e, a) for e, _hora, a in enlaces] == [(7, 101), (9, 102), (7, 103), (7, 104)]
    assert len({hora for _e, hora, _a in enlaces}) == 1
    alias = next(p for sql, p in conexion.viajes if sql.startswith("INSERT INTO empresa_aliases"))
    # La misma variante vista tres veces en el lote se escribe una.
    assert [fila[:4] for fila in alias] == [
        (7, "ACME CONSULTING", "B12345674", "pscp"),
        (9, "INDRA SISTEMAS", "A28599033", "pscp"),
    ]


def test_un_fallo_a_mitad_del_lote_deshace_la_transaccion(
    conexion: _Conexion, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = RuntimeError("fallo al enlazar")

    def link_que_falla(_conn: object, _enlaces: object) -> None:
        raise error

    monkeypatch.setattr(entity_resolution, "link_adjudicaciones", link_que_falla)

    with pytest.raises(RuntimeError, match="fallo al enlazar"):
        entity_resolution.resolve_unlinked_adjudicaciones()
    assert conexion.salidas == [error]
