"""T5 — la bandeja «Próximas» del Radar: universo, orden y fecha prevista.

Lista **solo `PRE | CPM` abiertos**, con la fecha prevista cuando existe y «sin fecha»
cuando no (ADR-014). Sin Postgres: el SQL se captura en la frontera sin ejecutarlo, y la
ruta se llama directamente con el repositorio parcheado.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

from api.pagination import PageParams
from api.routes import radar as radar_route
from db.repositories.licitaciones import LicitacionRepository
from services.classification import ESTADOS_PRE_LICITACION
from shared.estados import ESTADOS_CERRADOS


def test_el_universo_son_los_dos_codigos_previos_y_ninguno_es_terminal() -> None:
    """Si uno entrara en `ESTADOS_CERRADOS`, la bandeja quedaría siempre vacía."""
    assert set(ESTADOS_PRE_LICITACION) == {"PRE", "CPM"}
    assert not set(ESTADOS_PRE_LICITACION) & set(ESTADOS_CERRADOS)


def test_las_consultas_acotan_cuentan_y_ordenan_en_el_servidor() -> None:
    ctx = MagicMock()
    ejecutar = ctx.__enter__.return_value.execute
    ejecutar.return_value.fetchone.return_value = (0, 0)
    with (
        patch("db.repositories.licitaciones.connect_read", return_value=ctx),
        patch("db.repositories.licitaciones.rows_to_dicts", return_value=[]),
    ):
        LicitacionRepository().proximas(estados=ESTADOS_PRE_LICITACION)

    conteos, datos = (" ".join(c.args[0].split()) for c in ejecutar.call_args_list)
    for llamada in ejecutar.call_args_list:
        sql, valores = llamada.args
        assert "licitaciones.estado IN" in sql
        assert list(valores[:2]) == ["PRE", "CPM"]
        assert "NOT IN" in sql
        assert set(ESTADOS_CERRADOS) <= set(valores)

    # Los denominadores no salen de la página servida, y `count(col)` no cuenta NULL.
    assert "count(*)" in conteos
    assert "count(licitaciones.fecha_inicio)" in conteos

    # `GET /licitaciones` no trae `fecha_inicio`: es la razón de esta bandeja.
    seleccion, orden = datos.split("ORDER BY")
    assert "SELECT licitaciones.id_externo" in seleccion
    assert "licitaciones.fecha_inicio" in seleccion.split(" FROM ")[0]
    # Las que no tienen fecha van al final, no se esconden, y el desempate es estable.
    assert orden.strip().startswith("licitaciones.fecha_inicio ASC NULLS LAST")
    assert "licitaciones.id_externo ASC" in orden
    assert "fecha_inicio IS NOT NULL" not in datos


def test_sin_estados_no_se_abre_la_conexion() -> None:
    """Un universo vacío no es una consulta sin `WHERE`: es cero filas."""
    with patch("db.repositories.licitaciones.connect_read") as conectar:
        assert LicitacionRepository().proximas(estados=()) == ([], 0, 0)

    conectar.assert_not_called()


def test_la_ruta_declara_universo_y_conteos_y_no_rellena_la_fecha() -> None:
    con_fecha: dict[str, Any] = {
        "id_externo": "PRE-1",
        "titulo": "Programa de actividades de Navidad",
        "organo_contratacion": "Distrito de Chamberí",
        "importe": 351641.8,
        "estado": "PRE",
        "fecha_publicacion": "2026-05-22",
        "fecha_inicio": "2026-11-01",
        "ccaa": "MAD",
        "cpv": "92000000",
        "url": None,
        "tecnologia": None,
    }
    sin_fecha = con_fecha | {"id_externo": "CPM-1", "estado": "CPM", "fecha_inicio": None}

    with patch.object(
        radar_route._lic_repo, "proximas", return_value=([con_fecha, sin_fecha], 47, 3)
    ):
        resultado = asyncio.run(
            radar_route.get_proximas(page=PageParams(limit=50, offset=0), _ctx={})
        )

    # El cliente recibe los códigos y la procedencia de la fecha, no los reescribe.
    assert resultado.estados == ["PRE", "CPM"]
    assert resultado.fecha_prevista_origen == "planned_period_start"
    # Los totales son los del repositorio, no los de la página.
    assert (resultado.total, resultado.con_fecha_prevista) == (47, 3)
    # `None` es «sin fecha»: ni cadena vacía, ni la de publicación, ni una derivada.
    assert [i.fecha_prevista for i in resultado.items] == ["2026-11-01", None]
    assert resultado.items[1].fecha_publicacion == "2026-05-22"
    # Puntuar un expediente sin plazo exigiría inventar la dimensión que falta.
    assert not {"score", "band"} & set(resultado.items[0].model_dump())
