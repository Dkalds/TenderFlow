"""``describir_esquema`` / ``describir_tabla`` contra Postgres con el rol del MCP."""

from __future__ import annotations

import json
import re
from types import ModuleType

import pytest

from db.consulta_libre import (
    ErrorConsulta,
    ejecutar_select,
    ejemplo_de,
    filas_aproximadas,
    inspeccionar_tabla,
)
from mcp_server.catalogo import CATALOGO, DOMINIOS, Visibilidad, tablas_visibles
from mcp_server.tools.consulta import consultar_sql
from mcp_server.tools.esquema import describir_esquema, describir_tabla, glosario
from tests.escenarios import sembrar_licitacion
from tests.glosario import ejemplos_sql_del_glosario


def test_describir_esquema_lista_solo_visibles_por_dominio(rol_mcp: str) -> None:
    esquema = describir_esquema()
    json.dumps(esquema)
    assert esquema["glosario"] == glosario()
    sin_glosario = describir_esquema(incluir_glosario=False)
    assert "glosario" not in sin_glosario
    assert sin_glosario["dominios"] == esquema["dominios"]

    orden = [d["dominio"] for d in esquema["dominios"]]
    assert orden == [d for d in DOMINIOS if d in orden]
    tablas = [t for d in esquema["dominios"] for t in d["tablas"]]
    assert {t["tabla"] for t in tablas} == {e.tabla for e in tablas_visibles()}
    for t in tablas:
        assert set(t) - {"de_cliente"} == {"tabla", "descripcion", "filas_aprox"}
        assert ("de_cliente" in t) is CATALOGO[t["tabla"]].de_cliente
        filas = t["filas_aprox"]
        assert filas is None or (isinstance(filas, int) and filas >= 0)


def test_describir_cada_tabla_visible_no_enseña_lo_oculto(rol_mcp: str) -> None:
    """Ni columnas excluidas ni FK a tablas ocultas; y ningún tipo raro tumba la tool."""
    visibles = {e.tabla for e in tablas_visibles()}
    con_exclusiones = 0
    for entrada in tablas_visibles():
        d = describir_tabla(entrada.tabla)
        json.dumps(d)
        nombres = {c["nombre"] for c in d["columnas"]}
        assert nombres, entrada.tabla
        assert "password_hash" not in nombres, entrada.tabla
        assert {fk["tabla_destino"] for fk in d["claves_foraneas"]} <= visibles, entrada.tabla
        # De una tabla de cliente nunca salen filas por aquí, aunque se pidan.
        assert ("ejemplo" in d) is not entrada.de_cliente, entrada.tabla
        if entrada.visibilidad is Visibilidad.COLUMNAS_EXCLUIDAS:
            con_exclusiones += 1
            assert nombres <= set(entrada.columnas_permitidas), entrada.tabla
            assert not nombres & set(entrada.columnas_excluidas), entrada.tabla
            if not entrada.de_cliente:
                assert set(d["ejemplo"]["columnas"]) == nombres, entrada.tabla
    assert con_exclusiones >= 3


def test_describir_tabla_licitaciones_con_ejemplo_de_tres_filas(rol_mcp: str) -> None:
    for i in range(5):
        sembrar_licitacion(f"LIC-ESQ-{i}", f"Expediente {i}")
    d = describir_tabla("licitaciones")
    json.dumps(d)
    assert d["tabla"] == "licitaciones"
    assert d["dominio"] == "Licitaciones y fuente"
    assert d["descripcion"]
    por_nombre = {c["nombre"]: c for c in d["columnas"]}
    assert por_nombre["id_externo"]["nulo"] is False
    assert por_nombre["importe"]["nulo"] is True
    assert por_nombre["importe"]["tipo"] == "double precision"
    assert d["ejemplo"]["n_filas"] == 3
    assert d["ejemplo"]["truncado"] is False
    assert "id_externo" in d["ejemplo"]["columnas"]
    assert any(ix["primaria"] is True for ix in d["indices"])
    sin_ejemplo = describir_tabla("licitaciones", incluir_ejemplo=False)
    assert "ejemplo" not in sin_ejemplo
    assert sin_ejemplo["indices"]

    r = ejemplo_de("licitaciones", ["id_externo", "titulo"])
    assert r.columnas == ["id_externo", "titulo"]
    assert r.n_filas == 3


def test_licitaciones_unicas_quita_solo_los_duplicados_confirmados(
    rol_mcp: str, db: ModuleType
) -> None:
    """El rol del MCP la lee, y un ``pending`` o un ``rejected`` siguen contando."""
    for i in ("U-CANONICA", "U-CONFIRMADA", "U-PENDIENTE", "U-RECHAZADA"):
        sembrar_licitacion(i, i)
    with db.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, status) "
            "VALUES (%s, 'U-CANONICA', 1, %s)",
            [
                ("U-CONFIRMADA", "confirmed"),
                ("U-PENDIENTE", "pending"),
                ("U-RECHAZADA", "rejected"),
            ],
        )
    r = consultar_sql("SELECT id_externo FROM licitaciones_unicas ORDER BY 1")
    assert r["filas"] == [["U-CANONICA"], ["U-PENDIENTE"], ["U-RECHAZADA"]]
    d = describir_tabla("licitaciones_unicas")
    assert "raw_keywords" not in {c["nombre"] for c in d["columnas"]}
    assert d["ejemplo"]["n_filas"] == 3


def test_describir_tabla_claves_foraneas(rol_mcp: str) -> None:
    assert {
        "columna": "licitacion_id",
        "tabla_destino": "licitaciones",
        "columna_destino": "id_externo",
    } in describir_tabla("adjudicaciones")["claves_foraneas"]


def test_introspeccion_no_interpola_el_nombre(rol_mcp: str) -> None:
    hostil = 'users"; DROP TABLE users; --'
    assert inspeccionar_tabla(hostil, incluir_ejemplo=False) == ([], [], [], None)
    assert filas_aproximadas([hostil]) == {hostil: None}
    with pytest.raises(ErrorConsulta):
        ejemplo_de(hostil, ["id"])
    with pytest.raises(ErrorConsulta):
        ejemplo_de("users", ['id" FROM users; --'])


def test_inspeccionar_tabla_respeta_los_privilegios_del_rol(rol_mcp: str) -> None:
    assert inspeccionar_tabla("users", incluir_ejemplo=False)[0] == []  # el rol de mercado
    columnas = inspeccionar_tabla("users", incluir_ejemplo=False, clientes=True)[0]
    nombres = {c["nombre"] for c in columnas}
    assert "id" in nombres
    assert "password_hash" not in nombres


@pytest.mark.schema_propio  # crea una tabla
def test_filas_aproximadas_sin_estadisticas_no_dice_cero(rol_mcp: str, db: ModuleType) -> None:
    sembrar_licitacion("LIC-F", "t")
    with db.connect() as c:
        c.execute("CREATE TABLE sin_analizar AS SELECT 1 AS a")
        c.execute("ANALYZE licitaciones")
    r = filas_aproximadas(["licitaciones", "sin_analizar"])
    assert r == {"licitaciones": 1, "sin_analizar": None}


def test_los_ejemplos_del_glosario_se_ejecutan_con_el_rol_mcp(rol_mcp: str) -> None:
    """Cada ejemplo SQL del glosario es válido contra el esquema real y visible."""
    ejemplos = ejemplos_sql_del_glosario()
    assert len(ejemplos) >= 10
    de_cliente = [e.tabla for e in tablas_visibles() if e.de_cliente]
    for sql in ejemplos:
        try:
            ejecutar_select(sql, clientes=any(re.search(rf"\b{t}\b", sql) for t in de_cliente))
        except ErrorConsulta as exc:
            pytest.fail(f"{exc.sqlstate}: {exc.mensaje}\n{sql}")


_TIMESTAMPTZ = "timestamp with time zone"
#: Tipo de cada fecha que nombra el §7 del glosario, tal como lo afirma el texto.
_TIPOS_DEL_GLOSARIO_7 = {
    "licitaciones": {
        "fecha_publicacion": "text",
        "fecha_limite": "text",
        "fecha_extraccion": "text",
        "primera_extraccion": "text",
        "fecha_pub_d": "date",
        "fecha_publicacion_ts": _TIMESTAMPTZ,
        "fecha_limite_ts": _TIMESTAMPTZ,
        "fecha_extraccion_ts": _TIMESTAMPTZ,
        "primera_extraccion_ts": _TIMESTAMPTZ,
        "fecha_inicio_ts": _TIMESTAMPTZ,
        "fecha_fin_ts": _TIMESTAMPTZ,
        "fecha_actualizacion_fuente_ts": _TIMESTAMPTZ,
    },
    "adjudicaciones": {"fecha_adjudicacion": "text", "fecha_adjudicacion_ts": _TIMESTAMPTZ},
}


@pytest.mark.parametrize("tabla", _TIPOS_DEL_GLOSARIO_7)
def test_el_glosario_dice_el_tipo_real_de_las_fechas(rol_mcp: str, tabla: str) -> None:
    """Si la migración de fechas cambia un tipo (fase 2), el §7 del glosario tiene que cambiar."""
    esperados = _TIPOS_DEL_GLOSARIO_7[tabla]
    seccion = glosario().split("## 7.", 1)[1].split("\n## ", 1)[0]
    assert [c for c in esperados if f"`{c}`" not in seccion] == []
    reales = {c["nombre"]: c["tipo"] for c in inspeccionar_tabla(tabla, incluir_ejemplo=False)[0]}
    assert {c: reales.get(c) for c in esperados} == esperados
