"""El filtro de rapidfuzz no cambia qué empresa propone el match fuzzy.

``_fuzzy_candidate`` descarta con rapidfuzz y decide con difflib. Si el filtro
se dejara fuera un alias que difflib acepta, la resolución daría de alta una
empresa duplicada en vez de mandarla a revisión.
"""

from __future__ import annotations

import difflib
import random

from db.empresas import EmpresaCaches
from services.entity_resolution import FUZZY_THRESHOLD, _cache_alias, _fuzzy_candidate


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


def test_un_empate_lo_decide_difflib_y_no_el_orden_de_los_alias() -> None:
    # Quedarse con el primero de rapidfuzz (``limit=1``) propondría uno u otro.
    for sufijos in ("AZ", "ZA"):
        caches = _caches([f"SISTEMAS INFORMATICOS NORT{letra}" for letra in sufijos])

        propuesta = _fuzzy_candidate("SISTEMAS INFORMATICOS NORTE", caches)

        assert propuesta is not None
        assert propuesta[0] == caches.alias["SISTEMAS INFORMATICOS NORTZ"]


def test_propone_lo_mismo_que_difflib_sin_filtro() -> None:
    azar = random.Random(7)
    palabras = [
        "SISTEMAS",
        "SERVICIOS",
        "INGENIERIA",
        "CONSULTING",
        "GRUPO",
        "IBERICA",
        "NORTE",
        "DATOS",
        "REDES",
    ]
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
