"""Paginación por cursor ordenada, de punta a punta contra Postgres.

Recorrer todas las páginas con cada orden tiene que dar **cada fila una vez**
y en el mismo orden que la consulta sin paginar, incluidos los importes
repetidos (el desempate por id) y los nulos (al final en los dos sentidos).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from config import settings
from db.database import connect
from tests.escenarios import sembrar_licitacion

_RUTA = "/api/v1/licitaciones/cursor"
_IMPORTES = {
    "C-01": 100.0,
    "C-02": 250.0,
    "C-03": 250.0,
    "C-04": None,
    "C-05": 50.0,
    "C-06": None,
    "C-07": 900.0,
}
_TITULOS = {
    "C-01": "Alfa soporte",
    "C-02": "Beta licencias",
    "C-03": "Gamma consultoría",
    "C-04": "Delta mantenimiento",
    "C-05": "Épsilon migración",
    # El de C-02: el desempate del orden por título es el id.
    "C-06": "Beta licencias",
    "C-07": "Eta auditoría",
}
_FECHADAS_DESC = sorted(_IMPORTES, reverse=True)


@pytest.fixture()
def sembrado(client: TestClient, auth: dict[str, str]) -> TestClient:
    for dia, (id_externo, importe) in enumerate(_IMPORTES.items(), start=5):
        sembrar_licitacion(
            id_externo,
            _TITULOS[id_externo],
            importe=importe,
            fecha_publicacion=f"2026-01-{dia:02}",
            tecnologia="SAP",
        )
    client.headers.update(auth)
    return client


def _sembrar_fecha(fecha: str | None, *ids: str) -> None:
    for id_externo in ids:
        sembrar_licitacion(
            id_externo, f"Fecha {fecha!r}", fecha_publicacion=fecha, tecnologia="SAP"
        )


def _recorrer(cliente: TestClient, **orden: str) -> list[str]:
    """Los ids de todas las páginas, de dos en dos; el total sólo se cuenta si se pide."""
    ids: list[str] = []
    total = None
    params: dict[str, Any] = {"with_total": True}
    for _ in range(20):
        resp = cliente.get(_RUTA, params={**orden, "limit": 2, **params})
        assert resp.status_code == 200, resp.text
        pagina = resp.json()
        if "with_total" in params:
            total = pagina["total"]
        else:
            assert pagina["total"] is None
        ids.extend(item["id_externo"] for item in pagina["items"])
        if not pagina["has_more"]:
            assert total == len(ids)
            return ids
        params = {"cursor": pagina["next_cursor"]}
    raise AssertionError(f"la paginación no terminó: {ids}")


@pytest.mark.parametrize(
    ("sort", "esperado"),
    [
        # Importe ascendente: empate 250 desempatado por id; nulos al final.
        ("importe", ["C-05", "C-01", "C-02", "C-03", "C-07", "C-04", "C-06"]),
        # Descendente: empate por id descendente; nulos también al final.
        ("-importe", ["C-07", "C-03", "C-02", "C-01", "C-05", "C-06", "C-04"]),
        ("-fecha_publicacion", _FECHADAS_DESC[::-1]),
        ("fecha_publicacion", _FECHADAS_DESC),
    ],
)
def test_cada_fila_una_vez_y_en_orden(sembrado: TestClient, sort: str, esperado: list[str]) -> None:
    assert _recorrer(sembrado, sort=sort) == esperado


def test_solo_estos_ids_y_dentro_de_los_demas_filtros(sembrado: TestClient) -> None:
    """Es como el Resumen sabe qué oportunidades tuyas caen en el ámbito."""
    sembrar_licitacion("EXP 12, lote 3", "Con coma", importe=300.0, tecnologia="SAP")
    params = {"ids": ["C-01", "EXP 12, lote 3", "NO-ESTA"], "importe_min": 200}

    pagina = sembrado.get(_RUTA, params=params).json()

    assert [i["id_externo"] for i in pagina["items"]] == ["EXP 12, lote 3"]
    assert sembrado.get(_RUTA, params={"ids": ["X"] * 51}).status_code == 422


@pytest.mark.parametrize(
    ("sort", "order_by"),
    [("titulo", "titulo, id_externo"), ("-titulo", "titulo DESC, id_externo DESC")],
)
def test_por_titulo_sale_en_el_orden_de_la_base(
    sembrado: TestClient, sort: str, order_by: str
) -> None:
    """El orden de texto lo decide la colación de la base, no Python: se le pregunta a ella."""
    with connect() as c:
        filas = c.execute(f"SELECT id_externo FROM licitaciones ORDER BY {order_by}").fetchall()  # noqa: S608
    esperado = [f[0] for f in filas]

    # Si coincidiera con el orden por id, ignorar el título pasaría en verde.
    assert esperado not in (_FECHADAS_DESC, _FECHADAS_DESC[::-1])
    assert _recorrer(sembrado, sort=sort) == esperado


@pytest.mark.parametrize("nucleo_tipado", [False, True])
def test_orden_por_defecto_atraviesa_las_fechas_nulas(
    sembrado: TestClient, monkeypatch: pytest.MonkeyPatch, nucleo_tipado: bool
) -> None:
    """Una página que acaba en fecha nula no puede dejar vacía la siguiente.

    El orden por defecto lleva los nulos delante (el de ``idx_lic_cursor``) y el
    cursor de una fila sin fecha viaja como ``|id``: sigue por la cola de nulos y
    luego por las fechadas. Con ``NUCLEO_TIPADO_LECTURA`` ese ``|id`` tampoco
    puede llegar a un cast de ``''``.
    """
    _sembrar_fecha(None, "C-08", "C-09", "C-10")
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_publicacion_ts = fecha_publicacion::timestamptz "
            "WHERE fecha_publicacion IS NOT NULL"
        )
    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", nucleo_tipado)

    assert _recorrer(sembrado) == ["C-10", "C-09", "C-08", *_FECHADAS_DESC]


def test_orden_por_defecto_con_fechas_vacias_heredadas_termina(sembrado: TestClient) -> None:
    """``''`` guardado y fecha nula viajan igual en el cursor (``|id``).

    El CHECK de formato de v59 es ``NOT VALID``: el histórico puede tener ``''``,
    que ordena **detrás** de todas las fechadas. Leer ``|id`` siempre como «nulo»
    volvía a empezar por las fechadas y el recorrido no terminaba nunca.
    """
    restriccion = "ck_licitaciones_fecha_publicacion_iso"
    with connect() as c:
        c.execute(f"ALTER TABLE licitaciones DROP CONSTRAINT {restriccion}")
    _sembrar_fecha(None, "C-08", "C-09", "C-10")
    _sembrar_fecha("", "V-01", "V-02", "V-03")
    with connect() as c:  # el estado de producción: CHECK presente, histórico sin validar
        c.execute(
            f"ALTER TABLE licitaciones ADD CONSTRAINT {restriccion} "
            "CHECK (fecha_publicacion IS NULL OR fecha_publicacion ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}') "
            "NOT VALID"
        )

    vacias = ["V-03", "V-02", "V-01"]
    assert _recorrer(sembrado) == ["C-10", "C-09", "C-08", *_FECHADAS_DESC, *vacias]


@pytest.mark.parametrize("origen", [{"sort": "importe"}, {}], ids=["importe", "por-defecto"])
def test_un_cursor_de_otro_orden_es_400(sembrado: TestClient, origen: dict[str, str]) -> None:
    cursor = sembrado.get(_RUTA, params={**origen, "limit": 2}).json()["next_cursor"]
    resp = sembrado.get(_RUTA, params={"sort": "titulo", "cursor": cursor, "limit": 2})
    assert resp.status_code == 400
