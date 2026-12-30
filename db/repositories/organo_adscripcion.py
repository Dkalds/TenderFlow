"""De quién depende cada organismo comprador: tabla ``organo_adscripcion`` (``v235``).

La escribe la ingesta de PLACSP, agregadas y PSCP, y la completa el reproceso
``adscripcion-organos``. Qué ministerio y qué sector salen de una cadena lo decide
``services/organos_adscripcion.py``.

Escritura idempotente (AGENTS.md §3.2): upsert por ``clave``. Un anuncio más viejo
que el guardado no lo cambia, ni uno sin jerarquía al que la trae.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields

from db.database import connect, connect_read, now_utc_iso
from db.repositories.cobertura import ESTADO_AGREGADO
from db.sql_fragments import clave_adscripcion_sql, es_placsp_sql
from shared.dates import instante_utc


@dataclass(frozen=True)
class FilaAdscripcion:
    """Un organismo tal como lo publica su fuente, con lo que se deduce de él."""

    clave: str
    nombre: str
    #: De abajo arriba: el superior inmediato primero.
    cadena: tuple[str, ...]
    actividades: tuple[int, ...]
    ministerio: str | None
    sector: str | None
    #: Fecha del anuncio que lo dice, en ISO con zona.
    visto_en: str


_COLUMNAS = tuple(f.name for f in fields(FilaAdscripcion))
_CONTENIDO = _COLUMNAS[1:]
_TIPOS = {"cadena": "text[]", "actividades": "smallint[]"}
_FILA_SQL = (
    "(" + ", ".join(f"%s::{_TIPOS.get(c, 'text')}" for c in (*_COLUMNAS, "updated_at")) + ")"
)
_POR_SENTENCIA = 500


def guardar(filas: Sequence[FilaAdscripcion]) -> int:
    """Escribe los organismos y devuelve cuántas filas cambiaron."""
    # Una sentencia no puede tocar dos veces la misma clave: gana la que trae cadena y,
    # entre ellas, la más reciente; el mismo orden que en el ``WHERE`` de abajo. Una
    # fecha que no se entiende tumbaría el lote entero, así que esa fila no entra.
    fechadas = [(instante, f) for f in filas if (instante := instante_utc(f.visto_en))]
    ultimas = {
        f.clave: f for _, f in sorted(fechadas, key=lambda par: (bool(par[1].cadena), par[0]))
    }
    # Ordenadas: dos escritores que las toman en el mismo orden no se bloquean entre sí.
    unicas = [ultimas[clave] for clave in sorted(ultimas)]
    ahora = now_utc_iso()
    escritas = 0
    with connect() as c:
        for inicio in range(0, len(unicas), _POR_SENTENCIA):
            tanda = unicas[inicio : inicio + _POR_SENTENCIA]
            valores = [
                list(valor) if isinstance(valor, tuple) else valor
                for fila in tanda
                for valor in (*(getattr(fila, columna) for columna in _COLUMNAS), ahora)
            ]
            escritas += (
                c.execute(
                    f"INSERT INTO organo_adscripcion ({', '.join(_COLUMNAS)}, updated_at) "
                    f"VALUES {', '.join([_FILA_SQL] * len(tanda))} "
                    "ON CONFLICT (clave) DO UPDATE SET "
                    + ", ".join(f"{x} = EXCLUDED.{x}" for x in (*_CONTENIDO, "updated_at"))
                    + " WHERE (cardinality(EXCLUDED.cadena) > 0, EXCLUDED.visto_en::timestamptz) "
                    ">= (cardinality(organo_adscripcion.cadena) > 0, "
                    "organo_adscripcion.visto_en::timestamptz) "
                    f"AND ({', '.join(f'EXCLUDED.{x}' for x in _CONTENIDO)}) IS DISTINCT FROM "
                    f"({', '.join(f'organo_adscripcion.{x}' for x in _CONTENIDO)})",
                    valores,
                ).rowcount
                or 0
            )
    return escritas


#: ``visto_en`` de lo que se cruza por nombre: no lo dice ningún anuncio, así que
#: cualquiera que traiga la cadena lo pisa (:func:`guardar`) y no sirve de fuente a otro
#: cruce.
_SIN_ANUNCIO = "1970-01-01T00:00:00+00:00"


def cruzar_por_nombre() -> int:
    """Da la jerarquía a los organismos cuyo código no la trae, por su nombre publicado.

    PLACSP identificaba al organismo por su NIF hasta octubre de 2021, y TED y los RSS
    no dan código. Vale el nombre idéntico, el de ahora o uno anterior, si lleva a una sola
    cadena y la comunidad más repetida de esos contratos no lo contradice: la «Consejería
    de Sanidad» de Madrid no es la de Cantabria. La más repetida, porque TED trae
    comunidades sueltas mal puestas. Con un nombre anterior, que puede ser un «Gerencia»
    cualquiera, la comunidad tiene que constar y coincidir. Rehace lo cruzado antes, y devuelve cuántas filas
    cambiaron.
    """
    leida = "a.visto_en <> %s AND a.clave NOT LIKE 'pscp:%%'"

    def nombre(columna: str) -> str:
        # «M.P.», medio propio: la fuente lo pone o no al mismo organismo.
        return rf"regexp_replace({columna}, ' M\.P\.$', '') AS nombre"

    with connect_read() as c:
        filas = c.execute(
            "WITH contratos AS MATERIALIZED ("
            f"  SELECT {clave_adscripcion_sql('l')} AS clave, {nombre('l.organo_contratacion')}, "
            "          l.ccaa, count(*) AS n FROM licitaciones l "
            "   WHERE COALESCE(l.estado, '') <> %s AND l.fuente <> 'pscp' "
            "     AND l.organo_contratacion <> '' GROUP BY 1, 2, 3), "
            "nombres AS MATERIALIZED ("
            f"  SELECT a.clave, {nombre('a.nombre')}, a.cadena, TRUE AS actual "
            f"  FROM organo_adscripcion a WHERE {leida} AND cardinality(a.cadena) > 0 "
            "   UNION SELECT a.clave, k.nombre, a.cadena, FALSE FROM contratos k "
            f"  JOIN organo_adscripcion a ON a.clave = k.clave AND {leida} "
            "    AND cardinality(a.cadena) > 0), "
            "conocidos AS (SELECT nombre, min(cadena) AS cadena, bool_or(actual) AS actual, "
            "       count(DISTINCT cadena) AS cadenas FROM nombres GROUP BY nombre), "
            "donde AS MATERIALIZED ("
            "  SELECT k.nombre, array_agg(DISTINCT k.ccaa) AS ccaas FROM contratos k "
            f"  JOIN organo_adscripcion a ON a.clave = k.clave AND {leida} "
            "   WHERE k.ccaa IS NOT NULL GROUP BY k.nombre), "
            "sueltos AS (SELECT k.clave, k.nombre, "
            "       (array_agg(k.ccaa ORDER BY k.ccaa IS NULL, k.n DESC, k.ccaa))[1] AS ccaa "
            "  FROM contratos k WHERE NOT EXISTS (SELECT 1 FROM organo_adscripcion a "
            f"      WHERE a.clave = k.clave AND {leida}) GROUP BY k.clave, k.nombre), "
            "cruces AS (SELECT s.clave, min(s.nombre) AS nombre FROM sueltos s "
            "  JOIN conocidos o ON o.nombre = s.nombre LEFT JOIN donde d ON d.nombre = s.nombre "
            "  GROUP BY s.clave HAVING count(DISTINCT o.cadena) = 1 AND max(o.cadenas) = 1 "
            "     AND bool_and(COALESCE(s.ccaa = ANY(d.ccaas), o.actual))) "
            "SELECT DISTINCT ON (x.clave) x.clave, a.nombre, a.cadena, a.actividades, "
            "       a.ministerio, a.sector FROM cruces x "
            "JOIN nombres m ON m.nombre = x.nombre JOIN organo_adscripcion a ON a.clave = m.clave "
            "ORDER BY x.clave, a.visto_en::timestamptz DESC, a.clave",
            (ESTADO_AGREGADO, *[_SIN_ANUNCIO] * 4),
        ).fetchall()
    cruzadas = [
        FilaAdscripcion(
            clave, nombre, tuple(cadena), tuple(actividades), ministerio, sector, _SIN_ANUNCIO
        )
        for clave, nombre, cadena, actividades, ministerio, sector in filas
    ]
    with connect() as c:
        borradas = c.execute(
            "DELETE FROM organo_adscripcion WHERE visto_en = %s AND clave <> ALL(%s::text[])",
            (_SIN_ANUNCIO, [f.clave for f in cruzadas]),
        ).rowcount
    return (borradas or 0) + guardar(cruzadas)


def claves_pendientes() -> set[str]:
    """Organismos del corpus sin fila que algún anuncio puede dar.

    No cuentan los de contratos menores ni los que la fuente solo nombra.
    """
    clave = clave_adscripcion_sql("l")
    with connect_read() as c:
        filas = c.execute(
            f"SELECT DISTINCT {clave} FROM licitaciones l "
            f"WHERE COALESCE(l.estado, '') <> %s AND {clave} IS NOT NULL "
            "AND (l.organo_ref_fuente IS NOT NULL OR l.fuente = 'pscp') "
            f"AND NOT EXISTS (SELECT 1 FROM organo_adscripcion a WHERE a.clave = {clave})",
            (ESTADO_AGREGADO,),
        ).fetchall()
    return {str(fila[0]) for fila in filas}


def todas() -> list[FilaAdscripcion]:
    with connect_read() as c:
        filas = c.execute(
            f"SELECT {', '.join(_COLUMNAS)} FROM organo_adscripcion ORDER BY clave"
        ).fetchall()
    return [
        FilaAdscripcion(clave, nombre, tuple(cadena), tuple(actividades), *resto)
        for clave, nombre, cadena, actividades, *resto in filas
    ]


def ministerios() -> list[str]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT ministerio FROM organo_adscripcion "
            "WHERE ministerio IS NOT NULL ORDER BY ministerio"
        ).fetchall()
    return [str(fila[0]) for fila in filas]


@dataclass(frozen=True)
class Cobertura:
    """Contratos de una fuente cuyo organismo se identifica, y qué se sabe de él."""

    fuente: str
    con_clave: int
    con_cadena: int
    con_ministerio: int
    con_sector: int


def cobertura() -> list[Cobertura]:
    with connect_read() as c:
        filas = c.execute(
            f"SELECT CASE WHEN {es_placsp_sql('l')} THEN 'placsp' ELSE l.fuente END, "
            "count(*), count(*) FILTER (WHERE cardinality(a.cadena) > 0), "
            "count(a.ministerio), count(a.sector) FROM licitaciones l "
            f"LEFT JOIN organo_adscripcion a ON a.clave = {clave_adscripcion_sql('l')} "
            f"WHERE COALESCE(l.estado, '') <> %s AND {clave_adscripcion_sql('l')} IS NOT NULL "
            "GROUP BY 1 ORDER BY 1",
            (ESTADO_AGREGADO,),
        ).fetchall()
    return [Cobertura(*fila) for fila in filas]


def vincular_organos() -> int:
    """Enlaza cada organismo con su ficha del maestro: la que más contratos suyos usan."""
    with connect() as c:
        return (
            c.execute(
                "UPDATE organo_adscripcion a SET organo_id = v.organo_id "
                "FROM (SELECT DISTINCT ON (clave) clave, organo_id "
                f"      FROM (SELECT {clave_adscripcion_sql('l')} AS clave, l.organo_id, "
                "                    count(*) AS n FROM licitaciones l "
                f"            JOIN organo_adscripcion s ON s.clave = {clave_adscripcion_sql('l')} "
                "            WHERE l.organo_id IS NOT NULL AND s.organo_id IS NULL "
                "            GROUP BY 1, 2) t "
                "      ORDER BY clave, n DESC, organo_id) v "
                "WHERE a.clave = v.clave"
            ).rowcount
            or 0
        )
