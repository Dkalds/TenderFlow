"""El orden de canónica, ejecutado: el SQL y su gemelo Python eligen la misma fila.

``tests/test_dedupe_publico.py`` compara los dos criterios como texto. Eso no ve
la deriva que solo aparece al ejecutar —un ``LIKE`` cuyo ``_`` actúa de comodín,
un ``NULL`` que Postgres ordena al final y Python no—, así que aquí se ordena el
mismo conjunto en los dos. Y, de punta a punta, que la vista materializada se
queda con la fila que dice el criterio.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.repositories.publico import refrescar_vista_canonicas
from db.sql_fragments import orden_canonico_sql
from services.dedupe import _rango_canonico
from tests.escenarios import sembrar_licitacion

_EXTRACCION = "2026-07-01T00:00:00+00:00"

# Mezcla las tres franjas del criterio y, dentro de cada una, los desempates por
# fecha de publicación, primera extracción e id. `bulkx` no es del carril bulk.
_FILAS: list[dict[str, Any]] = [
    {"id_externo": "ted:1", "fuente": "ted", "fecha_publicacion": "2020-01-01"},
    {"id_externo": "ted:0", "fuente": "ted", "fecha_publicacion": "2020-01-01"},
    {"id_externo": "pscp:B", "fuente": "pscp", "fecha_publicacion": "2026-05-01"},
    {"id_externo": "pscp:A", "fuente": "pscp", "fecha_publicacion": None},
    {"id_externo": "gal:1", "fuente": "galicia_rss", "fecha_publicacion": "2024-01-01"},
    {"id_externo": "raro:1", "fuente": "bulkx", "fecha_publicacion": "2021-01-01"},
    {"id_externo": "EXP-2", "fuente": "bulk_202606", "fecha_publicacion": "2026-06-01"},
    {"id_externo": "EXP-1", "fuente": "placsp", "fecha_publicacion": "2026-06-01"},
    {
        "id_externo": "EXP-0",
        "fuente": "placsp",
        "fecha_publicacion": None,
        "primera_extraccion": "2026-01-01T00:00:00+00:00",
    },
]


def _ids(consulta: str) -> list[str]:
    with connect() as c:
        return [str(r[0]) for r in c.execute(consulta).fetchall()]


def test_postgres_y_python_ordenan_igual(tmp_db) -> None:
    for fila in _FILAS:
        sembrar_licitacion(titulo="Suministro", estado=None, fecha_extraccion=_EXTRACCION, **fila)
    en_sql = _ids(
        f"SELECT l.id_externo FROM licitaciones l ORDER BY {orden_canonico_sql('l')}"  # noqa: S608 -- fragmento constante
    )
    en_python = [
        str(f["id_externo"])
        for f in sorted(
            ({**f, "fecha_extraccion": _EXTRACCION} for f in _FILAS), key=_rango_canonico
        )
    ]

    assert en_sql == en_python
    assert en_sql[:3] == ["EXP-1", "EXP-2", "EXP-0"]
    assert en_sql[-2:] == ["ted:0", "ted:1"]


@pytest.mark.parametrize(
    ("filas", "elegida"),
    [
        # TED publicó antes y aun así no gana por antigüedad.
        pytest.param(
            [("ted:A", "ted", "2026-03-01", None), ("pscp:A", "pscp", "2026-03-20", None)],
            "pscp:A",
            id="nunca-ted-si-hay-otra",
        ),
        pytest.param(
            [("EXP", "bulk_202603", "2026-03-25", None), ("pscp:B", "pscp", "2026-03-02", None)],
            "EXP",
            id="el-bulk-cuenta-como-placsp",
        ),
        # Un anuncio previo va al final aunque sea más antiguo o de una fuente mejor (v196).
        pytest.param(
            [("ted:previo", "ted", "2026-06-09", "PRE"), ("ted:lic", "ted", "2026-06-10", None)],
            "ted:lic",
            id="previo-de-la-misma-fuente",
        ),
        pytest.param(
            [
                ("placsp_consultas:L:1", "placsp_consultas", "2026-06-01", "CPM"),
                ("ted:D", "ted", "2026-06-20", None),
            ],
            "ted:D",
            id="consulta-previa-frente-a-ted",
        ),
        pytest.param(
            [("EXP", "placsp", "2026-06-01", "PRE"), ("pscp:E", "pscp", "2026-06-20", None)],
            "pscp:E",
            id="previo-de-placsp-frente-a-pscp",
        ),
        # Dentro de PLACSP, el cerrado va detrás del que sigue abierto (v205).
        pytest.param(
            [
                ("EXP-1", "bulk_202606", "2026-06-01", "RES"),
                ("EXP-2", "placsp", "2026-06-20", "PUB"),
            ],
            "EXP-2",
            id="relanzamiento-en-placsp",
        ),
        pytest.param(
            [("EXP", "placsp", "2026-06-01", "RES"), ("ted:G", "ted", "2026-06-20", "PUB")],
            "EXP",
            id="placsp-cerrado-frente-a-ted-abierto",
        ),
        pytest.param(
            [("EXP-1", "placsp", "2026-06-01", "RES"), ("EXP-2", "placsp", "2026-06-20", "RES")],
            "EXP-1",
            id="los-dos-cerrados-manda-la-antiguedad",
        ),
        # En PSCP solo relanza un expediente con otro código, abierto y posterior (v208).
        pytest.param(
            [
                ("pscp:u1:X1", "pscp", "2026-06-01", "ANUL"),
                ("pscp:u2:X1.1", "pscp", "2026-06-05", "PUB"),
            ],
            "pscp:u2:X1.1",
            id="relanzamiento-en-pscp",
        ),
        pytest.param(
            [
                ("pscp:u3:C1", "pscp", "2026-06-01", "AGR"),
                ("pscp:u4:C1", "pscp", "2026-06-10", "PUB"),
            ],
            "pscp:u3:C1",
            id="ficha-de-fase-atrasada-del-mismo-expediente",
        ),
        pytest.param(
            [
                ("pscp:u5:K", "pscp", "2026-06-01", "ANUL"),
                ("pscp:u6:K.1", "pscp", "2026-06-01", "PUB"),
            ],
            "pscp:u5:K",
            id="mismo-dia-no-dice-cual-relanza",
        ),
        # B ya está adjudicado: su ficha en PUB es una fase atrasada, no un relanzamiento.
        pytest.param(
            [
                ("pscp:u7:A", "pscp", "2026-06-01", "ANUL"),
                ("pscp:u8:B", "pscp", "2026-06-05", "PUB"),
                ("pscp:u9:B", "pscp", "2026-06-05", "ADJ"),
            ],
            "pscp:u7:A",
            id="fase-atrasada-de-otro-expediente",
        ),
    ],
)
def test_la_vista_se_queda_con_la_canonica(
    tmp_db, filas: list[tuple[str, str, str, str | None]], elegida: str
) -> None:
    """Filas que colapsan por clave: mismo órgano, CPV4, año-mes y título."""
    for id_externo, fuente, fecha, estado in filas:
        sembrar_licitacion(
            id_externo,
            "Servicio de mantenimiento de la plataforma municipal",
            fuente=fuente,
            fecha_publicacion=fecha,
            estado=estado,
            fecha_extraccion=_EXTRACCION,
        )

    refrescar_vista_canonicas()

    assert _ids("SELECT id_externo FROM licitaciones_canonicas") == [elegida]
