"""Glosario y tools de esquema del MCP: lo que no necesita Postgres (unitarios)."""

from __future__ import annotations

import re
from typing import Any

import pytest

from mcp_server.catalogo import tablas_visibles
from mcp_server.tools import ErrorHerramienta
from mcp_server.tools.esquema import describir_tabla, glosario
from tests.glosario import ejemplos_sql_del_glosario


@pytest.mark.parametrize(
    "tabla",
    ['users"; --', "api_keys", "pg_shadow", "LICITACIONES", "", "mcp_oauth_tokens"],
)
def test_describir_tabla_rechaza_fuera_de_catalogo(tabla: str) -> None:
    with pytest.raises(ErrorHerramienta) as e:
        describir_tabla(tabla)
    assert "describir_esquema" in (e.value.pista or "")


def test_el_error_lista_las_tablas_validas_y_no_repite_basura() -> None:
    hostil = "x" * 5_000
    with pytest.raises(ErrorHerramienta) as e:
        describir_tabla(hostil)
    assert "licitaciones" in (e.value.pista or "")
    assert hostil not in e.value.mensaje
    assert len(e.value.mensaje) < 300


def test_glosario_no_vacio_y_cubre_canonica_e_importe() -> None:
    g = glosario()
    assert "canónica" in g
    assert "importe" in g


def test_glosario_cubre_los_puntos_del_brief() -> None:
    g = glosario()
    for fragmento in (
        "licitaciones_duplicados",
        "importe_adjudicado",
        "importe_tipo",
        "con_iva",
        "estado",
        "id_externo",
        "NIF",
        "DIR3",
        "organization_id",
        "pursuit",
        "tecnologia",
        "text",
    ):
        assert fragmento in g, fragmento


def test_glosario_es_compacto_y_se_lee_una_sola_vez() -> None:
    assert len(glosario().splitlines()) < 250
    assert glosario() is glosario()


def test_ejemplos_del_glosario_solo_tocan_tablas_visibles() -> None:
    visibles = {e.tabla for e in tablas_visibles()}
    ejemplos = ejemplos_sql_del_glosario()
    assert len(ejemplos) >= 6
    for sql in ejemplos:
        tablas = re.findall(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", sql, flags=re.IGNORECASE)
        assert tablas, sql
        for t in tablas:
            # CTEs del propio ejemplo (WITH x AS …) no son tablas.
            if re.search(rf"\bWITH\s+{t}\b|,\s*{t}\s+AS\b", sql):
                continue
            assert t in visibles, f"{t} no es visible en: {sql}"


def test_describir_esquema_y_tabla_cachean_metadatos_y_permiten_sin_ejemplo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from db.consulta_libre import ResultadoConsulta
    from mcp_server.tools import esquema as mod

    mod.limpiar_cache_esquema()
    monkeypatch.setenv("MCP_DATABASE_URL", "postgresql://mcp@localhost/cache_test")
    llamadas_filas = 0

    def _filas(tablas: list[str]) -> dict[str, int]:
        nonlocal llamadas_filas
        llamadas_filas += 1
        return {t: 10 for t in tablas}

    monkeypatch.setattr(mod, "filas_aproximadas", _filas)
    mod.describir_esquema(incluir_glosario=False)
    mod.describir_esquema(incluir_glosario=False)
    assert llamadas_filas == 1

    llamadas_meta = 0
    llamadas_ejemplo = 0

    def _inspeccionar(
        tabla: str,
        *,
        columnas_permitidas: Any = None,
        columnas_excluidas: Any = (),
        incluir_ejemplo: bool = True,
        n_ejemplo: int = 3,
        clientes: bool = False,
    ) -> tuple[Any, Any, Any, Any]:
        nonlocal llamadas_meta
        llamadas_meta += 1
        ej = ResultadoConsulta(["id"], [[1]], 1, False, 1) if incluir_ejemplo else None
        return (
            [{"nombre": "id", "tipo": "integer", "nulo": False}],
            [],
            [
                {
                    "nombre": "licitaciones_pkey",
                    "metodo": "btree",
                    "unico": True,
                    "primaria": True,
                    "columnas": ["id"],
                    "definicion": "CREATE UNIQUE INDEX licitaciones_pkey ON licitaciones (id)",
                }
            ],
            ej,
        )

    def _ejemplo(tabla: str, cols: Any) -> ResultadoConsulta:
        nonlocal llamadas_ejemplo
        llamadas_ejemplo += 1
        return ResultadoConsulta(["id"], [[2]], 1, False, 1)

    monkeypatch.setattr(mod, "inspeccionar_tabla", _inspeccionar)
    monkeypatch.setattr(mod, "ejemplo_de", _ejemplo)

    sin_ej = mod.describir_tabla("licitaciones", incluir_ejemplo=False)
    assert "ejemplo" not in sin_ej
    assert sin_ej["indices"] and llamadas_meta == 1 and llamadas_ejemplo == 0

    # Segunda llamada con incluir_ejemplo=True reutiliza metadatos cacheados y pide ejemplo fresco.
    con_ej = mod.describir_tabla("licitaciones", incluir_ejemplo=True)
    assert llamadas_meta == 1 and llamadas_ejemplo == 1
    assert isinstance(con_ej["ejemplo"], dict) and con_ej["ejemplo"]["filas"] == [[2]]
    mod.limpiar_cache_esquema()
