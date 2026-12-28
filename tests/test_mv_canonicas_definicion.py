"""La vista ``licitaciones_canonicas`` define lo mismo que los fragmentos del repositorio.

La vista congela su cuerpo en la migración: si se separa de los fragmentos que el
repositorio considera canónicos **nada falla**, y las superficies públicas sirven un
conjunto que no es el que su código dice servir. Por eso se compara el literal entero.

Si este fichero falla, la corrección **no** es editar la revisión vigente, que ya corrió:
es escribir una nueva que reconstruya la vista y apuntar ``_REVISION`` a ella.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from db.repositories.publico import _BASE_WHERE, _organo_slug_sql
from db.sql_fragments import (
    clave_canonica_agrupable_sql,
    exclude_duplicados_sql,
    orden_canonico_sql,
)

# La última revisión que cambia el cuerpo de la vista: apuntar a una vieja haría pasar el
# test contra una vista que ya no existe en producción.
_REVISION: Any = importlib.import_module("db.alembic.versions.v208_mv_canonicas_relanzamiento_pscp")
_CUERPO: str = _REVISION._CUERPO


def test_el_cuerpo_congelado_es_el_que_componen_los_fragmentos() -> None:
    clave = clave_canonica_agrupable_sql("l")
    esperado = (
        f"SELECT DISTINCT ON ({clave}) "  # noqa: S608 -- no se ejecuta: se compara
        "l.id_externo, l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion, "
        f"l.organo_contratacion, {_organo_slug_sql('l')} AS organo_slug "
        f"FROM licitaciones l WHERE {_BASE_WHERE} "
        f"ORDER BY {clave}, {orden_canonico_sql('l')}"
    )
    assert esperado == _CUERPO


def test_la_vista_excluye_los_duplicados_y_desempata_por_la_clave_primaria() -> None:
    """La clave canónica tapa las reemisiones que nadie miró y ``licitaciones_duplicados``
    los pares que confirmó un humano: hacen falta los dos. Y sin el desempate final la
    URL de un contrato en el sitemap cambiaría entre refrescos."""
    assert "licitaciones_duplicados" in exclude_duplicados_sql("l.id_externo")
    assert exclude_duplicados_sql("l.id_externo") in _CUERPO
    assert _CUERPO.endswith("l.id_externo")


def test_la_vista_tiene_el_indice_unico_que_exige_el_refresco_concurrente() -> None:
    """Sin ``CONCURRENTLY`` el refresco bloquea las lecturas de la superficie pública."""
    fuente = Path(_REVISION.__file__).read_text(encoding="utf-8")
    assert "CREATE UNIQUE INDEX uq_{VISTA_NUEVA}_id_externo ON {VISTA_NUEVA} (id_externo)" in fuente
