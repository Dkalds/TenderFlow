"""Diccionario de tecnologías como dato (C5.6, D28, v126).

El criterio —qué diccionario está vigente, cuándo se cae a la semilla, cómo se
mide el impacto de una keyword— vive en `services/tecnologias_diccionario.py`.
Aquí solo está el SQL.
"""

from __future__ import annotations

import json
from typing import Any, Literal, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.tecnologia_pliego import SENTINELS, SIN_EVIDENCIA_SENTINEL
from db.sql_fragments import FOLD_TABLE, escape_like, fold_expr
from observability.logging import get_logger

log = get_logger(__name__)

#: Ventana del preview de impacto, en días.
#:
#: Noventa, como pide el ítem: suficiente para que un término estacional
#: aparezca y corto para que la consulta no recorra el corpus entero — que son
#: 700 000 filas y una pantalla de `/ops` no puede pagar eso.
VENTANA_IMPACTO_DIAS = 90

#: Los términos que añade y retira ``services.tecnologias_auto``.
ORIGEN_AUTO = "auto"

#: Dónde deja de contar una palabra que se apagó sola.
Apagado = Literal["pliego", "todo"]

_TIMEOUT_TITULOS_MS = 60_000


class DecisionKeyword(TypedDict):
    """Una fila del diccionario y, si es automática, qué se decidió con ella."""

    tecnologia: str
    keyword: str
    activa: bool
    origen: str
    #: ``aplicado``, ``descartado``, ``retirado``, ``apagado`` o ``encendido``; ``None`` en
    #: las demás.
    decision: str | None


class TituloEtiquetado(TypedDict):
    """Un título con las tecnologías que leyó en él el LLM (o una persona)."""

    titulo: str
    organo: str
    familias: list[str]


class TecnologiasKeywordsRepository:
    """Acceso a ``tecnologias_keywords``."""

    def listar(self, *, incluir_inactivas: bool = False) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, tecnologia, keyword, activa, origen, created_by_user_id, "
            "created_at, updated_at FROM tecnologias_keywords "
        )
        if not incluir_inactivas:
            sql += "WHERE activa "
        sql += "ORDER BY tecnologia, lower(keyword)"
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql))

    def diccionario_activo(self) -> dict[str, list[str]]:
        """`{tecnologia: [keywords]}` de las filas activas de semilla o puestas a mano.

        Devuelve `{}` cuando no hay ninguna **o la tabla no existe**: las dos son
        «no hay diccionario en base de datos», y el servicio cae a la semilla.
        Distinguirlas obligaría a cada llamante a tratar un caso que resuelve
        igual.

        Las automáticas van aparte (:meth:`terminos_automaticos`): si contasen
        aquí, la primera sustituiría a la semilla entera.
        """
        return self._activas(automaticas=False)

    def terminos_automaticos(self) -> dict[str, list[str]]:
        """`{tecnologia: [keywords]}` de los términos que añadió ``services.tecnologias_auto``."""
        return self._activas(automaticas=True)

    def _activas(self, *, automaticas: bool) -> dict[str, list[str]]:
        try:
            filas = self.listar()
        except Exception:
            log.warning("tecnologias_keywords_lectura_fallida", exc_info=True)
            return {}
        salida: dict[str, list[str]] = {}
        for f in filas:
            if (f["origen"] == ORIGEN_AUTO) is automaticas:
                salida.setdefault(str(f["tecnologia"]), []).append(str(f["keyword"]))
        return salida

    def apagados(self) -> dict[tuple[str, str], Apagado]:
        """``{(tecnologia, keyword en minúsculas): dónde}`` de lo que se apagó solo.

        ``pliego``: no puntúa el texto de los pliegos y en los títulos sigue.
        ``todo``: no cuenta en ningún sitio. Lo que ha tocado una persona no sale.
        """
        try:
            with connect_read() as c:
                filas = c.execute(
                    "SELECT tecnologia, lower(keyword), medida->>'donde' "
                    "FROM tecnologias_keywords "
                    "WHERE origen <> 'manual' AND medida->>'decision' = 'apagado'"
                ).fetchall()
        except Exception:
            log.warning("tecnologias_keywords_lectura_fallida", exc_info=True)
            return {}
        return {(str(t), str(k)): "pliego" if d == "pliego" else "todo" for t, k, d in filas}

    def retiradas(self) -> set[tuple[str, str]]:
        """``(tecnologia, keyword en minúsculas)`` que retiró una persona."""
        try:
            decisiones = self.decisiones()
        except Exception:
            log.warning("tecnologias_keywords_lectura_fallida", exc_info=True)
            return set()
        return {
            (d["tecnologia"], d["keyword"].lower())
            for d in decisiones
            if d["origen"] == "manual" and not d["activa"]
        }

    def apagar(
        self, *, tecnologia: str, keyword: str, donde: Apagado, medida: dict[str, object]
    ) -> bool:
        """Apaga una palabra de serie sin borrarla. ``True`` si escribió.

        Con la semilla en el código no hay fila que apagar: se crea una ``auto`` inactiva
        que el diccionario resta. El `WHERE` deja fuera lo que puso o retiró una persona.
        Una que ya estaba apagada cambia de sitio.
        """
        ahora = now_utc_iso()
        datos = {"decision": "apagado", "donde": donde, **medida}
        with connect() as c:
            cur = c.execute(
                "INSERT INTO tecnologias_keywords "
                "(tecnologia, keyword, activa, origen, medida, created_at, updated_at) "
                "VALUES (%s, %s, false, 'auto', %s::jsonb, %s, %s) "
                "ON CONFLICT (tecnologia, lower(keyword)) DO UPDATE SET "
                "activa = (tecnologias_keywords.origen = 'semilla' AND %s), "
                "medida = excluded.medida, updated_at = excluded.updated_at "
                "WHERE tecnologias_keywords.origen = 'auto' "
                "OR (tecnologias_keywords.origen = 'semilla' AND (tecnologias_keywords.activa "
                "    OR tecnologias_keywords.medida->>'decision' = 'apagado') "
                # Tocada y sin medida: la reactivó alguien cuando aún no pasaba a `manual`.
                "    AND (tecnologias_keywords.updated_at = tecnologias_keywords.created_at "
                "         OR tecnologias_keywords.medida IS NOT NULL))",
                (
                    *(tecnologia, keyword, json.dumps(datos, ensure_ascii=False), ahora, ahora),
                    donde == "pliego",
                ),
            )
            return bool(getattr(cur, "rowcount", 0))

    def encender(self, *, tecnologia: str, keyword: str, medida: dict[str, object]) -> bool:
        """Deshace :meth:`apagar`. ``True`` si estaba apagada sola."""
        with connect() as c:
            cur = c.execute(
                "UPDATE tecnologias_keywords SET activa = (origen = 'semilla'), "
                "medida = %s::jsonb, updated_at = %s "
                "WHERE tecnologia = %s AND lower(keyword) = lower(%s) "
                "AND origen <> 'manual' AND medida->>'decision' = 'apagado'",
                (
                    json.dumps({"decision": "encendido", **medida}, ensure_ascii=False),
                    *(now_utc_iso(), tecnologia, keyword),
                ),
            )
            return bool(getattr(cur, "rowcount", 0))

    def upsert(
        self,
        *,
        tecnologia: str,
        keyword: str,
        activa: bool = True,
        origen: str = "manual",
        user_id: int | None = None,
    ) -> bool:
        """Alta o reactivación de una keyword. `True` si la fila cambió.

        `ON CONFLICT` sobre `(tecnologia, lower(keyword))`: reañadir una keyword
        desactivada la reactiva en vez de fallar, que es lo que quien la escribe
        espera. Lo que escribe una persona pasa a ser suyo (`manual`), viniera de
        donde viniera: la automatización ya no puede retirarlo ni apagarlo. Una
        resiembra no lo toca.
        """
        ahora = now_utc_iso()
        with connect() as c:
            cur = c.execute(
                "INSERT INTO tecnologias_keywords "
                "(tecnologia, keyword, activa, origen, created_by_user_id, "
                " created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (tecnologia, lower(keyword)) DO UPDATE SET "
                "activa = excluded.activa, updated_at = excluded.updated_at, "
                "origen = excluded.origen",
                (tecnologia, keyword, activa, origen, user_id, ahora, ahora),
            )
            return bool(getattr(cur, "rowcount", 0))

    def guardar_auto(
        self, *, tecnologia: str, keyword: str, activa: bool, medida: dict[str, object]
    ) -> bool:
        """Alta, retirada o propuesta descartada de un término automático, con su medida.

        El `WHERE` es la garantía de que esto **nunca toca** una fila de la
        semilla ni de una persona, aunque quien llama se equivoque. `True` si
        escribió.
        """
        ahora = now_utc_iso()
        with connect() as c:
            cur = c.execute(
                "INSERT INTO tecnologias_keywords "
                "(tecnologia, keyword, activa, origen, medida, created_at, updated_at) "
                "VALUES (%s, %s, %s, 'auto', %s::jsonb, %s, %s) "
                "ON CONFLICT (tecnologia, lower(keyword)) DO UPDATE SET "
                "activa = excluded.activa, medida = excluded.medida, "
                "updated_at = excluded.updated_at "
                "WHERE tecnologias_keywords.origen = 'auto'",
                (
                    *(tecnologia, keyword, activa),
                    *(json.dumps(medida, ensure_ascii=False), ahora, ahora),
                ),
            )
            return bool(getattr(cur, "rowcount", 0))

    def decisiones(self) -> list[DecisionKeyword]:
        """Todas las filas, activas o no: lo que una propuesta nueva no puede repetir."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT tecnologia, keyword, activa, origen, medida->>'decision' AS decision "
                "FROM tecnologias_keywords ORDER BY id"
            )
            return typed_rows(DecisionKeyword, rows_to_dicts(cur))

    def titulos_etiquetados(self) -> list[TituloEtiquetado]:
        """Título, órgano y familias leídas, de todo lo etiquetado.

        `familias` son las de la revisión humana (`revision_ti`) si la hay; si
        no, las de la lectura vigente del LLM (`llm_metadata`) sobre el mínimo de
        score. Una respuesta cuyas citas no se sostuvieron no cuenta, ni a favor
        ni en contra. Unas 11.000 filas el 2026-12-26: corre una vez por semana.
        """
        from config import settings

        with connect_read(statement_timeout_ms=_TIMEOUT_TITULOS_MS) as c:
            cur = c.execute(
                "WITH vigentes AS ("
                "  SELECT licitacion_id, tecnologia, score, signal_version = FIRST_VALUE("
                "    signal_version) OVER (PARTITION BY licitacion_id "
                "    ORDER BY computed_at DESC, signal_version DESC) AS vigente "
                "  FROM licitacion_tecnologia_pliego WHERE method = 'llm_metadata'"
                "), llm AS ("
                "  SELECT licitacion_id, coalesce(array_agg(tecnologia) FILTER ("
                "    WHERE score >= %(minimo)s AND tecnologia <> ALL(%(sentinels)s)), '{}') "
                "    AS familias "
                "  FROM vigentes WHERE vigente GROUP BY licitacion_id "
                "  HAVING NOT bool_or(tecnologia = %(sin_evidencia)s)"
                "), humana AS ("
                "  SELECT DISTINCT ON (expediente) expediente, CASE WHEN relevante = 1 "
                "    THEN array_remove(array[tecnologia], NULL) || ARRAY(SELECT "
                "      jsonb_array_elements_text("
                "        coalesce(nullif(tecnologias_secundarias, ''), '[]')::jsonb)) "
                "    ELSE '{}' END AS familias "
                "  FROM ml_feedback WHERE source = %(revision)s "
                "  ORDER BY expediente, created_at DESC, id DESC"
                ") "
                "SELECT l.titulo, coalesce(l.organo_contratacion, '') AS organo, "
                "  coalesce(h.familias, m.familias) AS familias "
                "FROM llm m FULL JOIN humana h ON h.expediente = m.licitacion_id "
                "JOIN licitaciones l ON l.id_externo = coalesce(h.expediente, m.licitacion_id) "
                "WHERE l.titulo IS NOT NULL",
                {
                    "minimo": settings.PLIEGO_TECH_MIN_SCORE,
                    "sentinels": list(SENTINELS),
                    "sin_evidencia": SIN_EVIDENCIA_SENTINEL,
                    "revision": FUENTE_REVISION_TI,
                },
            )
            return typed_rows(TituloEtiquetado, rows_to_dicts(cur))

    def desactivar(self, *, tecnologia: str, keyword: str) -> bool:
        """Retira una keyword sin borrar la fila.

        Con `DELETE`, «esta keyword se quitó el martes» dejaría de ser una
        pregunta contestable, y retirar un término es una decisión tan revisable
        como añadirlo. Lo que retira una persona pasa a `manual`: así la
        automatización no lo vuelve a proponer ni a encender.
        """
        with connect() as c:
            cur = c.execute(
                "UPDATE tecnologias_keywords SET activa = false, updated_at = %s, "
                "origen = 'manual' "
                "WHERE tecnologia = %s AND lower(keyword) = lower(%s) "
                "AND (activa OR (origen <> 'manual' AND medida->>'decision' = 'apagado'))",
                (now_utc_iso(), tecnologia, keyword),
            )
            return bool(getattr(cur, "rowcount", 0))

    def sembrar(self, semilla: dict[str, list[str]]) -> int:
        """Inserta las keywords de la semilla que falten. Idempotente.

        `ON CONFLICT DO NOTHING`: una keyword que alguien desactivó a mano **no
        se reactiva** al resembrar. Si lo hiciera, cada despliegue desharía en
        silencio una decisión del equipo, y la tabla dejaría de gobernar. Una
        propuesta automática que la semilla ya trae sí se convierte en semilla:
        esa inactiva no la decidió nadie. Una palabra de serie que se apagó sola
        sigue apagada: copiar la lista no dice nada de ella.
        """
        ahora = now_utc_iso()
        filas = [
            (tec, kw, True, "semilla", None, ahora, ahora)
            for tec, kws in semilla.items()
            for kw in kws
        ]
        if not filas:
            return 0
        with connect() as c:
            c.execute(
                "UPDATE tecnologias_keywords t "
                "SET origen = 'semilla', updated_at = %s, "
                "activa = (coalesce(t.medida->>'decision', '') <> 'apagado' "
                "          OR t.medida->>'donde' = 'pliego'), "
                "medida = CASE WHEN t.medida->>'decision' = 'apagado' THEN t.medida END "
                "FROM unnest(%s::text[], %s::text[]) AS s(tecnologia, keyword) "
                "WHERE t.origen = 'auto' AND t.tecnologia = s.tecnologia "
                "AND lower(t.keyword) = lower(s.keyword)",
                (ahora, [f[0] for f in filas], [f[1] for f in filas]),
            )
            cur = c.executemany(
                "INSERT INTO tecnologias_keywords "
                "(tecnologia, keyword, activa, origen, created_by_user_id, "
                " created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (tecnologia, lower(keyword)) DO NOTHING",
                filas,
            )
            return int(getattr(cur, "rowcount", 0) or 0)

    def impacto(self, keyword: str, *, dias: int = VENTANA_IMPACTO_DIAS) -> dict[str, Any]:
        """Cuántos expedientes **nuevos** traería una keyword (preview de D28).

        «Nuevos» es la palabra que hace útil el número: se cuentan solo los que
        casan con la keyword y **no tienen ya tecnología asignada**. Contar
        todos los que la mencionan daría cifras enormes y sin significado —«SAP»
        aparece en miles de expedientes que ya están dentro—, y quien decide
        necesita saber qué *añade*, no qué toca.

        Es una estimación, no el filtro: busca la keyword como subcadena, sin
        tildes ni mayúsculas, y la ingesta la casa con límites de palabra y
        plurales (`config.keywords.patron_de_keywords`). Suele contar de más —con
        «sap» cuenta también «desaparecer»—. La expresión plegada es la que
        indexan los GIN de trigramas de `v143`.
        """
        patron = f"%{escape_like(keyword.strip().translate(FOLD_TABLE).lower())}%"
        with connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*) AS nuevos FROM licitaciones "
                "WHERE fecha_publicacion >= (CURRENT_DATE - CAST(%s AS INTEGER))::text "
                "  AND tecnologia IS NULL "
                f"  AND ({fold_expr('titulo')} LIKE %s OR {fold_expr('descripcion')} LIKE %s)",
                (int(dias), patron, patron),
            ).fetchone()
        return {
            "keyword": keyword,
            "dias": int(dias),
            "expedientes_nuevos": int(fila[0]) if fila else 0,
        }
