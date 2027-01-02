"""Persistencia de fichas estructuradas de pliego."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.documentos import (
    POR_TURNOS_SQL,
    CasanRegla,
    _sin_publicar_sql,
    parametros_de_turnos,
    registrar_demanda,
)
from db.repositories.publico import _EN_PLAZO_SQL
from db.sql_fragments import (
    exclude_duplicados_presentacion_sql,
    iso_guard,
    tecnologia_tokens_sql,
)
from shared.estados import abierta_sql

#: Una ficha que se enseña: entera, o con algo por confirmar (ADR-046).
FICHA_VISIBLE_SQL = "IN ('extracted', 'needs_review')"

#: Fallos de una ficha que dependen de los **documentos** y no del extractor:
#: repetir la extracción con los mismos documentos da el mismo fallo, así que
#: solo vuelven a ser elegibles cuando un documento del expediente cambia
#: después del fallo. Son subcadenas de los mensajes que escribe
#: ``services/rag/fact_sheet.py`` (``_missing_pages_detail`` y ``_SIN_TEXTO``);
#: ``tests/test_unit_ficha_reintentos.py`` comprueba que siguen ahí.
FALLOS_DE_DOCUMENTOS: tuple[str, ...] = (
    "no referencia ningún pliego descargable",
    "ha publicado el pliego",
    "PLACSP no está respondiendo",
    "siguen en cola de procesado",
    "en un formato que todavía no",
    "sin capa de texto",
    "No se pudo extraer texto de los pliegos",
    "No hay texto por página",
)

#: Fallos del **proveedor** del modelo (credencial, modelo retirado, saturación,
#: tope de reloj): no dicen nada de la ficha, así que se reintentan aunque la
#: versión del extractor no haya cambiado, como mucho una vez cada
#: ``reintento_dias``. Subcadenas de ``llm/providers/__init__.py``,
#: ``llm/client.py`` y ``services/rag/fact_sheet.py``.
FALLOS_DEL_PROVEEDOR: tuple[str, ...] = (
    "El proveedor rechazó la API key",
    "El proveedor no sirve el modelo",
    "no disponible. Modelos soportados",
    "devolvió una respuesta vacía",
    "superó el tope de",
    "no hay segundo lector",
    "el segundo lector no contestó",
)


def _del_proveedor(error_detail: str | None) -> bool:
    return any(s in (error_detail or "") for s in FALLOS_DEL_PROVEEDOR)


def _patrones_like(subcadenas: Sequence[str]) -> list[str]:
    """``%subcadena%`` para ``LIKE ANY``; ninguna lleva ``%`` ni ``_`` propios."""
    return [f"%{s}%" for s in subcadenas]


class PliegoEnPlazo(TypedDict):
    """Un expediente que admite ofertas hoy y hasta dónde llegó su pliego."""

    id_externo: str
    titulo: str | None
    fecha_limite: str | None
    con_documentos: bool
    con_texto: bool
    #: Los ``documentos.status`` que hay, con ``sin_publicar`` para lo que PLACSP aún no sirve.
    estados_documentos: list[str]
    ficha_visible: bool
    ficha_fallida: bool
    error_detail: str | None
    intentos: int


class FichasDelDia(TypedDict):
    """Las fichas cuyo último estado se escribió ese día, por modelo."""

    dia: str
    modelo: str | None
    hechas: int
    fallidas: int


class EstadoFicha(TypedDict):
    """La fila de la ficha sin sus datos: qué pasó, con qué modelo y cuándo."""

    status: str
    model: str | None
    error_detail: str | None
    intentos: int
    updated_at: str


class TenderFactSheetsRepository:
    """Repositorio fino para ``tender_fact_sheets``."""

    def pliegos_en_plazo(self) -> list[PliegoEnPlazo]:
        """Lo que admite ofertas hoy, sin duplicados, por fecha de cierre.

        Una fila por expediente y no los recuentos: son unos cientos, y así el
        embudo, los motivos y la lista de los que faltan salen de la misma lectura.
        """
        with connect_read() as c:
            return typed_rows(
                PliegoEnPlazo,
                rows_to_dicts(
                    c.execute(
                        "SELECT l.id_externo, l.titulo, l.fecha_limite, "
                        "  doc.con_documentos, doc.con_texto, doc.estados_documentos, "
                        f"  COALESCE(tf.status {FICHA_VISIBLE_SQL}, false) AS ficha_visible, "
                        "  COALESCE(tf.status = 'failed', false) AS ficha_fallida, "
                        "  tf.error_detail, COALESCE(tf.attempts, 0) AS intentos "
                        "FROM licitaciones l "
                        "LEFT JOIN tender_fact_sheets tf ON tf.licitacion_id = l.id_externo "
                        "CROSS JOIN LATERAL ("
                        "  SELECT COUNT(*) > 0 AS con_documentos, "
                        "         COALESCE(bool_or(d.status = 'extracted'), false) AS con_texto, "
                        f"         COALESCE(array_agg(DISTINCT CASE WHEN {_sin_publicar_sql()} "
                        "           THEN 'sin_publicar' ELSE d.status END), '{}') "
                        "           AS estados_documentos "
                        "  FROM documentos d WHERE d.licitacion_id = l.id_externo "
                        "  AND d.tipo <> 'acta' AND d.retirado_at IS NULL) doc "
                        f"WHERE {_EN_PLAZO_SQL} AND {exclude_duplicados_presentacion_sql()} "
                        "ORDER BY l.fecha_limite, l.id_externo"
                    )
                ),
            )

    def fichas_por_dia(self, *, dias: int) -> list[FichasDelDia]:
        """Fichas hechas y fallidas de los últimos ``dias`` días (hora de Madrid), por modelo.

        La tabla guarda solo el último estado de cada expediente: uno releído
        cuenta el día de la relectura y deja de contar en el anterior.
        """
        dia = "(nucleo_iso_a_timestamptz(updated_at) AT TIME ZONE 'Europe/Madrid')::date"
        with connect_read() as c:
            return typed_rows(
                FichasDelDia,
                rows_to_dicts(
                    c.execute(
                        "SELECT dia::text AS dia, model AS modelo, "
                        f"  COUNT(*) FILTER (WHERE status {FICHA_VISIBLE_SQL}) AS hechas, "
                        "  COUNT(*) FILTER (WHERE status = 'failed') AS fallidas "
                        f"FROM (SELECT {dia} AS dia, model, status FROM tender_fact_sheets) f "
                        "WHERE dia > (now() AT TIME ZONE 'Europe/Madrid')::date - %s::int "
                        "GROUP BY 1, 2 ORDER BY 1 DESC, 2",
                        (dias,),
                    )
                ),
            )

    def estado(self, licitacion_id: str) -> EstadoFicha | None:
        """Qué pasó con la ficha, sin leer su contenido."""
        with connect_read() as c:
            filas = typed_rows(
                EstadoFicha,
                rows_to_dicts(
                    c.execute(
                        "SELECT status, model, error_detail, attempts AS intentos, updated_at "
                        "FROM tender_fact_sheets WHERE licitacion_id = %s",
                        (licitacion_id,),
                    )
                ),
            )
        return filas[0] if filas else None

    def list_pending_licitaciones(
        self,
        *,
        extraction_version: str,
        limit: int = 20,
        casan_regla: CasanRegla | None = None,
        reintento_dias: int = 7,
        max_intentos: int = 3,
        max_cerradas: int | None = None,
        terminos_de_criterios: Sequence[str] = (),
        ahora: datetime | None = None,
    ) -> list[str]:
        """Licitaciones con páginas persistidas y pendientes de una ficha
        vigente. "Pendiente" cubre tres casos, en este orden de prioridad
        (el lote LLM es el caro, así que lo que nadie ha leído va primero):

        1. Sin fila en ``tender_fact_sheets`` -- nunca se procesó. Dentro de
           este grupo, tech-relevantes primero (mismo criterio que
           ``DocumentosRepository.list_pendientes``). Las que falló el
           **proveedor** van aquí cuando les toca: tampoco las ha leído nadie.
        2. Fila con ``status != 'failed'`` que se ha quedado vieja. Tras un
           intento fallido espera ``reintento_dias``, y con ``max_intentos`` se deja
           como está; ninguna de las dos cosas si cambian sus documentos. Lo está si:

           - su ``extraction_version`` no es la vigente (un bump del extractor);
           - la fuente retiró un documento después de hacerla;
           - sigue abierta con plazo y después de hacerla se leyó un documento que
             puede darle algo: un pliego, o un anexo con alguno de
             ``terminos_de_criterios``. Uno con el mismo contenido que otro ya
             leído no cuenta. Rehecha, la condición se apaga.
        3. ``status = 'failed'`` que **merece otro intento**. Solo si la
           licitación sigue abierta con plazo o tiene oportunidad o favorito
           (demanda 0-1): cerrada y sin nadie mirándola, otra ficha fallida no
           la va a abrir nadie. Y solo si el fallo puede no repetirse:

           - de los documentos (:data:`FALLOS_DE_DOCUMENTOS`: sin pliego
             descargable, PLACSP aún no lo ha publicado…): cuando algún
             documento del expediente cambió después del fallo. Es lo que
             espera, y la versión del extractor no lo arregla;
           - de una versión anterior del extractor: una vez por versión. La
             extracción reescribe la fila con la vigente, así que si vuelve a
             fallar ya no entra por aquí;
           - del proveedor (:data:`FALLOS_DEL_PROVEEDOR`) con la versión
             vigente: una vez cada ``reintento_dias``.

           El resto con la versión vigente (el modelo devolvió JSON roto o un
           objeto inválido para *ese* pliego) no se reintenta hasta el
           siguiente bump o hasta que cambien sus documentos.

           Tope explícito (``attempts``, v187): tras ``max_intentos`` fallos
           seguidos ya no entra ni por versión ni por proveedor; solo un
           cambio en sus documentos le da otra oportunidad.

        Por encima de esos tres casos manda la **demanda**: en preparación
        (-1), otra oportunidad abierta (0), favorito (1), ``casan_regla`` (2),
        abierta con plazo sin leer que encaja con las tecnologías de alguna
        organización (3), otra abierta con plazo (4) y el resto (5).

        En el 4, por este orden y, dentro de cada uno, por fecha de cierre: las de
        tecnología sin leer, las de tecnología que toca rehacer y las que no llevan
        ninguna. Al final, lo que menos aporta: las que cierran hoy y las repetidas
        de otro anuncio.

        ``casan_regla`` son los ``id_externo`` abiertos con plazo vigente que casan
        con alguna regla de vigilancia activa (D52 del plan 2026-10), con las
        organizaciones de esas reglas.
        Llegan ya calculados porque el casado vive en
        ``services/watchlist_rules.py`` y ``db/`` no puede importarlo: aquí solo
        se ordena con ellos.

        Del -1 al 2 el lote va por **turnos de organización**
        (:data:`db.repositories.documentos.POR_TURNOS_SQL`), con favoritos y
        reglas en la misma ronda: el volumen de una no deja a las demás sin ficha.

        El **encaje tecnológico** es el del Radar: algún código de
        ``OrganizationSettings.tecnologias`` está en el CSV de ``tecnologia``
        (:func:`db.sql_fragments.tecnologia_tokens_sql`, la expresión del
        filtro de ámbito) o en ``ml_tecnologias``, que el trigger de ``v136``
        deriva de ``licitacion_tecnologia_score`` (clasificador, LLM y señal
        del pliego) — las dos señales de
        :func:`db.sql_fragments.universo_tecnologico_sql`. Las tecnologías de
        todas las organizaciones se juntan antes en un único array, así que el
        coste por candidata no crece con el número de organizaciones: el
        recorrido de ``organizations`` es uno por lote.

        «Abierta con plazo» es la de ``scoring_candidates`` y de
        ``services.watchlist_rules._clausulas_universo_puntuable``: estado no
        terminal y ``fecha_limite`` de hoy en adelante. A partir del puesto
        ``max_cerradas`` no entra lo de demanda 5: el lote no crece con cerradas
        que nadie abre. ``ahora`` fija el reloj (hoy y el corte de
        ``reintento_dias``) para los tests.
        """
        ahora = ahora or datetime.now(UTC)
        hoy_iso = ahora.date().isoformat()
        corte_reintento = (ahora - timedelta(days=max(0, int(reintento_dias)))).isoformat()
        tokens_tec = tecnologia_tokens_sql("b.tecnologia")
        tokens_ml = tecnologia_tokens_sql("b.ml_tecnologias")
        cambio = (
            "EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = k.licitacion_id "
            "AND d.tipo <> 'acta' AND k.intentada_at < "
            "GREATEST(nucleo_iso_a_timestamptz(d.updated_at), d.retirado_at))"
        )
        abierta = (
            f"({abierta_sql('l.estado')} AND {iso_guard('l.fecha_limite')} "
            "AND l.fecha_limite >= %s)"
        )
        del_proveedor = _patrones_like(FALLOS_DEL_PROVEEDOR)
        casan_regla = casan_regla or {}
        with connect_read() as c:
            cola = (
                "WITH tecnologias_org AS ("
                # Todas las tecnologías declaradas por alguna organización, en
                # un array. `pg_input_is_valid` dentro del CASE: un
                # `settings_json` corrupto no puede tumbar el lote nocturno
                # (OrganizationRepository.get_settings lo lee como `{}`).
                "  SELECT COALESCE(array_agg(DISTINCT upper(trim(t.codigo))), "
                "                  '{}'::text[]) AS codigos "
                "  FROM organizations o "
                "  CROSS JOIN LATERAL (SELECT CASE "
                "    WHEN pg_input_is_valid(o.settings_json, 'jsonb') "
                "    THEN o.settings_json::jsonb -> 'tecnologias' END AS v) s "
                "  CROSS JOIN LATERAL jsonb_array_elements_text(CASE "
                "    WHEN jsonb_typeof(s.v) = 'array' THEN s.v ELSE '[]'::jsonb END) "
                "    AS t(codigo) "
                "  WHERE o.settings_json LIKE '%%\"tecnologias\"%%'"
                "), candidatos AS ("
                # Un expediente con solo páginas de acta no tiene pliego que
                # extraer (spec de las puntuaciones del acta, §3.3).
                "  SELECT DISTINCT d.licitacion_id FROM documentos d "
                "  WHERE d.tipo <> 'acta' AND d.retirado_at IS NULL "
                "  AND EXISTS (SELECT 1 FROM documento_pages dp WHERE dp.documento_id = d.id)"
                "), base AS ("
                "  SELECT c.licitacion_id, l.tecnologia, l.ml_tecnologias, l.fecha_limite, "
                "  tf.licitacion_id IS NULL AS sin_ficha, tf.status, "
                "  (tf.licitacion_id IS NULL OR (tf.status = 'failed' "
                "    AND COALESCE(tf.error_detail, '') LIKE ANY(%s::text[]))) AS sin_leer, "
                "  tf.extraction_version, COALESCE(tf.error_detail, '') AS error_detail, "
                "  tf.updated_at, COALESCE(tf.attempts, 0) AS attempts, tf.relectura_intentada_at, "
                # Un fallo no mueve la fecha de la ficha buena que se conserva.
                "  GREATEST(nucleo_iso_a_timestamptz(tf.updated_at), tf.relectura_intentada_at) "
                "    AS intentada_at, "
                f"  {abierta} AS abierta, "
                # Lo que cierra hoy ya no da tiempo, y una repetida sale con otro anuncio.
                "  (left(l.fecha_limite, 10) <= %s "
                f"   OR NOT {exclude_duplicados_presentacion_sql('c.licitacion_id')}) AS aporta_poco "
                "  FROM candidatos c "
                "  JOIN licitaciones l ON l.id_externo = c.licitacion_id "
                "  LEFT JOIN tender_fact_sheets tf ON tf.licitacion_id = c.licitacion_id "
                "  WHERE tf.licitacion_id IS NULL "
                "     OR tf.status = 'failed' "
                "     OR tf.extraction_version != %s"
                # La fuente retiró un documento después de hacerse la ficha: se
                # rehace sin él (v194). Una vez rehecha, la condición se apaga.
                "     OR EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = c.licitacion_id "
                "        AND d.retirado_at > nucleo_iso_a_timestamptz(tf.updated_at)) "
                # Se leyó después un documento que puede darle algo. Los criterios van
                # muchas veces en un anexo que llega días más tarde que el pliego.
                # shortcut: la fecha es la de guardar la ficha, así que lo leído mientras se
                # hacía no cuenta. Guardar cuándo se leyeron las páginas si pasa a menudo.
                f"     OR ({abierta} AND EXISTS (SELECT 1 FROM documentos d "
                "        WHERE d.licitacion_id = c.licitacion_id AND d.status = 'extracted' "
                "        AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                "        AND nucleo_iso_a_timestamptz(d.fetched_at) "
                "          > nucleo_iso_a_timestamptz(tf.updated_at) "
                "        AND NOT EXISTS (SELECT 1 FROM documentos o "
                "          WHERE o.licitacion_id = d.licitacion_id AND o.id <> d.id "
                "          AND o.sha256 = d.sha256 AND o.status = 'extracted' "
                "          AND o.tipo <> 'acta' AND o.retirado_at IS NULL "
                "          AND nucleo_iso_a_timestamptz(o.fetched_at) "
                "            <= nucleo_iso_a_timestamptz(tf.updated_at)) "
                "        AND (d.tipo IN ('legal', 'technical') OR EXISTS ("
                "          SELECT 1 FROM documento_pages p WHERE p.documento_id = d.id "
                "          AND p.texto ILIKE ANY(%s::text[])))))"
                "), clasificados AS ("
                "  SELECT b.*, "
                "  CASE "
                "    WHEN b.sin_ficha THEN 0 "
                "    WHEN b.status != 'failed' THEN 1 "
                "    ELSE 2 "
                "  END AS tier, "
                "  CASE "
                "    WHEN b.tecnologia IS NOT NULL AND b.tecnologia != '' THEN 0 "
                "    WHEN b.ml_tecnologias IS NOT NULL AND b.ml_tecnologias != '' THEN 1 "
                "    ELSE 2 "
                "  END AS tech_priority, "
                # Demanda real primero: un expediente que alguien convirtió en
                # oportunidad o marcó como favorito es el que va a abrir la
                # pestaña Pliego hoy. Con 25 fichas por pasada frente a cientos de
                # documentos descargados, el orden decide si la promesa «qué pide
                # el pliego» se cumple para quien la está mirando o para nadie.
                "  CASE WHEN EXISTS (SELECT 1 FROM pursuits p "
                "        WHERE p.licitacion_id = b.licitacion_id AND p.status = 'preparing') THEN -1 "
                "       WHEN EXISTS (SELECT 1 FROM pursuits p "
                "        WHERE p.licitacion_id = b.licitacion_id "
                "        AND p.status NOT IN ('won', 'lost', 'withdrawn')) THEN 0 "
                "       WHEN EXISTS (SELECT 1 FROM watchlist_items w "
                "        WHERE w.id_externo = b.licitacion_id) THEN 1 "
                # Lo abierto que casa con una regla de vigilancia es lo que el
                # resumen diario va a enseñar: sin ficha, el correo no puede
                # decir qué pide el pliego (D52, B3 del plan 2026-10).
                "       WHEN b.licitacion_id = ANY(%s::text[]) THEN 2 "
                # Lo abierto que el Radar de alguna organización le enseña por
                # su ámbito tecnológico: con una regla por organización como
                # mucho, el nivel 2 casi siempre está vacío.
                "       WHEN b.abierta AND b.sin_leer AND NOT b.aporta_poco AND ("
                f"         (b.tecnologia IS NOT NULL AND {tokens_tec} && tec_org.codigos) "
                f"         OR (b.ml_tecnologias IS NOT NULL AND {tokens_ml} && tec_org.codigos)"
                "       ) THEN 3 "
                # Y lo abierto antes que lo cerrado: una ficha de un expediente
                # adjudicado no la va a abrir nadie para decidir si se presenta.
                "       WHEN b.abierta THEN 4 "
                "       ELSE 5 END AS demanda "
                "  FROM base b CROSS JOIN tecnologias_org tec_org"
                ") "
                # tech_priority solo desempata entre lo que nadie ha leído: en lo demás,
                # un backlog de failed/stale tech-relevantes por encima del límite del
                # batch deja bloqueadas para siempre justo las licitaciones sin ninguna
                # señal de tecnología todavía -- las que este selector existe para descubrir.
                # `demanda` va antes que el tier: una ficha stale de una oportunidad
                # abierta importa más que una nunca intentada que nadie mira.
                "SELECT licitacion_id, demanda, row_number() OVER (ORDER BY demanda, "
                "  demanda = 4 AND aporta_poco, "
                # Salvo en lo abierto que nadie sigue: ahí rehacer una de tecnología va antes
                # que leer una sin ninguna, porque es de las que se abren. Con el lote corto
                # de la segunda mitad del mes, las que no llevan ninguna pueden cerrar sin leerse.
                "  CASE WHEN sin_leer AND (demanda <> 4 OR tech_priority < 2) THEN 0 "
                "       WHEN tier = 1 AND tech_priority < 2 THEN 1 "
                "       WHEN sin_leer THEN 2 WHEN tier = 1 THEN 3 ELSE 4 END, "
                "  CASE WHEN sin_leer THEN tech_priority ELSE 0 END, "
                "  CASE WHEN abierta THEN fecha_limite END, updated_at ASC NULLS FIRST, "
                "  licitacion_id) AS puesto "
                "FROM clasificados k "
                # Con fallo de documentos, o con el tope de intentos alcanzado
                # sea cual sea el fallo, solo vuelve si cambió algún documento.
                "WHERE k.tier = 0 OR ((k.tier = 1 OR k.abierta OR k.demanda <= 1) AND CASE "
                f"  WHEN k.error_detail LIKE ANY(%s::text[]) OR k.attempts >= %s THEN {cambio} "
                f"  WHEN k.tier = 1 THEN {cambio} "
                "    OR COALESCE(k.relectura_intentada_at, '-infinity') < %s::timestamptz "
                "  WHEN k.extraction_version != %s THEN TRUE "
                "  ELSE k.error_detail LIKE ANY(%s::text[]) AND k.updated_at < %s "
                "END)"
            )
            rows = c.execute(
                "SELECT licitacion_id, demanda "
                f"FROM (WITH cola AS ({cola}), {POR_TURNOS_SQL}) lote ORDER BY salida",
                (
                    del_proveedor,
                    hoy_iso,
                    hoy_iso,
                    extraction_version,
                    hoy_iso,
                    _patrones_like(terminos_de_criterios),
                    list(casan_regla),
                    _patrones_like(FALLOS_DE_DOCUMENTOS),
                    max(1, int(max_intentos)),
                    corte_reintento,
                    extraction_version,
                    del_proveedor,
                    corte_reintento,
                    *parametros_de_turnos(casan_regla, max(1, min(int(limit), 200))),
                ),
            ).fetchall()
            if max_cerradas is not None:
                rows = [r for i, r in enumerate(rows) if i < max_cerradas or r[1] < 5]
            registrar_demanda("ficha", (row[1] for row in rows))
            return [str(row[0]) for row in rows]

    def list_relecturas(
        self,
        *,
        limit: int = 20,
        reintento_dias: int = 3,
        max_intentos: int = 3,
        ahora: datetime | None = None,
    ) -> list[str]:
        """Fichas «a revisar» o fallidas que toca volver a leer, por fecha de cierre.

        Son las de antes de ADR-046 y las que el modelo no supo leer, que
        :meth:`list_pending_licitaciones` no repite mientras no cambie la versión.
        Primero las que siguen en plazo; las vencidas, solo si alguien las abrió
        (:meth:`pedir_relectura`). Un fallo de los documentos no se arregla
        releyendo. Entre dos lecturas pasan ``reintento_dias``, para que las que no
        salen no ocupen el lote cada noche, y a la tercera que falla se deja. Los
        fallos del proveedor no cuentan: no dicen nada de la ficha.
        """
        ahora = ahora or datetime.now(UTC)
        corte = ahora - timedelta(days=max(0, int(reintento_dias)))
        with connect_read() as c:
            filas = c.execute(
                "WITH candidatas AS ("
                "  SELECT tf.licitacion_id, tf.relectura_pedida_at, l.fecha_limite, "
                f"  ({abierta_sql('l.estado')} AND {iso_guard('l.fecha_limite')} "
                "    AND l.fecha_limite >= %s) AS abierta "
                "  FROM tender_fact_sheets tf "
                "  JOIN licitaciones l ON l.id_externo = tf.licitacion_id "
                "  WHERE COALESCE(tf.relectura_intentada_at, '-infinity') < %s AND ("
                "     (tf.status = 'needs_review' AND tf.attempts < %s) "
                "     OR (tf.status = 'failed' AND tf.updated_at < %s "
                "         AND (tf.attempts < %s "
                "              OR COALESCE(tf.error_detail, '') LIKE ANY(%s::text[])) "
                "         AND NOT COALESCE(tf.error_detail, '') LIKE ANY(%s::text[]))) "
                "  AND EXISTS (SELECT 1 FROM documento_pages dp "
                "    JOIN documentos d ON d.id = dp.documento_id "
                "    WHERE d.licitacion_id = tf.licitacion_id AND d.tipo <> 'acta' "
                "    AND d.retirado_at IS NULL)"
                ") SELECT licitacion_id FROM candidatas "
                "WHERE abierta OR relectura_pedida_at IS NOT NULL "
                "ORDER BY abierta DESC, CASE WHEN abierta THEN fecha_limite END, "
                "relectura_pedida_at, licitacion_id LIMIT %s",
                (
                    ahora.date().isoformat(),
                    corte,
                    max(1, int(max_intentos)),
                    corte.isoformat(),
                    max(1, int(max_intentos)),
                    _patrones_like(FALLOS_DEL_PROVEEDOR),
                    _patrones_like(FALLOS_DE_DOCUMENTOS),
                    max(1, min(int(limit), 200)),
                ),
            ).fetchall()
        return [str(f[0]) for f in filas]

    def list_con_pesos_incompletos(
        self, *, extraction_version: str, leidas_antes_de: datetime, ahora: datetime | None = None
    ) -> list[str]:
        """Fichas abiertas cuyos criterios no cuadran, por fecha de cierre.

        Suman menos de 90 puntos, o más de 100 sin varios lotes que lo expliquen. Las de
        otra versión del extractor no salen: ya las rehace :meth:`list_pending_licitaciones`.
        Tampoco las leídas desde ``leidas_antes_de``; un intento fallido no cuenta.
        """
        ahora = ahora or datetime.now(UTC)
        with connect_read() as c:
            filas = c.execute(
                "SELECT tf.licitacion_id FROM tender_fact_sheets tf "
                "JOIN licitaciones l ON l.id_externo = tf.licitacion_id "
                "CROSS JOIN LATERAL (SELECT tf.data_json::jsonb AS datos) f "
                "CROSS JOIN LATERAL ("
                "  SELECT COALESCE(SUM((k ->> 'weight_pct')::float8), 0) AS puntos "
                "  FROM jsonb_array_elements(COALESCE(f.datos -> 'award_criteria', '[]')) k) p "
                f"WHERE tf.status {FICHA_VISIBLE_SQL} AND tf.data_json IS NOT NULL "
                "AND tf.extraction_version = %s "
                f"AND {abierta_sql('l.estado')} AND {iso_guard('l.fecha_limite')} "
                f"AND l.fecha_limite >= %s AND {exclude_duplicados_presentacion_sql()} "
                "AND nucleo_iso_a_timestamptz(tf.updated_at) < %s "
                "AND (p.puntos < 90 OR (p.puntos > 100.5 "
                "  AND jsonb_array_length(COALESCE(f.datos -> 'lots', '[]')) <= 1)) "
                "AND EXISTS (SELECT 1 FROM documento_pages dp "
                "  JOIN documentos d ON d.id = dp.documento_id "
                "  WHERE d.licitacion_id = tf.licitacion_id AND d.tipo <> 'acta' "
                "  AND d.retirado_at IS NULL) "
                "ORDER BY l.fecha_limite, tf.licitacion_id",
                (extraction_version, ahora.date().isoformat(), leidas_antes_de),
            ).fetchall()
        return [str(f[0]) for f in filas]

    def pedir_relectura(self, licitacion_id: str) -> None:
        """Alguien abrió la ficha: si está «a revisar» o fallida, se relee aunque venciera."""
        with connect() as c:
            c.execute(
                "UPDATE tender_fact_sheets SET relectura_pedida_at = now() "
                "WHERE licitacion_id = %s AND relectura_pedida_at IS NULL "
                "AND status IN ('needs_review', 'failed')",
                (licitacion_id,),
            )

    def contrastables(self, *, desde: str, limit: int) -> list[dict[str, Any]]:
        """Fichas con criterios, garantías o solvencia, por ``licitacion_id``, para la medida semanal.

        ``pesos`` son los del anuncio y solo vienen si se comparan sin interpretar,
        como en ``db.repositories.modelos_llm.casos_fichas``. Fuera las que esperan a
        rehacerse por un documento retirado: ya no hablan del pliego vigente.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT tf.licitacion_id, tf.extraction_version, tf.model, tf.data_json, "
                "  tf.updated_at, (SELECT array_agg(k.peso_pct::float8 ORDER BY k.orden) "
                "    FROM licitacion_criterios_adjudicacion k "
                "    WHERE k.licitacion_id = tf.licitacion_id "
                "    HAVING count(*) >= 2 AND count(k.peso_pct) = count(*) "
                "    AND count(k.lote_numero) = 0 AND count(k.padre_orden) = 0 "
                "    AND sum(k.peso_pct) BETWEEN 99 AND 101) AS pesos "
                "FROM tender_fact_sheets tf "
                f"WHERE tf.licitacion_id > %s AND tf.status {FICHA_VISIBLE_SQL} "
                "AND tf.data_json IS NOT NULL AND tf.field_count > 0 "
                "AND NOT EXISTS (SELECT 1 FROM documentos d "
                "  WHERE d.licitacion_id = tf.licitacion_id "
                "  AND d.retirado_at > nucleo_iso_a_timestamptz(tf.updated_at)) "
                "ORDER BY tf.licitacion_id LIMIT %s",
                (desde, limit),
            )
            filas = rows_to_dicts(cur)
        for fila in filas:
            fila["facts"] = json.loads(str(fila.pop("data_json")))
        return filas

    def list_candidatas_golden(
        self, *, por_grupo: int = 15, fuente: str | None = None
    ) -> list[dict[str, Any]]:
        """Expedientes con texto de pliego, para elegir los casos del golden.

        Lo consume ``scripts/capturar_ficha_golden.py --listar``. Entra todo
        expediente con alguna página de texto, **tenga ficha o no**: los que no
        la tienen, o la tienen ``failed``, son justo donde hay que medir lo que
        la ficha omite (``docs/plans/2026-10-eval-ficha-pliego.md`` §3).

        El tope es **por fuente y grupo** (``sin_ficha``, ``fallida``,
        ``pobre`` con menos de cinco hechos, ``rica``), no global: con un
        ``LIMIT`` sobre la lista ordenada por fuente, la primera fuente la
        llenaba entera y ni las demás ni las fichas ricas llegaban a verse.
        ``total_grupo`` dice cuántas hay en el grupo, se enseñen o no. Dentro
        de cada grupo, primero las de más hechos y, a igualdad, las de más
        páginas.

        ``lotes`` y ``formulas`` salen del JSON de la ficha y valen 0 si no hay
        ficha, si no trae datos o si la clave no es una lista: el listado sirve
        para elegir, no para validar la fila.
        """
        with connect_read() as c:
            cur = c.execute(
                "WITH paginas AS ("
                "  SELECT d.licitacion_id, "
                "         COUNT(DISTINCT d.id) AS documentos, "
                "         COUNT(*) AS paginas, "
                "         COUNT(*) FILTER (WHERE dp.ocr) AS paginas_ocr "
                "  FROM documento_pages dp "
                "  JOIN documentos d ON d.id = dp.documento_id "
                # `octet_length` lee el tamaño sin descomprimir el texto de
                # cada página, que es lo que haría compararlo con ''.
                # Las páginas del acta no son pliego (spec §3.3).
                "  WHERE octet_length(dp.texto) > 0 AND d.tipo <> 'acta' "
                "  GROUP BY d.licitacion_id"
                "), candidatas AS ("
                "  SELECT p.licitacion_id, l.fuente, p.documentos, p.paginas, p.paginas_ocr, "
                "         tf.status, tf.extraction_version, tf.field_count, "
                "         CASE WHEN jsonb_typeof(f.datos -> 'lots') = 'array' "
                "              THEN jsonb_array_length(f.datos -> 'lots') ELSE 0 END AS lotes, "
                "         CASE WHEN jsonb_typeof(f.datos -> 'price_formula') = 'array' "
                "              THEN jsonb_array_length(f.datos -> 'price_formula') ELSE 0 END "
                "           AS formulas, "
                "         CASE WHEN tf.licitacion_id IS NULL THEN 'sin_ficha' "
                "              WHEN tf.status = 'failed' THEN 'fallida' "
                "              WHEN tf.field_count < 5 THEN 'pobre' "
                "              ELSE 'rica' END AS grupo "
                "  FROM paginas p "
                "  JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "  LEFT JOIN tender_fact_sheets tf ON tf.licitacion_id = p.licitacion_id "
                # `data_json` es `text`: se convierte aquí una sola vez, y una
                # cadena vacía se trata como «sin datos» en vez de romper el cast.
                "  LEFT JOIN LATERAL ("
                "    SELECT NULLIF(tf.data_json, '')::jsonb AS datos"
                "  ) f ON TRUE "
                "  WHERE (%s::text IS NULL OR l.fuente = %s)"
                "), numeradas AS ("
                "  SELECT c.*, "
                "         ROW_NUMBER() OVER ("
                "           PARTITION BY c.fuente, c.grupo "
                "           ORDER BY COALESCE(c.field_count, 0) DESC, c.paginas DESC, c.licitacion_id"
                "         ) AS orden, "
                "         COUNT(*) OVER (PARTITION BY c.fuente, c.grupo) AS total_grupo "
                "  FROM candidatas c"
                ") "
                "SELECT licitacion_id, fuente, grupo, documentos, paginas, paginas_ocr, status, "
                "       extraction_version, field_count, lotes, formulas, total_grupo "
                "FROM numeradas "
                "WHERE orden <= %s "
                "ORDER BY fuente, grupo, orden",
                (fuente, fuente, max(1, min(int(por_grupo), 200))),
            )
            return rows_to_dicts(cur)

    def get(self, licitacion_id: str) -> dict[str, Any] | None:
        """Ficha persistida; ``facts`` se devuelve como objeto Python."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT licitacion_id, status, extraction_version, model, data_json, "
                "field_count, evidence_count, error_detail, extracted_at, updated_at "
                "FROM tender_fact_sheets WHERE licitacion_id = %s",
                (licitacion_id,),
            )
            rows = rows_to_dicts(cur)
        if not rows:
            return None
        row = rows[0]
        raw = row.pop("data_json", None)
        row["facts"] = json.loads(str(raw)) if raw else None
        return row

    def get_many(self, licitacion_ids: list[str]) -> dict[str, dict[str, object]]:
        """Las fichas de varias licitaciones en una consulta, por ``licitacion_id``.

        Misma forma por fila que :meth:`get`. Las que no tienen ficha no
        aparecen. Existe para el resumen diario (B3 del plan 2026-10), que
        enseña la solvencia de cada licitación del correo: una consulta por
        licitación sería un N+1 por destinatario.
        """
        if not licitacion_ids:
            return {}
        with connect_read() as c:
            cur = c.execute(
                "SELECT licitacion_id, status, extraction_version, model, data_json, "
                "field_count, evidence_count, error_detail, extracted_at, updated_at "
                "FROM tender_fact_sheets WHERE licitacion_id = ANY(%s)",
                (list(licitacion_ids),),
            )
            rows = rows_to_dicts(cur)
        fichas: dict[str, dict[str, object]] = {}
        for row in rows:
            raw = row.pop("data_json", None)
            row["facts"] = json.loads(str(raw)) if raw else None
            fichas[str(row["licitacion_id"])] = row
        return fichas

    def certificaciones(self, licitacion_ids: Sequence[str]) -> dict[str, list[object]]:
        """Las que recoge cada ficha visible; ``[]`` si el pliego no pide ninguna.

        Solo esa lista y no la ficha entera, como :meth:`hechos_de_plazo`: se piden las
        de todas las licitaciones abiertas a la vez.
        """
        if not licitacion_ids:
            return {}
        with connect_read() as c:
            filas = c.execute(
                "SELECT licitacion_id, "
                "  COALESCE(NULLIF(data_json, '')::jsonb -> 'certifications', '[]')::text "
                f"FROM tender_fact_sheets WHERE licitacion_id = ANY(%s) AND status {FICHA_VISIBLE_SQL} "
                "  AND NULLIF(data_json, '') IS NOT NULL",
                (list(licitacion_ids),),
            ).fetchall()
        return {str(lic): json.loads(lista) for lic, lista in filas}

    def hechos_de_plazo(
        self,
        licitacion_ids: Sequence[str],
        *,
        lista: Literal["critical_deadlines", "extensions"] = "critical_deadlines",
    ) -> dict[str, tuple[list[object], frozenset[int]]]:
        """``licitacion_id -> (esa lista de la ficha, documentos retirados)`` en una lectura.

        Solo los plazos, o las prórrogas, y no la ficha entera: la agenda la pide para
        todas las oportunidades abiertas a la vez. Los documentos que la fuente
        retiró (v194) van con ella porque lo que solo se apoya en ellos ya no
        es del pliego vigente, aunque la ficha aún no se haya rehecho.
        """
        if not licitacion_ids:
            return {}
        with connect_read() as c:
            filas = c.execute(
                "SELECT tf.licitacion_id, f.hechos::text, "
                "  ARRAY(SELECT d.id FROM documentos d "
                "         WHERE d.licitacion_id = tf.licitacion_id AND d.retirado_at IS NOT NULL) "
                "FROM tender_fact_sheets tf "
                "CROSS JOIN LATERAL "
                "  (SELECT NULLIF(tf.data_json, '')::jsonb -> %s::text AS hechos) f "
                f"WHERE tf.licitacion_id = ANY(%s) AND tf.status {FICHA_VISIBLE_SQL} "
                "  AND jsonb_typeof(f.hechos) = 'array'",
                (lista, list(licitacion_ids)),
            ).fetchall()
        return {
            str(lic): (json.loads(hechos), frozenset(int(i) for i in retirados))
            for lic, hechos, retirados in filas
        }

    def upsert(
        self,
        *,
        licitacion_id: str,
        status: str,
        extraction_version: str,
        model: str | None,
        facts: dict[str, Any] | None,
        field_count: int,
        evidence_count: int,
        error_detail: str | None = None,
        cuenta_intento: bool = True,
    ) -> None:
        """Inserta o reemplaza de forma idempotente la ficha vigente.

        Un ``failed`` **nunca** pisa una ficha ``extracted``/``needs_review``: la
        ficha es dato compartido entre organizaciones y una regeneración fallida
        (presupuesto LLM agotado, proveedor caído) no es motivo para borrar la
        buena. El fallo queda en el log de quien lo provocó; la ficha vieja
        sigue siendo candidata a reextraerse por versión.

        ``attempts`` (v187) cuenta los ``failed`` seguidos que la fila ha
        guardado y vuelve a 0 con una ficha ``extracted``, no con una que hay que
        volver a leer; el selector lo usa de tope. ``cuenta_intento`` en ``False`` lo deja como estaba: es el fallo
        de un job al que la cola aún le da otro intento, y tres en minuto y
        medio agotarían un tope pensado para noches distintas. Sobre una ficha que
        se conserva, el fallo solo se anota: cuándo fue y, si no es del proveedor,
        que hubo uno más. Salga como salga, la relectura que alguien pidió al abrirla
        ya está atendida.
        """
        now = now_utc_iso()
        data_json = (
            json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
            if facts is not None
            else None
        )
        extracted_at = now if status in ("extracted", "needs_review") else None
        with connect() as c:
            c.execute(
                "INSERT INTO tender_fact_sheets "
                "(licitacion_id, status, extraction_version, model, data_json, "
                "field_count, evidence_count, error_detail, extracted_at, updated_at, attempts) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s) "
                "ON CONFLICT(licitacion_id) DO UPDATE SET "
                "status=excluded.status, extraction_version=excluded.extraction_version, "
                "model=excluded.model, data_json=excluded.data_json, "
                "field_count=excluded.field_count, evidence_count=excluded.evidence_count, "
                "error_detail=excluded.error_detail, extracted_at=excluded.extracted_at, "
                "updated_at=excluded.updated_at, relectura_pedida_at=NULL, "
                "relectura_intentada_at=CASE WHEN excluded.status = 'extracted' "
                "THEN NULL ELSE now() END, "
                "attempts=CASE WHEN excluded.status = 'extracted' "
                "THEN 0 ELSE tender_fact_sheets.attempts + excluded.attempts END "
                "WHERE NOT (excluded.status = 'failed' "
                f"AND tender_fact_sheets.status {FICHA_VISIBLE_SQL})",
                (
                    licitacion_id,
                    status,
                    extraction_version,
                    model,
                    data_json,
                    field_count,
                    evidence_count,
                    error_detail,
                    extracted_at,
                    now,
                    int(status == "failed" and cuenta_intento),
                ),
            )
            if status == "failed" and cuenta_intento:
                c.execute(
                    "UPDATE tender_fact_sheets SET attempts = attempts + %s, "
                    "relectura_intentada_at = now(), relectura_pedida_at = NULL "
                    f"WHERE licitacion_id = %s AND status {FICHA_VISIBLE_SQL}",
                    (int(not _del_proveedor(error_detail)), licitacion_id),
                )
