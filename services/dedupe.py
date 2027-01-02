"""Dedupe cross-fuente de licitaciones (Fase 5.2, RFC 20260611-1).

Con varias fuentes (PLACSP, TED, PSCP) el mismo contrato puede entrar dos
veces — los órganos catalanes publican en PSCP y una parte llega también a
PLACSP. Sin dedupe, las métricas competitivas (cuota, HHI, renovaciones)
contarían el contrato duplicado.

Estrategia: **marcado reversible, nunca merge físico**. Las filas duplicadas
se registran en ``licitaciones_duplicados`` apuntando a su canónica y las
consultas analíticas las excluyen vía
:func:`db.sql_fragments.exclude_duplicados_sql`.

Clave débil de matching: órgano normalizado (lower, sin acentos, sin formas
societarias) + expediente nacional (el id natural sin namespace de fuente). La
marca nace siempre ``pending``, con confianza 0.8: la clave dice que dos filas
pueden ser el mismo contrato, no que lo sean. Lo decide
``services/dedupe_revision.py`` en el mismo cierre comparando lo que publican, y lo
que decide se revisa en ``/admin/revision/duplicados``. El CPV a 4 dígitos se guarda
en ``clave_match`` pero no filtra: dos plataformas a veces lo asignan distinto.

Canónico: la fila PLACSP cuando existe (más detalle de adjudicación);
si no, la más antigua por fecha de publicación/extracción; y a igualdad de
fechas, la de ``id_externo`` menor. El último desempate no es cosmético: sin él
la canónica la decidía el orden en que la consulta devolvía las filas, o sea
que podía cambiar entre ejecuciones y llevarse consigo la URL que el sitemap
publica para ese contrato.

**Segundo caso, misma fuente.** Lo anterior empareja fuentes distintas por
expediente natural, y por construcción no puede ver una fuente que reemite el
mismo contrato con otro ``id_externo`` — que es lo que hacen TED (un
``publication-number`` por anuncio) y PSCP (cae al ``id`` de la fila cuando no
hay ``codi_expedient``). Eso lo cubre :func:`detect_republicaciones`, con la
clave órgano + CPV4 + año-mes + título y marcando siempre ``pending``: ver su
docstring para por qué no puede marcar ``confirmed``.

**Tercer caso, TED contra la plataforma del comprador.** Ninguno de los dos
anteriores ve el duplicado que más se nota: el mismo contrato publicado en
PLACSP (o PSCP) y reenviado al DOUE. El expediente natural de una fila TED es su
``publication-number`` y no el del comprador, y su título llegaba con el prefijo
«España \u2013 {CPV} \u2013 », así que ni el expediente ni la clave de reemisión podían
coincidir nunca. Lo cubre :func:`detect_duplicados_por_referencia`, que empareja
por las referencias que el propio aviso TED publica del expediente original
(``idEvl`` del deeplink de PLACSP y BT-22). En ese par la canónica es **siempre**
la otra fuente: TED republica, no origina.

**Cuarto caso, varios perfiles de PLACSP.** La central de contratación publica cada
compra con su propio expediente, y el organismo que la paga, con el suyo:
:func:`detect_contratos_en_varios_perfiles`.

El SQL de esos detectores vive en ``db/repositories/dedupe.py`` (ADR-022). Aquí
se queda la lógica de dominio: construir la clave, agrupar y elegir canónica.

La detección es incremental: cursor por fuente en ``ingestion_cursors``
(``dedupe_<fuente>``, watermark = max ``fecha_extraccion`` procesada), solo
evalúa filas nuevas de la pasada — sin full scan de pares.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import groupby
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse

from prometheus_client import Counter

from db.database import get_cursor, set_cursor
from db.repositories import dedupe as dedupe_repo
from db.repositories.dedupe import FilaAdjudicada, FilaDedupe
from db.repositories.dedupe_revision import adjudicatarios_de
from db.sql_fragments import periodo_canonico, plegar_organo
from observability.logging import get_logger
from observability.runtime_metrics import dedupe_marked_total, dedupe_match_rate
from services.dedupe_revision import SENALES_DEL_CONTRATO, decidir
from services.normalization import normalize_company
from shared.cpv import cpv4 as _cpv4
from shared.dates import a_fecha, fecha_de_plazo, hoy_peninsular
from shared.estados import ESTADOS_CERRADOS, ESTADOS_PRE_LICITACION
from shared.identidad_placsp import (
    FUENTE_AGREGADAS,
    FUENTE_CONSULTAS,
    FUENTE_EUSKADI,
    ORGANO_CENTRAL_DE_CONTRATACION,
    UUID_FICHA_EN_URL_RE,
    descomponer_clave_placsp,
    es_fuente_placsp,
    expediente_comparable,
    expediente_natural,
    expediente_sin_codigo_entidad,
    tramos_expediente,
)
from shared.normalization import fold_text

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

log = get_logger(__name__)

CONFIANZA_EXACTA = 1.0
CONFIANZA_REVISION = 0.8


# ── Señal de fallo del job ────────────────────────────────────────────────
# El llamador de :func:`detect_duplicates` (``scraper/connectors/base.py``,
# ``_post_ingestion``) es fail-open a propósito: un dedupe roto no puede tumbar
# una ingesta cuyas filas ya están persistidas. Pero hasta 2026-08 ese ``except``
# sólo dejaba un ``log.warning``, así que un ``detect_duplicates`` que reventara
# en todas las pasadas —por memoria, que es lo que hacía el índice de candidatas
# sin acotar— dejaba el run marcado como exitoso y no existía ninguna serie
# temporal donde se viera. Este contador es esa señal.
#
# Se declara junto al job cuyo fallo cuenta y no en
# ``observability/runtime_metrics.py`` —donde viven sus hermanas
# ``dedupe_marked_total`` y ``dedupe_match_rate``— para que el ``except`` del
# runner pueda importarlo del mismo módulo que acaba de fallar y no dependa de
# un tercero.
dedupe_run_failed_total = Counter(
    "dedupe_run_failed_total",
    "Pasadas de detect_duplicates que terminaron en excepción, por fuente",
    ["fuente"],
)


def normalize_organo(name: str | None) -> str | None:
    """Órgano plegado para matching: sin acentos, sin formas societarias, lower."""
    normalized = normalize_company(name)
    return normalized.lower() if normalized else None


#: Expediente nacional: el id natural sin el namespace de fuente (ADR-009).
natural_expediente = expediente_natural


def match_key(organo: str | None, expediente: str, cpv: str | None) -> str | None:
    """Clave débil de matching; None si faltan órgano o expediente."""
    organo_norm = normalize_organo(organo)
    if not organo_norm or not expediente:
        return None
    return f"{organo_norm}|{expediente}|{_cpv4(cpv) or ''}"


def normalize_titulo(titulo: str | None) -> str | None:
    """Título plegado para matching de reemisiones; ``None`` si no hay título.

    Espeja ``db.sql_fragments.titulo_normalizado_sql`` (``lower(btrim(...))``),
    que es la definición que aplica la superficie pública. Las dos tienen que
    dar el mismo resultado o el detector marcaría pares que la proyección no
    colapsa —y al revés—, y nadie se enteraría hasta ver dos veces el mismo
    contrato en un hub.

    Diferencia conocida y aceptada: ``str.strip()`` retira también tabuladores
    y saltos de línea, mientras que ``btrim`` de Postgres solo retira espacios.
    Python pliega por tanto un pelo más, así que el detector puede proponer a
    revisión un par que el SQL no colapsa. Ese lado del error es el barato: una
    entrada de más en una cola humana, no un contrato escondido.
    """
    plegado = (titulo or "").strip().lower()
    return plegado or None


def republicacion_key(
    organo: str | None, titulo: str | None, cpv: str | None, *, periodo: str = ""
) -> str | None:
    """Clave de reemisión: órgano + CPV4 + año-mes + título. ``None`` si falta alguno.

    Es la clave que usa la superficie pública (``db.sql_fragments``), y **no**
    la de :func:`match_key`. El motivo está en el docstring de aquel módulo:
    tanto TED como PSCP acuñan un ``id_externo`` por anuncio y no por contrato,
    así que el expediente natural difiere precisamente en el caso que hay que
    detectar. Lo que se repite palabra por palabra es el título publicado.

    El órgano se pliega con :func:`db.sql_fragments.plegar_organo` —el gemelo
    exacto de ``organo_normalizado_sql``— y no con :func:`normalize_organo`, que
    además retira formas societarias. Antes se usaba el segundo, y eso hacía que
    el detector plegara **más** que el SQL: proponía a revisión pares que la
    proyección no colapsa. Con el gemelo, las dos definiciones no pueden
    divergir sin que se vea.

    ``periodo`` es el año-mes de :func:`db.sql_fragments.periodo_canonico`. Es
    opcional para que las pruebas puedan interrogar la clave sin fabricar
    fechas, pero el detector siempre lo pasa: sin él, un órgano que licita el
    mismo objeto todos los años produce una única clave para todas sus
    ediciones.
    """
    organo_norm = plegar_organo(organo)
    titulo_norm = normalize_titulo(titulo)
    if not organo_norm or not titulo_norm:
        return None
    return f"{organo_norm}|{_cpv4(cpv) or ''}|{periodo}|{titulo_norm}"


@dataclass
class DedupeResult:
    fuente: str
    evaluadas: int = 0
    confirmados: int = 0
    pendientes: int = 0

    def anotar(
        self,
        duplicada: Mapping[str, object],
        canonica: Mapping[str, object],
        clave: str,
        confianza: float = CONFIANZA_EXACTA,
    ) -> tuple[str, str, str, float, str]:
        """Cuenta un par y devuelve su marca; solo la confianza exacta sale ``confirmed``."""
        status = "confirmed" if confianza == CONFIANZA_EXACTA else "pending"
        # El par real, que puede ser cross-fuente: con otra etiqueta la métrica mentiría.
        source_pair = "|".join(sorted((str(duplicada["fuente"]), str(canonica["fuente"]))))
        dedupe_marked_total.labels(source_pair=source_pair, status=status).inc()
        if status == "confirmed":
            self.confirmados += 1
        else:
            self.pendientes += 1
        ids = str(duplicada["id_externo"]), str(canonica["id_externo"])
        return (*ids, clave, confianza, status)

    def as_dict(self) -> dict[str, int | str]:
        return {
            "fuente": self.fuente,
            "evaluadas": self.evaluadas,
            "confirmados": self.confirmados,
            "pendientes": self.pendientes,
        }


def _rango_de_fuente(fuente: object) -> int:
    """Gemelo de ``db.sql_fragments.rango_de_fuente_sql``: PLACSP 0, resto 1, TED 2."""
    valor = None if fuente is None else str(fuente)
    if es_fuente_placsp(valor):
        return 0
    return 2 if valor == FUENTE_TED else 1


def _rango_canonico(row: Mapping[str, object]) -> tuple[int, str, str, str]:
    """Orden de preferencia de canónica; menor gana.

    Espeja ``db.sql_fragments._rango_canonico_sql`` campo a campo, salvo dos
    criterios que aquí faltan a propósito porque dependen del estado: el
    primero (``anuncio_previo_sql``, desde ``v196``; ver
    :func:`_tapa_a_una_licitacion`) y el tercero (``cerrada_relanzada_sql``,
    desde ``v205`` y ``v208``; ver :func:`_relanza_una_cerrada`). Termina en
    ``id_externo`` —la clave primaria— para que el orden sea **total**: sin ese
    desempate, dos filas con las mismas fechas quedaban decididas por el orden
    de los argumentos, o sea por el orden en que la consulta devolvió las filas.
    Eso hacía que la canónica pudiera cambiar entre ejecuciones, y con ella la
    URL que el sitemap publica para ese contrato.

    **``primera_extraccion`` antes que ``fecha_extraccion`` (revisión ``v100``).**
    El SQL pasó a desempatar por ``coalesce(primera_extraccion,
    fecha_extraccion, '9999')`` porque ``fecha_extraccion`` la reescribe
    ``db/upsert.py`` en cada pasada, y este gemelo se quedó atrás: el detector
    ordenaba por el último avistamiento y la proyección por el primero, así que
    para un grupo cuyas filas difieren en ese campo cada uno elegía **una
    canónica distinta**. El detector marcaba entonces como duplicada
    precisamente la fila que la superficie pública publica, y escondía la que
    lleva la URL viva. Que el respaldo ``fecha_extraccion`` siga en el
    ``coalesce`` es lo que mantiene el comportamiento anterior para las filas
    nuevas, que todavía traen la columna a ``NULL`` (ver ``v100``).

    Diferencia conocida y **anterior** a este arreglo: ``or`` trata la cadena
    vacía como ausente y ``coalesce`` no. Solo afecta a filas de legado con
    fechas en cadena vacía y se deja como estaba: cambiarlo movería canónicas
    que hoy están quietas, que es justo lo que este criterio existe para evitar.

    **PLACSP (con ``bulk_YYYYMM``) → resto → TED (revisión ``v157``).** El
    primer término era ``fuente != "placsp"``: una fila de PLACSP refrescada por
    el carril bulk competía como una fuente cualquiera, y TED ganaba a PSCP o a
    un RSS autonómico si era la más antigua. Ver :func:`_rango_de_fuente`.
    """
    return (
        _rango_de_fuente(row.get("fuente")),
        str(row.get("fecha_publicacion") or "9999"),
        str(row.get("primera_extraccion") or row.get("fecha_extraccion") or "9999"),
        str(row["id_externo"]),
    )


def _pick_canonical(a: FilaDedupe, b: FilaDedupe) -> tuple[FilaDedupe, FilaDedupe]:
    """(canónica, duplicada): PLACSP gana y TED pierde; si no, la más antigua; si no, la de id menor."""
    return (a, b) if _rango_canonico(a) <= _rango_canonico(b) else (b, a)


def _es_consulta(row: Mapping[str, object]) -> bool:
    """La fila es una consulta preliminar: no es el mismo contrato que ninguna licitación.

    Se publica antes que la licitación que anuncia y, con el mismo órgano, CPV4,
    año-mes y título, la «más antigua» de :func:`_rango_canonico` la elegía
    canónica: la licitación quedaba marcada como su duplicada y salía del Radar.
    Se mira la fuente y no ``estado = 'CPM'`` porque la fuente no cambia: un
    criterio que cambia sobre la misma fila (``PRE`` → ``PUB``) deja dos marcas
    recíprocas, ya que :func:`db.repositories.dedupe.marcar_duplicados` no
    reescribe nunca la primera. La vista de canónicas, que se recalcula entera en
    cada refresco, sí ordena por estado (:func:`db.sql_fragments.anuncio_previo_sql`).
    """
    return row.get("fuente") == FUENTE_CONSULTAS


def _anuncia(row: Mapping[str, object]) -> bool:
    """Gemelo de :func:`db.sql_fragments.anuncio_previo_sql`: anuncio previo o consulta."""
    return row.get("estado") in ESTADOS_PRE_LICITACION or _es_consulta(row)


def _tapa_a_una_licitacion(canonica: Mapping[str, object], duplicada: Mapping[str, object]) -> bool:
    """La canónica anuncia la compra (:func:`_anuncia`) y la duplicada ya la licita.

    Una marca así esconde la licitación detrás del anuncio que la precedió: el
    2026-12-01 había siete en producción (cinco ``PUB`` y dos ``RES``, de TED y
    PSCP). Esos pares no se marcan; ninguna de las dos filas desaparece. Las que
    ya estaban escritas las borra :func:`retirar_marcas_que_tapan`.

    Decide **si** se escribe la marca, nunca **cuál** es la canónica: el orden
    sigue siendo :func:`_rango_canonico`, que no depende del estado. Así toda
    marca apunta de una fila a otra mejor situada en un orden fijo y no pueden
    salir pares recíprocos aunque el anuncio pase luego a ``PUB``.

    shortcut: cuando el anuncio pasa a licitación, el par solo se marca si una
    pasada vuelve a leer la otra fila (``detect_duplicates`` de su fuente, o la
    ventana de TED); si no, el Radar enseña las dos hasta entonces. La vista de
    canónicas sí lo colapsa en cada refresco. Subirlo si se mide que pasa a
    menudo.
    """
    return _anuncia(canonica) and not _anuncia(duplicada)


def _relanza_una_cerrada(
    canonica: Mapping[str, object],
    duplicada: Mapping[str, object],
    grupo: Sequence[Mapping[str, object]],
) -> bool:
    """La duplicada, todavía abierta, relanza la canónica ya cerrada.

    Teguise resolvió ``2026/6486`` y lo volvió a licitar como ``2026/7738``, con el
    mismo título e importe: la marca de republicación escondía la licitación viva
    detrás de la cerrada. Como :func:`_tapa_a_una_licitacion`, decide **si** se
    escribe la marca, no cuál es la canónica.

    Solo dentro de la misma fuente (PLACSP con ``bulk_*``): una copia de otra
    fuente trae su propia fecha, posterior, y un estado que no siempre se
    refresca (TED lo deja en ``PUB``, el RSS autonómico lo lee una vez), así
    que pasaría por relanzamiento. Gemelo de ``_RELANZA_UNA_CERRADA`` en
    :mod:`db.repositories.dedupe`.

    La misma regla que la vista de canónicas
    (:func:`db.sql_fragments.cerrada_relanzada_sql`), para que el Radar no
    esconda la fila que el sitemap publica. **En PLACSP** (``v205``), cualquier
    estado que no esté cerrado ni anuncie, sin mirar fechas. **En PSCP**
    (``v208``), lo mismo pero con otro ``codi_expedient``, publicada un día
    posterior y sin otra ficha cerrada de su código en ``grupo``: PSCP abre una
    ficha por fase del mismo expediente, y la de la fase anterior se queda en
    ``PUB``. **En el resto de fuentes**, en ``PUB`` y publicada un día
    posterior. La fecha vacía cuenta como ausente.

    shortcut: ``grupo`` solo trae las filas publicables del grupo, y la vista y
    ``_RELANZA_UNA_CERRADA`` miran todas; si una ficha cerrada sin sustancia
    hace divergir el Radar del sitemap, pedir aquí el grupo entero.

    shortcut: fuera de PLACSP y PSCP la vista sigue eligiendo por antigüedad, así
    que sitemap y hubs enseñan el cerrado (ningún grupo el 2026-12-26); subirlo
    con un criterio para esa fuente en la vista si aparece.
    """
    if (
        duplicada.get("fuente") == FUENTE_TED
        or canonica.get("estado") not in ESTADOS_CERRADOS
        or _familia_de_fuente(duplicada.get("fuente")) != _familia_de_fuente(canonica.get("fuente"))
    ):
        return False
    abierta = duplicada.get("estado") not in (*ESTADOS_CERRADOS, *ESTADOS_PRE_LICITACION)
    if es_fuente_placsp(str(canonica.get("fuente") or "")):
        return abierta
    fecha_dup = str(duplicada.get("fecha_publicacion") or "")[:10]
    fecha_can = str(canonica.get("fecha_publicacion") or "")[:10]
    posterior = bool(fecha_can) and fecha_dup > fecha_can
    if canonica.get("fuente") == "pscp":
        codigo_dup, codigo_can = _codigo_pscp(duplicada), _codigo_pscp(canonica)
        otro_codigo = codigo_dup is not None and codigo_can is not None and codigo_dup != codigo_can
        fase_atrasada = any(
            g.get("fuente") == "pscp"
            and g.get("estado") in ESTADOS_CERRADOS
            and _codigo_pscp(g) == codigo_dup
            for g in grupo
        )
        return abierta and posterior and otro_codigo and not fase_atrasada
    return duplicada.get("estado") == "PUB" and posterior


def _codigo_pscp(fila: Mapping[str, object]) -> str | None:
    """El ``codi_expedient`` de ``pscp:{uuid}:{codi}``; gemelo de ``db.sql_fragments.codigo_pscp_sql``."""
    partes = str(fila.get("id_externo") or "").split(":", 2)
    return partes[2] if len(partes) == 3 and partes[0] == "pscp" else None


def _familia_de_fuente(fuente: object) -> str:
    """``placsp`` para PLACSP con sus dos etiquetas (:func:`es_fuente_placsp`); si no, la fuente."""
    valor = str(fuente or "")
    return "placsp" if es_fuente_placsp(valor) else valor


def retirar_marcas_que_tapan() -> int:
    """Borra las marcas automáticas que esconden una licitación detrás de su anuncio.

    Corre al final del dedupe de cada conector (``scraper.connectors.base``) y
    mira todas las fuentes, no solo la suya: la marca suele quedarse tapando
    cuando la duplicada pasa de anuncio a licitación, y esa transición la puede
    traer otra fuente. Ver
    :func:`db.repositories.dedupe.retirar_marcas_que_tapan_una_licitacion`.
    """
    retiradas = dedupe_repo.retirar_marcas_que_tapan_una_licitacion()
    if retiradas:
        log.info("dedupe_marcas_que_tapan_retiradas", retiradas=retiradas)
    return retiradas


def retirar_marcas_reciprocas() -> int:
    """Deshace los pares de filas marcadas cada una como duplicada de la otra.

    Corre al final del dedupe de cada conector, como :func:`retirar_marcas_que_tapan`,
    y mira todas las fuentes. Ver
    :func:`db.repositories.dedupe.retirar_marcas_reciprocas`.
    """
    retiradas = dedupe_repo.retirar_marcas_reciprocas()
    if retiradas:
        log.info("dedupe_marcas_reciprocas_retiradas", retiradas=retiradas)
    return retiradas


#: (duplicada, canónica, clave de match).
_Par = tuple[FilaDedupe, FilaDedupe, str]


def _mejores_pares(pares: Sequence[_Par]) -> list[tuple[_Par, bool]]:
    """Un par por duplicada, y si la revisión lo daría por bueno.

    La marca es una por fila, y con órganos homónimos una fila tiene varias
    candidatas. Gana la que pasaría :func:`services.dedupe_revision.decidir`; entre
    esas, la que comparte más señales del contrato y, si empatan, la de mejor
    :func:`_rango_canonico`.
    """
    adjudicatarios = adjudicatarios_de(
        sorted({fila["id_externo"] for par in pares for fila in par[:2]})
    )
    mejores: dict[str, tuple[tuple[bool, int, tuple[int, str, str, str]], _Par]] = {}
    for duplicada, canonica, clave in pares:
        decision = decidir(
            duplicada,
            canonica,
            clave_match=clave,
            adj_duplicada=adjudicatarios.get(duplicada["id_externo"], ()),
            adj_canonica=adjudicatarios.get(canonica["id_externo"], ()),
        )
        orden = (
            decision.estado == "rejected",
            -len(SENALES_DEL_CONTRATO.intersection(decision.senales)),
            _rango_canonico(canonica),
        )
        mejor = mejores.get(duplicada["id_externo"])
        if mejor is None or orden < mejor[0]:
            mejores[duplicada["id_externo"]] = (orden, (duplicada, canonica, clave))
    return [(par, not orden[0]) for orden, par in mejores.values()]


def detect_duplicates(*, fuente: str) -> DedupeResult:
    """Detecta duplicados cross-fuente entre las filas nuevas de ``fuente``.

    Toda marca nace ``pending``: nombre de órgano, expediente y CPV pueden
    coincidir en dos órganos homónimos. La confirma, en el mismo cierre,
    :func:`services.dedupe_revision.resolver_cola` con lo que publican las filas.

    Pensado para engancharse en ``_post_ingestion`` del runner de conectores
    (fail-open en el llamador) o ejecutarse manualmente tras un backfill.

    **El índice de candidatas se acota por expediente**, igual que
    :func:`detect_republicaciones` lo acota por órgano. El diseño anterior
    consultaba ``FROM licitaciones WHERE fuente != %s`` sin LIMIT ni watermark y
    lo materializaba como lista de dicts en cada ingesta —~1,7 M filas de PSCP—;
    como el llamador traga la excepción, reventar por memoria no impedía que el
    run se declarara exitoso. Aquí el prefiltro no pierde nada: el matching de
    abajo exige expediente natural idéntico, así que toda fila descartada por el
    ``ANY`` habría fallado igual la comparación (ver
    ``db/repositories/dedupe.py``).
    """
    result = DedupeResult(fuente=fuente)
    cursor_source = f"dedupe_{fuente}"
    watermark = str((get_cursor(cursor_source) or {}).get("last_seen_updated") or "")

    nuevas = dedupe_repo.filas_nuevas_de_fuente(fuente, watermark)
    if not nuevas:
        return result

    # Índice expediente → filas del resto de fuentes, acotado a los expedientes
    # que esta pasada puede emparejar. El coste por fila nueva sigue siendo O(1).
    expedientes = sorted({e for row in nuevas if (e := natural_expediente(str(row["id_externo"])))})
    por_expediente: dict[str, list[FilaDedupe]] = {}
    for row in dedupe_repo.iter_filas_de_otras_fuentes_por_expediente(fuente, expedientes):
        por_expediente.setdefault(natural_expediente(str(row["id_externo"])), []).append(row)

    pares: list[_Par] = []
    max_extraccion = watermark
    for row in nuevas:
        result.evaluadas += 1
        if (row.get("fecha_extraccion") or "") > max_extraccion:
            max_extraccion = str(row["fecha_extraccion"])
        expediente = natural_expediente(row["id_externo"])
        organo_norm = normalize_organo(row.get("organo_contratacion"))
        if not expediente or not organo_norm:
            continue
        for candidata in por_expediente.get(expediente, []):
            if normalize_organo(candidata.get("organo_contratacion")) != organo_norm:
                continue
            canonica, duplicada = _pick_canonical(row, candidata)
            if _tapa_a_una_licitacion(canonica, duplicada):
                continue
            clave = match_key(row.get("organo_contratacion"), expediente, row.get("cpv")) or ""
            pares.append((duplicada, canonica, clave))

    elegidos = _mejores_pares(pares)
    dedupe_repo.retirar_rechazos_automaticos(
        [(dup["id_externo"], can["id_externo"]) for (dup, can, _), bueno in elegidos if bueno]
    )
    dedupe_repo.marcar_duplicados(
        [result.anotar(dup, can, clave, CONFIANZA_REVISION) for (dup, can, clave), _ in elegidos]
    )
    if max_extraccion and max_extraccion != watermark:
        set_cursor(cursor_source, last_seen_updated=max_extraccion)
    if result.evaluadas:
        # Solo se actualiza cuando hubo filas nuevas: una pasada vacía no debe
        # arrastrar el gauge a 0 y disparar la alerta de banda en falso.
        rate = (result.confirmados + result.pendientes) / result.evaluadas
        dedupe_match_rate.labels(fuente=fuente).set(rate)
    if result.confirmados or result.pendientes:
        log.info("dedupe_detected", **result.as_dict())
    return result


def _clave_de_fila(row: FilaDedupe) -> str | None:
    """Clave de reemisión de una fila, con su año-mes. ``None`` si no la tiene.

    ``primera_extraccion`` se pasa **explícitamente** porque el docstring de
    :func:`db.sql_fragments.periodo_canonico` lo exige a quien lea filas que
    traen la columna: desde ``v100`` el año-mes de la proyección sale de
    ``coalesce(fecha_publicacion, primera_extraccion, fecha_extraccion)``, y
    omitirlo aquí agrupaba por un año-mes que se mueve solo al cruzar de mes —el
    detector separaba en dos grupos lo que la superficie colapsa en uno, o al
    revés—. La fila la sirve ``db/repositories/dedupe.py``, que trae la columna
    en ``_COLUMNAS``; si faltara, ``.get`` devuelve ``None`` y el ``coalesce``
    cae al respaldo de siempre.
    """
    return republicacion_key(
        row.get("organo_contratacion"),
        row.get("titulo"),
        row.get("cpv"),
        periodo=periodo_canonico(
            row.get("fecha_publicacion"),
            row.get("fecha_extraccion"),
            primera_extraccion=row.get("primera_extraccion"),
        ),
    )


def detect_republicaciones(*, fuente: str, sin_cursor_desde: str = "") -> DedupeResult:
    """Detecta reemisiones del mismo contrato entre las filas nuevas de ``fuente``.

    :func:`detect_duplicates` no las ve, y no por olvido: consulta candidatas
    con ``fuente != %s`` y empareja por expediente natural. Para dos filas de
    la misma fuente con el mismo expediente natural el ``id_externo`` sería el
    mismo —es ``fuente:expediente``— y el upsert las habría fundido en una. O
    sea que ese emparejamiento, aplicado a una sola fuente, no puede encontrar
    nada por construcción.

    Lo que sí ocurre es que la fuente acuñe un id **por anuncio**: TED da un
    ``publication-number`` nuevo a cada corrigendo y a cada adjudicación, y el
    conector de PSCP cae al ``id`` de la fila cuando el registro no trae
    ``codi_expedient``. Ahí el expediente natural difiere y el título no. De
    ahí :func:`republicacion_key`.

    **Todo lo que marca va como ``pending``**, nunca ``confirmed``. Coincidir
    en órgano, CPV4, año-mes y título es fuerte para decidir qué se publica —dos
    filas así sirven la misma página— pero no lo bastante para retirar un contrato de
    la cuota de mercado o del HHI sin que lo mire un humano: dos lotes de un
    acuerdo marco pueden compartir las tres cosas. El error de marcar de menos
    aquí lo tapa la proyección pública, que no depende de este job; el de
    marcar de más ensuciaría las métricas competitivas para siempre.

    **El índice de candidatas se filtra como la superficie pública.** Solo
    entran filas *publicables* —umbral de sustancia y sin duplicado confirmado,
    ver ``db/repositories/dedupe.py``— y de **cualquier** fuente, no solo de
    ``fuente``. Las dos cosas espejan lo que hace ``fila_canonica_sql``, y no
    hacerlo tenía consecuencias distintas: sin el filtro de publicabilidad el
    job podía proponer como canónica una fila que la superficie no publica, y en
    cuanto un humano confirmara el par el contrato desaparecía entero; sin
    abrir el índice a otras fuentes, los pares PLACSP↔PSCP que el SQL sí colapsa
    no llegaban nunca a la cola.

    Volumen: sin cursor, la pasada evalúa lo extraído desde ``sin_cursor_desde``,
    y con él vacío la fuente entera. El runner de conectores pasa el inicio de
    la pasada (``scraper.connectors.base``), y es lo que evita que la primera
    tras activarlo encole de golpe la fuente entera: medido el 2026-11-07, la
    misma clave daba ~9.300 marcas ``pending`` sobre todo el corpus, frente a
    286 en la cola. Lo antiguo entra cuando su fila vuelve a leerse (la ventana
    de TED, un backfill). En régimen solo mira lo llegado desde el watermark,
    como el resto del módulo.
    El índice se acota además a los órganos de las filas nuevas: el diseño
    anterior materializaba la fuente entera —~1,7 M filas de PSCP como lista de
    dicts— en cada pasada con al menos una fila nueva.
    """
    result = DedupeResult(fuente=fuente)
    cursor_source = f"republicacion_{fuente}"
    watermark = str((get_cursor(cursor_source) or {}).get("last_seen_updated") or sin_cursor_desde)

    nuevas = dedupe_repo.filas_nuevas_de_fuente(fuente, watermark)
    if not nuevas:
        return result

    # Solo se indexa lo que puede emparejar con algo de esta pasada: las claves
    # de las filas nuevas acotan qué se guarda, y sus órganos acotan qué se pide.
    # Si no sale ninguna clave el índice queda vacío y no se marca nada, pero el
    # bucle de abajo se recorre igual: es el que mueve el watermark, y saltárselo
    # dejaría la pasada repitiendo las mismas filas para siempre.
    claves_buscadas = {clave for row in nuevas if (clave := _clave_de_fila(row))}
    organos = sorted({o for row in nuevas if (o := plegar_organo(row.get("organo_contratacion")))})

    por_clave: dict[str, list[FilaDedupe]] = {}
    for row in dedupe_repo.iter_filas_publicables_de_organos(organos):
        clave = _clave_de_fila(row)
        if clave is not None and clave in claves_buscadas:
            por_clave.setdefault(clave, []).append(row)

    marcas: list[tuple[str, str, str, float, str]] = []
    max_extraccion = watermark
    for row in nuevas:
        result.evaluadas += 1
        if (row.get("fecha_extraccion") or "") > max_extraccion:
            max_extraccion = str(row["fecha_extraccion"])
        clave = _clave_de_fila(row)
        if not clave:
            continue
        # Una consulta solo se empareja con otra consulta (ver `_es_consulta`), y
        # una licitación no se compara con anuncios previos (`_tapa_a_una_licitacion`).
        candidatas = por_clave.get(clave, [])
        grupo = [
            g
            for g in candidatas
            if _es_consulta(g) == _es_consulta(row)
            and not _tapa_a_una_licitacion(g, row)
            and not _relanza_una_cerrada(g, row, candidatas)
        ]
        # Se compara contra el grupo *menos la propia fila*, y no con
        # `len(grupo) < 2`: la fila nueva puede no ser publicable y por tanto no
        # estar en el índice, y ese es justo el caso en que hay que marcarla
        # (esconde la copia pobre y deja viva la buena).
        if not [gemela for gemela in grupo if gemela["id_externo"] != row["id_externo"]]:
            continue
        # La canónica se elige sobre el grupo entero y no par a par: con tres o
        # más reemisiones, decidir por pares dejaría a cada duplicada apuntando
        # a una canónica distinta según con quién se comparase.
        canonica = min(grupo, key=_rango_canonico)
        if canonica["id_externo"] == row["id_externo"]:
            continue
        marcas.append(result.anotar(row, canonica, clave, CONFIANZA_REVISION))

    dedupe_repo.marcar_duplicados(marcas)
    if max_extraccion and max_extraccion != watermark:
        set_cursor(cursor_source, last_seen_updated=max_extraccion)
    if result.pendientes:
        log.info("dedupe_republicaciones_detected", **result.as_dict())
    return result


# ── Referencias explícitas: TED contra la plataforma del comprador ──────────
#
# Medido el 2026-09-24 contra la API pública de TED (300 avisos ESP de CPV 48/72
# desde el 2026-08-01) y contra el feed ATOM de PLACSP (los 99 expedientes del
# 2026-09-08 publicados también en el DOUE):
#
# - El ``notice-title`` lleva el prefijo «España \u2013 {CPV} \u2013 » en el 100 % de los
#   avisos, y su tercer tramo es exactamente BT-21 (``title-proc``).
# - BT-22 (``internal-identifier-proc``) viene en el 93 % y es el
#   ``ContractFolderID`` de PLACSP: 98 de los 99 expedientes aparecen en TED
#   con ese valor.
# - Pero BT-22 **no es único**: «01/2026», «20/2026» o «34/2025» los comparten
#   decenas de órganos, y el mismo «2026-00054» salía a la vez en una autoridad
#   portuaria española y en un ayuntamiento sueco. Sin comprobar el órgano, BT-22
#   solo empareja basura.
# - El ``idEvl`` del deeplink de PLACSP (BT-15) solo viene en el 19 %, pero es
#   exacto: en los 157 pares que lo traían, coincidió siempre que el órgano
#   coincidía, y cada discrepancia de ``idEvl`` era un falso positivo de BT-22.
# - El único par verdadero con órgano distinto («ADIF - Presidencia» frente a
#   «Administrador de Infraestructuras Ferroviarias») coincidía en título.
#
# Medido el 2026-11-09 sobre las 410 convocatorias TED sin pareja: en 130 el
# BT-22 casaba con una fila de otra fuente. Órgano o título confirmaban 77; en
# las otras 53 fallaban sobre todo por el idioma (la Diputació de Barcelona en
# catalán en la agregada, «DIPUTACIÓN DE BARCELONA» en castellano en TED). El
# valor estimado (BT-27, sin IVA en las dos) coincidía al céntimo en 75 de los
# 77 confirmados y en 33 de las 53, y nunca con dos candidatas a la vez: es la
# tercera confirmación, la que no depende del idioma. Las 33 eran el mismo
# contrato (revisadas una a una) y en las 33 el expediente tenía una sola
# candidata. Por eso el valor solo confirma un expediente sin ambigüedad: con
# varias candidatas, BT-22 es el «01/2026» que comparten decenas de órganos, y
# un importe redondo repetido no basta para elegir.
#
# Medido el 2026-12-31: hay compradores que numeran distinto en cada sitio. Galicia
# publica ``PcPG/2026/829809`` y en el DOUE ``AMT-2027-0020``, que la agregada solo
# lleva en el título; los hospitales de Madrid, ``PA SUM 47/2025 (A/SUM-045308/2025)``.
# 80 convocatorias TED sin pareja tenían una única fila con su mismo valor estimado y
# fecha cercana. Revisadas una a una, 8 eran otro contrato (una, del mismo órgano): el
# valor solo no basta. Con las pruebas de ``_gemela_por_valor`` salen 57 de las 72
# buenas mientras la gemela sigue abierta, y ninguna de las 8 malas. De 5.151 contratos
# de 2026 de más de 140.000 €, solo 7 parejas comparten valor, plazo y órgano.

#: Fuente que nunca es canónica frente a otra: publica en el DOUE lo que el
#: comprador ya publicó en su plataforma, con menos detalle (sin lotes, sin
#: pliegos, sin importes por lote).
FUENTE_TED = "ted"


@dataclass(frozen=True)
class ReferenciaCruzada:
    """Lo que un aviso de TED dice del expediente en la plataforma del comprador.

    ``expediente`` es BT-22, el identificador interno del procedimiento: en
    PLACSP coincide con el ``ContractFolderID`` y en PSCP con el
    ``codi_expedient``. ``id_evl`` es el identificador del deeplink de PLACSP
    que el aviso publica como acceso a los pliegos (BT-15), ya decodificado.
    ``procedimiento`` es BT-04 en minúsculas: en lo que envía la plataforma
    catalana es el UUID de su ficha (:func:`uuid_ficha_de_url`).
    """

    expediente: str | None = None
    id_evl: str | None = None
    procedimiento: str | None = None

    @property
    def vacia(self) -> bool:
        return not self.expediente and not self.id_evl and not self.procedimiento

    @property
    def completa(self) -> bool:
        """Salió del aviso, no solo del ``idEvl`` de la URL (:func:`reemparejar_ted_por_id_evl`)."""
        return bool(self.expediente or self.procedimiento)


def uuid_ficha_de_url(url: str | None) -> str | None:
    """UUID de la ficha de ``contractaciopublica.cat`` en *url*, o ``None``.

    Lo llevan todas las filas PSCP y las agregadas que vienen de la plataforma
    catalana (``…/detall-publicacio/<uuid>/<id>``). Gemelo de
    ``db.repositories.dedupe._UUID_FICHA_SQL``.
    """
    if not url or (encontrado := re.search(UUID_FICHA_EN_URL_RE, url)) is None:
        return None
    return encontrado.group(1)


def id_evl_de_url(url: str | None) -> str | None:
    """``idEvl`` de un deeplink de PLACSP, decodificado; ``None`` si la URL no lo lleva.

    El mismo expediente llega escrito de dos maneras: PLACSP pone
    ``idEvl=CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D`` en el enlace de su feed y el
    aviso TED lo copia a veces igual y a veces con otra capitalización del
    escape. El valor es base64, así que se compara decodificado.

    ``unquote`` y no ``unquote_plus``: un ``+`` literal es parte del base64, no
    un espacio.
    """
    if not url:
        return None
    for parametro in urlparse(url).query.split("&"):
        clave, _, valor = parametro.partition("=")
        if clave.lower() == "idevl" and valor:
            return unquote(valor)
    return None


def _organo_emparejable(nombre: str | None) -> str | None:
    """Órgano plegado para comparar con TED; colapsa el «X - X» que TED repite.

    Los avisos que llegan de la plataforma de Euskadi traen el comprador dos
    veces («Bomberos Forales de Álava - Bomberos Forales de Álava»). Se colapsa
    **antes** de :func:`normalize_organo`, que convierte el guion en espacio y
    ya no dejaría ver las dos mitades.
    """
    if nombre:
        izquierda, separador, derecha = nombre.partition(" - ")
        if separador and normalize_organo(izquierda) == normalize_organo(derecha):
            nombre = izquierda
    return normalize_organo(nombre)


def _organos_emparejables(nombre: str | None) -> set[str]:
    """El órgano para comparar con TED, y también su último tramo tras « - ».

    TED antepone a veces el organismo del que depende la unidad que licita
    («Servicio Madrileño de Salud - Hospital Universitario La Paz») y la
    plataforma del comprador solo pone la unidad («Hospital Universitario La
    Paz»): el mismo contrato, que no casaba por órgano (2026-11-05). Basta con
    que los dos conjuntos compartan una clave; ya hay una referencia que une
    las dos filas.
    """
    claves = {o} if (o := _organo_emparejable(nombre)) else set()
    if nombre and " - " in nombre and (tramo := normalize_organo(nombre.rpartition(" - ")[2])):
        claves.add(tramo)
    return claves


def _valor_estimado(fila: Mapping[str, object]) -> float | None:
    """``valor_estimado`` en céntimos para comparar, o ``None`` si no hay uno positivo."""
    valor = fila.get("valor_estimado")
    if isinstance(valor, int | float) and valor > 0:
        return round(float(valor), 2)
    return None


def _coinciden(fila_ted: FilaDedupe, otra: FilaDedupe, *, vale_el_valor: bool = True) -> bool:
    """¿Comparten órgano, título o, si *vale_el_valor*, valor estimado al céntimo?

    Lo que se exige además de una referencia que sola no identifica el contrato: un número
    de expediente se repite entre órganos, y un enlace puede ser al acuerdo marco.
    """
    titulo = normalize_titulo(fila_ted.get("titulo"))
    valor = _valor_estimado(fila_ted) if vale_el_valor else None
    return bool(
        _organos_emparejables(fila_ted.get("organo_contratacion"))
        & _organos_emparejables(otra.get("organo_contratacion"))
        or (titulo and normalize_titulo(otra.get("titulo")) == titulo)
        or (valor is not None and _valor_estimado(otra) == valor)
    )


#: Artículos, preposiciones, conjunciones y formas societarias de las dos lenguas: no
#: distinguen a nadie.
_PALABRA_VACIA_RE = re.compile(
    r"a|als?|amb|con|d|de|dels?|els?|en|i|l|las?|les|los|n|o|para|per|s|sa|slu?|u|y"
)
#: Lo que cambia dentro de una palabra del castellano al catalán, ya sin tildes; las
#: terminaciones las quita :func:`_palabras_sin_lengua`.
_DE_UNA_LENGUA_A_OTRA = (
    ("ajuntament", "ayuntament"),
    ("consejo", "consell"),
    ("iento", "ent"),
    ("tz", "z"),
    ("ny", "n"),
    ("d", "t"),
)


def _palabras_sin_lengua(texto: str | None) -> frozenset[str]:
    """Las palabras de *texto* escritas igual venga en castellano o en catalán.

    Enteras salvo la terminación, y también las cortas: por el principio son iguales
    «Montgat» y «Montblanc», y sin las cortas el Ajuntament de Vic es uno cualquiera.
    """
    palabras = set()
    for palabra in re.findall(r"[a-z]+", fold_text(texto or "").replace("·", "")):
        if not _PALABRA_VACIA_RE.fullmatch(palabra):
            for castellano, catalan in _DE_UNA_LENGUA_A_OTRA:
                palabra = palabra.replace(castellano, catalan)
            palabras.add(re.sub(r"(?<=\w\w)[aeo]?n?s?$", "", palabra))
    return frozenset(palabras)


def _coinciden_traducidos(fila_ted: FilaDedupe, otra: FilaDedupe) -> bool:
    """¿El órgano o el título son el mismo en la otra lengua?

    Del órgano, todas las palabras: lo que distingue a dos universidades o a dos consejos
    comarcales es una. TED le antepone a veces el organismo del que depende
    (:func:`_organos_emparejables`), así que vale también su último tramo contra el nombre
    entero del otro. Del título, más de la mitad y al menos cuatro: uno corto es genérico
    («Servei de manteniment»).
    """
    uno, otro = (str(f.get("organo_contratacion") or "") for f in (fila_ted, otra))
    entero_uno, entero_otro, tramo_uno, tramo_otro = (
        _palabras_sin_lengua(nombre)
        for nombre in (uno, otro, uno.rpartition(" - ")[2], otro.rpartition(" - ")[2])
    )
    if (entero_otro and entero_otro in (entero_uno, tramo_uno)) or (
        entero_uno and entero_uno == tramo_otro
    ):
        return True
    a, b = _palabras_sin_lengua(fila_ted.get("titulo")), _palabras_sin_lengua(otra.get("titulo"))
    comunes = len(a & b)
    return comunes >= 4 and comunes * 2 > min(len(a), len(b))


def _en_euros(fila: Mapping[str, object]) -> float | None:
    """``valor_estimado`` sin céntimos, o ``None`` si no hay uno positivo.

    Galicia lo publica a veces con un céntimo menos que TED (911.569,19 frente a
    911.569,20 €). Gemelo del prefiltro de ``iter_candidatas_por_referencia``.
    """
    valor = fila.get("valor_estimado")
    return (float(round(valor)) or None) if isinstance(valor, int | float) and valor > 0 else None


#: Candidatas por la referencia con la que casan (``idEvl``, BT-04 o expediente).
_IndiceCandidatas = dict[str, list[FilaDedupe]]


def _expedientes_de_candidata(candidata: Mapping[str, object]) -> set[str]:
    """Con qué expediente puede citar un aviso TED a una candidata: el suyo.

    En las agregadas, también sin el ``NNNN_`` de entidad que la plataforma
    antepone y el DOUE no publica
    (:func:`shared.identidad_placsp.expediente_sin_codigo_entidad`). Gemelo del
    prefiltro de ``db.repositories.dedupe.iter_candidatas_por_referencia``.
    """
    natural = natural_expediente(str(candidata["id_externo"]))
    if candidata.get("fuente") != FUENTE_AGREGADAS:
        return {natural}
    return {natural, expediente_sin_codigo_entidad(natural)}


def _indexar_candidatas(
    fuente: str,
    referencias: Collection[ReferenciaCruzada],
    filas: Collection[FilaDedupe] = (),
) -> tuple[_IndiceCandidatas, _IndiceCandidatas, _IndiceCandidatas, dict[float, list[FilaDedupe]]]:
    """Candidatas ajenas a ``fuente`` por ``idEvl``, por ficha catalana, por expediente y por valor.

    Por valor estimado solo se piden las de ``filas``, los avisos que se van a emparejar.
    """
    por_id_evl: _IndiceCandidatas = {}
    por_procedimiento: _IndiceCandidatas = {}
    por_expediente: _IndiceCandidatas = {}
    por_valor: dict[float, list[FilaDedupe]] = {}
    for candidata in dedupe_repo.iter_candidatas_por_referencia(
        fuente,
        sorted({expediente_comparable(r.expediente) for r in referencias if r.expediente}),
        sorted({r.id_evl for r in referencias if r.id_evl}),
        sorted({r.procedimiento for r in referencias if r.procedimiento}),
        sorted({euros for fila in filas if (euros := _en_euros(fila)) is not None}),
    ):
        if candidata.get("fuente") == fuente:
            continue
        if (evl := id_evl_de_url(candidata.get("url"))) is not None:
            por_id_evl.setdefault(evl, []).append(candidata)
        if (ficha := uuid_ficha_de_url(candidata.get("url"))) is not None:
            por_procedimiento.setdefault(ficha, []).append(candidata)
        for clave in {expediente_comparable(e) for e in _expedientes_de_candidata(candidata)}:
            por_expediente.setdefault(clave, []).append(candidata)
        if (euros := _en_euros(candidata)) is not None:
            por_valor.setdefault(euros, []).append(candidata)
    return por_id_evl, por_procedimiento, por_expediente, por_valor


def _orden_de_candidata(fila: FilaDedupe) -> tuple[bool, tuple[int, str, str, str]]:
    """Qué fila representa al contrato cuando TED tiene varias gemelas: PLACSP primero.

    Detrás, el mismo criterio total de :func:`_rango_canonico`, para que el
    resultado no dependa del orden en que la consulta devolvió las filas.
    """
    return (not es_fuente_placsp(fila.get("fuente")), _rango_canonico(fila))


def _cita(texto: str | None, referencia: str | None) -> bool:
    """¿Lleva *texto* dentro el número *referencia*, lo teclee como lo teclee?

    Dos números sueltos no identifican nada («01/2026» lo comparten decenas de
    órganos): hace falta una letra o un tercer tramo. Solo palabras («ACUERDO MARCO»)
    tampoco es un número.
    """
    entero, buscado = tramos_expediente(texto or ""), tramos_expediente(referencia or "")
    n = len(buscado)
    if n < 2 or (n == 2 and all(tramo.isdigit() for tramo in buscado)):
        return False
    if not any(map(str.isdigit, "".join(buscado))):
        return False
    return any(entero[i : i + n] == buscado for i in range(len(entero) - n + 1))


#: Días entre el aviso TED y su gemela: lejos de ahí, el mismo título con el mismo
#: valor es la renovación anual del contrato, no el mismo.
_DIAS_DE_LA_GEMELA = range(-45, 31)


def _gemela_por_valor(
    fila_ted: FilaDedupe, referencia: ReferenciaCruzada, candidatas: Sequence[FilaDedupe]
) -> FilaDedupe | None:
    """La candidata con el valor de ``fila_ted`` que es su mismo contrato, si hay una sola.

    El valor lo comparten contratos que no tienen nada que ver, así que hace falta otra
    prueba: que el número de uno aparezca dentro del número o del título del otro
    (:func:`_cita`), el mismo título (salvo que difieran el órgano y el plazo) o, si el
    aviso no trae número (Navarra), el mismo órgano con el mismo plazo. Con número no:
    un órgano saca a la vez dos contratos del mismo importe, y es lo que los distingue.

    Un aviso abierto solo va detrás de una fila cerrada si comparten plazo: si no, la
    cerrada es la que se anuló o quedó desierta, y el aviso su relanzamiento.

    No se rescata aquí lo que ya se descartó con mejores pruebas: la candidata con ese
    mismo BT-22 (otro órgano y otro título) ni la de PLACSP con otro ``idEvl``. La
    primera sí cuenta como duda si hay otra.
    """
    publicado = a_fecha(fila_ted.get("fecha_publicacion"))
    plazo = a_fecha(fila_ted.get("fecha_limite"))
    titulo = normalize_titulo(fila_ted.get("titulo"))
    organo = _organo_emparejable(fila_ted.get("organo_contratacion"))
    bt22 = referencia.expediente
    abierto = fila_ted.get("estado") not in ESTADOS_CERRADOS

    def es_gemela(candidata: FilaDedupe) -> bool:
        fecha = a_fecha(candidata.get("fecha_publicacion"))
        if not publicado or not fecha or (fecha - publicado).days not in _DIAS_DE_LA_GEMELA:
            return False
        if referencia.id_evl and id_evl_de_url(candidata.get("url")):
            return False
        su_plazo = a_fecha(candidata.get("fecha_limite"))
        mismo_plazo = plazo is not None and su_plazo == plazo
        if abierto and candidata.get("estado") in ESTADOS_CERRADOS and not mismo_plazo:
            return False
        if _cita(candidata.get("titulo"), bt22) or any(
            _cita(e, bt22) or _cita(bt22, e) or _cita(fila_ted.get("titulo"), e)
            for e in _expedientes_de_candidata(candidata)
        ):
            return True
        mismo_organo = (
            organo is not None
            and _organo_emparejable(candidata.get("organo_contratacion")) == organo
        )
        if titulo is not None and normalize_titulo(candidata.get("titulo")) == titulo:
            return mismo_organo or mismo_plazo or plazo is None or su_plazo is None
        # Con ``idEvl`` la gemela es una fila de PLACSP que aún no ha llegado.
        return mismo_organo and mismo_plazo and not bt22 and not referencia.id_evl

    gemelas = [c for c in candidatas if es_gemela(c)]
    if len(gemelas) != 1 or (
        bt22
        and expediente_comparable(bt22)
        in map(expediente_comparable, _expedientes_de_candidata(gemelas[0]))
    ):
        return None
    return gemelas[0]


def _elegir_canonica_por_referencia(
    fila_ted: FilaDedupe,
    referencia: ReferenciaCruzada,
    *,
    por_id_evl: _IndiceCandidatas,
    por_procedimiento: _IndiceCandidatas,
    por_expediente: _IndiceCandidatas,
    por_valor: Mapping[float, list[FilaDedupe]],
) -> tuple[FilaDedupe, str] | None:
    """(canónica, clave de match) para una fila TED, o ``None`` si no tiene gemela.

    Cuatro caminos, en orden de fuerza:

    1. **``idEvl``**: identifica un expediente de PLACSP sin ambigüedad. Basta.
    2. **BT-04 = UUID de la ficha catalana** (:func:`uuid_ficha_de_url`): un
       UUID v4 tampoco se repite. Basta.
    3. **BT-22 + órgano, título o valor estimado**: BT-22 solo no vale (ver el
       bloque de arriba), pero dentro de un mismo órgano el número de
       expediente no se repite, y dos contratos con el mismo expediente y el
       mismo título son el mismo. El valor estimado al céntimo confirma cuando
       órgano y título están en otro idioma, y solo si el expediente tiene una
       única candidata: con varias, no distingue cuál.
       El expediente se compara sin espacios ni mayúsculas
       (``expediente_comparable``) y el órgano también por su último tramo
       tras « - » (:func:`_organos_emparejables`).
    4. **Valor estimado + otra prueba** (:func:`_gemela_por_valor`), para el comprador
       que numera distinto en cada sitio. No es definitiva: si después llega una de
       las tres anteriores, la sustituye.

    Las candidatas nunca son de TED: las trae así la consulta, y se vuelve a
    filtrar aquí porque la regla es de dominio, no de SQL.
    """

    def ajenas(candidatas: list[FilaDedupe]) -> list[FilaDedupe]:
        return [
            c
            for c in candidatas
            if c.get("fuente") != FUENTE_TED and c["id_externo"] != fila_ted["id_externo"]
        ]

    if referencia.id_evl:
        por_evl = ajenas(por_id_evl.get(referencia.id_evl, []))
        if por_evl:
            return min(por_evl, key=_orden_de_candidata), f"idEvl:{referencia.id_evl}"
    if referencia.procedimiento:
        por_ficha = ajenas(por_procedimiento.get(referencia.procedimiento, []))
        if por_ficha:
            return (
                min(por_ficha, key=_orden_de_candidata),
                f"procedimiento:{referencia.procedimiento}",
            )
    if referencia.expediente:
        candidatas = ajenas(por_expediente.get(expediente_comparable(referencia.expediente), []))
        unica = len(candidatas) == 1
        mismo_contrato = [c for c in candidatas if _coinciden(fila_ted, c, vale_el_valor=unica)]
        if mismo_contrato:
            return (
                min(mismo_contrato, key=_orden_de_candidata),
                f"expediente:{referencia.expediente}",
            )
    # Sin el número del aviso se elegiría entre dos lo que con él es una duda.
    if (
        referencia.completa
        and (euros := _en_euros(fila_ted)) is not None
        and (gemela := _gemela_por_valor(fila_ted, referencia, ajenas(por_valor.get(euros, []))))
    ):
        return gemela, f"{dedupe_repo.CLAVE_POR_VALOR}{euros:.0f}"
    return None


def detect_duplicados_por_referencia(
    *, fuente: str, referencias: Mapping[str, ReferenciaCruzada]
) -> DedupeResult:
    """Marca como duplicada cada fila de ``fuente`` cuyo expediente ya tiene otra fuente.

    ``referencias`` son las que el conector leyó en esta pasada, por
    ``id_externo``: BT-22 y el ``idEvl`` no son columnas de ``licitaciones``,
    así que solo existen mientras el aviso está en memoria. Por eso el conector
    de TED re-lee sus últimos 14 días en cada ejecución (``_OVERLAP_DAYS``) y
    empareja lo re-leído: si el expediente de PLACSP llega después que el aviso
    TED, el emparejamiento ocurre en cualquiera de las pasadas de esa ventana.
    Pasada la ventana, un backfill (``python -m scraper.connectors.ted --desde
    YYYYMMDD``) re-lee y vuelve a emparejar.

    **Marca ``confirmed``**, y no ``pending`` como las reemisiones: ``idEvl`` es
    un identificador exacto, y BT-22 dentro del mismo órgano (o con el mismo
    título, o con el mismo valor estimado si es su única candidata) también lo es,
    igual que el valor con el número de uno dentro del otro. Eso retira la fila
    TED de las métricas competitivas, que es justo lo que hace falta: el aviso de
    adjudicación de TED trae su propia ``Adjudicacion`` y, sin la marca, la cuota
    de mercado contaba dos veces el contrato.

    **La canónica tiene que seguir visible.** Solo son candidatas las filas
    publicables (mismo predicado que la superficie pública) y que no estén ya
    marcadas como duplicadas de nada. Si no, esconder la fila TED podía hacer
    desaparecer el contrato entero —o, con una marca previa en sentido
    contrario, crear un ciclo en el que las dos filas se esconden mutuamente—.

    Una marca ``pending`` previa sin resolver se **promueve**: la evidencia de
    aquí es más fuerte que la clave de reemisión. Una por valor estimado cede ante
    cualquiera de las otras tres referencias, y se retira si el aviso, aún en plazo y
    con sus referencias completas, ya no tiene pareja. Lo que un humano ya resolvió
    no se toca (ver :func:`db.repositories.dedupe.marcar_duplicados_por_referencia`).
    """
    result = DedupeResult(fuente=fuente)
    utiles = {id_externo: ref for id_externo, ref in referencias.items() if not ref.vacia}
    if not utiles:
        return result

    filas = dedupe_repo.filas_por_id(sorted(utiles))
    por_id_evl, por_procedimiento, por_expediente, por_valor = _indexar_candidatas(
        fuente, utiles.values(), filas
    )
    # Un idEvl sin fila visible puede ser el de un expediente anulado y republicado, o el
    # de otro perfil del mismo contrato: su pareja es la canónica. Nunca desplaza a una
    # fila que lo lleve ella misma.
    sueltos = sorted({ref.id_evl for ref in utiles.values() if ref.id_evl} - por_id_evl.keys())
    for evl, canonica in dedupe_repo.canonicas_de_id_evl_escondidos(fuente, sueltos).items():
        por_id_evl[evl] = [canonica]

    marcas: list[tuple[str, str, str, float, str]] = []
    sin_pareja: list[str] = []
    for fila in filas:
        result.evaluadas += 1
        referencia = utiles[str(fila["id_externo"])]
        elegida = _elegir_canonica_por_referencia(
            fila,
            referencia,
            por_id_evl=por_id_evl,
            por_procedimiento=por_procedimiento,
            por_expediente=por_expediente,
            por_valor=por_valor,
        )
        if elegida is None:
            # Vencido el plazo, que la gemela esté cerrada ya no dice que sea otra.
            plazo = fecha_de_plazo(fila.get("fecha_limite"))
            if referencia.completa and (plazo is None or plazo >= hoy_peninsular()):
                sin_pareja.append(str(fila["id_externo"]))
            continue
        canonica, clave = elegida
        if _tapa_a_una_licitacion(canonica, fila):
            continue
        marcas.append(result.anotar(fila, canonica, clave))

    dedupe_repo.marcar_duplicados_por_referencia(marcas)
    if retiradas := dedupe_repo.retirar_marcas_por_valor(sin_pareja):
        log.info("dedupe_por_valor_retiradas", n=retiradas)
    if result.confirmados:
        log.info("dedupe_referencias_detected", **result.as_dict())
    return result


def detect_duplicados_euskadi() -> DedupeResult:
    """Marca cada fila de ``euskadi_rss`` cuyo anuncio ya trajeron las agregadas.

    La plataforma vasca publica en su RSS y PLACSP lo reenvía en la sindicación
    de agregadas, con la misma carpeta del portal en la URL. Ninguno de los
    otros detectores lo ve: el RSS no da órgano, expediente ni CPV, así que ni
    el expediente natural (``exp…`` frente al del órgano) ni la clave de
    reemisión casan.

    **La canónica es siempre la agregada**, como TED frente a PLACSP: trae
    órgano, importe, CPV y expediente, y el RSS solo título y fecha. Y marca
    ``confirmed``: la carpeta identifica el anuncio sin ambigüedad.

    **No depende del orden de llegada.** La agregada suele llegar después (el
    2026-12-01 la mediana de su retraso eran 2 días), así que corre tras la
    pasada de cualquiera de las dos fuentes y lee todas las filas
    del RSS que siguen sin marca, no solo las de la pasada.
    """
    result = DedupeResult(fuente=FUENTE_EUSKADI)
    marcas: list[tuple[str, str, str, float, str]] = []
    for par in dedupe_repo.gemelas_euskadi_en_agregadas():
        result.evaluadas += 1
        # `par` trae estado y fuente de la canónica; la fila del RSS no tiene estado.
        if _tapa_a_una_licitacion(par, {"fuente": FUENTE_EUSKADI}):
            continue
        carpeta = par["duplicada"].removeprefix(f"{FUENTE_EUSKADI}:")
        marcas.append(
            result.anotar(
                {"id_externo": par["duplicada"], "fuente": FUENTE_EUSKADI},
                {"id_externo": par["canonica"], "fuente": FUENTE_AGREGADAS},
                f"carpeta_euskadi:{carpeta}",
            )
        )
    dedupe_repo.marcar_duplicados_por_referencia(marcas)
    if result.confirmados:
        log.info("dedupe_euskadi_detected", **result.as_dict())
    return result


def _es_de_la_central(fila: FilaAdjudicada) -> bool:
    clave = descomponer_clave_placsp(fila["id_externo"])
    return clave is not None and clave.organo == ORGANO_CENTRAL_DE_CONTRATACION


def _mismo_contrato(filas: Sequence[FilaAdjudicada]) -> list[list[FilaAdjudicada]]:
    """Los grupos de ``filas``, adjudicadas todas igual, que son un solo contrato.

    Que ganador, importe, fecha y base coincidan no basta: tres casinos del mismo grupo
    adjudican a la vez tres contratos idénticos. Hace falta además una razón para que el
    contrato salga en dos perfiles: que el expediente sea el mismo, o que uno de los
    dos perfiles sea el de la central de contratación. Las ya decididas no entran en
    ningún grupo, pero la de la central sigue contando como la compra de ese contrato.
    """
    por_expediente: dict[str, list[FilaAdjudicada]] = {}
    de_la_central = [f for f in filas if _es_de_la_central(f)]
    for fila in filas:
        if not _es_de_la_central(fila) and not fila["decidida"]:
            por_expediente.setdefault(expediente_natural(fila["id_externo"]), []).append(fila)
    contratos = list(por_expediente.values())
    # Con dos compras iguales del mismo día no se sabe cuál es cuál.
    if len(de_la_central) == 1 and not de_la_central[0]["decidida"] and len(contratos) == 1:
        contratos[0] += de_la_central
    return [c for c in contratos if len(c) > 1]


def detect_contratos_en_varios_perfiles() -> DedupeResult:
    """Marca el contrato que PLACSP publica en el perfil de varios órganos.

    La renovación de licencias de Defensa de 2026 (73,6 M€) está tres veces: en el perfil
    del órgano que la tramitó, en el de la subdirección que lo sustituyó y en el de la
    central de contratación. Cada uno tiene su identificador de órgano, así que para los
    demás detectores son expedientes distintos.

    La canónica es la del organismo que compra, no la de la central; entre varias,
    :func:`_rango_canonico`. Marca ``confirmed``: la cola de revisión rechaza por
    sistema dos filas de PLACSP con órgano distinto. Medido el 2027-01-02: 299 contratos,
    305 filas de más y 297 M€; de unas 130 parejas leídas, ninguna era de dos contratos.
    """
    result = DedupeResult(fuente="placsp")
    marcas: list[tuple[str, str, str, float, str]] = []
    iguales = dedupe_repo.adjudicadas_igual_en_varios_perfiles()
    for _, filas in groupby(iguales, key=lambda f: f["adjudicacion"]):
        for contrato in _mismo_contrato(list(filas)):
            result.evaluadas += len(contrato)
            canonica = min(
                (f for f in contrato if f["visible"]),
                key=lambda f: (_es_de_la_central(f), _rango_canonico(f)),
                default=None,
            )
            if canonica is None:
                continue
            marcas += [
                result.anotar(
                    f, canonica, f"{dedupe_repo.CLAVE_MISMA_ADJUDICACION}{canonica['id_externo']}"
                )
                for f in contrato
                if f is not canonica and not _tapa_a_una_licitacion(canonica, f)
            ]
    dedupe_repo.marcar_duplicados_por_referencia(marcas)
    if result.confirmados:
        log.info("dedupe_varios_perfiles_detected", **result.as_dict())
    return result


def expedientes_por_referencia(
    avisos: Mapping[str, tuple[str | None, ReferenciaCruzada]],
) -> dict[str, str]:
    """Para cada aviso de TED, el expediente de otra fuente que es su mismo contrato.

    ``avisos`` va de una clave cualquiera a ``(órgano del aviso, referencia)``.
    Más estricto que :func:`_elegir_canonica_por_referencia`, porque aquí no se
    esconde una fila: se cuelga un dato de un expediente. Valen el ``idEvl``
    (identifica el expediente de PLACSP sin ambigüedad), BT-04 cuando es el
    UUID de la ficha de la plataforma catalana (tampoco se repite) y BT-22
    **dentro del mismo órgano**; ni el título ni el valor estimado bastan, y BT-22 sin
    órgano solo es un techo (2026-11-10: 611 BT-22 distintos de avisos de
    modificación casaban con 327 filas, sin saber cuántas eran el contrato).
    Lo usa el enlazado de las modificaciones de TED
    (``services.modificaciones.enlazar_pendientes``). Sin candidata, el aviso
    no sale en el resultado.
    """
    utiles = {k: v for k, v in avisos.items() if not v[1].vacia}
    if not utiles:
        return {}
    por_id_evl, por_procedimiento, por_expediente, _ = _indexar_candidatas(
        FUENTE_TED, [ref for _, ref in utiles.values()]
    )

    out: dict[str, str] = {}
    for aviso, (organo, ref) in utiles.items():
        candidatas = por_id_evl.get(ref.id_evl, []) if ref.id_evl else []
        if not candidatas and ref.procedimiento:
            candidatas = por_procedimiento.get(ref.procedimiento, [])
        if not candidatas and ref.expediente:
            organos = _organos_emparejables(organo)
            candidatas = [
                c
                for c in por_expediente.get(expediente_comparable(ref.expediente), [])
                if organos & _organos_emparejables(c.get("organo_contratacion"))
            ]
        if candidatas:
            out[aviso] = str(min(candidatas, key=_orden_de_candidata)["id_externo"])
    return out


def reemparejar_ted_por_id_evl() -> DedupeResult:
    """Pasa por la detección por referencia las filas TED antiguas que siguen sin pareja.

    :func:`detect_duplicados_por_referencia` solo ve los avisos de la pasada
    (los 14 días de solapamiento de TED), y entró el 2026-09-25: lo publicado
    antes no se evaluó nunca. Medido el 2026-10-02, 332 avisos TED con el
    ``idEvl`` de un expediente de PLACSP que **sí** estaba en BD seguían sin
    pareja, todos publicados en TED hasta el 2026-09-09, y su ficha se quedaba
    sin los pliegos de la canónica.

    El ``idEvl`` vive en ``licitaciones.url`` (es el enlace que el aviso publica
    como acceso a los pliegos), así que se puede releer de la BD; BT-22 no se
    guarda, y para esos avisos el remedio sigue siendo el backfill con
    ``python -m scraper.connectors.ted --desde YYYYMMDD``. Corre tras cada
    pasada de TED y es idempotente: lo ya emparejado sale de la consulta.
    """
    referencias = {
        str(fila["id_externo"]): ReferenciaCruzada(id_evl=evl)
        for fila in dedupe_repo.ted_sin_pareja_con_id_evl()
        if (evl := id_evl_de_url(fila.get("url"))) is not None
    }
    return detect_duplicados_por_referencia(fuente=FUENTE_TED, referencias=referencias)


def _orden_de_publicacion_ted(fila: FilaDedupe) -> tuple[str, int]:
    """Fecha y, dentro del mismo día, número de anuncio: TED los asigna crecientes."""
    numero = str(fila["id_externo"]).removeprefix(f"{FUENTE_TED}:").partition("-")[0]
    return (str(fila.get("fecha_publicacion") or ""), int(numero) if numero.isdigit() else 0)


_CLAVE_RECTIFICACION = "rectificacion_ted:"
#: Claves que no prueban el expediente de las demás versiones: la del valor, por débil, y
#: la de rectificación, que lo copió de otra versión y puede haberlo perdido ya.
_NO_PRUEBAN = (dedupe_repo.CLAVE_POR_VALOR, _CLAVE_RECTIFICACION)


def emparejar_rectificaciones_ted(grupos: Mapping[str, Sequence[str]]) -> DedupeResult:
    """Deja visible solo la última versión de cada convocatoria TED.

    ``grupos`` va del identificador de procedimiento (BT-04) a los ``id_externo`` de sus
    convocatorias. TED publica cada rectificación como un anuncio entero con otro
    número, y la vigente es la última: trae el plazo y el importe corregidos. Por
    título solo se emparejaban las del mismo mes, y detrás de la más antigua. El
    2026-12-30 eran 245 procedimientos desde junio; uno de 10.000 M€ contaba tres veces.

    Solo ``PUB``: el aviso de adjudicación comparte BT-04, pero trae las suyas. Si
    alguna versión ya está detrás del expediente de otra fuente, van todas ahí. Es
    ``confirmed`` porque BT-04 es un identificador. Una pareja por valor estimado solo
    cuenta si es la de la última: heredada, quedaría como definitiva sin serlo.

    Un grupo se queda como está si una persona ya decidió, en un sentido u otro, sobre
    dos de sus versiones, o si la última no se publica y otra sí: detrás de ella el
    contrato desaparecería entero.
    """
    result = DedupeResult(fuente=FUENTE_TED)
    filas = {
        str(f["id_externo"]): f
        for f in dedupe_repo.filas_por_id(sorted({i for ids in grupos.values() for i in ids}))
        if f.get("fuente") == FUENTE_TED and f.get("estado") == "PUB"
    }
    previas = dedupe_repo.marcas_de(sorted(filas))
    publicables = dedupe_repo.publicables_sin_mirar_marcas(sorted(filas))
    marcas: list[tuple[str, str, str, float, str]] = []
    vigentes: list[str] = []
    for procedimiento, ids in grupos.items():
        versiones = sorted(
            (filas[i] for i in set(ids) if i in filas), key=_orden_de_publicacion_ted, reverse=True
        )
        if len(versiones) < 2:
            continue
        orden = [str(f["id_externo"]) for f in versiones]
        result.evaluadas += len(orden)
        suyas = [previas[i] for i in orden if i in previas]
        if any(m["humana"] and m["canonical_id"] in orden for m in suyas):
            continue
        ajenas = {
            i: m
            for i in orden
            if (m := previas.get(i)) is not None
            and m["status"] == "confirmed"
            and not m["canonical_id"].startswith(f"{FUENTE_TED}:")
        }
        elegida = next(
            (m for m in ajenas.values() if m["humana"] or not m["clave"].startswith(_NO_PRUEBAN)),
            ajenas.get(orden[0]),
        )
        canonica = elegida["canonical_id"] if elegida else orden[0]
        if canonica == orden[0] and canonica not in publicables and publicables & set(orden):
            continue
        previa = previas.get(canonica)
        if previa is not None and previa["canonical_id"] in orden:
            vigentes.append(canonica)
        for id_externo in orden:
            hecha = previas.get(id_externo)
            if id_externo == canonica or (
                hecha is not None
                and (
                    hecha["humana"]
                    or (hecha["canonical_id"], hecha["status"]) == (canonica, "confirmed")
                )
            ):
                continue
            marcas.append(
                (
                    id_externo,
                    canonica,
                    f"{_CLAVE_RECTIFICACION}{procedimiento}",
                    CONFIANZA_EXACTA,
                    "confirmed",
                )
            )
            dedupe_marked_total.labels(source_pair="ted|ted", status="confirmed").inc()
            result.confirmados += 1
    if marcas or vigentes:
        dedupe_repo.marcar_rectificaciones(marcas, vigentes)
        log.info("dedupe_rectificaciones_ted", **result.as_dict())
    return result


@dataclass(frozen=True)
class RepublicacionesTed:
    """Qué pasó con los anuncios TED que cita una ficha de la plataforma del comprador."""

    #: Marcados ``confirmed`` como republicación de la canónica.
    marcadas: list[str] = field(default_factory=list)
    #: Existen y siguen sin pareja porque la canónica no se publica: son la
    #: única cara visible del contrato, así que los pliegos van a ellos.
    sin_canonica_visible: list[str] = field(default_factory=list)


def marcar_republicaciones_ted(canonica_id: str, numeros_ted: Sequence[str]) -> RepublicacionesTed:
    """Marca los anuncios TED que la plataforma del comprador cita como suyos.

    La ficha de una publicación de la PSCP declara su anuncio TED
    (``publicacionsOficials``). Es una referencia en el sentido contrario al
    habitual —la canónica señala a la republicación—, y la única para esos
    avisos: su BT-15 apunta al perfil del comprador, no al expediente, y el
    BT-22 falta en muchos (12 de los 20 medidos el 2026-10-02).

    Mismas garantías que :func:`detect_duplicados_por_referencia`: ``confirmed``
    solo si el aviso y la canónica comparten órgano, título o valor estimado
    (:func:`_coinciden`), también traducidos —la ficha suele ir en catalán y el
    aviso en castellano (:func:`_coinciden_traducidos`)—, si la canónica sigue
    visible (``es_canonica_visible``) y sin tocar lo que alguien ya resolvió. El
    que no comparte nada ni se marca ni se devuelve: si es el suyo, lo empareja
    la referencia del propio aviso.

    Si la canónica no se publica —PSCP guarda sin etiqueta de tecnología lo que
    entra solo por CPV, y TED lo publica igual—, esconder el aviso TED borraría
    el contrato: no se marca, y se devuelve en ``sin_canonica_visible`` para que
    quien llama le dé los pliegos directamente. Los que ya tienen pareja
    confirmada con otra fila no se devuelven: su ficha ya lee otros pliegos.
    """
    ids = sorted({f"{FUENTE_TED}:{numero}" for numero in numeros_ted})
    filas = {f["id_externo"]: f for f in dedupe_repo.filas_por_id([canonica_id, *ids])}
    canonica = filas.get(canonica_id)
    if canonica is None:
        return RepublicacionesTed()
    citados = [i for i in ids if i in filas and filas[i].get("fuente") == FUENTE_TED]
    existentes = [
        i
        for i in citados
        if _coinciden(filas[i], canonica) or _coinciden_traducidos(filas[i], canonica)
    ]
    if len(existentes) < len(citados):
        log.info(
            "dedupe_publicacion_oficial_sin_coincidencia",
            canonica=canonica_id,
            avisos=sorted(set(citados) - set(existentes)),
        )
    if not existentes:
        return RepublicacionesTed()
    if not dedupe_repo.es_canonica_visible(canonica_id):
        return RepublicacionesTed(
            sin_canonica_visible=[
                id_ted
                for id_ted in existentes
                if dedupe_repo.canonical_for(id_ted, solo_confirmadas=True) is None
            ]
        )
    marcas = [
        (id_ted, canonica_id, f"publicacion_oficial:{id_ted}", CONFIANZA_EXACTA, "confirmed")
        for id_ted in existentes
    ]
    dedupe_repo.marcar_duplicados_por_referencia(marcas)
    # La fuente se lee de la fila, no del prefijo del id: la clave nueva de
    # PLACSP lleva prefijo y la vieja no, y `bulk_YYYYMM` es el mismo carril.
    source_pair = "|".join(sorted((FUENTE_TED, _familia_de_fuente(canonica.get("fuente")))))
    dedupe_marked_total.labels(source_pair=source_pair, status="confirmed").inc(len(marcas))
    log.info("dedupe_publicacion_oficial", canonica=canonica_id, marcadas=existentes)
    return RepublicacionesTed(marcadas=existentes)


def expediente_del_pliego(licitacion_id: str) -> str:
    """El expediente cuyos pliegos son los de *licitacion_id*.

    Una republicación **confirmada** no tiene pliegos propios: TED reenvía al
    DOUE un contrato que el comprador publicó en PLACSP, y los adjuntos solo se
    parsean del CODICE de la plataforma del comprador. Medido el 2026-09-30:
    2.593 filas TED y ninguna con un solo documento. Una oportunidad abierta
    sobre el anuncio TED se quedaba así sin ficha, sin páginas que citar y sin
    guion, con los pliegos de la canónica ya descargados y extraídos.

    Solo ``confirmed`` (``idEvl``/BT-22, o expediente + órgano + CPV): un par
    ``pending`` puede ser otro contrato, y enseñar como suyos los requisitos de
    otro pliego es peor que no enseñar ninguno. Resuelve un solo salto: la
    detección por referencia ya descarta como canónica una fila marcada.
    """
    return dedupe_repo.canonical_for(licitacion_id, solo_confirmadas=True) or licitacion_id


def expedientes_del_pliego(licitacion_ids: Sequence[str]) -> dict[str, str]:
    """:func:`expediente_del_pliego` de varios ids en una lectura."""
    canonicas = dedupe_repo.canonicas_de(licitacion_ids, solo_confirmadas=True)
    return {lic: canonicas.get(lic, lic) for lic in licitacion_ids}
