"""``describir_esquema`` / ``describir_tabla`` contra Postgres con el rol del MCP."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from db.consulta_libre import (
    ErrorConsulta,
    JSONValue,
    ejecutar_select,
    ejemplo_de,
    filas_aproximadas,
    inspeccionar_tabla,
)
from mcp_server.catalogo import CATALOGO, DOMINIOS, Visibilidad, tablas_visibles
from mcp_server.tools.consulta import consultar_sql
from mcp_server.tools.esquema import (
    describir_esquema,
    describir_tabla,
    glosario,
)
from tests.glosario import ejemplos_sql_del_glosario


def _dict(valor: JSONValue) -> dict[str, JSONValue]:
    assert isinstance(valor, dict)
    return valor


def _lista(valor: JSONValue) -> list[JSONValue]:
    assert isinstance(valor, list)
    return valor


def _nombres_de_columnas(d: dict[str, JSONValue]) -> set[str]:
    return {str(_dict(c)["nombre"]) for c in _lista(d["columnas"])}


def _tablas_listadas() -> set[str]:
    return {
        str(_dict(t)["tabla"])
        for dominio in _lista(describir_esquema()["dominios"])
        for t in _lista(_dict(dominio)["tablas"])
    }


def test_describir_esquema_lista_solo_visibles(rol_mcp: str) -> None:
    nombres = _tablas_listadas()
    assert "licitaciones" in nombres
    assert "api_keys" not in nombres
    assert nombres == {e.tabla for e in tablas_visibles()}


def test_describir_esquema_forma_y_glosario(rol_mcp: str) -> None:
    esquema = describir_esquema()
    assert esquema["glosario"] == glosario()
    sin_glosario = describir_esquema(incluir_glosario=False)
    assert "glosario" not in sin_glosario
    assert sin_glosario["dominios"] == esquema["dominios"]
    dominios = [_dict(d) for d in _lista(esquema["dominios"])]
    orden = [d["dominio"] for d in dominios]
    assert orden == [d for d in DOMINIOS if d in orden]
    for d in dominios:
        for t in _lista(d["tablas"]):
            tabla = _dict(t)
            assert set(tabla) - {"de_cliente"} == {"tabla", "descripcion", "filas_aprox"}
            assert ("de_cliente" in tabla) is CATALOGO[str(tabla["tabla"])].de_cliente
            filas = tabla["filas_aprox"]
            assert filas is None or (isinstance(filas, int) and filas >= 0)
    json.dumps(esquema)


def test_describir_tabla_users_sin_password_hash(rol_mcp: str) -> None:
    d = describir_tabla("users")
    assert "email" in _nombres_de_columnas(d)
    assert "password_hash" not in _nombres_de_columnas(d)
    # De una tabla de cliente nunca salen filas por aquí, aunque se pidan.
    assert "ejemplo" not in d


def test_describir_tabla_nunca_muestra_columnas_excluidas(rol_mcp: str) -> None:
    revisadas = 0
    for entrada in tablas_visibles():
        if entrada.visibilidad is not Visibilidad.COLUMNAS_EXCLUIDAS:
            continue
        d = describir_tabla(entrada.tabla)
        nombres = _nombres_de_columnas(d)
        assert nombres, entrada.tabla
        assert nombres <= set(entrada.columnas_permitidas), entrada.tabla
        assert not nombres & set(entrada.columnas_excluidas), entrada.tabla
        revisadas += 1
    assert revisadas >= 3


def test_describir_tabla_licitaciones_con_ejemplo(rol_mcp: str, tmp_db: Any) -> None:
    db_mod, _ = tmp_db
    with db_mod.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            [(f"LIC-ESQ-{i}", f"Expediente {i}", "2026-09-01T00:00:00+00:00") for i in range(5)],
        )
    d = describir_tabla("licitaciones")
    assert d["tabla"] == "licitaciones"
    assert d["dominio"] == "Licitaciones y fuente"
    assert d["descripcion"]
    por_nombre = {str(_dict(c)["nombre"]): _dict(c) for c in _lista(d["columnas"])}
    assert por_nombre["id_externo"]["nulo"] is False
    assert por_nombre["importe"]["nulo"] is True
    assert por_nombre["importe"]["tipo"] == "double precision"
    ejemplo = _dict(d["ejemplo"])
    assert ejemplo["n_filas"] == 3
    assert ejemplo["truncado"] is False
    assert "id_externo" in _lista(ejemplo["columnas"])
    indices = [_dict(ix) for ix in _lista(d["indices"])]
    assert any(ix["primaria"] is True for ix in indices)
    sin_ejemplo = describir_tabla("licitaciones", incluir_ejemplo=False)
    assert "ejemplo" not in sin_ejemplo
    assert sin_ejemplo["indices"]
    json.dumps(d)


def test_licitaciones_unicas_quita_solo_los_duplicados_confirmados(
    rol_mcp: str, tmp_db: Any
) -> None:
    """El rol del MCP la lee, y un ``pending`` o un ``rejected`` siguen contando."""
    db_mod, _ = tmp_db
    ids = ["U-CANONICA", "U-CONFIRMADA", "U-PENDIENTE", "U-RECHAZADA"]
    with db_mod.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            [(i, i, "2026-09-01T00:00:00+00:00") for i in ids],
        )
        c.executemany(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, status) "
            "VALUES (%s, 'U-CANONICA', 1, %s)",
            [
                ("U-CONFIRMADA", "confirmed"),
                ("U-PENDIENTE", "pending"),
                ("U-RECHAZADA", "rejected"),
            ],
        )
    r = consultar_sql(
        "SELECT id_externo FROM licitaciones_unicas WHERE id_externo LIKE 'U-%' ORDER BY 1"
    )
    assert r["filas"] == [["U-CANONICA"], ["U-PENDIENTE"], ["U-RECHAZADA"]]
    d = describir_tabla("licitaciones_unicas")
    assert "raw_keywords" not in _nombres_de_columnas(d)
    assert _dict(d["ejemplo"])["n_filas"] == 3


def test_describir_tabla_claves_foraneas(rol_mcp: str) -> None:
    fks = _lista(describir_tabla("adjudicaciones")["claves_foraneas"])
    esperada: JSONValue = {
        "columna": "licitacion_id",
        "tabla_destino": "licitaciones",
        "columna_destino": "id_externo",
    }
    assert esperada in fks


def test_las_fk_hacia_tablas_ocultas_no_se_muestran(rol_mcp: str) -> None:
    visibles = {e.tabla for e in tablas_visibles()}
    for e in tablas_visibles():
        for fk in _lista(describir_tabla(e.tabla)["claves_foraneas"]):
            assert _dict(fk)["tabla_destino"] in visibles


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
    nombres = {str(c["nombre"]) for c in columnas}
    assert "id" in nombres
    assert "password_hash" not in nombres


@pytest.mark.schema_propio  # crea una tabla
def test_filas_aproximadas_sin_estadisticas_no_dice_cero(rol_mcp: str, tmp_db: Any) -> None:
    db_mod, _ = tmp_db
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('LIC-F', 't', '2026-09-01')"
        )
        c.execute("CREATE TABLE sin_analizar AS SELECT 1 AS a")
        c.execute("ANALYZE licitaciones")
    r = filas_aproximadas(["licitaciones", "sin_analizar"])
    assert r == {"licitaciones": 1, "sin_analizar": None}


def test_ejemplo_de_acota_a_tres_filas(rol_mcp: str, tmp_db: Any) -> None:
    db_mod, _ = tmp_db
    with db_mod.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            [(f"LIC-EJ-{i}", "t", "2026-09-01T00:00:00+00:00") for i in range(10)],
        )
    r = ejemplo_de("licitaciones", ["id_externo", "titulo"])
    assert r.columnas == ["id_externo", "titulo"]
    assert r.n_filas == 3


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


def test_describir_tabla_funciona_en_todas_las_tablas_visibles(rol_mcp: str) -> None:
    """Ninguna tabla visible (tipos raros incluidos) tumba la tool ni deja el ejemplo vacío."""
    for entrada in tablas_visibles():
        d = describir_tabla(entrada.tabla)
        assert _nombres_de_columnas(d), entrada.tabla
        json.dumps(d)


#: Tipo de cada fecha que nombra el §7 del glosario, tal como lo afirma el texto.
_TIPOS_DEL_GLOSARIO_7 = {
    ("licitaciones", "fecha_publicacion"): "text",
    ("licitaciones", "fecha_limite"): "text",
    ("licitaciones", "fecha_extraccion"): "text",
    ("licitaciones", "primera_extraccion"): "text",
    ("adjudicaciones", "fecha_adjudicacion"): "text",
    ("licitaciones", "fecha_pub_d"): "date",
    ("licitaciones", "fecha_publicacion_ts"): "timestamp with time zone",
    ("licitaciones", "fecha_limite_ts"): "timestamp with time zone",
    ("licitaciones", "fecha_extraccion_ts"): "timestamp with time zone",
    ("licitaciones", "primera_extraccion_ts"): "timestamp with time zone",
    ("licitaciones", "fecha_inicio_ts"): "timestamp with time zone",
    ("licitaciones", "fecha_fin_ts"): "timestamp with time zone",
    ("licitaciones", "fecha_actualizacion_fuente_ts"): "timestamp with time zone",
    ("adjudicaciones", "fecha_adjudicacion_ts"): "timestamp with time zone",
}


def test_el_glosario_dice_el_tipo_real_de_las_fechas(rol_mcp: str) -> None:
    """Si la migración de fechas cambia un tipo (fase 2), el §7 del glosario tiene que cambiar."""
    seccion = glosario().split("## 7.", 1)[1].split("\n## ", 1)[0]
    tipos = {
        (tabla, str(c["nombre"])): str(c["tipo"])
        for tabla in {t for t, _ in _TIPOS_DEL_GLOSARIO_7}
        for c in inspeccionar_tabla(tabla, incluir_ejemplo=False)[0]
    }
    for (tabla, columna), tipo in _TIPOS_DEL_GLOSARIO_7.items():
        assert f"`{columna}`" in seccion, columna
        assert tipos.get((tabla, columna)) == tipo, f"{tabla}.{columna}: actualiza el §7"
