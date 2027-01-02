"""SQL de los detectores de duplicados y reemisiones (ADR-022).

``services/dedupe.py`` está en la whitelist TID251 de ``pyproject.toml``, pero
esa entrada exime **abrir conexiones**, no la ubicación del SQL: AGENTS.md §3.10
y ADR-022 dicen que todo el SQL vive en ``db/``, y la whitelist está declarada
congelada (solo se quitan líneas). Así que las consultas del detector de
reemisiones nacen aquí y en ``services/`` se queda lo que es lógica de dominio:
agrupar por clave y elegir canónica.

Las tres funciones de este módulo tienen un invariante compartido con
``db/repositories/publico.py`` que es la razón de ser del fichero:

**El índice de candidatas se filtra con el mismo predicado de publicabilidad
que la superficie pública.** Antes no era así, y el modo de fallo era grave y
silencioso: el detector podía proponer como canónica una fila que la superficie
pública **no publica** (título corto, sin importe ni descripción), un humano
confirmaba el par desde ``resolver_pendiente``, ``exclude_duplicados_sql`` escondía
la duplicada… y el contrato desaparecía entero de la superficie. Es exactamente
el fallo que ``test_la_subconsulta_filtra_la_fila_gemela_igual_que_la_exterior``
protege en el lado SQL y que nadie protegía en el lado Python.

Tampoco se restringe el índice a una sola fuente. La proyección pública compara
``licitaciones l2`` sin filtro de fuente —colapsa PLACSP contra PSCP—, así que
un índice acotado a ``fuente = %s`` dejaba fuera pares que el SQL sí colapsa.
La fuente sigue acotando **las filas nuevas** que se evalúan, que es lo que hace
incremental al job.

El detector *cross-fuente* (``detect_duplicates``) llegó después a este módulo,
por el mismo motivo y con el mismo modo de fallo: consultaba
``FROM licitaciones WHERE fuente != %s`` sin LIMIT ni watermark y lo
materializaba entero como lista de dicts en **cada** ingesta. Su índice se acota
por expediente natural —ver :func:`iter_filas_de_otras_fuentes_por_expediente`—
y no por órgano, porque ahí el emparejamiento sí exige expediente idéntico y
acotar por él no puede perder ningún par.

El tercero, el de referencias explícitas de TED
(``detect_duplicados_por_referencia``), acota sus candidatas por BT-22 o por el
``idEvl`` de PLACSP y vuelve al invariante de arriba con un filtro más: la fila
que salga se queda como canónica y la de TED se esconde, así que tiene que ser
publicable **y** no estar marcada ya como duplicada de nada. Ver
:func:`iter_candidatas_por_referencia`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NotRequired, TypedDict, cast

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import decision_automatica_sql, rows_to_dicts, typed_rows
from db.repositories.dedupe_revision import LadoDelPar

# Privado a propósito, como `_publicable_sql` abajo: es la definición de
# «convocatoria vigente» con la que se completan los documentos de TED.
from db.repositories.documentos import _vigente_sql

# Importa el privado a propósito. `_publicable_sql` es la definición de qué hace
# publicable a una fila (umbral de sustancia + dedupe ya marcado) y una segunda
# copia aquí sería justo la divergencia que el docstring de `_sustancia_sql`
# dice temer: el día que el umbral cambie en un sitio y no en el otro, el
# detector volvería a proponer canónicas que la superficie no publica.
from db.repositories.publico import _publicable_sql, _sustancia_sql
from db.sql_fragments import (
    UNIVERSO_OTRO_SECTOR,
    # Privado a propósito: el orden con el que la vista de canónicas elige, no una copia.
    _rango_canonico_sql,
    anuncio_previo_sql,
    codigo_pscp_sql,
    es_placsp_sql,
    escape_like,
    exclude_duplicados_presentacion_sql,
    expediente_pscp_cerrado_sql,
    instante_sql,
    organo_normalizado_sql,
    param_instante_sql,
    universo_producto_sql,
)
from shared.estados import ESTADOS_CERRADOS, ESTADOS_PRE_LICITACION
from shared.identidad_placsp import (
    CARPETA_EUSKADI_EN_URL_RE,
    FUENTE_AGREGADAS,
    FUENTE_EUSKADI,
    UUID_FICHA_EN_URL_RE,
    expediente_comparable_sql,
    expediente_natural_sql,
    expediente_sin_codigo_entidad_sql,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from db.connection import _PgConnAdapter

#: Columnas ligeras que necesita el matching. Se enumeran una sola vez porque
#: todas las consultas del módulo tienen que traer exactamente las mismas: si
#: divergieran, el índice y las filas nuevas se compararían con claves
#: construidas de distinta forma y el detector marcaría pares que no existen.
#:
#: ``primera_extraccion`` (revisión ``v100``) entra por la misma razón: desde esa
#: revisión el año-mes de la clave y el desempate de canónica la prefieren sobre
#: ``fecha_extraccion``, que el upsert reescribe en cada pasada. Sin traerla, los
#: gemelos Python de ``services/dedupe.py`` no pueden reproducir lo que hace la
#: proyección y el detector elegiría otra canónica que la superficie pública.
#:
#: ``valor_estimado`` confirma un BT-22 cuando órgano y título vienen en otro
#: idioma (``services.dedupe._elegir_canonica_por_referencia``). ``estado``
#: impide marcar una licitación detrás de su anuncio previo
#: (``services.dedupe._tapa_a_una_licitacion``). Con los importes y el plazo se elige
#: entre varias candidatas (``services.dedupe._mejores_pares``).
_COLUMNAS = (
    "l.id_externo, l.organo_contratacion, l.titulo, l.cpv, l.fuente, l.estado, "
    "l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, l.valor_estimado, "
    "l.importe, l.importe_tipo, l.fecha_limite"
)

#: Expediente natural: el ``id_externo`` sin el namespace de fuente (ADR-009).
#: Gemelo SQL de ``services.dedupe.natural_expediente``; los dos salen de
#: ``shared/identidad_placsp.py`` para que no puedan divergir: si lo hicieran,
#: el prefiltro de este módulo escondería pares que el matching de Python sí
#: considera, y el dedupe dejaría de ver duplicados sin decir nada. Entiende
#: la clave vieja de PLACSP (sin prefijo: el id entero), la nueva
#: (``placsp:<órgano>:<expediente>``: lo que sigue al segundo ``:``), el UUID de
#: ficha con que PSCP acota su código y el prefijo del resto de fuentes.
_EXPEDIENTE_NATURAL_SQL = expediente_natural_sql("l.id_externo")


def _deshacer_escape(expr: str, escape: str, decodificado: str) -> str:
    """``replace`` de un escape ``%XX`` en sus dos capitalizaciones.

    ``chr(37)`` es el ``%``: escrito literal habría que duplicarlo para psycopg
    en cualquier consulta con parámetros, y uno sin duplicar no da un resultado
    raro, rompe la consulta entera.
    """
    for hexa in (escape.upper(), escape.lower()):
        expr = f"replace({expr}, chr(37) || '{hexa}', '{decodificado}')"
    return expr


#: ``idEvl`` del deeplink de PLACSP guardado en ``l.url``, con los tres escapes
#: que puede llevar un valor base64 (``/``, ``+``, ``=``) deshechos. Gemelo SQL
#: de ``services.dedupe.id_evl_de_url`` para los valores que emite PLACSP: el
#: mismo expediente llega como ``%2F`` en su feed y a veces como ``%2f`` en el
#: aviso TED que lo copia. Un escape fuera de esos tres deja el valor sin
#: decodificar y el par sin emparejar, que es el lado barato del error.
_ID_EVL_SQL = "substring(l.url from '[?&][iI][dD][eE][vV][lL]=([^&#]+)')"
for _escape, _decodificado in (("2F", "/"), ("2B", "+"), ("3D", "=")):
    _ID_EVL_SQL = _deshacer_escape(_ID_EVL_SQL, _escape, _decodificado)


#: UUID de la ficha de ``contractaciopublica.cat`` en ``l.url``. Gemelo SQL de
#: ``services.dedupe.uuid_ficha_de_url``: el mismo patrón de ``shared``.
_UUID_FICHA_SQL = f"substring(l.url from '{UUID_FICHA_EN_URL_RE}')"


#: Con qué empieza la ``clave_match`` de un aviso TED emparejado por su valor estimado
#: (``services.dedupe._gemela_por_valor``), la más débil de las referencias.
CLAVE_POR_VALOR = "valor_estimado:"
#: La de un contrato que PLACSP publica en varios perfiles
#: (``services.dedupe.detect_contratos_en_varios_perfiles``).
CLAVE_MISMA_ADJUDICACION = "misma_adjudicacion:"


def _por_valor_sql(alias: str) -> str:
    """La marca salió del valor. ``left`` por lo mismo que :func:`decision_automatica_sql`."""
    return f"left(coalesce({alias}.clave_match, ''), {len(CLAVE_POR_VALOR)}) = '{CLAVE_POR_VALOR}'"


#: Un par que una referencia explícita (``idEvl``, BT-22) ya no puede mover: una
#: marca ``confirmed`` o la decisión de una persona. El rechazo de una regla
#: (``services.dedupe_revision``) no cuenta: se tomó sin ver esa referencia. Ni la
#: marca que nadie revisó y salió del valor: la referencia puede llegar después.
_DECIDIDA = (
    f"(d.status = 'confirmed' AND NOT (d.resolved_at IS NULL AND {_por_valor_sql('d')}) "
    f"OR d.resolved_at IS NOT NULL AND NOT {decision_automatica_sql('d')})"
)


class FilaDedupe(LadoDelPar):
    """Una fila de ``_COLUMNAS``: lo que el detector compara entre fuentes."""

    organo_contratacion: str | None
    primera_extraccion: str | None
    fecha_extraccion: str
    #: Solo en :func:`iter_candidatas_por_referencia`, que empareja por la URL.
    url: NotRequired[str | None]


class TedConDeeplink(TypedDict):
    """Fila TED con ``idEvl`` en la URL (:func:`ted_sin_pareja_con_id_evl`)."""

    id_externo: str
    url: str | None


def _iter_dicts(sql: str, params: tuple[object, ...]) -> Iterator[FilaDedupe]:
    """Recorre un SELECT sin construir la lista completa de dicts.

    Es la mitad barata de ``rows_to_dicts``: las **tuplas** sí se materializan
    —el adaptador de ``db/connection.py`` no expone cursor iterable, sólo
    ``fetchall``/``fetchone``, así que no hay streaming que aprovechar— pero no
    se añade encima una lista de dicts, que es varias veces más pesada y es la
    que provocaba el pico con la fuente entera. Ver
    :func:`iter_filas_publicables_de_organos`.

    Se escribió primero como ``for fila in cur``, que es lo natural con un
    cursor de psycopg y aquí lanza ``TypeError``: ``execute`` devuelve el
    adaptador, no el cursor.
    """
    with connect_read() as c:
        cur = c.execute(sql, params)
        columnas = [d[0] for d in cur.description]
        for fila in cur.fetchall():
            yield cast(FilaDedupe, dict(zip(columnas, fila, strict=False)))


def filas_nuevas_de_fuente(fuente: str, watermark: str) -> list[FilaDedupe]:
    """Filas de ``fuente`` extraídas después del watermark del cursor.

    Sin filtro de publicabilidad: una fila que hoy no se publica puede ser
    reemisión de una que sí, y marcarla es correcto (esconde la copia pobre y
    deja viva la buena). Lo que no puede ocurrir es lo contrario, y de eso se
    ocupa el filtro del índice.
    """
    with connect_read() as c:
        return typed_rows(
            FilaDedupe,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_COLUMNAS} FROM licitaciones l "
                    "WHERE l.fuente = %s AND l.fecha_extraccion > %s",
                    (fuente, watermark),
                )
            ),
        )


def iter_filas_publicables_de_organos(organos_plegados: Sequence[str]) -> Iterator[FilaDedupe]:
    """Filas **publicables** cuyo órgano plegado está en la lista, de cualquier fuente.

    ``organos_plegados`` son los órganos de las filas nuevas pasados por
    ``db.sql_fragments.plegar_organo``, que es el gemelo exacto de
    ``organo_normalizado_sql``. Acotar por ahí es lo que evita el pico de
    memoria del diseño anterior, que materializaba la fuente entera —~1,7 M
    filas para PSCP— como lista de dicts en cada pasada con al menos una fila
    nueva. Es la misma clase de fallo que el postmortem de ``OOM Render
    2026-07-14`` que cita ``services/_data_cache.py``.

    **El pico no queda eliminado, queda acotado**: la primera pasada sobre una
    fuente sin cursor trae todos los órganos, y el driver materializa el
    resultado en cliente aunque esto sea un generador. Lo que sí se evita es la
    segunda copia —la lista de dicts, mucho más pesada que las tuplas del
    cursor— y, en régimen incremental, la lista de órganos es corta. El arreglo
    definitivo es un cursor de servidor.
    """
    if not organos_plegados:
        return
    sql = (
        f"SELECT {_COLUMNAS} FROM licitaciones l "
        f"WHERE {organo_normalizado_sql('l')} = ANY(%s) AND {_publicable_sql('l')}"
    )
    yield from _iter_dicts(sql, (list(organos_plegados),))


def iter_filas_de_otras_fuentes_por_expediente(
    fuente: str, expedientes: Sequence[str]
) -> Iterator[FilaDedupe]:
    """Candidatas del dedupe cross-fuente: otras fuentes, expediente en la lista.

    ``detect_duplicates`` empareja fila nueva ↔ candidata exigiendo **expediente
    natural idéntico** (además de órgano). Acotar por los expedientes de las
    filas nuevas es por tanto una restricción sin pérdida: cualquier fila que el
    ``ANY`` deja fuera habría fallado igualmente la comparación en Python. Es lo
    que la distingue del prefiltro por órgano de
    :func:`iter_filas_publicables_de_organos`, que ahí sí puede plegar distinto
    que el matching y por eso vive acompañado del filtro de publicabilidad.

    Y es lo que sustituye al ``SELECT ... WHERE fuente != %s`` sin LIMIT ni
    watermark que había en ``services/dedupe.py``: ese traía la fuente entera
    —~1,7 M filas de PSCP— como lista de dicts en cada ingesta, con el llamador
    en modo fail-open, o sea que cuando reventaba por memoria la ingesta se
    declaraba exitosa igual.

    **No hay filtro de publicabilidad** aquí, al revés que en el detector de
    reemisiones. Este detector no elige canónica entre gemelas de la misma
    proyección: empareja el mismo expediente publicado por dos administraciones
    y la canónica la decide ``_rango_canonico`` (PLACSP primero). Filtrar por
    publicabilidad escondería el par en vez de marcarlo.

    El ``ANY`` sobre la expresión de expediente no usa índice —no existe uno
    funcional sobre ella—, así que sigue habiendo un recorrido de la tabla; lo
    que desaparece es el transporte y la materialización de millones de filas
    que el matching iba a descartar de todas formas.
    """
    if not expedientes:
        return
    sql = (
        f"SELECT {_COLUMNAS} FROM licitaciones l "
        f"WHERE l.fuente <> %s AND {_EXPEDIENTE_NATURAL_SQL} = ANY(%s)"
    )
    yield from _iter_dicts(sql, (fuente, list(expedientes)))


def marcar_duplicados(marcas: Sequence[tuple[str, str, str, float, str]]) -> int:
    """Registra pares (duplicada, canónica) en ``licitaciones_duplicados``.

    ``ON CONFLICT DO NOTHING``: la primera marca de una fila manda. Reejecutar
    el job no puede reescribir un par que un humano ya resolvió, que es lo que
    hace que ejecutarlo sea reversible y barato.
    """
    if not marcas:
        return 0
    with connect() as c:
        c.executemany(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT(licitacion_id) DO NOTHING",
            list(marcas),
        )
    return len(marcas)


def retirar_rechazos_automaticos(pares: Sequence[tuple[str, str]]) -> None:
    """Quita el rechazo que una regla dejó en la duplicada contra **otra** canónica.

    ``pares`` son ``(duplicada, canónica)`` que la regla daría por buenos: el rechazo
    no hablaba de ellos. Lo que decidió una persona no se toca.
    """
    if not pares:
        return
    with connect() as c:
        c.execute(
            "DELETE FROM licitaciones_duplicados d "
            "USING unnest(%s::text[], %s::text[]) AS v(licitacion_id, canonical_id) "
            "WHERE d.licitacion_id = v.licitacion_id AND d.canonical_id <> v.canonical_id "
            f"AND d.status = 'rejected' AND {decision_automatica_sql('d')}",
            ([p[0] for p in pares], [p[1] for p in pares]),
        )


def filas_por_id(ids: Sequence[str]) -> list[FilaDedupe]:
    """Las filas de ``ids``, con las columnas del matching. Orden estable por id."""
    if not ids:
        return []
    with connect_read() as c:
        return typed_rows(
            FilaDedupe,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_COLUMNAS} FROM licitaciones l "
                    "WHERE l.id_externo = ANY(%s) ORDER BY l.id_externo",
                    (list(ids),),
                )
            ),
        )


def iter_candidatas_por_referencia(
    fuente: str,
    expedientes: Sequence[str],
    id_evls: Sequence[str],
    procedimientos: Sequence[str] = (),
    euros: Sequence[float] = (),
) -> Iterator[FilaDedupe]:
    """Filas de **otras** fuentes que un aviso TED puede estar republicando.

    Entran por cualquiera de las tres referencias que publica el aviso: el
    expediente natural (BT-22 frente al ``ContractFolderID`` de PLACSP o el
    ``codi_expedient`` de PSCP; *expedientes* llegan ya comparables, sin espacios
    y en mayúsculas), el ``idEvl`` del deeplink de PLACSP o BT-04 frente al UUID
    de la ficha catalana en ``url`` (*procedimientos*, en minúsculas). O por su
    valor estimado redondeado (*euros*), para el comprador que numera distinto en
    cada sitio. El emparejamiento fino —órgano o título para BT-22— lo hace
    ``services.dedupe``; aquí solo se acota, y sin pérdida: una fila que el
    ``OR`` deja fuera no comparte ninguna de las cuatro.

    **Solo filas que siguen visibles**: publicables con el mismo predicado que
    la superficie pública, y sin marca de duplicado ni ``confirmed`` ni
    ``pending``. La fila que salga de aquí va a quedarse como canónica y la de
    TED se va a esconder; si la canónica ya estuviera escondida —o no se
    publicara—, el contrato desaparecería entero. Es el mismo invariante que
    el índice de :func:`iter_filas_publicables_de_organos`, con un filtro más:
    el de presentación, que es el que evita ciclos de dos filas escondiéndose
    mutuamente.

    Coste: como :func:`iter_filas_de_otras_fuentes_por_expediente`, un
    recorrido de la tabla sin índice sobre las dos expresiones. Corre una vez
    por pasada de TED, con los ~400 avisos de su ventana de solapamiento. Los
    *euros* de esos avisos traen 835 filas en 4,7 s en producción (2026-12-31).
    """
    condiciones: list[str] = []
    params: list[object] = [fuente]
    if expedientes:
        # Comparables (``shared.identidad_placsp.expediente_comparable``): cada
        # plataforma teclea el expediente a su manera, con o sin espacios.
        condiciones.append(f"{expediente_comparable_sql(_EXPEDIENTE_NATURAL_SQL)} = ANY(%s)")
        params.append(list(expedientes))
        # Y, en las agregadas, sin el `NNNN_` de entidad que BT-22 no lleva
        # (gemelo de ``services.dedupe._expedientes_de_candidata``).
        sin_codigo = expediente_sin_codigo_entidad_sql(_EXPEDIENTE_NATURAL_SQL)
        condiciones.append(
            f"(l.fuente = '{FUENTE_AGREGADAS}' "
            f"AND {expediente_comparable_sql(sin_codigo)} = ANY(%s))"
        )
        params.append(list(expedientes))
    if id_evls:
        condiciones.append(f"{_ID_EVL_SQL} = ANY(%s)")
        params.append(list(id_evls))
    if procedimientos:
        # BT-04 frente a la ficha de la plataforma catalana en la URL.
        condiciones.append(f"{_UUID_FICHA_SQL} = ANY(%s)")
        params.append(list(procedimientos))
    if euros:
        # Gemelo de ``services.dedupe._en_euros``: el ``round`` de ``double precision``
        # y el de Python redondean igual el medio euro (al par).
        condiciones.append("round(l.valor_estimado) = ANY(%s)")
        params.append(list(euros))
    if not condiciones:
        return
    sql = (
        f"SELECT {_COLUMNAS}, l.url FROM licitaciones l "
        f"WHERE l.fuente <> %s AND ({' OR '.join(condiciones)}) "
        f"AND {_publicable_sql('l')} "
        f"AND {exclude_duplicados_presentacion_sql('l.id_externo')}"
    )
    yield from _iter_dicts(sql, tuple(params))


def canonicas_de_id_evl_escondidos(fuente: str, id_evls: Sequence[str]) -> dict[str, FilaDedupe]:
    """``idEvl`` de un expediente escondido → la fila que lo representa.

    Un órgano que anula un expediente y lo publica de nuevo deja dos ``idEvl``,
    y el aviso TED puede enlazar el viejo: FUNDAE publicó
    ``2020/3120014888/204`` en vez de ``2026/…``, lo anuló y lo republicó, y
    sus dos avisos TED siguieron sin pareja (2026-12-26). Y el contrato que sale en
    varios perfiles de PLACSP tiene un ``idEvl`` en cada uno: el aviso puede enlazar el
    del perfil que no es la canónica.
    :func:`iter_candidatas_por_referencia` no devuelve la escondida; aquí se devuelve
    su canónica, con el mismo filtro de visibilidad.

    Solo cuenta una marca ``confirmed`` (la del detector o la que confirma una
    persona en la cola de revisión): una ``pending`` de republicación es una coincidencia de órgano, CPV, mes y
    título, que dos lotes también comparten, y el aviso TED se confirmaría
    detrás del lote equivocado. Un ``idEvl`` que lleve a dos canónicas
    distintas tampoco se empareja.
    """
    if not id_evls:
        return {}
    id_evl_escondido = _ID_EVL_SQL.replace("l.url", "a.url")
    with connect_read() as c:
        filas = c.execute(
            f"SELECT DISTINCT {id_evl_escondido}, l.id_externo FROM licitaciones a "
            "JOIN licitaciones_duplicados d ON d.licitacion_id = a.id_externo "
            "AND d.status = 'confirmed' "
            f"AND (a.estado = 'ANUL' OR starts_with(d.clave_match, '{CLAVE_MISMA_ADJUDICACION}')) "
            "JOIN licitaciones l ON l.id_externo = d.canonical_id "
            "WHERE a.fuente <> %s AND l.fuente <> %s "
            f"AND {id_evl_escondido} = ANY(%s) "
            f"AND {_publicable_sql('l')} "
            f"AND {exclude_duplicados_presentacion_sql('l.id_externo')} "
            "ORDER BY 1, 2",
            (fuente, fuente, list(id_evls)),
        ).fetchall()
    canonicas: dict[str, set[str]] = {}
    for evl, canonica in filas:
        canonicas.setdefault(str(evl), set()).add(str(canonica))
    pares = {evl: ids.pop() for evl, ids in canonicas.items() if len(ids) == 1}
    if not pares:
        return {}
    republicadas = {
        f["id_externo"]: f
        for f in _iter_dicts(
            f"SELECT {_COLUMNAS}, l.url FROM licitaciones l WHERE l.id_externo = ANY(%s)",
            (sorted(set(pares.values())),),
        )
    }
    # Releída en otra conexión: si desapareció entre medias, ese aviso espera a la próxima pasada.
    return {evl: republicadas[c] for evl, c in pares.items() if c in republicadas}


class GemelaEuskadi(TypedDict):
    """Una fila de :func:`gemelas_euskadi_en_agregadas`; ``estado`` y ``fuente`` son de la canónica."""

    duplicada: str
    canonica: str
    estado: str | None
    fuente: str


def gemelas_euskadi_en_agregadas() -> list[GemelaEuskadi]:
    """Cada fila de ``euskadi_rss`` y la agregada que publica el mismo anuncio.

    Casan por la carpeta del portal vasco: es el id natural de la fila del RSS y
    va en la URL de la agregada (``CARPETA_EUSKADI_EN_URL_RE``). El ``estado`` y
    la ``fuente`` de la canónica los necesita ``services.dedupe`` para no
    esconder una licitación tras su anuncio.

    La canónica tiene que seguir visible, como en
    :func:`iter_candidatas_por_referencia`: publicable y sin marca. Fuera quedan
    las filas del RSS con una marca que ya no se reescribe (``_DECIDIDA``); una
    ``pending`` sin resolver sí sale, y :func:`marcar_duplicados_por_referencia`
    la promueve.

    Coste: ``idx_lic_fuente`` acota los dos lados; la carpeta se extrae solo de
    las agregadas (3.220 filas el 2026-12-01).
    """
    carpeta = f"substring(a.url from '{CARPETA_EUSKADI_EN_URL_RE}')"
    sql = (
        "SELECT DISTINCT ON (e.id_externo) e.id_externo AS duplicada, "
        "a.id_externo AS canonica, a.estado, a.fuente "
        "FROM licitaciones e JOIN licitaciones a "
        f"ON a.fuente = %s AND {carpeta} = substr(e.id_externo, length(%s) + 2) "
        f"WHERE e.fuente = %s AND {_publicable_sql('a')} "
        f"AND {exclude_duplicados_presentacion_sql('a.id_externo')} "
        "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
        f"WHERE d.licitacion_id = e.id_externo AND {_DECIDIDA}) "
        "ORDER BY e.id_externo, a.id_externo"
    )
    with connect_read() as c:
        filas = c.execute(sql, (FUENTE_AGREGADAS, FUENTE_EUSKADI, FUENTE_EUSKADI)).fetchall()
    return [
        GemelaEuskadi(duplicada=str(f[0]), canonica=str(f[1]), estado=f[2], fuente=str(f[3]))
        for f in filas
    ]


class FilaAdjudicada(FilaDedupe):
    """Una fila de :func:`adjudicadas_igual_en_varios_perfiles`."""

    #: Igual en todas las que tienen los mismos ganadores, importes, fechas, base y
    #: división CPV.
    adjudicacion: str
    #: Se publica y nada la esconde: puede ser la canónica de otra.
    visible: bool
    #: Ya tiene una marca que no se reescribe (``_DECIDIDA``).
    decidida: bool


def adjudicadas_igual_en_varios_perfiles() -> list[FilaAdjudicada]:
    """Las filas de PLACSP cuya adjudicación, entera, está repetida en otra fila.

    «Igual» es el mismo conjunto de NIF, importe al céntimo y fecha, el mismo presupuesto
    base y la misma división CPV; si a un adjudicatario le falta uno de los tres, la fila
    no entra. Si dos de ellas son el mismo contrato lo decide
    ``services.dedupe.detect_contratos_en_varios_perfiles``.

    Coste: agrega las adjudicaciones de PLACSP enteras, unos 3 s en producción
    (2027-01-02). No se acota a lo nuevo porque la pareja puede llegar meses después.
    """
    igual = "concat_ws('|', f.firma, l.importe, left(l.cpv, 2))"
    sql = f"""
        WITH firmadas AS (
            SELECT a.licitacion_id,
                   string_agg(upper(a.nif) || ':' || a.importe_adjudicado || ':'
                              || a.fecha_adjudicacion, ';'
                              ORDER BY upper(a.nif), a.importe_adjudicado, a.fecha_adjudicacion
                   ) AS firma
            FROM adjudicaciones a
            JOIN licitaciones l ON l.id_externo = a.licitacion_id
            WHERE ({es_placsp_sql("l")}) AND l.importe > 0 AND l.cpv IS NOT NULL
            GROUP BY a.licitacion_id
            HAVING bool_and(COALESCE(a.importe_adjudicado, 0) > 0 AND a.nif IS NOT NULL
                            AND a.fecha_adjudicacion IS NOT NULL)
        ),
        iguales AS (
            SELECT {_COLUMNAS}, {igual} AS adjudicacion,
                   count(*) OVER (PARTITION BY {igual}) AS veces,
                   ({_publicable_sql("l")}
                    AND {exclude_duplicados_presentacion_sql("l.id_externo")}) AS visible,
                   EXISTS (SELECT 1 FROM licitaciones_duplicados d
                           WHERE d.licitacion_id = l.id_externo AND {_DECIDIDA}) AS decidida
            FROM firmadas f
            JOIN licitaciones l ON l.id_externo = f.licitacion_id
            WHERE f.firma IN (SELECT firma FROM firmadas GROUP BY firma HAVING count(*) > 1)
        )
        SELECT * FROM iguales WHERE veces > 1 ORDER BY adjudicacion, id_externo
    """
    with connect_read() as c:
        return typed_rows(FilaAdjudicada, rows_to_dicts(c.execute(sql)))


def ted_sin_pareja_con_id_evl() -> list[TedConDeeplink]:
    """Filas TED con deeplink de PLACSP (``idEvl`` en ``url``) y sin pareja decidida.

    «Decidida» es una marca ``confirmed`` o una que alguien resolvió a mano
    (``_DECIDIDA``): las dos son definitivas para
    :func:`marcar_duplicados_por_referencia`, así que no tiene sentido volver a
    evaluarlas. Una ``pending``, una que rechazó una regla o una que salió del
    valor sí entran: la referencia exacta las promueve o las sustituye.

    Alimenta el re-emparejamiento del histórico
    (``services.dedupe.reemparejar_ted_por_id_evl``), que la detección por
    referencia solo hacía con los avisos de su ventana de 14 días.
    Son unos cientos de filas sobre ``idx_lic_fuente``.
    """
    with connect_read() as c:
        return typed_rows(
            TedConDeeplink,
            rows_to_dicts(
                c.execute(
                    "SELECT l.id_externo, l.url FROM licitaciones l "
                    "WHERE l.fuente = 'ted' AND l.url ILIKE %s "
                    "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
                    f"    WHERE d.licitacion_id = l.id_externo AND {_DECIDIDA}) "
                    "ORDER BY l.id_externo",
                    ("%idevl=%",),
                )
            ),
        )


def ted_vigentes_sin_pareja(limit: int = 300, *, excluir: Sequence[str] = ()) -> list[str]:
    """``id_externo`` de las convocatorias TED vigentes sin pareja decidida.

    Las re-empareja cada pasada de TED releyendo sus referencias en la API
    (``TedConnector.reemparejar_vigentes``): BT-22 y BT-04 no se guardan, y sin
    esto una convocatoria abierta solo se comparaba durante sus 14 días de
    ventana. «Vigente» es la misma regla que da el anuncio TED como documento
    (``_vigente_sql``) y «decidida», la de :func:`ted_sin_pareja_con_id_evl`.
    75 filas el 2026-11-09, sobre ``idx_lic_fuente``.

    *excluir* son las que la pasada ya evaluó. Se quitan antes del ``LIMIT``:
    son las más recientes, y quitadas después dejarían fuera a las antiguas.
    """
    with connect_read() as c:
        return [
            str(fila[0])
            for fila in c.execute(
                "SELECT l.id_externo FROM licitaciones l "
                "WHERE l.fuente = 'ted' AND l.estado IN ('PUB', 'PRE') "
                f"AND {_vigente_sql()} "
                "AND NOT (l.id_externo = ANY(%s)) "
                "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
                f"    WHERE d.licitacion_id = l.id_externo AND {_DECIDIDA}) "
                "ORDER BY l.fecha_pub_d DESC NULLS LAST, l.id_externo "
                "LIMIT %s",
                (list(excluir), max(1, min(int(limit), 1000))),
            ).fetchall()
        ]


class TedEsperandoPlacsp(TypedDict):
    """Un aviso de :func:`ted_esperando_placsp`."""

    id_externo: str
    fecha_publicacion: str | None
    #: Si el expediente de PLACSP que enlaza ya está en la BD.
    en_bd: bool


def ted_esperando_placsp(antes_de: str) -> list[TedEsperandoPlacsp]:
    """Convocatorias TED vigentes que enlazan PLACSP por ``idEvl`` y siguen sin pareja.

    Las que el healthcheck avisa si entraron antes de *antes_de* (ISO, comparado
    con ``primera_extraccion`` como texto o, con ``FECHAS_TS_LECTURA``, como instante).
    Cada fila trae ``id_externo``, ``fecha_publicacion`` y ``en_bd``: si el
    expediente de PLACSP ya está en la BD. Sin él, la entry pasó antes de que
    existiera el aviso y solo la trae ``scraper.reproceso_ted``; con él, el
    reproceso se la salta y lo que falla es el emparejamiento (la fila de
    PLACSP marcada como duplicada de otra, o no publicable). «Vigente» y
    «decidida», las de :func:`ted_vigentes_sin_pareja`. Un aviso de otro sector no espera
    a nadie: :func:`urls_ted_con_id_evl` tampoco lo cuenta, así que su expediente puede
    no entrar nunca.

    Coste: decenas de avisos sobre ``idx_lic_fuente`` y, si hay alguno, un
    recorrido de las filas con ``idEvl`` en la URL, como el de
    :func:`iter_candidatas_por_referencia`.
    """
    primera = instante_sql("licitaciones", "primera_extraccion", "l")
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"SELECT l.id_externo, l.fecha_publicacion, {_ID_EVL_SQL} AS id_evl "
                "FROM licitaciones l "
                "WHERE l.fuente = 'ted' AND l.estado IN ('PUB', 'PRE') "
                f"AND {_vigente_sql()} AND l.analysis_universe IS DISTINCT FROM %s "
                f"AND l.url ILIKE %s AND {primera} < {param_instante_sql()} "
                "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
                f"    WHERE d.licitacion_id = l.id_externo AND {_DECIDIDA}) "
                f"ORDER BY {primera}, l.id_externo",
                (UNIVERSO_OTRO_SECTOR, "%idevl=%", antes_de),
            )
        )
        if not filas:
            return []
        presentes = {
            fila[0]
            for fila in c.execute(
                f"SELECT DISTINCT {_ID_EVL_SQL} FROM licitaciones l "
                f"WHERE l.fuente <> 'ted' AND l.url ILIKE %s AND {_ID_EVL_SQL} = ANY(%s)",
                ("%idevl=%", [f["id_evl"] for f in filas]),
            ).fetchall()
        }
    return [
        TedEsperandoPlacsp(
            id_externo=str(f["id_externo"]),
            fecha_publicacion=f["fecha_publicacion"],
            en_bd=f["id_evl"] in presentes,
        )
        for f in filas
    ]


def urls_ted_con_id_evl() -> list[str]:
    """``url`` de toda fila TED con deeplink de PLACSP, tenga pareja o no.

    La lee ``scraper.connectors.placsp.EsperadasPorTed``: el expediente de PLACSP
    que un aviso TED enlaza entra aunque la puerta tecnológica lo descarte, y
    tiene que seguir entrando **después** del emparejamiento, o sus
    actualizaciones (adjudicación, rectificaciones) se perderían. Del orden del
    millar de filas, sobre ``idx_lic_fuente``. No cuenta el aviso retirado por ser de
    otro sector: si lo es, su expediente también.
    """
    with connect_read() as c:
        return [
            str(fila[0])
            for fila in c.execute(
                "SELECT url FROM licitaciones WHERE fuente = 'ted' AND url ILIKE %s "
                "AND analysis_universe IS DISTINCT FROM %s",
                ("%idevl=%", UNIVERSO_OTRO_SECTOR),
            ).fetchall()
        ]


def tapan_un_aviso_del_radar(ids: Sequence[str]) -> set[str]:
    """De ``ids``, las que tienen escondida detrás una fila del radar que no está en ``ids``.

    Por la marca de duplicado, sea de TED, de Euskadi o de otro perfil de PLACSP, o porque
    un aviso TED las enlaza por ``idEvl`` (los de :func:`urls_ted_con_id_evl`). Quien saca
    filas del radar deja estas: sin ellas, el contrato desaparecería entero.
    """
    evl_ted = _ID_EVL_SQL.replace("l.url", "t.url")
    lista = list(ids)
    with connect_read() as c:
        filas = c.execute(
            "SELECT d.canonical_id FROM licitaciones_duplicados d "
            "JOIN licitaciones t ON t.id_externo = d.licitacion_id "
            "WHERE d.canonical_id = ANY(%s) AND d.status IN ('confirmed', 'pending') "
            f"AND {universo_producto_sql('t')} AND NOT (t.id_externo = ANY(%s)) "
            "UNION SELECT l.id_externo FROM licitaciones l "
            f"JOIN licitaciones t ON {evl_ted} = {_ID_EVL_SQL} "
            "WHERE l.id_externo = ANY(%s) AND l.fuente <> 'ted' AND l.url ILIKE %s "
            "AND t.fuente = 'ted' AND t.url ILIKE %s "
            "AND t.analysis_universe IS DISTINCT FROM %s AND NOT (t.id_externo = ANY(%s))",
            (lista, lista, lista, "%idevl=%", "%idevl=%", UNIVERSO_OTRO_SECTOR, lista),
        ).fetchall()
    return {str(f[0]) for f in filas}


def tapadas_por_un_aviso_del_radar(ids: Sequence[str]) -> set[str]:
    """De ``ids``, las escondidas detrás de una fila del radar que no está en ``ids``.

    El revés de :func:`tapan_un_aviso_del_radar`, con los mismos dos enlaces. Que sigan no
    enseña nada de más, y el expediente de PLACSP que entró por su aviso TED solo se
    refresca mientras el aviso siga (:func:`urls_ted_con_id_evl`).
    """
    evl_ted = _ID_EVL_SQL.replace("l.url", "t.url")
    lista = list(ids)
    with connect_read() as c:
        filas = c.execute(
            "SELECT d.licitacion_id FROM licitaciones_duplicados d "
            "JOIN licitaciones l ON l.id_externo = d.canonical_id "
            "WHERE d.licitacion_id = ANY(%s) AND d.status IN ('confirmed', 'pending') "
            f"AND {universo_producto_sql('l')} AND NOT (l.id_externo = ANY(%s)) "
            "UNION SELECT t.id_externo FROM licitaciones t "
            f"JOIN licitaciones l ON {_ID_EVL_SQL} = {evl_ted} "
            "WHERE t.id_externo = ANY(%s) AND t.fuente = 'ted' AND t.url ILIKE %s "
            "AND l.fuente <> 'ted' AND l.url ILIKE %s "
            f"AND {universo_producto_sql('l')} AND NOT (l.id_externo = ANY(%s))",
            (lista, lista, lista, "%idevl=%", "%idevl=%", lista),
        ).fetchall()
    return {str(f[0]) for f in filas}


def es_canonica_visible(id_externo: str) -> bool:
    """¿Puede *id_externo* hacer de canónica de otra fila sin que el contrato desaparezca?

    El mismo invariante que :func:`iter_candidatas_por_referencia`: publicable
    con el predicado de la superficie pública y sin marca de duplicado propia.
    Esconder una fila detrás de otra que tampoco se publica borraría el contrato
    entero; detrás de una que ya está escondida, crearía un ciclo.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT 1 FROM licitaciones l WHERE l.id_externo = %s "
            f"AND {_publicable_sql('l')} "
            f"AND {exclude_duplicados_presentacion_sql('l.id_externo')}",
            (id_externo,),
        ).fetchone()
    return fila is not None


def marcar_duplicados_por_referencia(marcas: Sequence[tuple[str, str, str, float, str]]) -> int:
    """Como :func:`marcar_duplicados`, pero promueve una marca ``pending`` sin resolver.

    La referencia explícita (``idEvl``, BT-22) es más fuerte que la clave de
    reemisión que deja las marcas ``pending``, así que las sustituye, y también
    al rechazo de una regla (``auto:…``), que se decidió sin ella. Lo que
    **no** se toca es lo que alguien ya resolvió —``resolved_at`` puesto, sea
    ``confirmed`` o ``rejected``— ni una marca ``confirmed`` automática: la
    primera evidencia fuerte sigue mandando, y reejecutar no reescribe nada.

    El valor estimado (``CLAVE_POR_VALOR``) no es fuerte: su marca cede ante
    cualquier otra referencia o ante otra pareja por valor, y no levanta el
    rechazo de ese mismo par.
    """
    if not marcas:
        return 0
    with connect() as c:
        c.executemany(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT(licitacion_id) DO UPDATE SET "
            "canonical_id = excluded.canonical_id, clave_match = excluded.clave_match, "
            "confianza = excluded.confianza, status = excluded.status, "
            "resolved_at = NULL, resolved_by = NULL "
            "WHERE licitaciones_duplicados.status = 'pending' "
            "AND licitaciones_duplicados.resolved_at IS NULL "
            "OR (licitaciones_duplicados.status <> 'confirmed' "
            f"AND {decision_automatica_sql('licitaciones_duplicados')} "
            "OR licitaciones_duplicados.resolved_at IS NULL "
            f"AND {_por_valor_sql('licitaciones_duplicados')}) "
            f"AND NOT ({_por_valor_sql('excluded')} "
            "AND licitaciones_duplicados.canonical_id = excluded.canonical_id)",
            list(marcas),
        )
        _reapuntar(c, [m[0] for m in marcas])
    return len(marcas)


def retirar_marcas_por_valor(ids: Sequence[str]) -> int:
    """Quita la marca por valor de las filas de ``ids``, si nadie la revisó. Cuántas eran."""
    if not ids:
        return 0
    with connect() as c:
        return len(
            c.execute(
                "DELETE FROM licitaciones_duplicados d WHERE d.licitacion_id = ANY(%s) "
                f"AND d.resolved_at IS NULL AND {_por_valor_sql('d')} RETURNING d.licitacion_id",
                (list(ids),),
            ).fetchall()
        )


def _reapuntar(c: _PgConnAdapter, escondidas: Sequence[str]) -> None:
    """Lo que apuntaba a una fila recién escondida pasa a la canónica de esta.

    La ficha resuelve un solo salto: sin esto acabaría en una fila que no se enseña.
    """
    c.execute(
        "UPDATE licitaciones_duplicados d SET canonical_id = h.canonical_id "
        "FROM licitaciones_duplicados h "
        "WHERE h.licitacion_id = ANY(%s) AND h.status = 'confirmed' "
        "AND d.canonical_id = h.licitacion_id AND d.licitacion_id <> h.canonical_id "
        "AND d.status IN ('pending', 'confirmed') "
        f"AND (d.resolved_at IS NULL OR {decision_automatica_sql('d')})",
        (list(escondidas),),
    )


def publicables_sin_mirar_marcas(ids: Sequence[str]) -> set[str]:
    """Las de ``ids`` que se publicarían si no tuvieran marca de duplicado."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT l.id_externo FROM licitaciones l WHERE l.id_externo = ANY(%s) "
            f"AND {_sustancia_sql('l')} AND {universo_producto_sql('l')}",
            (list(ids),),
        ).fetchall()
    return {str(f[0]) for f in filas}


class MarcaDeFila(TypedDict):
    """La marca de una fila, y si la decidió una persona."""

    canonical_id: str
    status: str
    humana: bool
    clave: str


def marcas_de(ids: Sequence[str]) -> dict[str, MarcaDeFila]:
    """La marca de cada fila de ``ids`` que tenga una."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT d.licitacion_id, d.canonical_id, d.status, "
            f"d.resolved_at IS NOT NULL AND NOT {decision_automatica_sql('d')}, "
            "coalesce(d.clave_match, '') "
            "FROM licitaciones_duplicados d WHERE d.licitacion_id = ANY(%s)",
            (list(ids),),
        ).fetchall()
    return {
        str(f[0]): MarcaDeFila(
            canonical_id=str(f[1]), status=str(f[2]), humana=bool(f[3]), clave=str(f[4])
        )
        for f in filas
    }


def marcar_rectificaciones(
    marcas: Sequence[tuple[str, str, str, float, str]], vigentes: Sequence[str]
) -> None:
    """Pone cada versión anterior detrás de su canónica y deja sin marca a las ``vigentes``.

    A diferencia de :func:`marcar_duplicados_por_referencia`, sustituye también una
    marca ``confirmed`` automática: con cada rectificación la vigente cambia. Lo que
    apuntaba a una versión que ahora se esconde pasa a su canónica, para que ninguna
    marca lleve a una fila escondida. Lo que decidió una persona no se toca.
    """
    automatica = f"(d.resolved_at IS NULL OR {decision_automatica_sql('d')})"
    with connect() as c:
        c.execute(
            "DELETE FROM licitaciones_duplicados d "
            f"WHERE d.licitacion_id = ANY(%s) AND {automatica}",
            (list(vigentes),),
        )
        c.executemany(
            "INSERT INTO licitaciones_duplicados AS d "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT(licitacion_id) DO UPDATE SET "
            "canonical_id = excluded.canonical_id, clave_match = excluded.clave_match, "
            "confianza = excluded.confianza, status = excluded.status, "
            "resolved_at = NULL, resolved_by = NULL "
            f"WHERE {automatica}",
            list(marcas),
        )
        _reapuntar(c, [m[0] for m in marcas])


def convocatorias_ted_desde(tras: str, limit: int) -> list[str]:
    """``id_externo`` de las convocatorias TED detrás de *tras*, en orden de id."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT l.id_externo FROM licitaciones l "
            "WHERE l.fuente = 'ted' AND l.estado = 'PUB' AND l.id_externo > %s "
            "ORDER BY l.id_externo LIMIT %s",
            (tras, limit),
        ).fetchall()
    return [str(f[0]) for f in filas]


# ---------------------------------------------------------------------------
# Cola de revisión humana (ADR-026)
# ---------------------------------------------------------------------------
#
# Vivían en ``services/dedupe.py`` con el SQL en línea —fuera de ``db/``, contra
# ADR-022— y sin más llamador que los tests. Las consume
# ``api/routes/admin_revision.py``: resolver un par no tiene regla de negocio
# que transformar (ADR-024), así que la ruta llama aquí directamente.

#: Tope de una página de la cola. La consola enseña unas decenas; el tope
#: impide que un ``limit`` sin acotar traiga la tabla entera.
MAX_PENDIENTES = 500


#: Lo que una persona puede decidir o cambiar, con sus dos filas. Un par cuya fila
#: ya no existe no sale (``JOIN``): no hay nada que comparar.
_REVISABLES = (
    "FROM licitaciones_duplicados d "
    "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
    "JOIN licitaciones lc ON lc.id_externo = d.canonical_id "
    f"WHERE (d.status = 'pending' OR {decision_automatica_sql('d')})"
)


def _filtro_revisables(estado: str | None, buscar: str | None) -> tuple[str, list[object]]:
    """El resto del ``WHERE``: el estado y un trozo del identificador o del título."""
    sql, params = "", list[object]()
    if estado:
        sql += " AND d.status = %s"
        params.append(estado)
    if texto := (buscar or "").strip():
        sql += (
            " AND (d.licitacion_id ILIKE %s OR d.canonical_id ILIKE %s "
            "OR l.titulo ILIKE %s OR lc.titulo ILIKE %s)"
        )
        params += [f"%{escape_like(texto)}%"] * 4
    return sql, params


def pendientes_de_revision(
    limit: int = 100, *, offset: int = 0, estado: str | None = None, buscar: str | None = None
) -> list[dict[str, Any]]:
    """Lo que una persona puede decidir: los pares ``pending`` y los que decidió una regla.

    Los que nadie ha mirado primero, el más antiguo delante; detrás, los de
    ``services.dedupe_revision``, lo último decidido delante (``status``,
    ``resolved_by`` y ``resolved_at`` dicen qué decidió y por qué). Trae de cada
    lado lo que hace falta para decidir sin abrir dos fichas: título, fuente,
    órgano, fecha e importe.
    """
    filtro, params = _filtro_revisables(estado, buscar)
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                f"""
                SELECT d.licitacion_id, d.canonical_id, d.clave_match, d.confianza,
                       d.detectado_en, d.status, d.resolved_by, d.resolved_at,
                       l.titulo, l.fuente, l.organo_contratacion AS organo,
                       l.fecha_publicacion, l.importe,
                       lc.titulo AS titulo_canonica, lc.fuente AS fuente_canonica,
                       lc.organo_contratacion AS organo_canonica,
                       lc.fecha_publicacion AS fecha_publicacion_canonica,
                       lc.importe AS importe_canonica
                {_REVISABLES}{filtro}
                ORDER BY d.resolved_at DESC NULLS FIRST, d.detectado_en, d.licitacion_id
                LIMIT %s OFFSET %s
                """,
                (*params, max(1, min(int(limit), MAX_PENDIENTES)), max(0, int(offset))),
            )
        )


def revisables_count(*, estado: str | None = None, buscar: str | None = None) -> int:
    """Cuántos pares hay detrás de :func:`pendientes_de_revision` con esos filtros."""
    filtro, params = _filtro_revisables(estado, buscar)
    with connect_read() as c:
        fila = c.execute(f"SELECT COUNT(*) {_REVISABLES}{filtro}", params).fetchone()
    return int(fila[0] or 0) if fila else 0


def pendientes_count() -> int:
    """Pares que ninguna regla ni persona ha mirado. Se publica en ``/analytics/quality``.

    Fuera quedan los que ``services.dedupe_revision`` deja ``pending`` a propósito
    (``auto:adjudicada_solo_la_duplicada``): esperan a la fuente, no a una persona.
    """
    with connect_read() as c:
        # Con alias a propósito: la tabla seguida de su filtro por estado, sin
        # alias, es la forma que `tests/test_dedup_guardrail.py` persigue como
        # copia a mano de `exclude_duplicados_sql`. Esto cuenta la cola, no
        # excluye nada.
        fila = c.execute(
            "SELECT COUNT(*) FROM licitaciones_duplicados d "
            "WHERE d.status = 'pending' AND d.resolved_at IS NULL"
        ).fetchone()
    return int(fila[0] or 0) if fila else 0


def resolver_pendiente(licitacion_id: str, *, accept: bool, resolved_by: str = "") -> bool:
    """Resuelve un par pendiente: aceptar lo confirma, rechazarlo lo descarta.

    Devuelve ``False`` si el par no existe o ya lo decidió una persona: esa
    decisión no se reabre desde aquí. La de una regla (``auto:…``) sí: queda a
    nombre de quien la corrige y ninguna pasada la vuelve a tocar. ``confirmed`` esconde la fila de
    listados **y** métricas; ``rejected`` la devuelve a los dos, y ningún
    detector vuelve a marcarla: :func:`marcar_duplicados` no pisa una marca
    existente y :func:`marcar_duplicados_por_referencia` solo promueve las
    ``pending``.
    """
    # resolved_at es TEXT ISO (v39_licitaciones_duplicados). Un `NOW()::text`
    # lo escribía con espacio en vez de `T` y offset corto (normalizado en v151).
    with connect() as c:
        cur = c.execute(
            "UPDATE licitaciones_duplicados "
            "SET status = %s, resolved_at = %s, resolved_by = %s "
            f"WHERE licitacion_id = %s AND (status = 'pending' OR {decision_automatica_sql()})",
            ("confirmed" if accept else "rejected", now_utc_iso(), resolved_by, licitacion_id),
        )
        return bool(cur.rowcount)


#: Marcas que ningún humano ha decidido: ``resolver_pendiente`` rellena
#: ``resolved_at``, y las de una regla llevan además ``resolved_by = 'auto:…'``.
_MARCA_AUTOMATICA_VIGENTE = (
    "d.status IN ('pending', 'confirmed') "
    f"AND (d.resolved_at IS NULL OR {decision_automatica_sql('d')})"
)

#: La marca esconde una licitación detrás de un anuncio: la canónica anuncia y la
#: duplicada no. Mismo fragmento que ordena la vista de canónicas (``v196``), y
#: gemelo SQL de ``services.dedupe._tapa_a_una_licitacion``.
_TAPA_A_UNA_LICITACION = f"{anuncio_previo_sql('c')} = 1 AND {anuncio_previo_sql('dup')} = 0"


def _familia_de_fuente_sql(alias: str) -> str:
    """Gemelo de ``services.dedupe._familia_de_fuente``: PLACSP con sus dos etiquetas."""
    return f"CASE WHEN {es_placsp_sql(alias)} THEN 'placsp' ELSE {alias}.fuente END"


def _lista_sql(valores: tuple[str, ...]) -> str:
    return ", ".join(repr(v) for v in valores)


#: La marca de republicación esconde el relanzamiento en plazo detrás del expediente
#: cerrado que sustituye, de la misma fuente. Gemelo SQL de
#: ``services.dedupe._relanza_una_cerrada``: en PLACSP, cualquier estado que no esté
#: cerrado ni anuncie (``NULL`` cuenta como abierto); en PSCP, eso con otro
#: ``codi_expedient``, un día posterior y sin otra ficha cerrada de su código;
#: fuera, ``PUB`` y un día posterior. La fecha vacía cuenta como ausente.
_ABIERTA = (
    f"coalesce(dup.estado, '') NOT IN ({_lista_sql((*ESTADOS_CERRADOS, *ESTADOS_PRE_LICITACION))})"
)
_POSTERIOR = (
    "left(nullif(dup.fecha_publicacion, ''), 10) > left(nullif(c.fecha_publicacion, ''), 10)"
)
_RELANZA_UNA_CERRADA = (
    "d.status = 'pending' AND dup.fuente <> 'ted' "
    f"AND c.estado IN ({_lista_sql(ESTADOS_CERRADOS)}) "
    f"AND {_familia_de_fuente_sql('dup')} = {_familia_de_fuente_sql('c')} "
    f"AND CASE WHEN {es_placsp_sql('c')} THEN {_ABIERTA} "
    f"WHEN c.fuente = 'pscp' THEN {_ABIERTA} AND {_POSTERIOR} "
    f"AND {codigo_pscp_sql('dup')} <> {codigo_pscp_sql('c')} "
    f"AND NOT {expediente_pscp_cerrado_sql('dup')} "
    f"ELSE dup.estado = 'PUB' AND {_POSTERIOR} END"
)

_JOIN_PAR = (
    "JOIN licitaciones c ON c.id_externo = d.canonical_id "
    "JOIN licitaciones dup ON dup.id_externo = d.licitacion_id "
)


class MarcaQueTapa(TypedDict):
    """Una fila de :func:`marcas_que_tapan_una_licitacion`."""

    licitacion_id: str
    canonical_id: str
    status: str
    fuente_duplicada: str | None
    estado_duplicada: str | None
    estado_canonica: str | None


def marcas_que_tapan_una_licitacion() -> list[MarcaQueTapa]:
    """Marcas automáticas vigentes que esconden una licitación detrás de su anuncio."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT d.licitacion_id, d.canonical_id, d.status, dup.fuente, dup.estado, c.estado "
            f"FROM licitaciones_duplicados d {_JOIN_PAR}"
            f"WHERE {_MARCA_AUTOMATICA_VIGENTE} AND {_TAPA_A_UNA_LICITACION} "
            "ORDER BY d.licitacion_id"
        ).fetchall()
    return [
        MarcaQueTapa(
            licitacion_id=str(f[0]),
            canonical_id=str(f[1]),
            status=str(f[2]),
            fuente_duplicada=f[3],
            estado_duplicada=f[4],
            estado_canonica=f[5],
        )
        for f in filas
    ]


def retirar_marcas_que_tapan_una_licitacion() -> int:
    """Borra las marcas automáticas que esconden una licitación detrás de su anuncio.

    Los detectores no escriben esas marcas, pero una que se escribió cuando las
    dos filas eran anuncios sigue ahí cuando la duplicada pasa a licitación
    (``marcar_duplicados`` no reescribe). ``DELETE`` y no ``rejected``: sin la marca, el
    detector vuelve a emparejar el par cuando el anuncio pase también a
    licitación; ``rejected`` lo impediría para siempre y el contrato contaría
    dos veces en las métricas. Una marca que decidió un humano no se toca.

    También borra la ``pending`` de republicación que esconde un relanzamiento
    en plazo detrás del expediente cerrado que sustituye (``_RELANZA_UNA_CERRADA``):
    el 2026-12-26 eran tres, entre ellas la de Teguise, cuyo aviso TED quedaba
    además sin poder emparejarse con la licitación viva.
    """
    with connect() as c:
        cur = c.execute(
            "DELETE FROM licitaciones_duplicados d USING licitaciones c, licitaciones dup "
            "WHERE c.id_externo = d.canonical_id AND dup.id_externo = d.licitacion_id "
            f"AND {_MARCA_AUTOMATICA_VIGENTE} "
            f"AND (({_TAPA_A_UNA_LICITACION}) OR ({_RELANZA_UNA_CERRADA}))"
        )
        return int(cur.rowcount or 0)


def retirar_marcas_reciprocas() -> int:
    """Deshace los pares de filas marcadas cada una como duplicada de la otra.

    Un par así esconde las dos filas: con las dos ``confirmed`` el contrato sale
    además de las métricas. Pasa cuando el orden de canónica cambia entre dos
    pasadas —una fila todavía sin ``primera_extraccion`` desempata por
    ``fecha_extraccion``, que el upsert reescribe— y ``marcar_duplicados`` no
    mira si ya existe la marca inversa (2026-12-26: 716 pares, 608 con las dos
    ``confirmed``). De cada par se borra, en este orden:

    1. la automática, si la otra la decidió un humano;
    2. la ``pending``, si la otra es ``confirmed``: las métricas solo excluyen
       ``confirmed``, y borrar esa haría contar el contrato dos veces;
    3. con el mismo estado, la que esconde a la fila que hoy gana el orden de
       canónica (:func:`db.sql_fragments._rango_canonico_sql`).

    ``DELETE`` y no ``rejected``, como en
    :func:`retirar_marcas_que_tapan_una_licitacion`.
    """
    with connect() as c:
        cur = c.execute(
            "DELETE FROM licitaciones_duplicados d "
            "USING licitaciones_duplicados r, licitaciones c, licitaciones dup "
            "WHERE r.licitacion_id = d.canonical_id AND r.canonical_id = d.licitacion_id "
            "AND r.status IN ('pending', 'confirmed') "
            "AND c.id_externo = d.canonical_id AND dup.id_externo = d.licitacion_id "
            f"AND {_MARCA_AUTOMATICA_VIGENTE} "
            f"AND ((r.resolved_at IS NOT NULL AND NOT {decision_automatica_sql('r')}) "
            "OR (d.status = 'pending' AND r.status = 'confirmed') "
            f"OR (d.status = r.status AND {_rango_canonico_sql('dup')} < {_rango_canonico_sql('c')}))"
        )
        return int(cur.rowcount or 0)


def marcas_rechazadas_por(resolved_by: str) -> list[str]:
    """``licitacion_id`` de las marcas que ``resolved_by`` pasó a ``rejected``."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id FROM licitaciones_duplicados "
            "WHERE status = 'rejected' AND resolved_by = %s ORDER BY licitacion_id",
            (resolved_by,),
        ).fetchall()
    return [str(fila[0]) for fila in filas]


def borrar_marcas_rechazadas_por(resolved_by: str) -> int:
    """Borra las marcas que ``resolved_by`` pasó a ``rejected``: deshace su decisión.

    Para un script que rechazó marcas y no debía: el detector vuelve a decidir
    esos pares. Las que rechazó otro (un humano desde la cola) no se tocan.
    """
    with connect() as c:
        cur = c.execute(
            "DELETE FROM licitaciones_duplicados WHERE resolved_by = %s AND status = 'rejected'",
            (resolved_by,),
        )
        return int(cur.rowcount or 0)


__all__ = [
    "CLAVE_MISMA_ADJUDICACION",
    "CLAVE_POR_VALOR",
    "borrar_marcas_rechazadas_por",
    "canonicas_de_id_evl_escondidos",
    "convocatorias_ted_desde",
    "es_canonica_visible",
    "filas_nuevas_de_fuente",
    "filas_por_id",
    "iter_candidatas_por_referencia",
    "iter_filas_de_otras_fuentes_por_expediente",
    "iter_filas_publicables_de_organos",
    "marcar_duplicados",
    "marcar_duplicados_por_referencia",
    "marcar_rectificaciones",
    "marcas_de",
    "marcas_que_tapan_una_licitacion",
    "marcas_rechazadas_por",
    "pendientes_count",
    "pendientes_de_revision",
    "publicables_sin_mirar_marcas",
    "resolver_pendiente",
    "retirar_marcas_por_valor",
    "retirar_marcas_que_tapan_una_licitacion",
    "retirar_marcas_reciprocas",
    "revisables_count",
    "tapadas_por_un_aviso_del_radar",
    "tapan_un_aviso_del_radar",
    "ted_esperando_placsp",
    "ted_sin_pareja_con_id_evl",
    "urls_ted_con_id_evl",
]


def canonical_for(id_externo: str, *, solo_confirmadas: bool = False) -> str | None:
    """``canonical_id`` si *id_externo* está marcado como republicación (C4.2).

    Devuelve ``None`` cuando la fila no es duplicada de nada, que es el caso
    normal. Por defecto se consultan los dos estados —``pending`` y
    ``confirmed``— porque la ficha **enseña** el aviso: es la superficie donde
    ocultar de más costaría (un enlace guardado dejaría de explicar por qué esa
    página ya no sale en ningún listado) y donde el usuario puede juzgar por sí
    mismo si el par es correcto. Es la asimetría de ADR-026 §D23: esconder en el
    Radar, avisar en el Detalle.

    ``solo_confirmadas`` es para quien no avisa sino que **sustituye** un dato
    por el de la canónica (los pliegos, ``services.dedupe.expediente_del_pliego``):
    ahí un par ``pending`` puede ser otro contrato.
    """
    estados = ["confirmed"] if solo_confirmadas else ["pending", "confirmed"]
    with connect_read() as c:
        fila = c.execute(
            "SELECT canonical_id FROM licitaciones_duplicados "
            "WHERE licitacion_id = %s AND status = ANY(%s) "
            "ORDER BY confianza DESC LIMIT 1",
            (id_externo, estados),
        ).fetchone()
    return str(fila[0]) if fila and fila[0] else None


def canonicas_de(ids_externos: Sequence[str], *, solo_confirmadas: bool = False) -> dict[str, str]:
    """:func:`canonical_for` de varios ids en una lectura: ``{id: canonical_id}``.

    Los ids que no son republicación de nada no aparecen.
    """
    if not ids_externos:
        return {}
    estados = ["confirmed"] if solo_confirmadas else ["pending", "confirmed"]
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT ON (licitacion_id) licitacion_id, canonical_id "
            "FROM licitaciones_duplicados "
            "WHERE licitacion_id = ANY(%s) AND status = ANY(%s) "
            "ORDER BY licitacion_id, confianza DESC",
            (list(ids_externos), estados),
        ).fetchall()
    return {str(lic): str(canonica) for lic, canonica in filas if canonica}
