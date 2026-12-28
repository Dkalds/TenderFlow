"""Resolución de identidad de competidores en SQL (``db/repositories/competitor_identity.py``).

Necesita Postgres real: se verifica el comportamiento del motor (``unaccent``,
el dialecto ARE de las expresiones regulares y la terminación del CTE
recursivo). Se comparan **particiones**, no etiquetas: el SQL nombra cada grupo
con ``MIN(token)`` y el nombre visible lo elige después ``_preferred_names``.
Cada capa se prueba por separado para que un fallo diga *dónde*.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd
import pytest

from db.database import connect_read
from db.repositories.competitor_identity import (
    IDENTITY_TAIL_SELECT,
    SUFFIX_RE_ARE,
    components_sql,
    normalize_company_lateral,
    normalize_nif_sql,
    tokens_sql,
    unaccent_function,
)
from services.analytics.competitors import (
    _COLUMNAS,
    _CURATED_GROUPS_BY_NIF,
    _GROUP_KEY,
    _prepare_company_identity,
)
from services.normalization import normalize_company, normalize_nif

pytestmark = pytest.mark.usefixtures("tmp_db")


def _particion(labels: Sequence[Any]) -> list[set[int]]:
    """Reparto de posiciones en grupos, ignorando cómo se llame cada grupo."""
    grupos: dict[Any, set[int]] = {}
    for position, label in enumerate(labels):
        grupos.setdefault(label, set()).add(position)
    return list(grupos.values())


def _sql_normalize_company(nombres: Sequence[str]) -> list[str | None]:
    with connect_read() as c:
        cadena = normalize_company_lateral("src.raw", "nom", unaccent_function(c))
        sql = (
            # S608 no aplica: `cadena` la genera db/, sin datos; el corpus va con %s.
            "WITH pat AS (SELECT %s::text AS re), "  # noqa: S608
            "src AS (SELECT * FROM unnest(%s::text[]) WITH ORDINALITY AS s(raw, pos)) "
            "SELECT nom_out.v FROM src CROSS JOIN pat\n" + cadena + "\nORDER BY src.pos"
        )
        rows = c.execute(sql, [SUFFIX_RE_ARE, list(nombres)]).fetchall()
    return [row[0] for row in rows]


# Razones sociales reales más los tres mecanismos que la traducción a SQL puede
# romper por su cuenta: tildes/ñ/ü (unaccent), sufijos anglosajones (``\b`` de
# PCRE es un backspace en ARE y hay que escribir ``\y``) y sufijos apilados (el
# bucle hasta punto fijo, desenrollado un número finito de veces).
_NOMBRES_REALISTAS = (
    "ACCENTURE S.L.",
    "Accenture SLU",
    "Salesforce Iberia",
    "Oracle Ibérica",
    "Indra Sistemas",
    "INDRA SISTEMAS, S.A.",
    "MINSAIT BUSINESS CONSULTING, S.L.",
    "ACME, S.L.",
    "ACME SA",
    "Empresa Norte, S.L.",
    "Empresa Sur, S.L.",
    "North Consulting, S.L.",
    "North Advisory, S.A.",
    "DELOITTE CONSULTING, S.L.U.",
    "Deloitte Technology & Transformation S-L.U.",
    "Deloitte Advisory, S.L.",
    "Telefónica Soluciones, S.A.U.",
    "COMPAÑÍA ESPAÑOLA DE SEGUROS",
    "Construcciones Muñoz e Hijos, Sociedad Limitada Unipersonal",
    "Grüne Energie GmbH",
    "Setúbal Consultores LTD",
    "ACME S.A. S.L.",
    "SERVICIOS INTEGRALES, S.COOP.",
    "  espacios   colapsados  , s.l. ",
    "U.T.E. Norte Sur",
)


def test_normalize_company_sql_replica_a_python():
    obtenido = _sql_normalize_company(_NOMBRES_REALISTAS)
    assert dict(zip(_NOMBRES_REALISTAS, obtenido, strict=True)) == {
        nombre: normalize_company(nombre) for nombre in _NOMBRES_REALISTAS
    }


def test_normalize_company_divergencias_de_unaccent_son_inofensivas():
    """NFKD y ``unaccent`` no coinciden en ``Ø``/``Æ``/``ﬁ``: basta una clave estable."""
    obtenido = _sql_normalize_company(
        ["Ørsted Energía, S.L.", "Æther Consulting SA", "Oﬁcina Técnica del Norte, S.L."]
    )
    # Con NULL o vacío la fila perdería su token de nombre y dejaría de agrupar.
    assert all(obtenido)
    assert _sql_normalize_company([str(v) for v in obtenido]) == obtenido


def test_normalize_nif_sql_replica_a_python():
    nifs = [
        "A-28599033",
        "a28599033",
        " B11111111 ",
        "B 8169 0471",
        "N/A",
        "n/a",
        "NO CONSTA",
        "000-000-000",
        "",
        "   ",
    ]
    sql = (
        # S608 no aplica: la expresión la genera db/, sin datos; el corpus va con %s.
        "WITH src AS (SELECT * FROM unnest(%s::text[]) WITH ORDINALITY AS s(raw, pos)) "  # noqa: S608
        f"SELECT {normalize_nif_sql('src.raw')} FROM src ORDER BY src.pos"
    )
    with connect_read() as c:
        obtenido = [row[0] for row in c.execute(sql, [nifs]).fetchall()]

    assert obtenido == [normalize_nif(nif) for nif in nifs]
    # La barra sobrevive: sin ella ``ES/2024`` y ``ES-2024`` cambiarían de identidad.
    assert obtenido[nifs.index("N/A")] == "N/A"


# (grupo_id, empresa_id, nif_key, name_key): las señales ya normalizadas de cada fila.
_Senales = tuple[str | None, str | None, str | None, str | None]


@pytest.mark.parametrize(
    ("filas", "esperado"),
    [
        pytest.param(
            [
                (None, "10", "A-CANON", "ACCENTURE"),
                (None, "10", "A-CANON", "ACCENTURE"),
                (None, "20", "B-CANON", "SALESFORCE"),
                (None, "30", "C-CANON", "ORACLE"),
            ],
            [{0, 1}, {2}, {3}],
            id="maestro_por_empresa_id",
        ),
        pytest.param(
            [
                (None, None, "A28599033", "INDRA SISTEMAS"),
                (None, None, "A28599033", "MINSAIT BUSINESS CONSULTING"),
            ],
            [{0, 1}],
            id="solo_por_nif",
        ),
        pytest.param(
            [(None, "40", "B11111111", "ACME"), (None, "41", "A22222222", "ACME")],
            [{0, 1}],
            id="solo_por_nombre",
        ),
        pytest.param(
            [(None, None, None, "EMPRESA NORTE"), (None, None, None, "EMPRESA SUR")],
            [{0}, {1}],
            id="placeholder_no_une",
        ),
        pytest.param(
            [
                ("7", "50", "B11111111", "NORTH CONSULTING"),
                ("7", "51", "A22222222", "NORTH ADVISORY"),
            ],
            [{0, 1}],
            id="grupo_del_maestro",
        ),
        pytest.param(
            [
                (None, "66", "B81690471", "DELOITTE"),
                (None, "551", "B16436099", "DELOITTE TECHNOLOGY TRANSFORMATION"),
                (None, "116", "B86466448", "DELOITTE ADVISORY"),
            ],
            [{0, 1, 2}],
            id="grupo_curado_deloitte",
        ),
        pytest.param(
            [(None, None, None, None), (None, None, None, None), (None, "9", None, "SOLA")],
            [{0}, {1}, {2}],
            id="fila_sin_señales",
        ),
        pytest.param(
            [(None, None, "X1", "ALFA"), (None, None, "X1", "BETA"), (None, None, "X2", "BETA")],
            [{0, 1, 2}],
            id="cadena_transitiva",
        ),
    ],
)
def test_componentes_sql_reparten_por_identidad(filas: list[_Senales], esperado: list[set[int]]):
    sql = (
        # S608 no aplica: todo lo interpolado sale de db/; los datos van con %s.
        "WITH RECURSIVE base AS ("  # noqa: S608
        "SELECT * FROM unnest(%s::bigint[], %s::text[], %s::text[], %s::text[], %s::text[]) "
        "AS b(row_id, grupo_id, empresa_id, nif_key, name_key)),"
        " curated AS (SELECT * FROM unnest(%s::text[], %s::text[]) AS c(nif, grupo_key)),"
        f"{tokens_sql()},{components_sql()}{IDENTITY_TAIL_SELECT}"
    )
    params = [
        list(range(len(filas))),
        *(list(columna) for columna in zip(*filas, strict=True)),
        list(_CURATED_GROUPS_BY_NIF),
        [grupo[0] for grupo in _CURATED_GROUPS_BY_NIF.values()],
    ]
    with connect_read() as c:
        rows = c.execute(sql, params).fetchall()
    # `IDENTITY_TAIL_SELECT` ordena por row_id, que aquí es la posición.
    assert _particion([row[1] for row in rows]) == esperado


def test_prepare_company_identity_une_por_nif_y_no_por_placeholder():
    filas = pd.DataFrame(
        [
            ("INDRA SISTEMAS, S.A.", "A-28599033"),
            ("MINSAIT BUSINESS CONSULTING, S.L.", "A28599033"),
            ("Empresa Norte, S.L.", "N/A"),
            ("Empresa Sur, S.L.", "N/A"),
        ],
        columns=["nombre", "nif"],
    ).reindex(columns=_COLUMNAS)
    assert _particion(_prepare_company_identity(filas)[_GROUP_KEY].tolist()) == [{0, 1}, {2}, {3}]
