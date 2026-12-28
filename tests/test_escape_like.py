"""Un texto de usuario con ``\\``, ``%`` y ``_`` se busca como texto.

Postgres usa la barra invertida como carácter de escape de ``LIKE``/``ILIKE``
aunque la sentencia no lleve ``ESCAPE``: sin doblar la del usuario, la búsqueda
casa con la cadena sin la barra, y un patrón acabado en barra es un error (un 500).
El patrón solo se puede juzgar ejecutándolo: se siembran cuatro filas que se
distinguen justo en esos tres caracteres.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from db.sql_fragments import escape_like
from shared.dto import FiltrosLicitacion

LITERAL = r"C:\100%_x"

# Solo ``LIT`` contiene el literal; cada una de las otras es lo que casaría si uno
# de los tres caracteres no se escapara.
_TEXTOS = {
    "LIT": LITERAL,
    "SIN-BARRA": r"C:100%_x",
    "COMODIN-PCT": r"C:\100abc_x",
    "COMODIN-GUION": r"C:\100%Zx",
}


def test_la_barra_se_dobla_antes_de_escapar_los_comodines():
    assert escape_like(r"a\b%c_d") == r"a\\b\%c\_d"
    # En el otro orden, la barra que escapa al `%` saldría doblada: `\\%`.
    assert escape_like("%") == r"\%"


@pytest.mark.parametrize("texto", ["\\", "C:\\", "\\\\", "%\\", "_\\", "a\\\\\\", "SAP\\"])
def test_el_texto_escapado_nunca_deja_una_barra_suelta_al_final(texto):
    escapado = escape_like(texto)
    barras_finales = len(escapado) - len(escapado.rstrip("\\"))
    assert barras_finales % 2 == 0


def test_no_vuelve_a_haber_una_segunda_copia_del_escapado():
    """Las copias divergieron una vez; un escapado nuevo se importa, no se teclea."""
    raiz = Path(__file__).resolve().parents[1]
    paquetes = [
        "api",
        "config",
        "db",
        "llm",
        "observability",
        "scheduler",
        "scraper",
        "services",
        "shared",
    ]
    escapa_comodin = re.compile(r"""\.replace\(\s*["']%["']""")
    copias = [
        fichero.relative_to(raiz).as_posix()
        for paquete in paquetes
        for fichero in (raiz / paquete).rglob("*.py")
        if escapa_comodin.search(fichero.read_text(encoding="utf-8"))
    ]
    assert copias == ["db/sql_fragments.py"]


@pytest.fixture()
def sembrado(tmp_db: object) -> None:
    from db.upsert import Licitacion, upsert_licitaciones

    cierre = (datetime.now(UTC).date() + timedelta(days=10)).isoformat()
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=id_externo,
                titulo=f"Migración de la ruta {texto} a la nube",
                descripcion="Servicio de migración de ficheros",
                organo_contratacion=f"Ayuntamiento de {texto}",
                cpv=f"{texto}-9",
                estado="PUB",
                fecha_publicacion="2026-01-01T00:00:00+00:00",
                fecha_extraccion="2026-01-01",
                fecha_limite=cierre,
                tecnologia="SAP",
                ccaa="Madrid",
            )
            for id_externo, texto in _TEXTOS.items()
        ]
    )


def _ids(filas: list[dict[str, Any]]) -> set[str]:
    return {str(f["id_externo"]) for f in filas}


@pytest.mark.parametrize(
    ("criterio", "esperadas"),
    [
        ({"keyword": LITERAL}, {"LIT"}),
        ({"cpv": LITERAL}, {"LIT"}),
        # `C:\` escapaba al `%` de cierre: el patrón pedía un `%` literal.
        ({"keyword": "C:\\"}, {"LIT", "COMODIN-PCT", "COMODIN-GUION"}),
    ],
    ids=["keyword", "cpv", "keyword-acabada-en-barra"],
)
def test_agenda_el_criterio_se_busca_como_literal(sembrado, criterio, esperadas):
    from db.repositories.agenda import signal_rows
    from services.watchlist_rules import WatchlistRule, predicado_de_regla

    clausulas = predicado_de_regla(WatchlistRule(id=1, **criterio))
    assert clausulas is not None
    assert _ids(signal_rows(clausulas, user_id=1, organization_id=1)) == esperadas


# Cada entrada es un camino distinto hasta un LIKE: SA Core (`_base_filters`,
# `search_advanced`), la rama FTS del listado (`_list_fts`, que arma su propio
# SQL) y las consultas a mano con `ESCAPE '\'`.
_BUSQUEDAS: dict[str, Callable[[Any], set[str]]] = {
    "cursor_q": lambda r: _ids(r.list_cursor(FiltrosLicitacion(q=LITERAL))),
    "cursor_cpv": lambda r: _ids(r.list_cursor(FiltrosLicitacion(cpv=LITERAL))),
    "cursor_organo": lambda r: _ids(r.list_cursor(FiltrosLicitacion(organo=LITERAL))),
    "listado_cpv": lambda r: _ids(r.list_paginated(FiltrosLicitacion(cpv=LITERAL))[0]),
    "listado_organo": lambda r: _ids(r.list_paginated(FiltrosLicitacion(organo=LITERAL))[0]),
    "fts_cpv": lambda r: _ids(r.list_paginated(FiltrosLicitacion(q="nube", cpv=LITERAL))[0]),
    "fts_organo": lambda r: _ids(r.list_paginated(FiltrosLicitacion(q="nube", organo=LITERAL))[0]),
    "avanzada_q": lambda r: _ids(r.search_advanced(q=LITERAL)[0]),
    "pdf_q": lambda r: _ids(r.fetch_for_pdf(q=LITERAL)),
}


@pytest.mark.parametrize("camino", sorted(_BUSQUEDAS))
def test_licitaciones_el_texto_se_busca_como_literal(sembrado, camino):
    from db.repositories.licitaciones import LicitacionRepository

    assert _BUSQUEDAS[camino](LicitacionRepository()) == {"LIT"}


@pytest.mark.parametrize("q", [None, "nube"], ids=["sa_core", "fts"])
def test_licitaciones_una_tecnologia_predicha_acabada_en_barra_no_revienta(sembrado, q):
    """El valor llega tal cual de la query string: sin escapar era un 500 desde fuera."""
    from db.database import connect
    from db.repositories.licitaciones import LicitacionRepository

    with connect() as c:
        for id_externo, predichas in (("LIT", "ORACLE,SAP\\"), ("SIN-BARRA", "ORACLE,SAP")):
            c.execute(
                "UPDATE licitaciones SET ml_tecnologias = %s WHERE id_externo = %s",
                [predichas, id_externo],
            )

    filtros = FiltrosLicitacion(q=q, tecnologia_predicha="SAP\\")
    assert _ids(LicitacionRepository().list_paginated(filtros)[0]) == {"LIT"}


@pytest.mark.parametrize("criterio", ["keyword", "cpv"])
def test_regla_de_vigilancia_el_texto_se_busca_como_literal(sembrado, criterio):
    from services.watchlist_rules import WatchlistRule, list_matches

    assert _ids(list_matches(WatchlistRule(**{criterio: LITERAL}))) == {"LIT"}
