"""La vista materializada define lo mismo que los fragmentos del repositorio.

Desde la revisión ``v94`` la definición de «qué contrato se publica» vive en la
vista ``licitaciones_canonicas`` (redefinida en ``v98`` para acotarla al universo
tecnológico, en ``v99`` para admitir la señal de ML/LLM/pliego, en ``v102`` para
agrupar por una clave que el upsert no reescribe, en ``v157`` para contar el bulk
como PLACSP y poner TED al final, en ``v168`` para admitir lo que entra por su
CPV, como el listado, en ``v196`` para que un anuncio previo no tape a su
licitación, en ``v198`` para llevar el órgano y su slug, y en ``v205`` para que
un expediente cerrado no tape a su relanzamiento, y en ``v208`` para lo mismo
en PSCP), y las seis superficies
indexables se limitan a leer de ella. Eso resuelve el coste —de ~200 s por petición a ~10 s por pasada
del pipeline— pero abre un modo de fallo nuevo: la vista congela su cuerpo en la
migración, y si ese cuerpo se separa de los fragmentos que el repositorio
considera canónicos, **nada falla**. La superficie serviría, muy deprisa, un
conjunto que no es el que su propio código dice servir.

Este fichero es la única cosa que impide eso, y por eso compara el literal
congelado carácter a carácter en vez de comprobar propiedades sueltas.

Aquí viven además dos propiedades que antes se comprobaban sobre el SQL de cada
consulta (``tests/test_dedupe_publico.py``) y que al materializar dejaron de
estar allí: siguen siendo ciertas, pero ahora son propiedades **de la vista**.

Si este fichero falla, la corrección **no** es editar la constante de la
revisión vigente: esa migración ya corrió y describe la vista que existe en
producción. Es escribir una revisión nueva que reconstruya la vista con la
definición nueva y mover ``_RUTA_VISTA`` a ella (v94 → v98 fue la primera vez;
v99, v102, v157, v168, v196, v198, v205 y v208, las siguientes).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from db.repositories.publico import _organo_slug_sql
from db.sql_fragments import (
    clave_canonica_agrupable_sql,
    exclude_duplicados_sql,
    orden_canonico_sql,
)

# La revisión que define la vista HOY. Cada redefinición mueve este puntero:
# v94 la creó; v98 la acotó al universo tecnológico; v99 le añadió la señal de
# ML/LLM/pliego; v102 cambió la componente temporal de la clave por una que el
# upsert no reescribe; v157 cambió el primer criterio de orden (PLACSP con el
# bulk → resto → TED); v168 admitió lo que entra por su CPV, el universo del
# listado; v196 puso delante el criterio del anuncio previo; v198 añadió dos
# columnas, el órgano y su slug; v205 puso el expediente cerrado de PLACSP detrás
# del abierto; v208, el de PSCP que su relanzamiento sustituye. (v156 también la
# rehace, pero con el cuerpo de v102: solo cambia el tipo de `importe`.) Apuntar
# a una revisión vieja haría pasar el test contra una vista que ya no existe en
# producción.
_RUTA_VISTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v208_mv_canonicas_relanzamiento_pscp.py"
)


def _cargar_revision_vigente() -> Any:
    """Carga la revisión por ruta: ``db/alembic/versions/`` no es un paquete."""
    spec = importlib.util.spec_from_file_location(
        "v208_mv_canonicas_relanzamiento_pscp", _RUTA_VISTA
    )
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_REVISION = _cargar_revision_vigente()
_CUERPO: str = _REVISION._CUERPO


def _publicable_esperado() -> str:
    """El umbral de sustancia más el dedupe marcado, compuesto desde el repositorio."""
    from db.repositories.publico import _BASE_WHERE

    return str(_BASE_WHERE)


def test_el_cuerpo_congelado_es_el_que_componen_los_fragmentos() -> None:
    """La comprobación que hace seguro congelar la definición.

    Se reconstruye el cuerpo desde las mismas piezas que usa el repositorio y se
    compara con el literal de la migración. Cualquier deriva —un umbral que
    cambie, un criterio de desempate que se mueva, una componente que se caiga de
    la clave— falla aquí y no en producción tres semanas después.

    Dos cosas del literal son contrato y no estilo. El ``WHERE`` de
    publicabilidad va **antes** del criterio de canónica: una fila pobre no puede
    tapar a la buena, o el contrato desaparecería entero de la superficie sin que
    fallara ninguna consulta. Y ``id_externo``, ``titulo``, ``ccaa`` y
    ``fecha_extraccion`` están en la proyección porque ``pagina_de_sitemap`` se
    sirve de la vista: sin alguna volvería a la tabla y perdería el índice único
    que resuelve su ``ORDER BY id_externo LIMIT/OFFSET``.
    """
    clave = clave_canonica_agrupable_sql("l")
    # S608: no se ejecuta nada. Es la reconstrucción del literal para compararlo
    # contra el congelado, y sus piezas son constantes del propio repositorio.
    esperado = (
        f"SELECT DISTINCT ON ({clave}) "  # noqa: S608
        "l.id_externo, l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion, "
        f"l.organo_contratacion, {_organo_slug_sql('l')} AS organo_slug "
        f"FROM licitaciones l WHERE {_publicable_esperado()} "
        f"ORDER BY {clave}, {orden_canonico_sql('l')}"
    )

    assert esperado == _CUERPO


def test_la_vista_excluye_los_duplicados_ya_marcados() -> None:
    """El filtro nuevo se **suma** al viejo, no lo sustituye.

    ``exclude_duplicados_sql`` tapa los pares cross-fuente que un humano ya
    confirmó; la clave canónica tapa las reemisiones que nadie miró. Son
    problemas distintos y hacen falta los dos.

    Esta propiedad se comprobaba sobre el SQL de cada superficie hasta ``v94``.
    Al materializar dejó de estar en las consultas —ninguna vuelve a nombrar
    ``licitaciones_duplicados``— sin dejar de ser cierta: ahora vive aquí.
    """
    assert exclude_duplicados_sql("l.id_externo") in _CUERPO
    assert "licitaciones_duplicados" in _CUERPO


def test_el_orden_termina_en_la_clave_primaria() -> None:
    """Sin el desempate final, la URL de un contrato cambia entre refrescos.

    ``DISTINCT ON`` se queda con la primera fila de cada grupo según el
    ``ORDER BY``. Si dos gemelas empataran en los tres primeros criterios,
    Postgres podría devolver una u otra según el plan, y el sitemap publicaría
    una URL distinta en cada refresco — que es justo lo que un sitemap existe
    para evitar.
    """
    assert _CUERPO.rstrip().endswith("l.id_externo")
