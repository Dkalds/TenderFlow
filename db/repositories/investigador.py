"""SQL de la búsqueda por texto del Investigador: anuncios y pliegos.

Hasta 2026-10 la ruta ``/search/semantic`` buscaba con
``websearch_to_tsquery`` —todas las palabras a la vez— y, si no salía nada,
con un ``ILIKE`` del primer token de cuatro letras de la consulta cruda.
Medido contra producción el 2026-10-09: una pregunta normal no casaba con
nada, el último recurso buscaba «Puedes» o «licitaciones» sobre una columna
sin índice (5,4 s) y devolvía filas sin orden. Y el ámbito se aplicaba después,
contra un conjunto de 5.000 ids sin ordenar, frente a comunidades de 60.000
filas.

Lo que hay aquí:

- :func:`anuncios_por_terminos` — basta casar **alguno** de los términos, y el
  orden lo da cuánto pesan los que casan (los raros pesan más) y, a igualdad,
  ``ts_rank_cd``. Quien casa con todos queda arriba sin una pasada aparte, y
  cada fila dice qué términos le faltan.
- :func:`anuncios_por_expresion` — la consulta trae comillas o ``-exclusión``:
  se respeta entera con ``websearch_to_tsquery``.
- :func:`licitaciones_con_pasaje` y :func:`mejores_pasajes` — expedientes con
  algún fragmento de pliego que contiene todos los términos, y ese fragmento.
  ``documento_chunks`` tiene su propio GIN de texto desde v56 y nadie lo
  consultaba: la búsqueda miraba el anuncio, nunca el pliego.
- :func:`anuncios_literales` — último recurso por subcadena, sobre los GIN
  trigram del texto plegado (los mismos del listado).
- :func:`anuncios_del_ambito` — sin texto que buscar: lo más reciente del
  ámbito.

A igual coincidencia, lo que sigue abierto va delante
(:func:`shared.estados.abierta_sql`): con los mismos términos, quien prepara
ofertas busca lo que aún puede presentar, no un expediente adjudicado hace años.

En todos el ámbito va **en el WHERE** (``ambito_busqueda_sql``): el orden se
calcula ya dentro de él. Y en todos se esconden los duplicados marcados
(``confirmed`` y ``pending``, :func:`_visibles`), como en cualquier listado: el
2026-10-17, 6 de los 11 primeros de «servicio de mantenimiento» eran copias de
TED de un expediente de PLACSP, y uno salía tres veces.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal, NotRequired, TypedDict

from db.database import connect_read
from db.repositories.base import ambito_busqueda_sql, rows_to_dicts, typed_rows
from db.search_backend import TS_RANK_NORMALIZATION, TS_RANK_WEIGHTS
from db.sql_fragments import (
    columna_nucleo_sql,
    exclude_duplicados_presentacion_sql,
    fecha_valida_sql,
    fold_expr,
)
from db.terminos_busqueda import (
    Terminos,
    casa_con_todos_sql,
    patron_de_organo,
    patron_literal,
    plegar,
    variantes_de,
)
from shared.estados import abierta_sql
from shared.geo import PROVINCIAS

__all__ = [
    "MARCA_FIN",
    "MARCA_INICIO",
    "Ambito",
    "anuncios_del_ambito",
    "anuncios_literales",
    "anuncios_por_expresion",
    "anuncios_por_id",
    "anuncios_por_terminos",
    "contar_del_ambito",
    "licitaciones_con_pasaje",
    "mejores_pasajes",
    "paginas_de_pliegos",
    "pasajes_de_contexto",
    "resumen_de_coincidencias",
]

#: Delimitadores que ``ts_headline`` pone alrededor de lo que casa. Dos
#: caracteres del área de uso privado de Unicode: no aparecen en un pliego, y
#: quien los recibe los convierte en tramos tipados antes de que salgan de la
#: API (``services.investigador.busqueda``). No son HTML a propósito: el texto
#: del extracto es de terceros y nunca se interpreta como marcado.
MARCA_INICIO = ""
MARCA_FIN = ""

#: Opciones de ``ts_headline``: hasta dos fragmentos cortos alrededor de lo que
#: casa. Si nada casa, devuelve el arranque del texto.
_OPCIONES_EXTRACTO = (
    f"StartSel={MARCA_INICIO}, StopSel={MARCA_FIN}, "
    'MaxFragments=2, MaxWords=28, MinWords=12, FragmentDelimiter=" … "'
)

#: Opciones para marcar el título entero, sin recortarlo.
_OPCIONES_TITULO = f"StartSel={MARCA_INICIO}, StopSel={MARCA_FIN}, HighlightAll=true"

#: Texto del anuncio sobre el que se calcula el extracto. Acotado: hay
#: descripciones de cientos de KB y ``ts_headline`` cuesta en proporción.
_TEXTO_ANUNCIO = "left(COALESCE(NULLIF(l.descripcion, ''), l.titulo, ''), 20000)"

_COLUMNAS = (
    "l.id_externo, l.titulo, l.organo_contratacion, l.importe, l.descripcion, l.url, "
    "l.fecha_publicacion, l.fecha_limite, l.ccaa, l.estado, l.tecnologia"
)


class AnuncioEncontrado(TypedDict):
    """Las columnas de :data:`_COLUMNAS` y lo que explica por qué casó.

    Las claves explicativas solo vienen en las consultas que las calculan: su
    presencia es lo que ``services.investigador.busqueda`` mira para saber si
    el anuncio casó por texto.
    """

    id_externo: str
    titulo: str | None
    organo_contratacion: str | None
    importe: float | None
    descripcion: str | None
    url: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    ccaa: str | None
    estado: str | None
    tecnologia: str | None
    puntos: NotRequired[float]
    rank: NotRequired[float]
    cobertura: NotRequired[int]
    n_terminos: NotRequired[int]
    ausentes: NotRequired[list[str]]
    total: NotRequired[int]
    titulo_marcado: NotRequired[str]
    extracto: NotRequired[str]


class PasajePliego(TypedDict):
    """El fragmento de pliego de un expediente, con lo que cita ``/ask``."""

    licitacion_id: str
    documento_id: int
    tipo: str
    filename: str | None
    chunk_index: int
    page_number: int | None
    texto: str
    #: Solo en :func:`mejores_pasajes`, con las marcas de lo que casa.
    extracto: NotRequired[str]


class PliegoPorPaginas(TypedDict):
    """Un pliego y en qué páginas suyas aparece lo buscado."""

    licitacion_id: str
    documento_id: int
    tipo: str
    filename: str | None
    paginas: int
    con_todo: list[int]
    con_parte: list[int]


_RANK = f"'{TS_RANK_WEIGHTS}'::float4[]"

#: Cómo se ordena la lista. ``relevancia`` es el orden de la búsqueda.
Orden = Literal["relevancia", "recientes", "plazo", "importe"]

#: Términos que entran en el último recurso por subcadena, como mucho, y su
#: longitud mínima: un patrón de menos de tres letras no puede usar el índice
#: trigram y recorrería la tabla.
_MAX_TERMINOS_LITERALES = 4
_MIN_LETRAS_LITERAL = 3


@dataclass(frozen=True)
class Ambito:
    """Los filtros que acotan una búsqueda del Investigador."""

    ccaa: tuple[str, ...] = ()
    #: Comunidades que salieron de la frase («en Galicia»), no de la barra de
    #: ámbito. Acotan igual, con una diferencia: una fila **sin** comunidad
    #: informada pasa si su texto la nombra. Quien escribe «en Galicia» no
    #: puede saber que al expediente de la Xunta le falta la columna, y un
    #: filtro que lo escondiera fallaría sin que nadie lo viera.
    ccaa_del_texto: tuple[str, ...] = ()
    #: Provincias o islas de la frase (claves de ``shared.geo.PROVINCIAS``). En
    #: OR con las comunidades de la frase: «en Madrid y Sevilla» son las dos.
    provincia_del_texto: tuple[str, ...] = ()
    tecnologia: tuple[str, ...] = ()
    fecha_desde: str | None = None
    fecha_hasta: str | None = None
    importe_min: float | None = None
    importe_max: float | None = None
    solo_abiertas: bool = False
    #: Ventana del fin del plazo de presentación (``fecha_limite``), por día.
    cierre_desde: str | None = None
    cierre_hasta: str | None = None
    #: Códigos CODICE de procedimiento (``shared.procedimientos``).
    procedimiento: tuple[str, ...] = ()
    #: Órganos de contratación nombrados en la frase, como se escribieron.
    organo: tuple[str, ...] = ()

    def sql(self, alias: str = "l") -> tuple[list[str], list[object]]:
        """``(cláusulas, parámetros)`` del ámbito sobre ``licitaciones``."""
        clausulas: list[str] = []
        valores: list[object] = []
        lugares: list[str] = []
        for nombre in self.ccaa_del_texto:
            lugares.append(
                f"({alias}.ccaa = %s OR (COALESCE({alias}.ccaa, '') = '' "
                f"AND {alias}.search_vector @@ plainto_tsquery('spanish', %s)))"
            )
            valores += [nombre, nombre]
        for nombre in self.provincia_del_texto:
            clausula, propios = provincia_sql(alias, nombre)
            lugares.append(clausula)
            valores += propios
        if lugares:
            clausulas.append("(" + " OR ".join(lugares) + ")")
        resto, valores_resto = ambito_busqueda_sql(
            alias,
            ccaa=list(self.ccaa),
            tecnologia=list(self.tecnologia),
            fecha_desde=self.fecha_desde,
            fecha_hasta=self.fecha_hasta,
            importe_min=self.importe_min,
            importe_max=self.importe_max,
            solo_abiertas=self.solo_abiertas,
            cierre_desde=self.cierre_desde,
            cierre_hasta=self.cierre_hasta,
            procedimiento=list(self.procedimiento),
            organo=list(self.organo),
        )
        return [*clausulas, *resto], [*valores, *valores_resto]

    @property
    def vacio(self) -> bool:
        return not self.sql()[0]


#: Lo que las fuentes escriben en ``provincia`` cuando solo saben la comunidad,
#: además del propio nombre de la comunidad: no dice en qué provincia es.
_SIN_PROVINCIA = ("", "illes balears")


def provincia_sql(alias: str, nombre: str) -> tuple[str, list[object]]:
    """``(condición, parámetros)``: el expediente es de la provincia ``nombre``.

    Tres de cada cuatro expedientes no traen provincia (103.776 de 140.965 el
    2026-12-26). Esos pasan si su comunidad no lo contradice y el anuncio o el
    órgano la nombran: el Ayuntamiento de Sevilla licita en Sevilla aunque
    falte la columna. De una provincia cuyo nombre es ambiguo («cuenca»,
    «León» dentro de «Castilla y León») solo vale el nombre del órgano, detrás
    de la institución: «Ayuntamiento de León».
    """
    provincia = PROVINCIAS[nombre]
    columna = f"COALESCE({fold_expr(f'{alias}.provincia')}, '')"
    organo = fold_expr(f"{alias}.organo_contratacion")
    formas = "|".join(re.escape(a) for a in provincia.alias)
    comunidad = provincia.ccaa
    if provincia.ambigua:
        nombrada = f"{organo} ~ %s"
        propios: list[object] = [
            rf"\m(ayuntamiento|diputacion|provincial|provincia|universidad) (de|en) ({formas})\M"
        ]
    else:
        nombrada = (
            f"({alias}.search_vector @@ websearch_to_tsquery('spanish', %s) OR {organo} ~ %s)"
        )
        # El nombre con su grafía además de los alias: el diccionario quita las
        # tildes pero no la eñe, y «coruna» no casa con «Coruña».
        frases = " or ".join(f'"{f}"' for f in (nombre, *provincia.alias))
        propios = [frases, rf"\m({formas})\M"]
    condicion = (
        f"({columna} = ANY(%s) OR ({columna} = ANY(%s) "
        f"AND COALESCE({alias}.ccaa, '') IN ('', %s) AND {nombrada}))"
    )
    return condicion, [
        [*provincia.alias, *provincia.columna],
        [*_SIN_PROVINCIA, plegar(comunidad)],
        comunidad,
        *propios,
    ]


def _y(clausulas: Sequence[str]) -> str:
    """``AND a AND b`` para añadir a un WHERE que ya tiene condición, o ``""``."""
    return "".join(f" AND {c}" for c in clausulas)


def _visibles(ambito: Ambito, alias: str = "l") -> tuple[list[str], list[object]]:
    """Las cláusulas del ámbito más la que esconde los duplicados marcados.

    Va aparte de :meth:`Ambito.sql` a propósito: ``Ambito.vacio`` pregunta si el
    usuario acotó algo, y esconder duplicados no es acotar.
    """
    clausulas, valores = ambito.sql(alias)
    return [*clausulas, exclude_duplicados_presentacion_sql(f"{alias}.id_externo")], valores


def _clave_de_orden(orden: Orden) -> tuple[str, str]:
    """``(expresión sobre l, sentido)`` con que se ordena cada :data:`Orden`.

    ``plazo`` es «lo que antes cierra de lo que aún no ha cerrado»: un plazo
    vencido no tiene clave y va al final, no el primero por ser el más antiguo.
    """
    if orden == "plazo":
        limite = columna_nucleo_sql("fecha_limite", "l")
        hoy = date.today().isoformat()
        vivo = f"{fecha_valida_sql('fecha_limite', 'l')} AND {limite} >= '{hoy}'"
        return f"CASE WHEN {vivo} THEN {limite} END", "ASC"
    if orden == "importe":
        return columna_nucleo_sql("importe", "l"), "DESC"
    return columna_nucleo_sql("fecha_publicacion", "l"), "DESC"


def anuncios_por_terminos(
    terminos: Sequence[str],
    ambito: Ambito,
    *,
    limit: int,
    orden: Orden = "relevancia",
    acentuadas: Sequence[str] = (),
) -> list[AnuncioEncontrado]:
    """Anuncios que casan con alguno de ``terminos``, los más completos primero.

    Cada término se normaliza con el diccionario español en la propia consulta
    (``plainto_tsquery``): los que son palabras vacías desaparecen y dos formas
    de la misma palabra («licencia», «licencias») cuentan como una.

    Un término casa en el texto del anuncio o en el nombre del órgano, por
    palabra entera: es el criterio de ``db.terminos_busqueda``, el mismo con el
    que una alerta decide si un expediente los tiene todos.

    El orden es la suma de los pesos de los términos que casan, y el peso de un
    término crece con lo raro que es **entre los candidatos** de esta misma
    consulta. Así un expediente que casa con todos va delante, y entre los que
    casan a medias gana el que tiene la palabra que distingue («temeraria»), no
    el que tiene la que está en todas partes («servicio»). A igualdad de
    términos, lo abierto delante de lo cerrado, y después ``ts_rank_cd`` con
    los pesos de ``db.search_backend`` (título por delante de la descripción).

    Con otro ``orden`` (:data:`_CLAVE_DE_ORDEN`) van primero los que casan con
    todos y, dentro, los que manda esa clave.

    ``acentuadas`` trae, alineada con ``terminos``, la forma con la tilde
    probable de cada uno (``""`` si no hay): el término casa con cualquiera de
    las dos, porque sin tilde el diccionario saca otra raíz
    (``db.terminos_busqueda.forma_acentuada``).

    Cada fila trae ``cobertura`` (términos que casan), ``n_terminos``,
    ``ausentes`` (los que no), ``total`` (cuántos expedientes del ámbito los
    tienen todos, estén o no en esta página) y ``extracto`` (con
    :data:`MARCA_INICIO` y :data:`MARCA_FIN` alrededor de lo que casa).

    Las CTE van ``MATERIALIZED`` a propósito. Postgres incrusta la que solo se
    usa en un sitio, y ``pesos`` se usa en una subconsulta **por candidato**:
    incrustada, recalculaba la frecuencia de cada término para cada fila
    —cuadrático—, y «licencia» (7.950 candidatos) caducaba a los 30 s contra
    producción. Calculada una vez, la misma consulta tarda 89 ms.
    """
    if not terminos:
        return []
    clausulas, valores = _visibles(ambito)
    clave, sentido = _clave_de_orden(orden)

    def _orden(alias: str) -> str:
        """El ``ORDER BY``, igual al recortar (``c``) y al devolver (``o``)."""
        if orden == "relevancia":
            return (
                f"{alias}.puntos DESC, {alias}.abierta DESC, {alias}.rank DESC, {alias}.id_externo"
            )
        return (
            f"(cardinality({alias}.casados) = (SELECT count(*) FROM terminos)) DESC, "
            f"{alias}.clave {sentido} NULLS LAST, {alias}.id_externo"
        )

    # El órgano no está en `search_vector`. El LIKE lo resuelve el índice
    # trigram y descarta barato; la regex, sobre lo que pasa, exige la palabra
    # entera. El nombre se pliega una vez por fila (`OFFSET 0` impide que
    # Postgres repita la expresión por término): 546 ms frente a 790 en
    # producción con «mantenimiento hospital», 16.000 candidatos.
    patrones = [patron_de_organo(t) or ("", "") for t in terminos]
    parecidos = [like for like, _ in patrones if like]
    variantes_por_termino = ["\n".join(variantes_de(t)) for t in terminos]
    organo = fold_expr("l.organo_contratacion")
    en_organo = "".join([f" OR {organo} LIKE %s"] * len(parecidos))
    sql = f"""
        WITH terminos AS MATERIALIZED (
            SELECT min(u.o) AS ord, min(u.t) AS termino, max(u.k) AS parecido,
                   max(u.p) AS palabra, lex::text AS lex_txt
            FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                WITH ORDINALITY AS u(t, a, k, p, v, o)
            CROSS JOIN LATERAL (
                SELECT (
                    CASE WHEN u.a <> ''
                        THEN plainto_tsquery('spanish', u.t) || plainto_tsquery('spanish', u.a)
                        ELSE plainto_tsquery('spanish', u.t)
                    END
                ) || COALESCE(
                    (
                        SELECT string_agg('(' || q::text || ')', ' | ')::tsquery
                        FROM unnest(string_to_array(NULLIF(u.v, ''), E'\\n')) AS alt
                        CROSS JOIN LATERAL plainto_tsquery('spanish', alt) AS q
                        WHERE numnode(q) > 0
                    ),
                    ''::tsquery
                ) AS lex
            ) x
            WHERE numnode(lex) > 0
            GROUP BY lex::text
        ),
        consulta AS MATERIALIZED (
            SELECT string_agg('(' || lex_txt || ')', ' | ')::tsquery AS q FROM terminos
        ),
        cand AS MATERIALIZED (
            SELECT l.id_externo, {clave} AS clave,
                   {abierta_sql("l.estado")} AS abierta,
                   ARRAY(
                       SELECT t.ord FROM terminos t
                       WHERE l.search_vector @@ t.lex_txt::tsquery
                          OR (o.plegado LIKE t.parecido AND o.plegado ~ t.palabra)
                   ) AS casados,
                   ts_rank_cd({_RANK}, l.search_vector, c.q, {TS_RANK_NORMALIZATION}) AS rank
            FROM consulta c
            JOIN licitaciones l ON (l.search_vector @@ c.q{en_organo})
            CROSS JOIN LATERAL (SELECT {organo} AS plegado OFFSET 0) o
            WHERE TRUE{_y(clausulas)}
        ),
        frecuencia AS MATERIALIZED (
            SELECT ord, count(*) AS n FROM cand, unnest(casados) AS ord GROUP BY ord
        ),
        pesos AS MATERIALIZED (
            SELECT f.ord, ln(1.0 + (SELECT count(*) FROM cand)::float8 / f.n) AS peso
            FROM frecuencia f
        ),
        ordenadas AS (
            SELECT c.*
            FROM (
                SELECT cand.*,
                       (SELECT COALESCE(sum(p.peso), 0) FROM pesos p
                        WHERE p.ord = ANY(cand.casados)) AS puntos
                FROM cand
                -- El LIKE del órgano deja pasar «cuerpo» por «erp»: sin ningún
                -- término casado, la fila no es un resultado.
                WHERE cardinality(cand.casados) > 0
            ) c
            ORDER BY {_orden("c")}
            LIMIT %s
        )
        SELECT {_COLUMNAS},
               o.puntos, o.rank,
               cardinality(o.casados) AS cobertura,
               (SELECT count(*) FROM terminos) AS n_terminos,
               (SELECT count(*) FROM cand
                WHERE cardinality(cand.casados) = (SELECT count(*) FROM terminos)) AS total,
               ARRAY(
                   SELECT t.termino FROM terminos t
                   WHERE NOT (t.ord = ANY(o.casados)) ORDER BY t.ord
               ) AS ausentes,
               ts_headline('spanish', COALESCE(l.titulo, ''), (SELECT q FROM consulta), %s)
                   AS titulo_marcado,
               ts_headline('spanish', {_TEXTO_ANUNCIO}, (SELECT q FROM consulta), %s) AS extracto
        FROM ordenadas o
        JOIN licitaciones l ON l.id_externo = o.id_externo
        ORDER BY {_orden("o")}
    """
    with connect_read() as c:
        cur = c.execute(
            sql,
            [
                list(terminos),
                _alineadas(acentuadas, len(terminos)),
                [like for like, _ in patrones],
                [palabra for _, palabra in patrones],
                variantes_por_termino,
                *parecidos,
                *valores,
                limit,
                _OPCIONES_TITULO,
                _OPCIONES_EXTRACTO,
            ],
        )
        return typed_rows(AnuncioEncontrado, rows_to_dicts(cur))


def anuncios_por_expresion(
    expresion: str,
    ambito: Ambito,
    *,
    limit: int,
    orden: Orden = "relevancia",
) -> list[AnuncioEncontrado]:
    """Anuncios que casan con ``expresion`` entera (``websearch_to_tsquery``).

    Para la consulta que trae comillas («gestión documental») o una exclusión
    (``-obra``): quien las escribe quiere exactamente eso, no «alguna de estas
    palabras». Sin relajación.
    """
    if not expresion.strip():
        return []
    clausulas, valores = _visibles(ambito)
    tsq = "websearch_to_tsquery('spanish', %s)"
    clave, sentido = _clave_de_orden(orden)
    por = "rank DESC" if orden == "relevancia" else f"clave {sentido} NULLS LAST"
    sql = f"""
        WITH ordenadas AS (
            SELECT l.id_externo, {clave} AS clave, count(*) OVER () AS total,
                   ts_rank_cd({_RANK}, l.search_vector, {tsq}, {TS_RANK_NORMALIZATION}) AS rank
            FROM licitaciones l
            WHERE l.search_vector @@ {tsq}{_y(clausulas)}
            ORDER BY {por}, l.id_externo
            LIMIT %s
        )
        SELECT {_COLUMNAS}, o.rank, o.total,
               ts_headline('spanish', COALESCE(l.titulo, ''), {tsq}, %s) AS titulo_marcado,
               ts_headline('spanish', {_TEXTO_ANUNCIO}, {tsq}, %s) AS extracto
        FROM ordenadas o
        JOIN licitaciones l ON l.id_externo = o.id_externo
        ORDER BY o.{por}, o.id_externo
    """
    with connect_read() as c:
        cur = c.execute(
            sql,
            [
                expresion,
                expresion,
                *valores,
                limit,
                expresion,
                _OPCIONES_TITULO,
                expresion,
                _OPCIONES_EXTRACTO,
            ],
        )
        return typed_rows(AnuncioEncontrado, rows_to_dicts(cur))


def _alineadas(acentuadas: Sequence[str], n: int) -> list[str]:
    """``acentuadas`` con un valor por término: ``""`` donde no hay o falta."""
    lista = [a or "" for a in acentuadas][:n]
    return lista + [""] * (n - len(lista))


def _tsquery_de_pasaje(
    texto: str, *, expresion: bool, acentuado: str | None
) -> tuple[str, list[str]]:
    """``(tsquery, params)`` de un pasaje: la expresión tal cual, o todos los términos.

    Con ``acentuado`` (los mismos términos con la tilde probable) vale
    cualquiera de las dos frases: el fragmento que escribe «instalación»
    también responde a «instalacion».
    """
    funcion = "websearch_to_tsquery" if expresion else "plainto_tsquery"
    if acentuado and not expresion:
        return f"({funcion}('spanish', %s) || {funcion}('spanish', %s))", [texto, acentuado]
    return f"{funcion}('spanish', %s)", [texto]


def licitaciones_con_pasaje(
    texto: str,
    ambito: Ambito,
    *,
    expresion: bool = False,
    acentuado: str | None = None,
    limite_pasajes: int = 2000,
    limit: int = 50,
) -> list[tuple[str, int]]:
    """Expedientes con algún fragmento de pliego que contiene **todo** ``texto``.

    ``[(id_externo, pasajes)]``, primero los que tienen más fragmentos que
    casan y, a igual número, los que siguen abiertos. Dentro de un fragmento se exigen todos los términos: uno solo, sobre
    345.000 fragmentos, casa con decenas de miles y no dice nada.

    ``limite_pasajes`` acota los fragmentos que se llegan a mirar. Un término
    muy común («mantenimiento», 40.690 fragmentos) no puede convertir una
    búsqueda en un recorrido de la tabla; con el tope, el recuento de esos
    casos es de una muestra, y el expediente sigue apareciendo.

    La muestra no se ordena a propósito. El 2026-10-17 se probó tomarla de los
    documentos más recientes (materializar las coincidencias y ordenar por
    ``documento_id``) y se midió en producción con «mantenimiento»: de 2,6 a 6,5 s
    frente a 175 a 509 ms, porque ordenar obliga a leer todas las coincidencias
    del GIN y no solo las primeras. Y no compraba lo que prometía:
    ``documento_id`` no sigue a la fecha de publicación, y la muestra ordenada
    traía 46 expedientes de 2026 frente a 54 de la que no se ordena. Con menos
    coincidencias que el tope (480 de «baja temeraria») las dos devuelven lo
    mismo.
    """
    if not texto.strip():
        return []
    clausulas, valores = ambito.sql("l")
    tsq, valores_tsq = _tsquery_de_pasaje(texto, expresion=expresion, acentuado=acentuado)
    join_ambito = "JOIN licitaciones l ON l.id_externo = d.licitacion_id " if clausulas else ""
    sql = f"""
        SELECT p.licitacion_id, p.pasajes
        FROM (
            SELECT m.licitacion_id, count(*) AS pasajes
            FROM (
                SELECT d.licitacion_id
                FROM documento_chunks dc
                JOIN documentos d ON d.id = dc.documento_id
                {join_ambito}
                WHERE dc.search_vector @@ {tsq} AND d.retirado_at IS NULL{_y(clausulas)}
                  AND {exclude_duplicados_presentacion_sql("d.licitacion_id")}
                LIMIT %s
            ) m
            GROUP BY m.licitacion_id
        ) p
        JOIN licitaciones v ON v.id_externo = p.licitacion_id
        ORDER BY p.pasajes DESC, {abierta_sql("v.estado")} DESC, p.licitacion_id
        LIMIT %s
    """
    with connect_read() as c:
        filas = c.execute(sql, [*valores_tsq, *valores, limite_pasajes, limit]).fetchall()
    return [(str(f[0]), int(f[1])) for f in filas]


def mejores_pasajes(
    ids: Sequence[str], texto: str, *, expresion: bool = False, acentuado: str | None = None
) -> dict[str, PasajePliego]:
    """El mejor fragmento de pliego de cada expediente de ``ids`` para ``texto``.

    Por ``id_externo``: ``documento_id``, ``tipo``, ``filename``,
    ``chunk_index``, ``page_number``, ``texto`` (el fragmento entero, que es lo
    que cita ``/ask``) y ``extracto`` (con las marcas alrededor de lo que casa).

    El extracto se calcula fuera del ``DISTINCT ON``: dentro se calcularía para
    cada fragmento candidato y solo se conserva uno por expediente.
    """
    if not ids or not texto.strip():
        return {}
    tsq, valores_tsq = _tsquery_de_pasaje(texto, expresion=expresion, acentuado=acentuado)
    sql = f"""
        WITH mejores AS (
            SELECT DISTINCT ON (d.licitacion_id)
                   d.licitacion_id, d.id AS documento_id, d.tipo, d.filename, dc.id AS chunk_id
            FROM documento_chunks dc
            JOIN documentos d ON d.id = dc.documento_id
            WHERE d.licitacion_id = ANY(%s) AND dc.search_vector @@ {tsq}
              AND d.retirado_at IS NULL
            ORDER BY d.licitacion_id, ts_rank_cd(dc.search_vector, {tsq}) DESC, dc.id
        )
        SELECT m.licitacion_id, m.documento_id, m.tipo, m.filename,
               dc.chunk_index, dc.page_number, dc.texto,
               ts_headline('spanish', dc.texto, {tsq}, %s) AS extracto
        FROM mejores m
        JOIN documento_chunks dc ON dc.id = m.chunk_id
    """
    with connect_read() as c:
        cur = c.execute(
            sql, [list(ids), *valores_tsq, *valores_tsq, *valores_tsq, _OPCIONES_EXTRACTO]
        )
        filas = typed_rows(PasajePliego, rows_to_dicts(cur))
    return {str(f["licitacion_id"]): f for f in filas}


#: Una fila con el ``tsquery`` de **alguno** de los términos; sus dos parámetros son los
#: términos y sus acentuadas (:func:`_alineadas`).
_ALGUNO_DE_LOS_TERMINOS_SQL = """
    SELECT string_agg('(' || lex::text || ')', ' | ')::tsquery AS q
    FROM unnest(%s::text[], %s::text[]) AS u(t, a)
    CROSS JOIN LATERAL (
        SELECT CASE WHEN u.a <> ''
            THEN plainto_tsquery('spanish', u.t) || plainto_tsquery('spanish', u.a)
            ELSE plainto_tsquery('spanish', u.t)
        END AS lex
    ) x
    WHERE numnode(lex) > 0
"""


def paginas_de_pliegos(
    ids: Sequence[str],
    texto: str,
    terminos: Sequence[str],
    *,
    acentuadas: Sequence[str] = (),
    expresion: bool = False,
    acentuado: str | None = None,
) -> list[PliegoPorPaginas]:
    """Cuántas páginas tiene cada pliego de ``ids`` y en cuáles aparece lo buscado.

    ``con_todo`` son las que responden a ``texto`` como en :func:`mejores_pasajes`, y
    ``con_parte``, las que tienen alguno de ``terminos``, aquellas incluidas. ``paginas`` es
    la última con texto. Un pliego sin ninguna no viene.
    """
    if not ids or not texto.strip():
        return []
    tsq, valores_tsq = _tsquery_de_pasaje(texto, expresion=expresion, acentuado=acentuado)
    sql = f"""
        WITH consulta AS MATERIALIZED ({_ALGUNO_DE_LOS_TERMINOS_SQL}),
        paginas AS MATERIALIZED (
            SELECT dc.documento_id, dc.page_number, bool_or(dc.search_vector @@ {tsq}) AS todo,
                   bool_or(dc.search_vector @@ {tsq} OR dc.search_vector @@ c.q) AS parte
            FROM documentos d
            JOIN documento_chunks dc ON dc.documento_id = d.id
            CROSS JOIN consulta c
            WHERE d.licitacion_id = ANY(%s) AND d.tipo <> 'acta' AND d.retirado_at IS NULL
              AND dc.page_number IS NOT NULL
            GROUP BY dc.documento_id, dc.page_number
        )
        SELECT d.licitacion_id, d.id AS documento_id, d.tipo, d.filename,
               p.paginas, p.con_todo, p.con_parte
        FROM (
            SELECT documento_id AS id, max(page_number) AS paginas,
                   COALESCE(array_agg(page_number ORDER BY page_number) FILTER (WHERE todo),
                            '{{}}') AS con_todo,
                   array_agg(page_number ORDER BY page_number) FILTER (WHERE parte) AS con_parte
            FROM paginas GROUP BY documento_id HAVING bool_or(parte)
        ) p
        JOIN documentos d ON d.id = p.id
        ORDER BY array_position(%s::text[], d.licitacion_id),
                 CASE d.tipo WHEN 'legal' THEN 0 WHEN 'technical' THEN 1 ELSE 2 END, d.id
    """
    # Acompañan a la lista, que no espera más por ellas.
    with connect_read(statement_timeout_ms=3_000) as c:
        cur = c.execute(
            sql,
            [
                list(terminos),
                _alineadas(acentuadas, len(terminos)),
                *valores_tsq,
                *valores_tsq,
                list(ids),
                list(ids),
            ],
        )
        return typed_rows(PliegoPorPaginas, rows_to_dicts(cur))


def pasajes_de_contexto(
    ids: Sequence[str], terminos: Sequence[str], acentuadas: Sequence[str] = ()
) -> dict[str, PasajePliego]:
    """El fragmento de pliego de cada expediente de ``ids`` que mejor responde.

    Para el contexto de ``/ask``, no para la lista: :func:`mejores_pasajes` exige
    todos los términos y casi nunca encuentra uno en un expediente que casó
    solo por el anuncio, así que el asistente respondía sobre el título y la
    descripción. Aquí basta **alguno** de ``terminos`` y manda ``ts_rank_cd``;
    si ninguno aparece, o no hay términos, el primero en orden documental
    (pliego administrativo, luego técnico), que suele traer el objeto.

    Mismo orden documental y misma exclusión del acta que
    ``DocumentosRepository.list_chunks_by_licitacion``: el acta no es pliego.
    Por ``id_externo``, con las claves que cita ``/ask``.

    Puntúa todos los fragmentos de ``ids``, sin tope previo. Medido contra
    producción el 2026-11-07: 0,28 s con los cinco primeros de «soporte SAP»
    (búsqueda incluida) y, en el peor caso —los 20 expedientes con más pliego,
    unos 19.000 fragmentos—, 0,36 s en caliente; 0,57 s en frío con los cinco
    mayores.
    """
    if not ids:
        return {}
    sql = f"""
        WITH consulta AS MATERIALIZED ({_ALGUNO_DE_LOS_TERMINOS_SQL})
        SELECT licitacion_id, documento_id, tipo, filename, chunk_index, page_number, texto
        FROM (
            SELECT d.licitacion_id, d.id AS documento_id, d.tipo, d.filename,
                   dc.chunk_index, dc.page_number, dc.texto,
                   row_number() OVER (
                       PARTITION BY d.licitacion_id
                       ORDER BY COALESCE(ts_rank_cd(dc.search_vector, c.q), 0) DESC,
                                CASE d.tipo WHEN 'legal' THEN 0 WHEN 'technical' THEN 1
                                            ELSE 2 END,
                                dc.documento_id, dc.chunk_index
                   ) AS puesto
            FROM documento_chunks dc
            JOIN documentos d ON d.id = dc.documento_id
            CROSS JOIN consulta c
            WHERE d.licitacion_id = ANY(%s) AND d.tipo <> 'acta' AND d.retirado_at IS NULL
              AND COALESCE(dc.texto, '') <> ''
        ) f
        WHERE puesto = 1
    """
    with connect_read() as c:
        cur = c.execute(sql, [list(terminos), _alineadas(acentuadas, len(terminos)), list(ids)])
        filas = typed_rows(PasajePliego, rows_to_dicts(cur))
    return {str(f["licitacion_id"]): f for f in filas}


def anuncios_por_id(
    ids: Sequence[str], ambito: Ambito | None = None
) -> dict[str, AnuncioEncontrado]:
    """Las columnas de resultado de los expedientes de ``ids``, por ``id_externo``.

    Un duplicado marcado no vuelve: lo que llega por el pliego o por la fusión
    pasa por aquí, y no puede colarse lo que las búsquedas por el anuncio ya
    esconden. Con ``ambito``, tampoco lo que cae fuera de él.
    """
    if not ids:
        return {}
    clausulas, valores = _visibles(ambito or Ambito())
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLUMNAS} FROM licitaciones l WHERE l.id_externo = ANY(%s){_y(clausulas)}",
            [list(ids), *valores],
        )
        return {f["id_externo"]: f for f in typed_rows(AnuncioEncontrado, rows_to_dicts(cur))}


def anuncios_literales(
    terminos: Sequence[str], ambito: Ambito, *, limit: int
) -> list[AnuncioEncontrado]:
    """Anuncios cuyo título o descripción contienen alguno de ``terminos``.

    Último recurso, para lo que el diccionario no encuentra: una palabra a
    medias o un código pegado a otra cosa. Compara el texto plegado —sin
    tildes ni mayúsculas, con la expresión de ``fold_expr``— para que resuelvan
    los GIN trigram ``idx_lic_titulo_plegado_trgm`` e
    ``idx_lic_descripcion_plegada_trgm``; el ``ILIKE`` sobre la columna cruda
    que había antes no tenía índice para la descripción.

    Primero los que contienen más términos y, dentro, los más recientes: no hay
    relevancia que ordenar. ``cobertura`` y ``n_terminos`` cuentan sobre los
    términos que de verdad se buscaron (los de tres letras o más, hasta cuatro).
    ``ausentes`` trae los que no están y los que no se buscaron: a este camino
    se llega cuando ninguno casó como palabra.
    """
    utiles = [t for t in terminos if len(t.strip()) >= _MIN_LETRAS_LITERAL]
    utiles = utiles[:_MAX_TERMINOS_LITERALES]
    if not utiles:
        return []
    clausulas, valores = _visibles(ambito)
    contiene = f"({fold_expr('l.titulo')} LIKE %s OR {fold_expr('l.descripcion')} LIKE %s)"
    cobertura = " + ".join([f"(CASE WHEN {contiene} THEN 1 ELSE 0 END)"] * len(utiles))
    alguno = " OR ".join([contiene] * len(utiles))
    patrones = [p for t in utiles for p in [patron_literal(t)] * 2]
    falta = ", ".join(
        [f"CASE WHEN NOT COALESCE({contiene}, FALSE) THEN %s::text END"] * len(utiles)
    )
    ausentes = [p for t in utiles for p in (*[patron_literal(t)] * 2, t)]
    sin_buscar = [t for t in terminos if t not in utiles]
    sql = f"""
        SELECT {_COLUMNAS}, {cobertura} AS cobertura, {len(utiles)} AS n_terminos,
               array_remove(ARRAY[{falta}], NULL) || %s::text[] AS ausentes
        FROM licitaciones l
        WHERE ({alguno}){_y(clausulas)}
        ORDER BY cobertura DESC, l.fecha_publicacion DESC NULLS LAST, l.id_externo
        LIMIT %s
    """
    with connect_read() as c:
        cur = c.execute(sql, [*patrones, *ausentes, sin_buscar, *patrones, *valores, limit])
        return typed_rows(AnuncioEncontrado, rows_to_dicts(cur))


def anuncios_del_ambito(
    ambito: Ambito, *, limit: int, orden: Orden = "recientes"
) -> list[AnuncioEncontrado]:
    """Lo del ámbito, sin texto que buscar: «abiertas en Madrid», «las últimas».

    Por defecto, lo más reciente primero: sin términos no hay relevancia.

    Solo expedientes con fecha de publicación, y ordenados ``DESC`` a secas.
    No es un detalle: ``DESC NULLS LAST`` no es el orden de ningún recorrido de
    ``idx_fecha_pub`` (hacia atrás, un btree da ``DESC NULLS FIRST``), así que
    Postgres ordenaba la tabla entera —5,1 s medidos contra producción el
    2026-10-09—. Con el ``IS NOT NULL`` el recorrido hacia atrás del índice ya
    es el orden pedido y corta en el ``LIMIT``: 5 ms. Un expediente sin fecha
    de publicación no puede ser «lo más reciente» de nada.
    """
    clausulas, valores = _visibles(ambito)
    if orden in ("plazo", "importe"):
        clave, sentido = _clave_de_orden(orden)
        por = f"{clave} {sentido} NULLS LAST"
    else:
        clausulas = ["l.fecha_publicacion IS NOT NULL", *clausulas]
        por = "l.fecha_publicacion DESC"
    sql = (
        f"SELECT {_COLUMNAS} FROM licitaciones l WHERE {' AND '.join(clausulas)} "
        f"ORDER BY {por}, l.id_externo LIMIT %s"
    )
    with connect_read() as c:
        cur = c.execute(sql, [*valores, limit])
        return typed_rows(AnuncioEncontrado, rows_to_dicts(cur))


def contar_del_ambito(ambito: Ambito) -> int:
    """Cuántos expedientes tiene el ámbito."""
    clausulas, valores = _visibles(ambito)
    with connect_read() as c:
        fila = c.execute(
            f"SELECT count(*) FROM licitaciones l WHERE {' AND '.join(clausulas)}", valores
        ).fetchone()
    return int(fila[0]) if fila else 0


class Reparto(TypedDict):
    """Cuántas coincidencias tiene un valor de una columna, y cuánto suman."""

    valor: str
    n: int
    importe: float


class ResumenCoincidencias(TypedDict):
    """Las cifras de lo que casa con una búsqueda, contadas en la base."""

    total: int
    en_plazo: int
    con_importe: int
    importe_total: float
    por_estado: list[Reparto]
    por_ccaa: list[Reparto]
    por_organo: list[Reparto]


#: Columna y techo de cada reparto de :func:`resumen_de_coincidencias`.
_REPARTOS = {"estado": 10, "ccaa": 10, "organo_contratacion": 5}


def resumen_de_coincidencias(terminos: Terminos, ambito: Ambito) -> ResumenCoincidencias:
    """Cuántos expedientes del ámbito tienen **todos** los términos, y su reparto.

    Es lo que contesta «¿cuántas hay?» o «¿qué órgano licita más?»: la lista que
    ve el asistente son cinco expedientes, y contar sobre ella daba «cinco».
    Consulta fija y tipada a propósito: el modelo recibe cifras, no escribe SQL.

    ``importe_total`` suma ``importe`` tal como se publicó, que mezcla bases con
    y sin IVA (ADR-032): quien lo enseñe tiene que decirlo.
    """
    clausulas, valores = _visibles(ambito)
    if not terminos.vacio:
        condicion, propios = casa_con_todos_sql("l", terminos)
        clausulas, valores = [condicion, *clausulas], [*propios, *valores]
    importe = columna_nucleo_sql("importe", "l")
    clave_plazo, _ = _clave_de_orden("plazo")
    repartos = " UNION ALL ".join(
        f"(SELECT '{columna}', COALESCE(NULLIF({columna}, ''), 'sin dato') AS valor, count(*) AS n, "
        "COALESCE(sum(importe), 0)::float8 AS suma, NULL::bigint, NULL::bigint "
        f"FROM casan GROUP BY 2 ORDER BY n DESC, valor LIMIT {tope})"
        for columna, tope in _REPARTOS.items()
    )
    sql = f"""
        WITH casan AS MATERIALIZED (
            SELECT l.estado, l.ccaa, l.organo_contratacion, {importe} AS importe,
                   ({clave_plazo}) IS NOT NULL AND {abierta_sql("l.estado")} AS en_plazo
            FROM licitaciones l
            WHERE {" AND ".join(clausulas)}
        )
        SELECT 'total', '' AS valor, count(*) AS n, COALESCE(sum(importe), 0)::float8 AS suma,
               count(*) FILTER (WHERE en_plazo), count(importe)
        FROM casan
        UNION ALL {repartos}
    """
    with connect_read() as c:
        filas = c.execute(sql, valores).fetchall()
    # Por su rótulo: un ``UNION ALL`` sin ``ORDER BY`` no promete la fila primera.
    _, _, total, suma_total, en_plazo, con_importe = next(f for f in filas if f[0] == "total")
    por: dict[str, list[Reparto]] = {columna: [] for columna in _REPARTOS}
    for columna, valor, n, suma, *_ in filas:
        if columna != "total":
            por[str(columna)].append({"valor": str(valor), "n": int(n), "importe": float(suma)})
    return {
        "total": int(total),
        "en_plazo": int(en_plazo),
        "con_importe": int(con_importe),
        "importe_total": float(suma_total),
        "por_estado": por["estado"],
        "por_ccaa": por["ccaa"],
        "por_organo": por["organo_contratacion"],
    }
