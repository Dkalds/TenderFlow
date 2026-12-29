"""Repository de las tablas de predicciones ML: escritura, lectura y purga.

``services/ml/scoring.py`` escribe las dos tablas a través de este
repository: ``predicciones_baja`` con :meth:`PrediccionesRepository.guardar_baja`
(desde que v140 cambió su unicidad, agregada o por lote) y
``predicciones_retencion`` con :meth:`PrediccionesRepository.guardar_retencion`,
que además purga lo que la corrida no refrescó. Cubre también las lecturas de
verificación/reporting que antes vivían como SQL inline en los heredocs de
``.github/workflows/ml-scoring.yml``, la lectura que alimenta la señal de
margen del scoring (antes inline en ``services/analytics/scoring_signals.py``),
las bajas reales por expediente y por lote que sirve
``GET /licitaciones/{id}/prediccion-baja`` (S3.1) y las purgas por antigüedad.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TypedDict

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import exclude_duplicados_sql, fecha_referencia_abierta_sql
from shared.estados import ESTADOS_CERRADOS


class EstadoTabla(TypedDict):
    """Lo que devuelve :meth:`PrediccionesRepository.estado`."""

    filas: int
    #: ``MAX(computed_at)``, texto ISO; ``None`` con la tabla vacía.
    ultimo_computed_at: str | None


class LoteRow(TypedDict):
    """Una fila de :meth:`PrediccionesRepository.lote_de`."""

    id: int
    numero: str
    importe: float | None


class RetencionHistoricaRow(TypedDict):
    """Una fila de :meth:`PrediccionesRepository.historico_retencion`."""

    licitacion_id: str
    empresa_id: int
    #: 0 cuando sirvió la línea base.
    model_version: int
    prob_retencion: float
    computed_at: str


class PrediccionRow(TypedDict):
    """Una fila de ``predicciones_baja`` (:meth:`PrediccionesRepository.prediccion_materializada`)."""

    p10: float
    p50: float
    p90: float
    #: ``NULL`` cuando sirvió la línea base y no un modelo.
    model_version: int | None
    computed_at: str
    prob_sin_baja: float | None


class PrediccionDeLoteRow(PrediccionRow):
    """Una fila de :meth:`PrediccionesRepository.predicciones_por_lote`."""

    lote_id: int
    #: El ``WHERE`` exige ``lote_numero IS NOT NULL``.
    lote_numero: str


class BajaRealLote(TypedDict):
    """Una fila de :meth:`PrediccionesRepository.baja_real_de_lote`."""

    presupuesto: float | None
    total_adjudicado: float | None


class BajaRealExpediente(TypedDict):
    """Una fila de :meth:`PrediccionesRepository.baja_real_de_expediente`."""

    presupuesto_efectivo: float | None
    total_adjudicado: float | None


# Tablas de predicciones cuyo estado se puede consultar. Whitelist explícita:
# el nombre se interpola en el SQL, así que nunca puede venir de fuera.
_TABLAS = frozenset({"predicciones_baja", "predicciones_retencion"})

# Tablas que admite :meth:`PrediccionesRepository.purgar_cerradas`. Solo la de
# baja: las filas de ``predicciones_retencion`` son contratos YA adjudicados
# —estado terminal, adjudicación de hace años—, así que el criterio «cerrado
# hace más de N días» las borraría todas nada más escribirlas. Su purga es la
# de :meth:`PrediccionesRepository.guardar_retencion`.
_TABLAS_PURGABLES_POR_CIERRE = frozenset({"predicciones_baja"})


class PrediccionesRepository:
    """Lecturas de verificación, señal de margen y purga de predicciones."""

    def estado(self, tabla: str = "predicciones_baja") -> EstadoTabla:
        """Número de filas y ``computed_at`` más reciente de una tabla.

        Args:
            tabla: Una de ``predicciones_baja`` / ``predicciones_retencion``.

        Returns:
            Dict con ``filas`` (int) y ``ultimo_computed_at`` (str | None).

        Raises:
            ValueError: Si ``tabla`` no está en la whitelist.
        """
        if tabla not in _TABLAS:
            raise ValueError(f"Tabla no permitida: {tabla!r}")
        with connect_read() as c:
            # Tabla interpolada pero validada contra _TABLAS: nunca input de
            # usuario. S608 ya está ignorado para db/** en pyproject.toml.
            row = c.execute(f"SELECT COUNT(*), MAX(computed_at) FROM {tabla}").fetchone()
        if not row:
            return {"filas": 0, "ultimo_computed_at": None}
        return {"filas": int(row[0] or 0), "ultimo_computed_at": row[1]}

    # La señal de margen del scoring lee ``predicciones_baja`` por dos caminos,
    # los dos acotados (C3.2). Hasta el 2026-12-01 era una sola lectura de la
    # tabla entera —cientos de miles de filas a un dict cacheado— para usar,
    # por request, el p50 de las pocas licitaciones puntuadas y dos conteos.
    #
    # Las dos leen solo la fila **agregada** (``lote_numero IS NULL``): la señal
    # es por expediente, y con las filas por lote de v140 dentro el p50 de un
    # lote cualquiera pisaría al del expediente. ``uq_pred_baja_expediente``
    # garantiza una fila agregada por licitación. No filtran por el universo
    # vivo: el modo page-aligned del Detalle puntúa expedientes ya cerrados, y
    # lo que evita que la tabla crezca es :meth:`purgar_cerradas`.

    def baja_conteo_por_origen(self) -> tuple[int, int]:
        """``(n_modelo, n_baseline)`` de las predicciones de baja por expediente.

        ``services/ml/scoring.py`` escribe en esta tabla las filas del
        **modelo** (``model_version`` entero) y las del **baseline histórico**
        (``model_version`` NULL). Un p50 de la media del segmento y uno de un
        GBM entrenado no valen lo mismo, y la salud del scoring dice cuál sirve.
        """
        sql = (
            "SELECT COUNT(*) FILTER (WHERE model_version IS NOT NULL), "
            "       COUNT(*) FILTER (WHERE model_version IS NULL) "
            "FROM predicciones_baja "
            "WHERE lote_numero IS NULL"
        )
        with connect_read() as c:
            row = c.execute(sql).fetchone()
        if row is None:
            return 0, 0
        return int(row[0] or 0), int(row[1] or 0)

    def baja_p50_por_ids(self, ids: list[str]) -> dict[str, float]:
        """p50 de baja por ``licitacion_id``, solo de las licitaciones pedidas."""
        if not ids:
            return {}
        sql = (
            "SELECT licitacion_id, p50 FROM predicciones_baja "
            "WHERE licitacion_id = ANY(%s) AND lote_numero IS NULL"
        )
        with connect_read() as c:
            rows = rows_to_dicts(c.execute(sql, [ids]))
        return {str(r["licitacion_id"]): float(r["p50"]) for r in rows}

    def guardar_baja(
        self,
        filas: list[tuple[str, str | None, float, float, float, int | None, str, float | None]],
    ) -> int:
        """Upsert idempotente de predicciones de baja, agregadas o por lote.

        Cada fila es ``(licitacion_id, lote_numero, p10, p50, p90,
        model_version, computed_at, prob_sin_baja)``; ``lote_numero`` ``None``
        es la predicción del expediente entero y ``prob_sin_baja`` (v173) es
        ``None`` cuando no hay probabilidad que dar.

        Dos sentencias y no una porque desde v140 la unicidad son **dos únicos
        parciales** (``uq_pred_baja_expediente`` / ``uq_pred_baja_lote``), y el
        árbitro de ``ON CONFLICT`` tiene que nombrar el predicado del índice
        que lo respalda: Postgres infiere un índice parcial solo si el
        ``WHERE`` del árbitro implica el del índice. Un único ``INSERT`` con
        filas de los dos tipos no tiene árbitro válido.

        Vive aquí y no en ``services.ml.scoring`` —donde estaba el upsert
        agregado— porque cambiar el árbitro era escribir SQL nuevo, y el SQL
        nuevo solo nace en ``db/`` (ADR-022).

        Returns:
            Filas enviadas (no cuántas cambiaron).
        """
        agregadas = [f for f in filas if f[1] is None]
        por_lote = [f for f in filas if f[1] is not None]
        actualizar = (
            "p10=excluded.p10, p50=excluded.p50, p90=excluded.p90, "
            "model_version=excluded.model_version, computed_at=excluded.computed_at, "
            "prob_sin_baja=excluded.prob_sin_baja"
        )
        columnas = (
            "INSERT INTO predicciones_baja "
            "(licitacion_id, lote_numero, p10, p50, p90, model_version, computed_at, "
            " prob_sin_baja) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
        )
        with connect() as c:
            if agregadas:
                c.executemany(
                    columnas + "ON CONFLICT (licitacion_id) WHERE lote_numero IS NULL "
                    f"DO UPDATE SET {actualizar}",
                    agregadas,
                )
            if por_lote:
                c.executemany(
                    columnas + "ON CONFLICT (licitacion_id, lote_numero) "
                    f"WHERE lote_numero IS NOT NULL DO UPDATE SET {actualizar}",
                    por_lote,
                )
        return len(filas)

    def guardar_baja_sombra(
        self,
        filas: list[tuple[str, float, float, float, float | None]],
        *,
        model_version: int,
        computed_at: str,
        conservar: Collection[int] = (),
    ) -> int:
        """Upsert de lo que habría predicho otra versión, sin servirlo (v174).

        Cada fila es ``(licitacion_id, p10, p50, p90, prob_sin_baja)``; la
        versión 0 es el baseline. En la misma transacción se borran las filas de
        las versiones que ya no se miden: todas menos esta y las de
        ``conservar`` (el candidato, la anterior a la activa y el baseline).
        Las filas de esta versión ya adjudicadas se conservan: son los pares
        que miden ``MlDatasetRepository.calibracion_baja_sombra`` y
        ``MlDatasetRepository.comparacion_baja_servida``. Se van cuando
        :meth:`purgar_cerradas` borra la predicción servida del expediente: el
        baseline no caduca nunca como versión y la tabla crecería sin fin.

        Returns:
            Filas enviadas.
        """
        with connect() as c:
            c.execute(
                "DELETE FROM predicciones_baja_sombra s WHERE s.model_version <> ALL(%s) "
                "OR NOT EXISTS (SELECT 1 FROM predicciones_baja p "
                "               WHERE p.licitacion_id = s.licitacion_id)",
                ([model_version, *conservar],),
            )
            if filas:
                c.executemany(
                    "INSERT INTO predicciones_baja_sombra "
                    "(licitacion_id, model_version, p10, p50, p90, prob_sin_baja, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (licitacion_id, model_version) DO UPDATE SET "
                    "p10=excluded.p10, p50=excluded.p50, p90=excluded.p90, "
                    "prob_sin_baja=excluded.prob_sin_baja, computed_at=excluded.computed_at",
                    [(f[0], model_version, *f[1:], computed_at) for f in filas],
                )
        return len(filas)

    def contar_baja_de_corrida(self, computed_at: str) -> int:
        """Filas **agregadas** de ``predicciones_baja`` escritas por una corrida.

        Es la verificación que :meth:`estado` no puede dar: «hay filas
        recientes» no distingue la corrida de hoy de la de ayer cuando el cron
        de Actions arranca con horas de retraso variable (entre las 08:05 y las
        19:29 UTC con el mismo ``30 7 * * *``, 2026-08/09). Todas las filas de
        una pasada comparten ``computed_at`` —``services.ml.scoring`` lo fija
        una vez por batch—, así que contar por ese valor exacto dice si lo que
        el batch reportó está de verdad en la BD.
        """
        with connect_read() as c:
            row = c.execute(
                "SELECT COUNT(*) FROM predicciones_baja "
                "WHERE computed_at = %s AND lote_numero IS NULL",
                (computed_at,),
            ).fetchone()
        return int(row[0] or 0) if row else 0

    def guardar_retencion(
        self,
        filas: list[tuple[str, int, float, float, int | None, str]],
        *,
        computed_at: str,
    ) -> dict[str, int]:
        """Upsert de ``predicciones_retencion`` y purga de lo que la corrida no tocó.

        Cada fila es ``(licitacion_id, empresa_id, prob_retencion,
        riesgo_cambio, model_version, computed_at)``, una por expediente y
        empresa adjudicataria (clave desde v175); ``model_version`` es
        ``None`` cuando la sirve el baseline. ``computed_at`` es el de la
        corrida, el mismo que llevan sus filas.

        La purga va en la misma transacción que el upsert. El upsert nunca
        borra, así que un vencimiento que salía de la población —venció, se le
        movió la fecha de fin, o se dejó de puntuar— conservaba para siempre la
        última cifra que se le calculó (el 2026-09-24 la tabla tenía 3.443 filas
        para 3.003 vencimientos puntuados). Se borra todo lo que tenga
        ``computed_at`` anterior al de esta corrida: lo vigente se acaba de
        reescribir con el suyo.

        Con ``filas`` vacía no se toca nada: una corrida que no produjo filas no
        sabe qué sobra, y purgar ahí vaciaría la tabla.

        Vive aquí y no en ``services.ml.scoring``, donde estaba el upsert
        duplicado en las dos ramas (modelo y baseline): la purga es SQL nuevo,
        y el SQL nuevo solo nace en ``db/`` (ADR-022).

        Returns:
            ``{"escritas": n, "purgadas": m}``.
        """
        if not filas:
            return {"escritas": 0, "purgadas": 0}
        with connect() as c:
            c.executemany(
                "INSERT INTO predicciones_retencion "
                "(licitacion_id, empresa_id, prob_retencion, riesgo_cambio, "
                " model_version, computed_at) VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (licitacion_id, empresa_id) DO UPDATE SET "
                "prob_retencion = excluded.prob_retencion, "
                "riesgo_cambio = excluded.riesgo_cambio, "
                "model_version = excluded.model_version, "
                "computed_at = excluded.computed_at",
                filas,
            )
            cur = c.execute(
                "DELETE FROM predicciones_retencion WHERE computed_at < %s",
                (computed_at,),
            )
            purgadas = int(getattr(cur, "rowcount", 0) or 0)
        return {"escritas": len(filas), "purgadas": purgadas}

    def registrar_retencion(
        self, filas: list[tuple[str, int, float, float, int | None, str]]
    ) -> None:
        """Guarda en el histórico (v201) las predicciones que aún no están.

        Recibe las mismas filas que :meth:`guardar_retencion`. Solo entra la
        primera de cada expediente, empresa y versión, así que repetir la
        corrida no cambia nada. El baseline va con versión 0.

        Lo que ya está se quita antes de enviar: cada noche son las mismas
        decenas de miles de filas, y casi ninguna es nueva.
        """
        if not filas:
            return
        with connect() as c:
            ya = {
                (str(lic), int(emp), int(ver))
                for lic, emp, ver in c.execute(
                    "SELECT licitacion_id, empresa_id, model_version "
                    "FROM predicciones_retencion_historico WHERE model_version = ANY(%s)",
                    (sorted({f[4] or 0 for f in filas}),),
                ).fetchall()
            }
            filas = [f for f in filas if (f[0], f[1], f[4] or 0) not in ya]
            if not filas:
                return
            c.executemany(
                "INSERT INTO predicciones_retencion_historico "
                "(licitacion_id, empresa_id, model_version, prob_retencion, computed_at) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (licitacion_id, empresa_id, model_version) DO NOTHING",
                [(lic, emp, version or 0, prob, en) for lic, emp, prob, _, version, en in filas],
            )

    def historico_retencion(self, licitacion_ids: list[str]) -> list[RetencionHistoricaRow]:
        """Predicciones guardadas de esos expedientes, de la más antigua a la más reciente."""
        if not licitacion_ids:
            return []
        with connect_read() as c:
            cur = c.execute(
                "SELECT licitacion_id, empresa_id, model_version, prob_retencion, computed_at "
                "FROM predicciones_retencion_historico WHERE licitacion_id = ANY(%s) "
                "ORDER BY computed_at",
                (licitacion_ids,),
            )
            return typed_rows(RetencionHistoricaRow, rows_to_dicts(cur))

    # ── Lecturas por lote (S3.1) ─────────────────────────────────────────────
    # El expediente no es la unidad sobre la que se puja: el lote lo es
    # (``v86``). Estas tres lecturas son las que necesita
    # ``services.ml.scoring.prediccion_baja`` para servir un lote, y viven aquí
    # —y no como SQL inline en el servicio— porque son SQL nuevo (ADR-022: la
    # whitelist TID251 de ``services/`` solo puede encoger).

    def lote_de(self, licitacion_id: str, lote_id: int) -> LoteRow | None:
        """El lote ``lote_id`` **si pertenece** a ``licitacion_id``, o ``None``.

        La pertenencia va en el mismo WHERE que la búsqueda (mismo criterio que
        ``PursuitRepository.lote_by_id``): sin ella se serviría la predicción
        del lote de otro expediente a quien pidiera el id equivocado.
        """
        with connect_read() as c:
            rows = typed_rows(
                LoteRow,
                rows_to_dicts(
                    c.execute(
                        "SELECT id, numero, importe FROM lotes WHERE id = %s AND licitacion_id = %s",
                        (lote_id, licitacion_id),
                    )
                ),
            )
        return rows[0] if rows else None

    def prediccion_materializada(
        self, licitacion_id: str, lote_numero: str | None = None
    ) -> PrediccionRow | None:
        """La fila de ``predicciones_baja`` de ese lote, o la agregada.

        ``lote_numero=None`` pide **explícitamente** la fila del expediente
        entero (``lote_numero IS NULL``). La del lote solo existe si el batch
        por lote la materializó (``ML_BAJA_POR_LOTE``, v140); servir la del
        expediente para un lote es una aproximación declarada, no un dato del
        lote — quien la use tiene que decirlo (``prediccion_ambito`` en el DTO
        de la ruta).

        Por ``lote_numero`` y no por ``lotes.id``: el id se renumera en cada
        re-ingesta (cabecera de v140).
        """
        # Una rectificación puede dejar sin base comparable una predicción materializada.
        clausula = "lote_numero IS NULL"
        if lote_numero is not None:
            clausula = (
                "lote_numero = %s AND EXISTS (SELECT 1 FROM lotes lo "
                "WHERE lo.licitacion_id = predicciones_baja.licitacion_id "
                "AND lo.numero = predicciones_baja.lote_numero "
                "AND lo.importe_tipo = 'sin_iva' AND lo.importe > 0)"
            )
        parametros: tuple[object, ...] = (
            (licitacion_id,) if lote_numero is None else (licitacion_id, lote_numero)
        )
        with connect_read() as c:
            rows = typed_rows(
                PrediccionRow,
                rows_to_dicts(
                    c.execute(
                        "SELECT p10, p50, p90, model_version, computed_at, prob_sin_baja "
                        f"FROM predicciones_baja WHERE licitacion_id = %s AND {clausula}",
                        parametros,
                    )
                ),
            )
        return rows[0] if rows else None

    def predicciones_por_lote(self, licitacion_id: str) -> list[PrediccionDeLoteRow]:
        """Las predicciones **propias** de cada lote publicado del expediente.

        Es el desglose que sirve ``GET /licitaciones/{id}/prediccion-baja``
        junto a la cifra agregada. Solo filas que el batch materializó para un
        lote (``lote_numero`` no nulo): un lote sin fila propia no aparece, en
        vez de aparecer con la cifra del expediente — el desglose afirma «esto
        es lo que el modelo por lote dice de este lote», y rellenarlo con el
        agregado convertiría 30 copias de la misma cifra en un desglose.

        El ``JOIN`` con ``lotes`` por la clave de negocio re-resuelve el
        ``lote_id`` vigente (se renumera en cada re-ingesta, ver v140) y deja
        fuera las predicciones de lotes que ya no figuran publicados.
        """
        with connect_read() as c:
            return typed_rows(
                PrediccionDeLoteRow,
                rows_to_dicts(
                    c.execute(
                        "SELECT lo.id AS lote_id, p.lote_numero, p.p10, p.p50, p.p90, "
                        "       p.model_version, p.computed_at, p.prob_sin_baja "
                        "FROM predicciones_baja p "
                        "JOIN lotes lo ON lo.licitacion_id = p.licitacion_id "
                        "             AND lo.numero = p.lote_numero "
                        "WHERE p.licitacion_id = %s AND p.lote_numero IS NOT NULL "
                        "AND lo.importe_tipo = 'sin_iva' AND lo.importe > 0 "
                        "ORDER BY lo.id",
                        (licitacion_id,),
                    )
                ),
            )

    def baja_real_de_lote(self, licitacion_id: str, lote_id: int) -> BajaRealLote | None:
        """``{presupuesto, total_adjudicado}`` del lote, o ``None`` si no existe.

        A diferencia del agregado por expediente
        (``services.ml.scoring._baja_real``), aquí el denominador no admite
        discusión: es el importe **de ese lote**. Puede venir NULL —hay pliegos
        que no publican el importe lote a lote—, y entonces no hay baja que
        calcular: quien llama devuelve la predicción sin la realidad en vez de
        dividir por el presupuesto del expediente, que daría una baja diez
        veces menor de la real (ADR-014).

        ``total_adjudicado`` suma las adjudicaciones **de ese lote**: un lote
        puede repartirse entre varias empresas y cada una es una fila.
        """
        # S608 no aplica: el único fragmento interpolado es una constante de
        # este mismo paquete; los valores viajan como parámetros.
        sql = f"""
            SELECT lo.importe AS presupuesto,
                   (
                       SELECT SUM(a.importe_adjudicado)
                       FROM adjudicaciones a
                       WHERE a.lote_id = lo.id
                         AND a.licitacion_id = lo.licitacion_id
                         AND a.importe_adjudicado > 0
                         AND {exclude_duplicados_sql("a.licitacion_id")}
                   ) AS total_adjudicado
            FROM lotes lo
            WHERE lo.id = %s AND lo.licitacion_id = %s AND lo.importe_tipo = 'sin_iva'
        """
        with connect_read() as c:
            rows = typed_rows(BajaRealLote, rows_to_dicts(c.execute(sql, (lote_id, licitacion_id))))
        return rows[0] if rows else None

    def baja_real_de_expediente(self, licitacion_id: str) -> BajaRealExpediente | None:
        """``{presupuesto_efectivo, total_adjudicado}`` del expediente, o ``None``.

        Gemela por expediente de :meth:`baja_real_de_lote`, y la regla de
        denominador es la parte delicada. El modelo aprende y ``calibration.py``
        mide contra la de ``db.repositories.ml_dataset._sql_agregado``: si TODAS
        las adjudicaciones del expediente tienen ``lote_id`` resuelto, el
        presupuesto es la suma de los lotes **distintos** adjudicados (un lote
        ganado por dos empresas no cuenta su presupuesto dos veces); si alguna
        no lo tiene (datos anteriores a v65_lotes), ``licitaciones.importe``.
        Dividir siempre entre ``licitaciones.importe`` hacía que un expediente
        de tres lotes con dos adjudicados enseñara una "baja real" del 61% junto
        a un intervalo entrenado contra el 22% de la porción adjudicada.

        Lo que **no** se importa del dataset son sus filtros de validez
        (universo ``technology_observed``, tolerancia de sobrecoste):
        seleccionan filas de entrenamiento, no filas que enseñar. Aplicarlos
        aquí convertiría en 404 expedientes reales por no ser aptos para
        entrenar.

        Estaba inline en ``services.ml.scoring._baja_real`` (whitelist TID251);
        la división sigue allí, que es lógica de dominio. ``None`` si el
        expediente no existe, no tiene importe o no tiene nada adjudicado.
        """
        # S608 no aplica: el único fragmento interpolado es una constante de
        # este mismo paquete; los valores viajan como parámetros.
        sql = f"""
            WITH adj AS (
                SELECT SUM(a.importe_adjudicado) AS total_adjudicado,
                       COUNT(*) AS n_adjudicaciones,
                       COUNT(a.lote_id) AS n_con_lote
                FROM adjudicaciones a
                WHERE a.licitacion_id = %s
                  AND a.importe_adjudicado > 0
                  AND {exclude_duplicados_sql("a.licitacion_id")}
            ),
            lotes_adjudicados AS (
                SELECT SUM(lo.importe) AS presupuesto_lotes
                FROM (
                    SELECT DISTINCT licitacion_id, lote_id
                    FROM adjudicaciones
                    WHERE licitacion_id = %s
                      AND lote_id IS NOT NULL
                      AND importe_adjudicado > 0
                ) d
                JOIN lotes lo ON lo.id = d.lote_id
                HAVING BOOL_AND(COALESCE(lo.importe_tipo = 'sin_iva', FALSE)
                                AND COALESCE(lo.importe, 0) > 0)
            )
            SELECT CASE
                       WHEN adj.n_adjudicaciones = adj.n_con_lote
                       THEN la.presupuesto_lotes
                       ELSE l.importe
                   END AS presupuesto_efectivo,
                   adj.total_adjudicado
            FROM adj
            JOIN licitaciones l ON l.id_externo = %s
            LEFT JOIN lotes_adjudicados la ON TRUE
            WHERE l.importe > 0 AND adj.total_adjudicado > 0
        """
        with connect_read() as c:
            rows = typed_rows(
                BajaRealExpediente,
                rows_to_dicts(c.execute(sql, (licitacion_id, licitacion_id, licitacion_id))),
            )
        return rows[0] if rows else None

    def purgar_cerradas(self, *, antes_de: str, tabla: str = "predicciones_baja") -> int:
        """Borra predicciones de expedientes cerrados antes de ``antes_de``.

        El upsert del batch nocturno nunca purga, así que la tabla crece de
        forma monótona: una vez que un expediente se cierra, su fila deja de
        actualizarse pero se queda para siempre — y el loader de la señal de
        margen la carga **entera** a un dict en cada refresco de caché.

        Criterio de "cerrado hace más de N días": estado terminal
        (``shared.estados.ESTADOS_CERRADOS``) y fecha de cierre anterior al
        corte. Como fecha de cierre se usa la última adjudicación del
        expediente y, si no tiene ninguna (anulados, agregados), la fecha
        límite o la de publicación. Los tres campos son TEXT en formato ISO, y
        la comparación lexicográfica sobre ``YYYY-MM-DD`` es la misma que usa
        el resto del esquema.

        Args:
            antes_de: Corte ``YYYY-MM-DD``; se borra lo cerrado **antes**.
            tabla: Una de las de :data:`_TABLAS_PURGABLES_POR_CIERRE` (hoy solo
                ``predicciones_baja``; ver la constante para el motivo).

        Returns:
            Número de filas borradas.

        Raises:
            ValueError: Si ``tabla`` no admite este criterio de purga.
        """
        if tabla not in _TABLAS_PURGABLES_POR_CIERRE:
            raise ValueError(f"Tabla no purgable por cierre: {tabla!r}")
        marcadores = ", ".join(["%s"] * len(ESTADOS_CERRADOS))
        # Tabla y marcadores se generan aquí (whitelist + longitud de una
        # constante del módulo); los valores viajan como parámetros.
        sql = f"""
            DELETE FROM {tabla}
            WHERE licitacion_id IN (
                SELECT p.licitacion_id
                FROM {tabla} p
                JOIN licitaciones l ON l.id_externo = p.licitacion_id
                LEFT JOIN (
                    SELECT licitacion_id, MAX(fecha_adjudicacion) AS fecha_cierre
                    FROM adjudicaciones
                    GROUP BY licitacion_id
                ) a ON a.licitacion_id = p.licitacion_id
                WHERE l.estado IN ({marcadores})
                  AND COALESCE(
                          substr(a.fecha_cierre, 1, 10),
                          substr(l.fecha_limite, 1, 10),
                          substr(l.fecha_publicacion, 1, 10)
                      ) < %s
            )
        """
        with connect() as c:
            cur = c.execute(sql, (*ESTADOS_CERRADOS, antes_de))
            borradas = int(getattr(cur, "rowcount", 0) or 0)
            c.commit()
        return borradas

    def purgar_sin_adjudicar(self, *, antes_de: str) -> int:
        """Borra predicciones de baja de licitaciones muertas sin adjudicar.

        Complementa a :meth:`purgar_cerradas`, que solo ve estados terminales.
        Una licitación sin ninguna adjudicación y sin estado terminal cuya fecha
        de referencia (plazo de ofertas o publicación,
        ``db.sql_fragments.fecha_referencia_abierta_sql``) es anterior a
        ``antes_de`` ya no entra en la población del batch
        (``MlDatasetRepository.licitaciones_abiertas``), así que su fila no se
        vuelve a refrescar nunca: sin esta purga se quedaba para siempre con la
        cifra de la última noche en que contó como abierta, y la señal de margen
        la seguía cargando entera.

        Mismo criterio que el filtro de la población, en negativo: las filas sin
        ninguna de las dos fechas no se tocan, porque el filtro tampoco las
        excluye. Borra las agregadas y las de lote. No afecta a la calibración:
        sin adjudicación no hay par predicción↔realidad que perder.

        Args:
            antes_de: Corte ``YYYY-MM-DD``; lo de :func:`services.ml.features.
                corte_abiertas_vivas`, el mismo que fija la población.

        Returns:
            Número de filas borradas.
        """
        marcadores = ", ".join(["%s"] * len(ESTADOS_CERRADOS))
        referencia = fecha_referencia_abierta_sql("l")
        # Marcadores y fragmento se generan aquí (longitud de una constante del
        # módulo y un fragmento constante); los valores viajan como parámetros.
        sql = f"""
            DELETE FROM predicciones_baja
            WHERE licitacion_id IN (
                SELECT p.licitacion_id
                FROM predicciones_baja p
                JOIN licitaciones l ON l.id_externo = p.licitacion_id
                WHERE COALESCE(l.estado, '') NOT IN ({marcadores})
                  AND NOT EXISTS (
                      SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo
                  )
                  AND {referencia} < %s
            )
        """
        with connect() as c:
            cur = c.execute(sql, (*ESTADOS_CERRADOS, antes_de))
            borradas = int(getattr(cur, "rowcount", 0) or 0)
        return borradas
