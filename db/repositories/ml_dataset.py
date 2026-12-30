"""Lecturas del dataset de los modelos de ML: baja predictiva y clasificadores.

Todo el SQL del dataset de ``services/ml/`` y de ``scraper/`` vive aquí
(ADR-022: el SQL solo existe en ``db/``). Antes estaba inline en
``services/ml/features.py``, ``services/ml/calibration.py``,
``services/ml/classifier_training.py`` y ``services/ml/tech_classifier.py``, todos en la
whitelist congelada del ratchet TID251 -- moverlo la encoge, que es la única
dirección permitida.

El módulo tiene dos mitades que no comparten SQL pero sí motivo:

- **Baja predictiva** (la clase :class:`MlDatasetRepository`): pares
  presupuesto↔adjudicado por expediente o por lote.
- **Clasificadores de texto** (las funciones de módulo del final): la
  población de entrenamiento y de scoring del clasificador SAP binario y del
  multi-tecnología. Son funciones y no métodos porque no comparten estado con
  el repositorio de baja; ``db/*.py`` y ``db/repositories/*`` son el mismo
  estrato (AGENTS.md §3.10) y no se convierte una cosa en la otra por estilo.

**La unidad por defecto es el expediente, no el lote.** Una licitación
multi-lote tiene varias filas en ``adjudicaciones``; en el camino agregado se
juntan en una sola observación antes de dividir. El motivo es que las tres
superficies que consumen esto hablaban de granularidades distintas:

- entrenamiento: una fila por adjudicación (baja del lote contra su lote),
- ``predicciones_baja``: PK ``licitacion_id``, una predicción por expediente,
- ``calibration.py``: baja realizada agregada por expediente.

Con el agregado, las tres miden lo mismo y la cobertura empírica del intervalo
pasa a ser comparable con la nominal.

**La variante por lote existe desde v86 pero NO es el default.** El lote es la
unidad sobre la que se puja, así que una cifra por expediente de 30 lotes es
menos accionable que 30 cifras; pero sustituir el agregado está condicionado a
medir antes el ``mae_p50`` por lote contra el agregado actual, y esa medida
requiere Postgres con histórico. :meth:`~MlDatasetRepository.pares_baja_por_lote`
y :meth:`~MlDatasetRepository.calibracion_baja_por_lote` son la instrumentación
que hace posible esa comparación (ver ``services.ml.calibration`` y
``scripts/comparar_baja_por_lote.py``); hasta que diga que el lote mejora, el
agregado se queda. Desde v140 ``predicciones_baja`` guarda además filas por
lote (``lote_numero`` no nulo) cuando el batch las materializa
(``ML_BAJA_POR_LOTE``): toda lectura **agregada** de esa tabla filtra
``lote_numero IS NULL``, o contaría cada expediente una vez por lote.

Denominador del target -- la regla está en :func:`_sql_agregado`:

- si **todas** las adjudicaciones del expediente tienen ``lote_id`` resuelto
  (v65_lotes), el presupuesto es la suma de los lotes **distintos**
  adjudicados: un lote adjudicado a dos empresas no debe contar su
  presupuesto dos veces. Sin la base sin IVA de todos ellos se descarta la fila;
- si alguna no lo tiene (datos anteriores a v65), cae a ``l.importe``, que es
  el denominador correcto de la comparación agregada.

Un expediente parcialmente adjudicado da así la baja de la porción adjudicada,
no una baja inflada contra el presupuesto total.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict, cast

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from db.repositories.feedback import FUENTE_REVISION_TI, FUENTES_HUMANAS
from db.sql_fragments import (
    BASE_DEL_EXPEDIENTE_SQL,
    CON_PUJA_SQL,
    IMPORTE_ES_BASE_SQL,
    SUELO_PRECIO_UNITARIO,
    TECHNOLOGY_OBSERVED_SQL,
    TOLERANCIA_SOBRECOSTE,
    UNIVERSO_NEGATIVOS_SEMBRADOS,
    UNIVERSOS_RETIRADOS,
    UNIVERSOS_TECNOLOGICOS,
    exclude_duplicados_sql,
    fecha_referencia_abierta_sql,
)
from shared.dates import ANIO_MINIMO_PLAUSIBLE

# Exclusión de duplicados cross-fuente. Era una copia literal de la subconsulta
# —``db/`` no podía depender de ``services/`` (ADR-024)—; desde que la
# definición canónica vive en ``db/sql_fragments.py`` se compone desde allí.
# Sigue siendo constante de módulo porque las cuatro consultas de este fichero
# la interpolan sobre el mismo alias. Solo excluye duplicados ``confirmed``;
# los ``pending`` cuentan hasta que un humano los confirme.
_NO_DUPLICADOS = exclude_duplicados_sql("a.licitacion_id")

_UNIVERSO = TECHNOLOGY_OBSERVED_SQL

# Una adjudicación sin lote se mide contra el expediente entero: solo si su importe es la
# base y no publica dos lotes o más. Como en toda baja que se enseña (ADR-049); solo sale
# del target, el scoring de abiertas no cambia.
_CONTRA_EL_EXPEDIENTE = f"({IMPORTE_ES_BASE_SQL} AND COALESCE(lp.n_lotes, 0) < 2)"

# Par presupuesto↔adjudicado que mide una baja de verdad. Lo comparten los dos
# datasets, y con ellos el entrenamiento, el baseline y la calibración.
_PAR_COMPARABLE = (
    "t.presupuesto_efectivo > 0 "
    f"AND t.total_adjudicado <= t.presupuesto_efectivo * {TOLERANCIA_SOBRECOSTE} "
    f"AND t.total_adjudicado > t.presupuesto_efectivo * {SUELO_PRECIO_UNITARIO}"
)

# Primer día plausible de una ``fecha_adjudicacion`` (``shared.dates``, C4.4).
# Desde C4.4 el conector de PSCP corta en origen el ``1899-12-30`` —el cero de
# la epoch de Excel, o sea una celda vacía—, pero las filas ya escritas siguen
# en ``adjudicaciones`` y el conector no puede verlas. Sin este corte ganaban el
# ``LEAST`` de ``fecha_anchor`` y entraban en el train de **todos** los folds con
# los acumuladores vacíos, alimentándolos como si precedieran a todo el
# histórico. Aquí se tratan igual que en el conector: como una adjudicación sin
# fecha, que es lo que son, y que ya estaba fuera del dataset por el
# ``fecha_adjudicacion IS NOT NULL``. Va como parámetro (no interpolado) y es
# un umbral de *plausibilidad* distinto del ``_ANIO_MINIMO`` del parser de
# ``services/ml/features.py``, que no se toca.
_FECHA_ADJ_MINIMA = f"{ANIO_MINIMO_PLAUSIBLE:04d}-01-01"


def _filtro_fecha_adj(columna: str, hasta: str | None) -> tuple[str, list[Any]]:
    """Cláusulas ``AND`` sobre la fecha de adjudicación: plausible y ``<= hasta``.

    Un ``>=`` también descarta los NULL, que es lo que ya hacía el ``<= hasta``
    cuando había corte: las subconsultas de lotes dejan de contar una
    adjudicación sin fecha que la CTE principal nunca vio.
    """
    sql = f" AND {columna} >= %s"
    params: list[object] = [_FECHA_ADJ_MINIMA]
    if hasta:
        sql += f" AND {columna} <= %s"
        params.append(hasta)
    return sql, params


def _filtro_abiertas_vivas(desde: str | None) -> tuple[str, list[Any]]:
    """Cláusula ``AND`` que deja fuera las abiertas muertas antes de ``desde``.

    Compara la fecha de referencia de la licitación (fin del plazo de ofertas
    o, si falta, publicación: :func:`db.sql_fragments.fecha_referencia_abierta_sql`)
    con el corte. Las que no traen ninguna de las dos fechas **se quedan**: es
    el complemento exacto de ``PrediccionesRepository.purgar_sin_adjudicar``,
    que tampoco las toca, y una población que las descartara dejaría sus filas
    de predicción sin refrescar y sin purgar. Sin ``desde``, cadena vacía.
    """
    if not desde:
        return "", []
    referencia = fecha_referencia_abierta_sql("l")
    return f" AND ({referencia} IS NULL OR {referencia} >= %s)", [desde]


def _sql_agregado(hasta: str | None) -> tuple[str, list[Any]]:
    """SQL de una fila por expediente adjudicado, con su presupuesto efectivo.

    ``hasta`` filtra por fecha de adjudicación **dentro de las agregaciones**:
    si se filtrase por fuera, un expediente con un lote adjudicado después del
    corte incluiría ese importe en la suma y el target vería el futuro.

    Devuelve ``(sql, params)``; el SELECT resultante expone ``fecha_anchor``,
    el instante desde el que se miran las features históricas: la fecha de
    publicación, **acotada** a no superar la de adjudicación. ``LEAST`` ignora
    NULLs, así que resuelve de una vez el respaldo (publicación ausente) y el
    tope: si una fila trae publicación posterior a su adjudicación --error de
    fuente-- el ancla cae en la adjudicación y el acumulador nunca puede
    incorporar el resultado de la propia fila antes de leerla, que es la
    garantía anti-fuga de ``services.ml.features``.
    """
    filtro_adj, params = _filtro_fecha_adj("a.fecha_adjudicacion", hasta)
    filtro_lote, params_lote = _filtro_fecha_adj("fecha_adjudicacion", hasta)
    params.extend(params_lote)

    sql = f"""
        WITH adj AS (
            SELECT a.licitacion_id AS lic_id,
                   SUM(a.importe_adjudicado) AS total_adjudicado,
                   COUNT(*) AS n_adjudicaciones,
                   COUNT(a.lote_id) AS n_con_lote,
                   MAX(a.fecha_adjudicacion) AS fecha_adjudicacion,
                   AVG(a.n_ofertas_recibidas::float) AS n_ofertas_media
            FROM adjudicaciones a
            WHERE a.importe_adjudicado > 0
              AND a.fecha_adjudicacion IS NOT NULL
              AND {_NO_DUPLICADOS}{filtro_adj}
            GROUP BY a.licitacion_id
        ),
        lotes_adjudicados AS (
            SELECT d.licitacion_id AS lic_id, SUM(lo.importe) AS presupuesto_lotes
            FROM (
                SELECT DISTINCT licitacion_id, lote_id
                FROM adjudicaciones
                WHERE lote_id IS NOT NULL AND importe_adjudicado > 0{filtro_lote}
            ) d
            JOIN lotes lo ON lo.id = d.lote_id
            GROUP BY d.licitacion_id
            HAVING BOOL_AND(COALESCE(lo.importe_tipo = 'sin_iva', FALSE)
                            AND COALESCE(lo.importe, 0) > 0)
        ),
        lotes_publicados AS (
            SELECT licitacion_id AS lic_id, COUNT(*) AS n_lotes
            FROM lotes GROUP BY licitacion_id
        )
        SELECT * FROM (
            SELECT l.id_externo,
                   adj.fecha_adjudicacion,
                   LEAST(substr(l.fecha_publicacion, 1, 10),
                         substr(adj.fecha_adjudicacion, 1, 10)) AS fecha_anchor,
                   l.fecha_publicacion, l.fecha_limite,
                   l.organo_contratacion AS organo,
                   l.cpv, l.ccaa, l.provincia, l.tipo_contrato, l.fuente,
                   l.importe, l.duracion_valor, l.duracion_unidad,
                   l.procedimiento, l.tramitacion, l.peso_precio_pct,
                   COALESCE(lp.n_lotes, 0) AS n_lotes,
                   adj.total_adjudicado, adj.n_ofertas_media,
                   CASE
                       WHEN adj.n_adjudicaciones = adj.n_con_lote
                       THEN la.presupuesto_lotes
                       WHEN {_CONTRA_EL_EXPEDIENTE}
                       THEN {BASE_DEL_EXPEDIENTE_SQL}
                   END AS presupuesto_efectivo
            FROM adj
            JOIN licitaciones l ON l.id_externo = adj.lic_id
            LEFT JOIN lotes_adjudicados la ON la.lic_id = adj.lic_id
            LEFT JOIN lotes_publicados lp ON lp.lic_id = adj.lic_id
            WHERE l.importe > 0 AND {_UNIVERSO} AND {CON_PUJA_SQL}
        ) t
        WHERE {_PAR_COMPARABLE}
    """  # Interpola solo fragmentos constantes del módulo; los valores van con %s.
    return sql, params


def _sql_por_lote(hasta: str | None) -> tuple[str, list[Any]]:
    """SQL de una fila por **lote adjudicado**, con el presupuesto de ese lote.

    Misma estructura y mismos filtros que :func:`_sql_agregado` (duplicados
    confirmados fuera, universo tecnológico, tolerancia de sobrecoste, corte
    ``hasta`` aplicado *dentro* de las agregaciones para no ver el futuro), y
    la misma columna ``fecha_anchor`` con su garantía anti-fuga. Lo que cambia
    es la clave y el denominador:

    - ``lote_id IS NOT NULL`` -> una fila por ``(expediente, lote)``, con
      denominador ``lotes.importe``. Un lote adjudicado a dos empresas suma sus
      importes en una única fila: son dos adjudicatarios de la misma unidad de
      compra, no dos observaciones.
    - ``lote_id IS NULL`` -> una sola fila por expediente con denominador
      ``licitaciones.importe``. Es el caso de lote único (o de datos anteriores
      a v65_lotes, donde el parser no resolvía el lote): el expediente **es** la
      unidad de puja, y por eso la clave admite lote NULL, igual que el único
      parcial ``uq_pred_baja_expediente`` de v140.

    El caso mixto —expediente con algunas adjudicaciones con lote resuelto y
    otras sin él— descarta las filas sin lote en vez de darles un denominador.
    ``licitaciones.importe`` ahí es el presupuesto del expediente **entero**,
    ya contado por las filas con lote: usarlo produciría una baja fantasma
    contra un presupuesto que no le corresponde. Es el mismo razonamiento que
    ``_sql_agregado`` aplica con ``n_adjudicaciones = n_con_lote``, resuelto
    aquí por fila en vez de por expediente.

    Una fila **con** lote se exige con ``lo.importe > 0``: un lote sin
    presupuesto publicado no tiene denominador propio y no puede entrar en el
    dataset por lote.
    """
    filtro_adj, params = _filtro_fecha_adj("a.fecha_adjudicacion", hasta)
    filtro_mixto, params_mixto = _filtro_fecha_adj("fecha_adjudicacion", hasta)
    params.extend(params_mixto)

    sql = f"""
        WITH adj AS (
            SELECT a.licitacion_id AS lic_id,
                   a.lote_id AS lote_id,
                   SUM(a.importe_adjudicado) AS total_adjudicado,
                   MAX(a.fecha_adjudicacion) AS fecha_adjudicacion,
                   AVG(a.n_ofertas_recibidas::float) AS n_ofertas_media
            FROM adjudicaciones a
            WHERE a.importe_adjudicado > 0
              AND a.fecha_adjudicacion IS NOT NULL
              AND {_NO_DUPLICADOS}{filtro_adj}
            GROUP BY a.licitacion_id, a.lote_id
        ),
        con_algun_lote AS (
            SELECT DISTINCT licitacion_id AS lic_id
            FROM adjudicaciones
            WHERE lote_id IS NOT NULL AND importe_adjudicado > 0{filtro_mixto}
        ),
        lotes_publicados AS (
            SELECT licitacion_id AS lic_id, COUNT(*) AS n_lotes
            FROM lotes GROUP BY licitacion_id
        )
        SELECT * FROM (
            SELECT l.id_externo,
                   adj.lote_id,
                   lo.numero AS lote_numero,
                   adj.fecha_adjudicacion,
                   LEAST(substr(l.fecha_publicacion, 1, 10),
                         substr(adj.fecha_adjudicacion, 1, 10)) AS fecha_anchor,
                   l.fecha_publicacion, l.fecha_limite,
                   l.organo_contratacion AS organo,
                   -- El CPV del lote cuando existe: en un expediente mixto
                   -- (obra + mantenimiento) el CPV del expediente es el del
                   -- conjunto y no describe la unidad que se puja.
                   COALESCE(lo.cpv, l.cpv) AS cpv,
                   l.ccaa, l.provincia, l.tipo_contrato, l.fuente,
                   l.importe, l.duracion_valor, l.duracion_unidad,
                   l.procedimiento, l.tramitacion, l.peso_precio_pct,
                   -- El tamaño **de la unidad que se puja**, conocido al
                   -- publicar: es la feature de importe del modelo por lote
                   -- (``services.ml.features``). ``importe`` sigue siendo el
                   -- del expediente para no cambiar el contrato de la columna.
                   lo.importe AS importe_lote,
                   COALESCE(lp.n_lotes, 0) AS n_lotes,
                   adj.total_adjudicado, adj.n_ofertas_media,
                   CASE WHEN adj.lote_id IS NOT NULL THEN lo.importe
                        ELSE {BASE_DEL_EXPEDIENTE_SQL} END AS presupuesto_efectivo
            FROM adj
            JOIN licitaciones l ON l.id_externo = adj.lic_id
            LEFT JOIN lotes lo ON lo.id = adj.lote_id
            LEFT JOIN lotes_publicados lp ON lp.lic_id = adj.lic_id
            WHERE l.importe > 0 AND {_UNIVERSO} AND {CON_PUJA_SQL}
              AND (
                  (adj.lote_id IS NOT NULL AND lo.importe_tipo = 'sin_iva' AND lo.importe > 0)
                  OR (adj.lote_id IS NULL AND {_CONTRA_EL_EXPEDIENTE} AND NOT EXISTS (
                          SELECT 1 FROM con_algun_lote cal WHERE cal.lic_id = adj.lic_id
                      ))
              )
        ) t
        WHERE {_PAR_COMPARABLE}
    """  # Interpola solo fragmentos constantes del módulo; los valores van con %s.
    return sql, params


# Predicción aplicable a una fila del dataset por lote: la del lote exacto si
# el batch la materializó, y si no la del expediente. El ``ORDER BY`` ordena
# false < true, así que la específica gana a la agregada; ``LIMIT 1`` garantiza
# que un expediente con predicción por lote Y agregada no cuente dos veces.
#
# El emparejamiento va por ``lote_numero`` (la clave de negocio que v140
# persiste), no por ``lotes.id``: la re-ingesta que trae la adjudicación
# renumera los lotes, y un JOIN por id no encontraría nunca la predicción que
# se hizo con el expediente abierto.
#
# Mientras el batch no materialice filas por lote (``ML_BAJA_POR_LOTE``
# apagado), TODAS las filas caen en la rama agregada: eso no es un apaño, es
# exactamente la medida que pide el gate — el modelo actual evaluado a
# granularidad de lote, el número contra el que se compara el modelo por lote.
_PREDICCION_APLICABLE = """
    SELECT p.p10, p.p50, p.p90, p.lote_numero, p.model_version
    FROM predicciones_baja p
    WHERE p.licitacion_id = pl.id_externo
      AND (p.lote_numero = pl.lote_numero OR p.lote_numero IS NULL)
    ORDER BY (p.lote_numero IS NULL)
    LIMIT 1
"""

# Agregados de calibración, medidos a la vez sobre el total y sobre cada
# régimen de serving. ``GROUPING(es_baseline)`` marca la fila del total, que así
# sale exacto en el mismo viaje en vez de recomponerse ponderando en Python.
_AGREGADOS_CALIBRACION = """
    GROUPING(es_baseline) AS es_total,
    es_baseline,
    COUNT(*) AS n,
    AVG(CASE WHEN realizada BETWEEN p10 AND p90 THEN 1.0 ELSE 0.0 END) AS cobertura,
    AVG(ABS(realizada - p50)) AS mae,
    AVG(realizada - p50) AS sesgo,
    AVG(CASE WHEN realizada > p50 THEN 1.0 ELSE 0.0 END) AS sobre_p50,
    AVG(CASE WHEN realizada < p50 THEN 1.0 ELSE 0.0 END) AS bajo_p50,
    AVG(CASE WHEN realizada > p90 THEN 1.0 ELSE 0.0 END) AS fallo_superior
"""


class MedidaSombra(TypedDict):
    """Una fila de :meth:`MlDatasetRepository.calibracion_baja_sombra`."""

    model_version: int
    n: int
    cobertura: float | None
    fallo_inferior: float | None
    fallo_inferior_con_empates: float | None
    fallo_superior: float | None
    fallo_superior_con_empates: float | None
    mae: float | None
    mae_mismos_pares: float | None
    mae_servido: float | None


class ComparacionServida(TypedDict):
    """La versión activa frente a otra sobre los mismos desenlaces reales."""

    #: Versión con la que se compara; 0 es el baseline.
    alternativa: int
    n: int
    perdida_activa: float
    perdida_alternativa: float
    #: De la diferencia emparejada, no de cada pérdida por su cuenta.
    error_estandar: float


# Medidas de ``_AGREGADOS_CALIBRACION``, en el orden en que salen tras las tres
# primeras columnas (``es_total``, ``es_baseline``, ``n``).
_MEDIDAS_CALIBRACION = ("cobertura", "mae", "sesgo", "sobre_p50", "bajo_p50", "fallo_superior")
_SIN_DATOS: dict[str, Any] = {"n": 0, **dict.fromkeys(_MEDIDAS_CALIBRACION)}


#: Medidas del total más ``por_regimen``, con un bloque igual por régimen.
#: ``Any``: mezcla cifras y bloques anidados; el DTO de la ruta los valida.
MedidaCalibracion = dict[str, Any]


def _por_regimen(filas: list[Any], con_lote: bool = False) -> MedidaCalibracion:
    """Descompone un GROUPING SET en total + un bloque por régimen de serving.

    Un solo número que promedie los intervalos que sirvió el modelo con los que
    sirvió el baseline no describe a ninguno de los dos: el modelo conformaliza
    su intervalo y el baseline el suyo, con anchuras distintas, así que la
    mezcla depende de en qué proporción se sirvió cada uno y no de si alguno
    está bien calibrado. El total se conserva —es lo que el usuario tiene
    servido, venga de donde venga— y el desglose es lo que permite **atribuir**
    una degradación en vez de solo detectarla.
    """
    total = dict(_SIN_DATOS)
    regimenes: dict[str, dict[str, Any]] = {
        "modelo": dict(_SIN_DATOS),
        "baseline": dict(_SIN_DATOS),
    }
    if con_lote:
        total["n_prediccion_por_lote"] = 0
        for bloque in regimenes.values():
            bloque["n_prediccion_por_lote"] = 0

    for fila in filas:
        medido: dict[str, Any] = {
            "n": int(fila[2] or 0),
            **{
                clave: float(fila[i]) if fila[i] is not None else None
                for i, clave in enumerate(_MEDIDAS_CALIBRACION, start=3)
            },
        }
        if con_lote:
            medido["n_prediccion_por_lote"] = int(fila[3 + len(_MEDIDAS_CALIBRACION)] or 0)
        if fila[0]:  # GROUPING(es_baseline) = 1 → la fila agregada
            total = medido
        else:
            regimenes["baseline" if fila[1] else "modelo"] = medido

    return {**total, "por_regimen": regimenes}


class MlDatasetRepository:
    """Repositorio read-only del dataset de baja. No escribe nada."""

    def pares_baja_agregada(self, hasta: str | None = None) -> list[dict[str, Any]]:
        """Un expediente adjudicado por fila, en orden de fecha ancla.

        El orden (``fecha_anchor`` asc) es el que consume
        ``services.ml.features``: procesa las filas en orden de publicación y
        alimenta los acumuladores con los eventos de adjudicación anteriores,
        de modo que ninguna fila ve información posterior a su publicación.
        """
        sql, params = _sql_agregado(hasta)
        sql += " ORDER BY t.fecha_anchor ASC, t.id_externo ASC"
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, params))

    def pares_baja_por_lote(self, hasta: str | None = None) -> list[dict[str, Any]]:
        """Un **lote adjudicado** por fila, en el mismo orden que el agregado.

        Gemela de :meth:`pares_baja_agregada` a la granularidad sobre la que se
        puja de verdad. Expone las mismas columnas más ``lote_id`` y
        ``lote_numero``, y con ``cpv`` resuelto al del lote cuando lo hay, para
        que un constructor de features pueda consumir cualquiera de las dos sin
        ramificar.

        El orden (``fecha_anchor`` asc) es el mismo contrato anti-fuga: los
        acumuladores históricos solo pueden haber visto adjudicaciones
        anteriores al ancla de la fila que están alimentando. Se desempata
        además por ``lote_id`` para que dos ejecuciones sobre los mismos datos
        devuelvan la misma secuencia -- sin ese desempate el orden de los lotes
        de un expediente lo decide el plan de ejecución, y un dataset de
        entrenamiento no reproducible es un modelo no reproducible.
        """
        sql, params = _sql_por_lote(hasta)
        sql += " ORDER BY t.fecha_anchor ASC, t.id_externo ASC, t.lote_id ASC NULLS FIRST"
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, params))

    def adjudicaciones_por_empresa(self, hasta: str | None = None) -> list[dict[str, Any]]:
        """Importe adjudicado por (expediente, empresa), en orden de adjudicación.

        Alimenta el HHI del segmento, que necesita la cuota de cada empresa y
        no sobreviviría a la agregación por expediente de
        :meth:`pares_baja_agregada`: atribuir todo el expediente a su
        adjudicatario principal distorsionaría la concentración medida.
        """
        filtro, params = _filtro_fecha_adj("a.fecha_adjudicacion", hasta)
        sql = f"""
            SELECT a.licitacion_id,
                   MAX(a.fecha_adjudicacion) AS fecha,
                   l.cpv, l.ccaa,
                   COALESCE(a.empresa_id::text, a.nombre) AS empresa,
                   SUM(a.importe_adjudicado) AS importe
            FROM adjudicaciones a
            JOIN licitaciones l ON l.id_externo = a.licitacion_id
            WHERE a.importe_adjudicado > 0
              AND a.fecha_adjudicacion IS NOT NULL
              AND {_UNIVERSO}
              AND {_NO_DUPLICADOS}{filtro}
            GROUP BY a.licitacion_id, l.cpv, l.ccaa, COALESCE(a.empresa_id::text, a.nombre)
            ORDER BY MAX(a.fecha_adjudicacion) ASC, a.licitacion_id ASC
        """  # Interpola solo fragmentos constantes del módulo; los valores van con %s.
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, params))

    def licitaciones_abiertas(
        self,
        *,
        estados_cerrados: tuple[str, ...],
        limit: int = 5000,
        desde: str | None = None,
    ) -> list[dict[str, Any]]:
        """Licitaciones sin adjudicación, para el batch de scoring.

        Expone las mismas columnas que :meth:`pares_baja_agregada` puede
        conocer antes de adjudicar (fechas, duración, lotes publicados,
        provincia): el camino de scoring tiene que poder construir exactamente
        las mismas features que el de entrenamiento.

        ``desde`` (``YYYY-MM-DD``) deja fuera los expedientes zombi: sin
        adjudicación ni estado terminal, pero con la fecha de referencia
        anterior al corte (:func:`_filtro_abiertas_vivas`). El 2026-09-24 al
        menos el 5% de las 4.414 «abiertas» era de 2019 o antes. Sin ``desde``,
        la población de siempre.
        """
        marcadores = ", ".join(["%s"] * len(estados_cerrados))
        vivas, params_vivas = _filtro_abiertas_vivas(desde)
        sql = f"""
            SELECT l.id_externo, l.organo_contratacion AS organo,
                   l.cpv, l.ccaa, l.provincia, l.tipo_contrato, l.fuente, l.importe,
                   l.fecha_publicacion, l.fecha_limite,
                   l.duracion_valor, l.duracion_unidad,
                   l.procedimiento, l.tramitacion, l.peso_precio_pct,
                   -- Subquery correlada, no un GROUP BY de toda `lotes`: esta
                   -- query devuelve como mucho `limit` filas y hay índice
                   -- (uq_lotes_licitacion_numero), así que cuesta N búsquedas
                   -- indexadas en vez de agregar la tabla entera.
                   (SELECT COUNT(*) FROM lotes lo WHERE lo.licitacion_id = l.id_externo)
                       AS n_lotes
            FROM licitaciones l
            WHERE l.importe > 0
              AND {_UNIVERSO}
              AND COALESCE(l.estado, '') NOT IN ({marcadores})
              AND NOT EXISTS (
                  SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo
              )
              AND {exclude_duplicados_sql("l.id_externo")}{vivas}
            ORDER BY l.fecha_publicacion DESC
            LIMIT %s
        """  # Marcadores y fragmentos se generan aquí; los valores van con %s.
        with connect_read() as c:
            return rows_to_dicts(
                c.execute(
                    sql,
                    (*estados_cerrados, *params_vivas, max(1, min(int(limit), 50_000))),
                )
            )

    def licitaciones_abiertas_por_lote(
        self,
        *,
        estados_cerrados: tuple[str, ...],
        limit: int = 5000,
        desde: str | None = None,
    ) -> list[dict[str, Any]]:
        """Un **lote** por fila de las licitaciones abiertas, para el batch por lote.

        Misma población que :meth:`licitaciones_abiertas` (mismos filtros de
        estado, universo, duplicados y, con ``desde``, zombis; ``limit`` acota
        **expedientes**, no lotes, para que activar el batch por lote no cambie
        qué expedientes se puntúan) y mismas columnas que
        :meth:`pares_baja_por_lote` puede conocer antes de adjudicar: ``cpv``
        resuelto al del lote e ``importe_lote``.

        Solo lotes con ``importe > 0``: es la condición con la que un lote
        entra en el dataset de entrenamiento por lote (sin presupuesto propio no
        hay denominador), y puntuar lo que el modelo nunca vio sería extrapolar.
        """
        marcadores = ", ".join(["%s"] * len(estados_cerrados))
        # Dentro de la CTE, antes de su LIMIT: fuera de ella el corte no
        # cambiaría qué expedientes entran, solo cuántos lotes quedan de ellos.
        vivas, params_vivas = _filtro_abiertas_vivas(desde)
        sql = f"""
            WITH abiertas AS (
                SELECT l.id_externo
                FROM licitaciones l
                WHERE l.importe > 0
                  AND {_UNIVERSO}
                  AND COALESCE(l.estado, '') NOT IN ({marcadores})
                  AND NOT EXISTS (
                      SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo
                  )
                  AND {exclude_duplicados_sql("l.id_externo")}{vivas}
                ORDER BY l.fecha_publicacion DESC
                LIMIT %s
            )
            SELECT l.id_externo, l.organo_contratacion AS organo,
                   COALESCE(lo.cpv, l.cpv) AS cpv,
                   l.ccaa, l.provincia, l.tipo_contrato, l.fuente, l.importe,
                   lo.importe AS importe_lote,
                   lo.id AS lote_id, lo.numero AS lote_numero,
                   l.fecha_publicacion, l.fecha_limite,
                   l.duracion_valor, l.duracion_unidad,
                   l.procedimiento, l.tramitacion, l.peso_precio_pct,
                   (SELECT COUNT(*) FROM lotes x WHERE x.licitacion_id = l.id_externo)
                       AS n_lotes
            FROM abiertas ab
            JOIN licitaciones l ON l.id_externo = ab.id_externo
            JOIN lotes lo ON lo.licitacion_id = l.id_externo
            WHERE lo.importe_tipo = 'sin_iva' AND lo.importe > 0
            ORDER BY l.fecha_publicacion DESC, l.id_externo, lo.numero
        """  # Marcadores y fragmentos se generan aquí; los valores van con %s.
        with connect_read() as c:
            return rows_to_dicts(
                c.execute(
                    sql,
                    (*estados_cerrados, *params_vivas, max(1, min(int(limit), 50_000))),
                )
            )

    def media_global_baja(self, defecto: float = 0.12, *, por_lote: bool = False) -> float:
        """Baja media del histórico, baseline sin modelo activo.

        Comparte la regla de denominador con el target de entrenamiento: el
        baseline y el modelo predicen la misma magnitud. ``por_lote`` la mide
        sobre el dataset por lote, que es la magnitud del modelo por lote.
        """
        sql, params = _sql_por_lote(None) if por_lote else _sql_agregado(None)
        envuelto = (
            "SELECT AVG((t2.presupuesto_efectivo - t2.total_adjudicado) "
            f"/ t2.presupuesto_efectivo) FROM ({sql}) t2"
        )
        with connect_read() as c:
            row = c.execute(envuelto, params).fetchone()
        return float(row[0]) if row and row[0] is not None else defecto

    def pares_baseline_resueltos(self, *, por_lote: bool = False) -> list[tuple[float, float]]:
        """``(p50_servido, baja_realizada)`` de los pares que sirvió el baseline.

        Solo filas con ``model_version IS NULL``: son exactamente las que
        produjo ``predecir_baseline``, y calibrar el baseline con intervalos que
        salieron del modelo mediría otra cosa.

        Devuelve el ``p50`` y **no** el intervalo almacenado, a propósito. El
        offset conformal tiene que medirse siempre contra el intervalo *crudo*
        de la regla (``services.ml.baja_model.intervalo_baseline``), que es
        reconstruible desde ``p50`` porque el offset nunca toca la mediana. Si
        se midiera contra el ``p10``/``p90`` ya guardados, cada noche se
        calcularía la corrección sobre un intervalo ya corregido: el score
        saldría ~0 y la anchura quedaría congelada en la de la primera pasada.

        Misma regla de denominador que el target de entrenamiento, por el mismo
        motivo que en :meth:`calibracion_baja`.

        Cada granularidad calibra su propio baseline: ``por_lote=False`` solo
        empareja filas agregadas (``lote_numero IS NULL``) con expedientes, y
        ``por_lote=True`` solo filas **de lote** con su lote adjudicado. Mezclar
        las dos mediría una anchura que no describe a ninguna.
        """
        if por_lote:
            sql, params = _sql_por_lote(None)
            union = "t2.id_externo = pb.licitacion_id AND pb.lote_numero = t2.lote_numero"
        else:
            sql, params = _sql_agregado(None)
            union = "t2.id_externo = pb.licitacion_id AND pb.lote_numero IS NULL"
        envuelto = f"""
            SELECT pb.p50 AS p50,
                   (t2.presupuesto_efectivo - t2.total_adjudicado)
                       / t2.presupuesto_efectivo AS realizada
            FROM predicciones_baja pb
            JOIN ({sql}) t2 ON {union}
            WHERE pb.model_version IS NULL
        """  # SQL propio del módulo; los valores van con %s.
        with connect_read() as c:
            filas = c.execute(envuelto, params).fetchall()
        return [
            (float(p50), float(realizada))
            for p50, realizada in filas
            if p50 is not None and realizada is not None
        ]

    def calibracion_baja(self) -> MedidaCalibracion:
        """Cobertura empírica, MAE y sesgo de ``predicciones_baja`` vs la realidad.

        La baja realizada se calcula con la **misma** regla que el target de
        entrenamiento, que es lo que hace comparable la cobertura empírica con
        la nominal. Antes esta query dividía siempre entre ``l.importe``
        mientras el entrenamiento usaba el presupuesto del lote: se medía una
        magnitud distinta de la que se entrenaba.
        """
        sql, params = _sql_agregado(None)
        envuelto = f"""
            WITH evaluadas AS (
                SELECT (pb.model_version IS NULL) AS es_baseline,
                       pb.p10 AS p10, pb.p50 AS p50, pb.p90 AS p90,
                       (t2.presupuesto_efectivo - t2.total_adjudicado)
                           / t2.presupuesto_efectivo AS realizada
                FROM predicciones_baja pb
                -- Solo la fila agregada: desde v140 puede haber además una
                -- por lote, y sin el filtro el expediente contaría N veces.
                JOIN ({sql}) t2 ON t2.id_externo = pb.licitacion_id
                               AND pb.lote_numero IS NULL
            )
            SELECT {_AGREGADOS_CALIBRACION}
            FROM evaluadas
            GROUP BY GROUPING SETS ((es_baseline), ())
        """  # SQL propio del módulo; los valores van con %s.
        with connect_read() as c:
            filas = c.execute(envuelto, params).fetchall()
        return _por_regimen(list(filas))

    def calibracion_baja_sombra(self) -> list[MedidaSombra]:
        """Calibración del candidato en sombra (v174), por versión.

        Mismos pares que :meth:`calibracion_baja` (misma regla de denominador),
        pero con la predicción que el candidato **habría** servido. Junto a la
        suya va la MAE de lo que sí se sirvió sobre exactamente los mismos
        expedientes (``mae_servido``): es la comparación que decide si activarlo,
        y sin el mismo conjunto de pares no compara nada. Las colas van por lado
        y con empates, como el gate de entrenamiento
        (``services.ml.baja_model.motivos_cobertura``).
        """
        sql, params = _sql_agregado(None)
        envuelto = f"""
            WITH evaluadas AS (
                SELECT s.model_version, s.p10, s.p50, s.p90,
                       pb.p50 AS p50_servido,
                       (t2.presupuesto_efectivo - t2.total_adjudicado)
                           / t2.presupuesto_efectivo AS realizada
                FROM predicciones_baja_sombra s
                JOIN ({sql}) t2 ON t2.id_externo = s.licitacion_id
                LEFT JOIN predicciones_baja pb ON pb.licitacion_id = s.licitacion_id
                                              AND pb.lote_numero IS NULL
                -- Solo candidatos: la tabla guarda además el baseline (0) y la
                -- versión anterior a la activa (`comparacion_baja_servida`).
                WHERE s.model_version > COALESCE(
                    (SELECT MAX(version) FROM model_versions
                     WHERE name = 'baja_model' AND is_active = 1), 0)
            )
            SELECT model_version,
                   COUNT(*) AS n,
                   AVG(CASE WHEN realizada BETWEEN p10 AND p90 THEN 1.0 ELSE 0.0 END)
                       AS cobertura,
                   AVG(CASE WHEN realizada < p10 THEN 1.0 ELSE 0.0 END) AS fallo_inferior,
                   AVG(CASE WHEN realizada <= p10 THEN 1.0 ELSE 0.0 END)
                       AS fallo_inferior_con_empates,
                   AVG(CASE WHEN realizada > p90 THEN 1.0 ELSE 0.0 END) AS fallo_superior,
                   AVG(CASE WHEN realizada >= p90 THEN 1.0 ELSE 0.0 END)
                       AS fallo_superior_con_empates,
                   AVG(ABS(realizada - p50)) AS mae,
                   AVG(ABS(realizada - p50)) FILTER (WHERE p50_servido IS NOT NULL)
                       AS mae_mismos_pares,
                   AVG(ABS(realizada - p50_servido)) AS mae_servido
            FROM evaluadas
            GROUP BY model_version
            ORDER BY model_version
        """  # SQL propio del módulo; los valores van con %s.
        with connect_read() as c:
            filas = rows_to_dicts(c.execute(envuelto, params))
        return [cast(MedidaSombra, fila) for fila in filas]

    def comparacion_baja_servida(self, version: int) -> list[ComparacionServida]:
        """La versión servida frente a sus alternativas, sobre los mismos expedientes.

        Alternativas: el baseline (0) y la versión anterior, que el batch puntúa
        en sombra. Solo cuentan los expedientes ya adjudicados que sirvió
        ``version``. La pérdida es el error absoluto de la mediana, y el error
        estándar es el de la diferencia **emparejada**.
        """
        sql, params = _sql_agregado(None)
        envuelto = f"""
            WITH pares AS (
                SELECT s.model_version AS alternativa,
                       ABS(t2.realizada - pb.p50) AS activa,
                       ABS(t2.realizada - s.p50) AS otra
                FROM predicciones_baja_sombra s
                JOIN predicciones_baja pb ON pb.licitacion_id = s.licitacion_id
                                         AND pb.lote_numero IS NULL
                                         AND pb.model_version = %s
                JOIN (
                    SELECT id_externo,
                           (presupuesto_efectivo - total_adjudicado)
                               / presupuesto_efectivo AS realizada
                    FROM ({sql}) t
                ) t2 ON t2.id_externo = s.licitacion_id
                WHERE s.model_version < %s
            )
            SELECT alternativa, COUNT(*) AS n,
                   AVG(activa) AS perdida_activa, AVG(otra) AS perdida_alternativa,
                   COALESCE(STDDEV_SAMP(activa - otra), 0) / SQRT(COUNT(*)) AS error_estandar
            FROM pares GROUP BY alternativa ORDER BY alternativa
        """  # SQL propio del módulo; los valores van con %s.
        with connect_read() as c:
            filas = rows_to_dicts(c.execute(envuelto, [version, *params, version]))
        return [
            ComparacionServida(
                alternativa=int(f["alternativa"]),
                n=int(f["n"]),
                perdida_activa=float(f["perdida_activa"]),
                perdida_alternativa=float(f["perdida_alternativa"]),
                error_estandar=float(f["error_estandar"]),
            )
            for f in filas
        ]

    def calibracion_baja_por_lote(self) -> MedidaCalibracion:
        """Lo mismo que :meth:`calibracion_baja`, pero un par por **lote**.

        Existe para poder responder a la única pregunta que decide si el modelo
        por lote sustituye al agregado: ¿cuánto vale ``mae_p50`` medido sobre la
        unidad que realmente se puja? Sin esta medida, cambiar la granularidad
        del serving sería una apuesta.

        Cada lote adjudicado se empareja con la predicción **más específica**
        disponible (la de su lote si existe; la del expediente si no). Devuelve
        además ``n_prediccion_por_lote``, el número de pares que usaron una
        predicción propia del lote: mientras el serving sea agregado ese contador
        vale 0 y la cifra que sale es "el modelo agregado evaluado por lote" --
        el baseline contra el que comparar. Leer el MAE sin mirar ese contador
        es confundir el baseline con el candidato.
        """
        sql, params = _sql_por_lote(None)
        envuelto = f"""
            WITH evaluadas AS (
                SELECT (pb.model_version IS NULL) AS es_baseline,
                       pb.p10 AS p10, pb.p50 AS p50, pb.p90 AS p90,
                       pb.lote_numero IS NOT NULL AS prediccion_propia,
                       (pl.presupuesto_efectivo - pl.total_adjudicado)
                           / pl.presupuesto_efectivo AS realizada
                FROM ({sql}) pl
                JOIN LATERAL ({_PREDICCION_APLICABLE}) pb ON TRUE
            )
            SELECT {_AGREGADOS_CALIBRACION},
                   COUNT(*) FILTER (WHERE prediccion_propia) AS n_prediccion_por_lote
            FROM evaluadas
            GROUP BY GROUPING SETS ((es_baseline), ())
        """  # SQL propio del módulo; los valores van con %s.
        with connect_read() as c:
            filas = c.execute(envuelto, params).fetchall()
        return _por_regimen(list(filas), con_lote=True)

    def regimen_servido(self) -> str | None:
        """``"modelo"`` o ``"baseline"``, según la última pasada de scoring.

        No se deduce de ``model_versions``: el scoring degrada a baseline aun
        con una versión activa si el artefacto no se resuelve o el layout de
        features no cuadra (``services.ml.scoring``). La fuente de verdad de lo
        que se está sirviendo es la propia tabla de predicciones.

        Mira solo el lote más reciente de ``computed_at`` (indexado): las filas
        viejas describen lo que se servía entonces, que es justo lo que no hay
        que confundir con lo de ahora. ``None`` si no hay ninguna predicción.

        Mira solo las filas agregadas: el batch por lote (v140) escribe con su
        propio ``computed_at`` y su propio modelo, y lo que este método describe
        es el régimen de la granularidad que se sirve.
        """
        sql = """
            SELECT (model_version IS NULL) AS es_baseline, COUNT(*) AS n
            FROM predicciones_baja
            WHERE lote_numero IS NULL
              AND computed_at = (
                  SELECT MAX(computed_at) FROM predicciones_baja WHERE lote_numero IS NULL
              )
            GROUP BY 1
            ORDER BY n DESC
            LIMIT 1
        """
        with connect_read() as c:
            row = c.execute(sql).fetchone()
        if not row:
            return None
        return "baseline" if row[0] else "modelo"

    def cobertura_features_pendientes(self) -> list[dict[str, Any]]:
        """Filas no nulas de ``procedimiento``, ``tramitacion`` y ``peso_precio_pct``.

        Se creó para decidir si esas tres columnas de v85 entraban en
        ``FEATURE_COLUMNS`` (umbral 50 %; ya superado el 2026-11-19 y cableadas
        en el modelo) y se conserva para vigilar regresiones de cobertura en
        dos poblaciones, porque la del feed y la del dataset no tienen por qué
        coincidir:

        - ``dataset_baja``: las filas de :func:`_sql_agregado`, o sea
          exactamente lo que entrena el modelo. Es la que decide.
        - ``universo_abierto``: expedientes del universo tecnológico **sin**
          adjudicación, los que puntúa el batch. Una feature cubierta en train
          y vacía en scoring no sirve de nada.

        Cada población sale con su total y partida por ``fuente`` y por año de
        ``fecha_publicacion`` (``GROUPING SETS``): el parser solo lee los tres
        campos desde v85 (2026-08-18) y solo del CODICE de PLACSP, así que un
        total bajo puede ser histórico sin reprocesar y no ausencia en la fuente.
        Devuelve conteos crudos; el porcentaje lo calcula quien presenta.
        """
        sql_dataset, params = _sql_agregado(None)
        sql = f"""
            WITH poblaciones AS (
                SELECT 'dataset_baja' AS poblacion, l.fuente,
                       substr(l.fecha_publicacion, 1, 4) AS anio,
                       l.procedimiento, l.tramitacion, l.peso_precio_pct
                FROM ({sql_dataset}) t
                JOIN licitaciones l ON l.id_externo = t.id_externo
                UNION ALL
                SELECT 'universo_abierto', l.fuente,
                       substr(l.fecha_publicacion, 1, 4),
                       l.procedimiento, l.tramitacion, l.peso_precio_pct
                FROM licitaciones l
                WHERE l.importe > 0 AND {_UNIVERSO}
                  AND NOT EXISTS (
                      SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo
                  )
                  -- Misma exclusión que `licitaciones_abiertas`: la población
                  -- que de verdad puntúa el batch.
                  AND {exclude_duplicados_sql("l.id_externo")}
            )
            SELECT poblacion,
                   GROUPING(fuente) = 0 AS por_fuente,
                   GROUPING(anio) = 0 AS por_anio,
                   fuente, anio,
                   COUNT(*) AS n,
                   COUNT(procedimiento) AS procedimiento,
                   COUNT(tramitacion) AS tramitacion,
                   COUNT(peso_precio_pct) AS peso_precio_pct
            FROM poblaciones
            GROUP BY GROUPING SETS ((poblacion), (poblacion, fuente), (poblacion, anio))
            ORDER BY poblacion, por_fuente, por_anio, fuente NULLS FIRST, anio NULLS FIRST
        """  # Interpola solo fragmentos constantes del módulo; los valores van con %s.
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, params))


# ── Población de los clasificadores de texto (S6.1) ───────────────────────
#
# Por qué existe este corte, con el dato que lo sostiene (backlog P2, medido
# contra producción el 2026-09-04):
#
#     fuente   filas      positivos   %
#     pscp     683.076    3.113       0,46 %
#     placsp     6.853    4.412       64 %
#     bulk_*    13.095      376       2,9 %
#     ted        2.015      140       6,9 %
#
# El conector de PSCP persiste la plataforma catalana **entera** (reactivos,
# obras, limpieza) y solo etiqueta ``tecnologia`` cuando el título casa con el
# diccionario; los demás conectores filtran por señal tecnológica ANTES de
# persistir. Mezclarlos deja el dataset en 1,14 % de clase minoritaria, y
# ``validate_training_data`` —que exige 5 %— aborta el entrenamiento: es lo que
# mató el run 33855421538 y por lo que ``model_versions`` no tiene ninguna fila
# de ``sap_classifier``.
#
# De las dos salidas que ofrece el plan (§5 S6.1) se elige **excluir las
# fuentes sin tecnología** y NO ``universo_tecnologico_sql``, por dos motivos
# que el diagnóstico sostiene:
#
# 1. ``universo_tecnologico_sql`` admite una fila por tener ``tecnologia`` no
#    vacía, que es exactamente la condición de la etiqueta positiva. Aplicado
#    como población, las 683k filas de PSCP entrarían **solo** con sus 3.113
#    positivos: un dataset donde la fuente decide la clase, que es peor
#    desequilibrio que el original y encima invisible.
# 2. Ese mismo predicado admite filas por ``ml_tecnologias`` no vacía, o sea
#    por la salida del propio clasificador. La población de entrenamiento la
#    elegiría el modelo anterior — la misma circularidad que S6.2 quita de las
#    etiquetas, reintroducida en las filas.
#
# El corte por universo de ingesta deja 21.963 filas con 4.928 positivos
# (22,4 %), muy por encima del suelo. La contrapartida es real y está asumida
# en el plan: el modelo aprende de una población distinta de la que puntuaba.
# Por eso :func:`filas_pendientes_ml_proba` sirve **la misma** población, y
# :func:`limpiar_ml_proba_fuera_de_poblacion` borra los scores heredados de
# fuera de ella: un score extrapolado a un corpus que el modelo nunca vio no
# es una predicción, es un número.

#: Nombre canónico de la población. Viaja al registro del modelo como
#: ``train_population`` para que una versión diga sobre qué se entrenó.
TRAIN_POPULATION_SAP = "universos_filtrados_en_ingesta"

#: Universos cuyo conector filtró por señal tecnológica antes de persistir.
#: Es :data:`db.sql_fragments.UNIVERSOS_TECNOLOGICOS` sin reinterpretarlo: la
#: lista de universos "estrechos" ya está definida allí y duplicarla aquí sería
#: la tercera copia del mismo criterio. Más los negativos sembrados, que se
#: insertan solo para esto.
POBLACION_SAP_UNIVERSOS: tuple[str, ...] = (*UNIVERSOS_TECNOLOGICOS, UNIVERSO_NEGATIVOS_SEMBRADOS)


def poblacion_clasificador_sql(alias: str = "l", *, sembrados: bool = True) -> str:
    """Predicado «esta fila pertenece a la población del clasificador».

    Con ``sembrados=False``, solo la que ve el producto: los negativos sembrados se
    insertaron para entrenar.

    ``COALESCE`` a ``technology_observed`` por el mismo motivo que en
    :data:`db.sql_fragments.TECHNOLOGY_OBSERVED_SQL`: las filas anteriores al
    linaje solo pudieron entrar por el filtro histórico.

    No reutiliza el literal de ``TECHNOLOGY_OBSERVED_SQL`` porque aquí hacen
    falta también los universos regionales, así que el índice parcial de
    ``v84`` no aplica: estas consultas recorren la tabla entera por diseño
    —entrenar es leer el corpus— y no hay plan que salvar.

    **Los duplicados confirmados quedan fuera de la población**, y la
    exclusión vive aquí y no repetida en cada consulta llamadora por dos
    motivos. El primero es de correción: un expediente republicado que el
    dedupe ya marcó cuenta dos veces al entrenar, y eso pesa doble esa fila en
    el ajuste — exactamente el modo de fallo que vigila
    ``tests/test_dedup_guardrail.py`` («riesgo de inflar métricas
    competitivas/ML»). El segundo es que «pertenecer a la población del
    clasificador» es una sola idea: si la exclusión se escribe a mano en cada
    query, la siguiente que alguien añada nacerá sin ella.

    Efecto en :func:`limpiar_ml_proba_fuera_de_poblacion`, que niega este
    predicado: un duplicado confirmado con ``ml_proba`` heredado pasa a ser
    candidato a limpieza, que es lo correcto — el modelo no opina sobre una
    fila que no es canónica.
    """
    universos = ", ".join(
        f"'{u}'" for u in (POBLACION_SAP_UNIVERSOS if sembrados else UNIVERSOS_TECNOLOGICOS)
    )
    universo_sql = f"COALESCE({alias}.analysis_universe, 'technology_observed') IN ({universos})"
    return f"({universo_sql} AND {exclude_duplicados_sql(f'{alias}.id_externo')})"


def reserva_sql(alias: str = "l") -> str:
    """Número estable de una convocatoria: la última cifra la reserva y la anterior la parte.

    Sale del título y no del identificador para que los lotes y las republicaciones de
    una convocatoria caigan juntos, a un lado o al otro.
    """
    clave = f"COALESCE(NULLIF({clave_convocatoria_sql(alias)}, ''), {alias}.id_externo)"
    return f"(('x' || left(md5({clave}), 7))::bit(28)::int)"


def clave_convocatoria_sql(alias: str = "l") -> str:
    """El título en minúsculas, sin tildes, cifras ni signos.

    Es la misma clave que ``services.ml.classifier_pipeline._clave_grupo``: si un lado
    distinguiera «gestión» de «gestion», una convocatoria repetida se examinaría y
    entrenaría a la vez.
    """
    # Se descompone antes de pasar a minúsculas: con la configuración regional «C»,
    # `lower` no toca las letras con tilde.
    sin_tildes = (
        f"lower(regexp_replace(normalize({alias}.titulo, NFKD), '[\\u0300-\\u036f]', '', 'g'))"
    )
    return f"left(btrim(regexp_replace({sin_tildes}, '[^a-z]+', ' ', 'g')), 120)"


def reservada_sql(alias: str = "l") -> str:
    """El 10 % de las convocatorias con el que se examina el nivel 1, y que nunca entrena."""
    return f"(mod({reserva_sql(alias)}, 10) = 0)"


#: La revisión humana vigente de «¿es TI?» por expediente. Un parámetro: la fuente.
REVISION_TI_VIGENTE_SQL = (
    "SELECT DISTINCT ON (f.expediente) f.expediente, f.relevante FROM ml_feedback f "
    "WHERE f.source = %s ORDER BY f.expediente, f.created_at DESC, f.id DESC"
)


def filas_entrenamiento_sap() -> list[dict[str, Any]]:
    """Filas de ``licitaciones`` que entrenan el clasificador SAP binario.

    Devuelve las columnas que consume ``SAPClassifier.train`` (texto, CPV,
    importe, fecha para el split temporal) más las dos que forman la etiqueta
    base: ``raw_keywords`` y ``tecnologia``.

    Sin la muestra de evaluación por consenso (``services.consenso_llm``): lo que
    puede completar el holdout del gate no entrena.
    """
    sql = f"""
        SELECT l.id_externo, l.titulo, l.descripcion, l.raw_keywords, l.cpv,
               l.importe, l.fecha_publicacion, l.tecnologia
        FROM licitaciones l
        WHERE {poblacion_clasificador_sql()}
          AND NOT EXISTS (
              SELECT 1 FROM etiquetas_consenso e
              WHERE e.ejemplo_id = l.id_externo AND e.procedencia IN ('sap', 'muestra')
          )
    """  # Interpola solo el predicado constante del módulo.
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql))


def feedback_humano_es_ti() -> list[dict[str, Any]]:
    """Revisión humana de «¿es TI?», la más reciente por expediente.

    Solo ``revision_ti``: las filas ``human`` anteriores al plan de tres
    niveles significaban «es SAP», y el binario aprende «es TI».

    No se filtra por población: un expediente sobre el que un humano se
    pronunció es información que no sobra, y si queda fuera del universo la
    unión con :func:`filas_entrenamiento_sap` lo descarta sola.
    """
    with connect_read() as c:
        return rows_to_dicts(c.execute(REVISION_TI_VIGENTE_SQL, (FUENTE_REVISION_TI,)))


def filas_etiquetadas_nivel1() -> list[dict[str, Any]]:
    """Filas de la población puntuada con alguna etiqueta independiente de las
    reglas, para el modelo de nivel 1 («¿es TI?», plan de tres niveles, F3).

    Dos etiquetas posibles por fila, y la decisión de cuál usar es del llamador
    (``services.ml.nivel1.etiqueta_nivel1``):

    - ``humano_es_ti``: ``relevante`` de la revisión ``revision_ti`` más
      reciente del expediente (``None`` si no hay). Las filas ``human``
      heredadas no cuentan: su ``relevante`` era «es SAP».
    - ``llm_es_ti``: el marcador de nivel 1 de la versión vigente de
      ``llm_metadata`` (misma ventana ``FIRST_VALUE`` que
      ``TecnologiaPliegoRepository.respuestas_llm_vigentes``), con la regla de
      ``__sin_evidencia__`` de
      :func:`db.repositories.tecnologia_pliego.es_ti_de_version_vigente`.

    Una fila sin ninguna de las dos no sale: sin etiqueta no es un negativo.
    Tampoco las de la reserva (:func:`reservada_sql`): con ellas se examina el modelo.
    ``tecnologia`` viaja para el baseline de reglas y la subpoblación «CPV
    48/72 sin keyword», no como etiqueta.
    """
    from db.repositories.tecnologia_pliego import es_ti_de_version_vigente

    sql = f"""
        WITH humano AS ({REVISION_TI_VIGENTE_SQL}), llm AS (
            SELECT v.licitacion_id, array_agg(v.tecnologia) AS tecnologias
            FROM (
                SELECT p.licitacion_id, p.tecnologia, p.signal_version,
                       FIRST_VALUE(p.signal_version) OVER (
                           PARTITION BY p.licitacion_id
                           ORDER BY p.computed_at DESC, p.signal_version DESC
                       ) AS version_vigente
                FROM licitacion_tecnologia_pliego p
                WHERE p.method = 'llm_metadata'
            ) v
            WHERE v.signal_version = v.version_vigente
            GROUP BY v.licitacion_id
        )
        SELECT l.id_externo, l.fuente, l.fecha_publicacion, l.titulo, l.descripcion,
               l.cpv, l.tecnologia, h.relevante AS humano_es_ti,
               g.tecnologias AS llm_tecnologias
        FROM licitaciones l
        LEFT JOIN humano h ON h.expediente = l.id_externo
        LEFT JOIN llm g ON g.licitacion_id = l.id_externo
        WHERE (h.expediente IS NOT NULL OR g.licitacion_id IS NOT NULL)
          AND {poblacion_clasificador_sql()} AND NOT {reservada_sql()}
    """  # Interpola solo el predicado constante del módulo; el resto va como parámetro.
    with connect_read() as c:
        filas = rows_to_dicts(c.execute(sql, (FUENTE_REVISION_TI,)))
    for fila in filas:
        tecnologias = fila.pop("llm_tecnologias", None)
        fila["llm_es_ti"] = es_ti_de_version_vigente(tecnologias) if tecnologias else None
    return filas


#: ``tecnologias_secundarias`` de una fila humana nombra alguna tecnología: una
#: cadena JSON no vacía dentro del texto. Decide lo mismo que
#: :func:`db.repositories.licitaciones.etiqueta_humana` para lo que escribe
#: ``FeedbackRepository.insert`` (una lista de códigos) y para lo vacío o roto
#: (``[]``, ``[""]``, ``null``, texto sin JSON), sin parsear JSON en SQL. Solo
#: difiere en una entrada no textual (``[1]``), que ese escritor no produce. Es
#: POSIX: se escribe igual en Postgres que en ``re`` (ver
#: ``tests/test_ml_poblacion_entrenamiento.py``).
PATRON_SECUNDARIAS_CON_TECNOLOGIA = '"[^"]+"'


def filas_entrenamiento_tecnologia() -> list[dict[str, Any]]:
    """Filas que entrenan el clasificador multi-tecnología.

    La población del binario **más** toda fila sobre la que se pronunció una
    fuente no circular, esté donde esté. Los dos disyuntos hacen falta:

    - el primero deja fuera la masa de PSCP etiquetada solo por keywords, que
      es la que ahoga el dataset y la que hace circular al entrenamiento;
    - el segundo garantiza que **ninguna etiqueta humana o del LLM se pierde
      por el corte**. Descartarlas sería trabajar en contra del gate de
      publicación, que exige un suelo de etiquetas independientes, y de la
      campaña de etiquetado que las produce (S6.3).

    ``tecnologia`` viaja como etiqueta de último recurso; las no circulares las
    aporta ``LicitacionRepository.etiquetas_tecnologia_no_circulares`` (S6.2),
    que es también quien define qué cuenta como pronunciamiento — este SQL
    replica su criterio de fuente/método, no lo amplía. Por eso mira grupos
    ``(licitación, method)``, igual que el lector: un grupo con
    ``SIN_EVIDENCIA_SENTINEL`` no admite nada, ni siquiera por el marcador de
    nivel 1 que viaja en la misma llamada (desde el prompt v3, un «es TI» cuyas
    citas de familia no se sostuvieron escribe ``__es_ti__`` y
    ``__sin_evidencia__`` juntos). El lector descarta ese grupo entero, así que
    una fila de fuera de la población que entrara por él lo haría sin etiqueta,
    es decir, como negativo de todas las familias. Un grupo con solo el
    marcador (o con ``__no_signal__``) sí admite: es una respuesta real,
    «ninguna familia». El lector se queda con la versión vigente del grupo y
    este predicado mira todas sus filas: con dos versiones conviviendo (un
    backfill) puede dejar fuera una fila que sí tendría etiqueta, nunca meter
    una que no la tenga.

    La condición humana replica igual a
    :func:`db.repositories.licitaciones.etiqueta_humana`, sobre la fila humana
    más reciente del expediente (``revision_ti`` o ``human``, el mismo
    ``DISTINCT ON`` que el lector): entra si esa fila se pronuncia, es decir,
    si es ``revision_ti`` (con tecnología o sin ella: «ninguna familia») o si
    es ``human`` heredada y nombra alguna tecnología, en ``tecnologia`` o en
    ``tecnologias_secundarias``. Una ``human`` sin tecnología no se pronuncia
    (su ``relevante`` era «es SAP»), así que la licitación entraría sin
    etiqueta humana y caería a la de keywords. Las secundarias son JSON en
    texto: se miran con :data:`PATRON_SECUNDARIAS_CON_TECNOLOGIA` y no se
    parsean, para que un JSON roto no tumbe el dataset.
    """
    from db.repositories.tecnologia_pliego import SIN_EVIDENCIA_SENTINEL

    sql = f"""
        SELECT l.id_externo, l.titulo, l.descripcion, l.cpv, l.importe,
               l.fecha_publicacion, l.tecnologia, l.raw_keywords
        FROM licitaciones l
        WHERE {poblacion_clasificador_sql()}
           OR l.id_externo IN (
                  SELECT h.expediente FROM (
                      SELECT DISTINCT ON (f.expediente) f.expediente, f.source,
                             f.tecnologia, f.tecnologias_secundarias
                      FROM ml_feedback f
                      WHERE f.source = ANY(%s)
                      ORDER BY f.expediente, f.created_at DESC, f.id DESC
                  ) h
                  WHERE h.source = %s
                     OR coalesce(h.tecnologia, '') <> ''
                     OR coalesce(h.tecnologias_secundarias, '') ~ %s
              )
           OR EXISTS (
                  SELECT 1 FROM licitacion_tecnologia_pliego p
                  WHERE p.licitacion_id = l.id_externo
                    AND p.method IN ('llm_metadata', 'llm')
                    AND NOT EXISTS (
                        SELECT 1 FROM licitacion_tecnologia_pliego s
                        WHERE s.licitacion_id = p.licitacion_id
                          AND s.method = p.method
                          AND s.tecnologia = %s
                    )
              )
    """  # Interpola solo el predicado constante del módulo; el resto va como parámetro.
    params = (
        list(FUENTES_HUMANAS),
        FUENTE_REVISION_TI,
        PATRON_SECUNDARIAS_CON_TECNOLOGIA,
        SIN_EVIDENCIA_SENTINEL,
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, params))


def filas_pendientes_ml_proba(*, force: bool = False) -> list[dict[str, Any]]:
    """Filas a las que aplicar ``ml_proba``, dentro de la población del modelo.

    ``force=False`` (default) solo devuelve las que no tienen score. El filtro
    de población es lo que hace que el clasificador puntúe la misma población
    sobre la que entrena; ver el bloque de comentario de arriba.

    Con ``force=True`` la reserva va al final. Es donde se comprueba si la columna es de
    la versión activa (``examen_nivel1.desfase_servido``), así que un recálculo que se
    corte a medias se nota ahí y la pasada siguiente lo repite entero.
    """
    where = f" ORDER BY {reservada_sql()}" if force else " AND l.ml_proba IS NULL"
    sql = f"""
        SELECT l.id_externo, l.fuente, l.titulo, l.descripcion, l.cpv
        FROM licitaciones l
        WHERE {poblacion_clasificador_sql()}{where}
    """  # Interpola solo fragmentos constantes del módulo.
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql))


def guardar_ml_proba(pares: Sequence[tuple[float | None, str]]) -> int:
    """Persiste ``(proba, id_externo)`` en ``licitaciones.ml_proba``.

    Devuelve cuántas filas se intentaron actualizar (no cuántas cambiaron):
    el llamador batchea y lo usa para su contador de progreso.
    """
    if not pares:
        return 0
    with connect() as c:
        c.executemany("UPDATE licitaciones SET ml_proba = %s WHERE id_externo = %s", pares)
    return len(pares)


def filas_pendientes_ml_tecnologias(
    *,
    force: bool = False,
    licitacion_ids: list[str] | None = None,
    after_id: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Licitaciones que ``precompute_ml_tecnologias`` tiene que puntuar.

    ``force=False`` (default) solo devuelve las que nunca se puntuaron
    (``ml_proba_max IS NULL``). Desde ``v136`` esa columna la deriva el trigger
    de ``licitacion_tecnologia_score`` en cuanto la licitación tiene alguna fila
    de score; la que se puntuó sin ninguna (todas las etiquetas a 0.0) la marca
    :func:`guardar_scores_tecnologia`, así que no vuelve a salir aquí.

    Con ``licitacion_ids`` devuelve exactamente esas, puntuadas o no; sin ellos,
    nunca las retiradas del radar (``UNIVERSOS_RETIRADOS``).
    ``after_id`` y ``limit`` permiten leer por cursor (``id_externo > %s
    ORDER BY id_externo LIMIT %s``) desde :func:`iter_filas_pendientes_ml_tecnologias`.
    """
    clausulas: list[str] = []
    params: list[object] = []
    if licitacion_ids is not None:
        clausulas.append("id_externo = ANY(%s)")
        params.append(list(licitacion_ids))
    else:
        clausulas.append("(analysis_universe IS NULL OR analysis_universe <> ALL(%s))")
        params.append(list(UNIVERSOS_RETIRADOS))
        if not force:
            clausulas.append("ml_proba_max IS NULL")
    if after_id is not None:
        clausulas.append("id_externo > %s")
        params.append(after_id)
    where = f" WHERE {' AND '.join(clausulas)}"
    tail = ""
    if after_id is not None or limit is not None:
        tail = " ORDER BY id_externo"
    if limit is not None:
        tail += " LIMIT %s"
        params.append(max(1, int(limit)))
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT id_externo, titulo, descripcion, cpv, importe, tecnologia FROM licitaciones"
                + where
                + tail,
                params,
            )
        )


def iter_filas_pendientes_ml_tecnologias(
    *,
    force: bool = False,
    licitacion_ids: list[str] | None = None,
    batch_size: int = 500,
) -> Iterator[dict[str, object]]:
    """Generador paginado por cursor de las filas pendientes para ``ml_tecnologias``.

    Lee por bloques ``WHERE ... id_externo > %s ORDER BY id_externo LIMIT %s``
    sin materializar toda la tabla en memoria. Comparte el criterio exacto con
    :func:`filas_pendientes_ml_tecnologias`.
    """
    if licitacion_ids is not None and not licitacion_ids:
        return
    tamano = max(1, int(batch_size))
    ultimo_id = ""
    while True:
        lote = filas_pendientes_ml_tecnologias(
            force=force,
            licitacion_ids=licitacion_ids,
            after_id=ultimo_id,
            limit=tamano,
        )
        if not lote:
            return
        yield from lote
        if len(lote) < tamano:
            return
        ultimo_id = str(lote[-1]["id_externo"])


def guardar_scores_tecnologia(
    *,
    scores: list[tuple[str, str, float, float]],
    sin_score: list[tuple[float, str]],
    reemplazar: list[str] | None = None,
) -> None:
    """Persiste un lote del clasificador multi-tecnología en su única fuente.

    ``licitacion_tecnologia_score`` es el origen de ``ml_tecnologias``,
    ``ml_tech_principal`` y ``ml_proba_max`` desde ``v136``: el trigger
    ``trg_lts_derivar_ml`` las recalcula al cerrar la transacción. Por eso aquí
    **no hay** ``UPDATE`` de esas columnas — hasta 2026-09-18 lo había, y
    reescribía el resumen sin la señal de pliego que otro paso había fundido
    (el clobber que ``tech_signal_merge`` existía para reparar).

    - ``scores``: ``(licitacion_id, tecnologia, probabilidad, threshold)`` de
      cada etiqueta con score > 0.
    - ``sin_score``: ``(proba_max, licitacion_id)`` de las licitaciones que se
      puntuaron y no dieron **ninguna** fila (todas las etiquetas a 0.0). Sin
      filas el trigger no tiene de dónde sacar ``ml_proba_max`` y lo deja como
      está; esta marca es lo que distingue «puntuada, nada» de «sin puntuar»
      para :func:`filas_pendientes_ml_tecnologias`. No toca ninguna de las dos
      columnas de etiqueta: ésas solo las escribe el trigger.
    - ``reemplazar``: licitaciones cuyas filas previas se borran antes (el
      ``force=True`` del precompute). Borra también lo que fundió el pliego;
      ``tech_signal_merge`` lo repone en la pasada siguiente, y ese es
      precisamente el contador («reparaciones») que decide cuándo se retira.
      Una etiqueta puesta que confirmó una persona se queda como estaba.

    Una licitación que desapareció entre la lectura del lote y esta escritura
    (purga, dedupe o re-key de la ingesta, que corren a la vez) se salta en vez
    de tumbar con la clave foránea todo lo que queda del precompute: el
    2026-10-31 un ``force=True`` sobre ~12.000 filas cayó en mitad por una sola.
    También la que se retiró del radar en ese rato: la etiqueta la devolvería.
    """
    from db.repositories.tecnologia_pliego import confirmada_sql

    with connect() as c:
        if reemplazar:
            confirmadas = c.execute(
                "SELECT s.licitacion_id, s.tecnologia, s.probabilidad, s.threshold_aplicado "
                "FROM licitacion_tecnologia_score s WHERE s.licitacion_id = ANY(%s) "
                "AND s.probabilidad >= s.threshold_aplicado "
                f"AND {confirmada_sql('s.licitacion_id', 's.tecnologia')}",
                (reemplazar, list(FUENTES_HUMANAS)),
            ).fetchall()
            suyas = {(str(i), str(t)): (str(i), str(t), p, u) for i, t, p, u in confirmadas}
            scores = [f for f in scores if f[:2] not in suyas] + list(suyas.values())
            c.execute(
                "DELETE FROM licitacion_tecnologia_score WHERE licitacion_id = ANY(%s)",
                (reemplazar,),
            )
        if scores:
            # `computed_at` es texto ISO (v151): un `NOW()` aquí lo escribiría
            # con el formato de salida de Postgres, con espacio en vez de `T`.
            ahora = now_utc_iso()
            c.executemany(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "SELECT %s, %s, %s, %s, %s "
                "WHERE EXISTS (SELECT 1 FROM licitaciones WHERE id_externo = %s "
                "AND (analysis_universe IS NULL OR analysis_universe <> ALL(%s))) "
                "ON CONFLICT(licitacion_id, tecnologia) DO UPDATE SET "
                "probabilidad=excluded.probabilidad, "
                "threshold_aplicado=excluded.threshold_aplicado, "
                "computed_at=excluded.computed_at",
                [(*fila, ahora, fila[0], list(UNIVERSOS_RETIRADOS)) for fila in scores],
            )
        if sin_score:
            c.executemany(
                "UPDATE licitaciones SET ml_proba_max = %s WHERE id_externo = %s",
                sin_score,
            )


#: Filas por pasada de :func:`limpiar_ml_proba_fuera_de_poblacion`. La primera
#: vez que esto corre en producción hay del orden de 600.000 scores heredados
#: que borrar (el corpus PSCP del backlog P2), y esa limpieza vive dentro del
#: cierre post-ingesta, que corre cada cuatro horas sobre la MISMA tabla en la
#: que escribe el scraper. Un solo ``UPDATE`` sin tope mantendría abierta una
#: transacción de escritura sobre `licitaciones` durante minutos: o se lo lleva
#: por delante el `statement_timeout` del rol, o bloquea al scraper. Con tope,
#: cada pasada hace un trabajo acotado y el resto cae en la siguiente — la
#: limpieza converge en unas pocas corridas y ninguna es larga.
#:
#: Mismo criterio y mismo orden de magnitud que ``_BLOBS_BATCH`` en
#: ``scheduler/jobs/retention_cleanup.py``, que resuelve el mismo problema.
_LIMPIEZA_BATCH = 5000


def limpiar_ml_proba_fuera_de_poblacion(
    *, limite: int = _LIMPIEZA_BATCH, todas: bool = False
) -> int:
    """Borra los ``ml_proba`` de las filas que el modelo ya no puntúa.

    Sin esto, acotar la población no cambiaría nada de lo que se ve: los scores
    que el modelo de mayo dejó sobre las 683k filas de PSCP seguirían ahí, y
    seguirían diciendo «SAP» sobre nueve de cada diez (backlog P2). Borrarlos
    es la parte honesta del cambio -- ``NULL`` significa «este modelo no opina
    sobre esta fila», que es exactamente el caso.

    Borra como mucho ``limite`` filas por llamada (ver :data:`_LIMPIEZA_BATCH`).
    Devolver ``limite`` significa «quedan más»: el llamador lo registra y la
    corrida siguiente sigue por donde ésta lo dejó.

    Con ``todas`` borra también los de dentro: se retiró la versión que los dio y no
    hay otra que sirva.

    Idempotente: una vez limpias todas, las pasadas siguientes devuelven 0.
    """
    fuera = "" if todas else f" AND NOT {poblacion_clasificador_sql()}"
    # El `UPDATE ... WHERE id_externo IN (SELECT ... LIMIT n)` es la forma de
    # acotar un UPDATE en Postgres: `UPDATE` no admite `LIMIT` directamente.
    sql = f"""
        UPDATE licitaciones SET ml_proba = NULL
        WHERE id_externo IN (
            SELECT l.id_externo FROM licitaciones l
            WHERE l.ml_proba IS NOT NULL{fuera}
            LIMIT %s
        )
    """  # Interpola solo el predicado constante del módulo; el tope va con %s.
    with connect() as c:
        cur = c.execute(sql, (int(limite),))
        return int(cur.rowcount or 0)


def distribucion_ml_proba(umbral: float = 0.7) -> dict[str, Any]:
    """Reparto de ``ml_proba`` por encima de ``umbral``, dentro y fuera de la población.

    Es la medición del criterio de aceptación de S6.1: un binario que da por
    SAP a nueve de cada diez filas puntuadas es una constante, no un
    clasificador. Se devuelven las dos proporciones porque miden cosas
    distintas: ``pct_puntuadas_por_encima`` describe **al modelo** (de lo que
    opina, cuánto llama SAP) y ``pct_corpus_por_encima`` describe **la
    superficie** (cuánto del corpus lleva ese sello).
    """
    sql = f"""
        SELECT {poblacion_clasificador_sql()} AS en_poblacion,
               COUNT(*) AS total,
               COUNT(l.ml_proba) AS puntuadas,
               COUNT(*) FILTER (WHERE l.ml_proba > %s) AS por_encima
        FROM licitaciones l
        GROUP BY 1
    """  # Interpola solo el predicado constante del módulo; el umbral va con %s.
    with connect_read() as c:
        filas = c.execute(sql, (float(umbral),)).fetchall()

    bloques = {
        True: {"total": 0, "puntuadas": 0, "por_encima": 0},
        False: {"total": 0, "puntuadas": 0, "por_encima": 0},
    }
    for en_poblacion, total, puntuadas, por_encima in filas:
        bloques[bool(en_poblacion)] = {
            "total": int(total or 0),
            "puntuadas": int(puntuadas or 0),
            "por_encima": int(por_encima or 0),
        }

    total = sum(b["total"] for b in bloques.values())
    puntuadas = sum(b["puntuadas"] for b in bloques.values())
    por_encima = sum(b["por_encima"] for b in bloques.values())
    return {
        "umbral": float(umbral),
        "poblacion": TRAIN_POPULATION_SAP,
        "total_corpus": total,
        "puntuadas": puntuadas,
        "por_encima": por_encima,
        "pct_corpus_por_encima": round(100.0 * por_encima / total, 2) if total else 0.0,
        "pct_puntuadas_por_encima": (
            round(100.0 * por_encima / puntuadas, 2) if puntuadas else None
        ),
        "dentro_poblacion": bloques[True],
        "fuera_poblacion": bloques[False],
    }
