"""Fragmentos SQL constantes que necesita el propio ``db/``.

Punto único de los fragmentos SQL constantes (antes había un gemelo en
``services/sql_fragments.py``, retirado: ``services/`` importa de aquí).
Existe por ADR-022 (todo el SQL vive en ``db/``) y ADR-024 (``db/`` no depende
de ``services/``): los fragmentos que interpolan las queries de ``db/`` y las
que aún quedan en ``services/`` tienen una sola definición, en el lado
permitido de la dependencia.

Regla de composición: solo se interpolan con f-string fragmentos constantes de
este módulo o whitelists internas de columnas; los valores de usuario van
siempre con placeholders ``%s``, y cada query que interpola lleva
``# noqa: S608`` con su justificación inline.

Los fragmentos de **clave canónica** del final del módulo nacieron aquí, no
bajaron de ``services/``. Viven en ``db/`` por ADR-022 —son SQL— y en este
módulo y no en el repositorio que los usa porque ``services/dedupe.py`` tiene
que poder espejar las mismas reglas en Python sin que las dos definiciones
diverjan en silencio.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta

from db import lecturas
from shared.dates import hoy_peninsular
from shared.estados import ESTADOS_CERRADOS, ESTADOS_PRE_LICITACION, abierta_sql
from shared.geo import NUTS_POR_PROVINCIA, provincia_de
from shared.identidad_placsp import FUENTE_CONSULTAS
from shared.procedimientos import NEGOCIADO_SIN_PUBLICIDAD

#: Días que algo sigue siendo noticia aunque la base lo vea por primera vez hoy. Más
#: allá es una carga de histórico, y avisar de ello sería avisar de contratos de hace
#: años. Un mes para una publicación, porque PLACSP publica a rachas; cuatro para una
#: adjudicación, porque los contratos menores se publican por trimestres (LCSP, art. 63.4).
_DIAS_NOTICIA_PUBLICACION = 30
_DIAS_NOTICIA_ADJUDICACION = 120


def _dias_antes(desde_iso: str, dias: int) -> str:
    return (datetime.fromisoformat(desde_iso) - timedelta(days=dias)).date().isoformat()


def cortes_publicacion_noticia(desde_iso: str) -> tuple[str, str]:
    """``(fecha_limite, fecha_publicacion)``: un aviso de publicación pide llegar a una.

    Sin plazo ni fecha de publicación no se avisa: nada dice que sea reciente, y la ficha
    y el buscador lo enseñan igual.
    """
    # Un día antes de hoy: el cierre de madrugada puede caer ayer en UTC.
    plazo = (hoy_peninsular() - timedelta(days=1)).isoformat()
    return plazo, _dias_antes(desde_iso, _DIAS_NOTICIA_PUBLICACION)


def cortes_adjudicacion_noticia(desde_iso: str) -> tuple[str, str]:
    """``(marca_pscp, fecha_adjudicacion)``: desde cuándo una recién vista es nueva.

    PSCP publica adjudicaciones de hace medio año: allí cuenta la marca de la fuente, que
    dice cuándo salieron y en una carga de histórico es antigua. En las demás, la fecha.
    """
    return (
        _dias_antes(desde_iso, _DIAS_NOTICIA_PUBLICACION),
        _dias_antes(desde_iso, _DIAS_NOTICIA_ADJUDICACION),
    )


# Universo por defecto de los agregados del radar. Las filas anteriores al
# linaje se consideran legado del radar porque el único pipeline histórico
# filtraba tecnología; las nuevas fuentes deben declarar su universo y quedan
# fuera salvo que una métrica las solicite expresamente.
TECHNOLOGY_OBSERVED_SQL = (
    "COALESCE(l.analysis_universe, 'technology_observed') = 'technology_observed'"
)


def technology_observed_sql(alias: str = "l") -> str:
    """:data:`TECHNOLOGY_OBSERVED_SQL`, escrito para un alias cualquiera.

    Existe porque la misma condición estrecha estaba copiada a mano en seis
    módulos con tres grafías distintas (``l.``, ``l2.`` y la columna desnuda de
    los jobs del scheduler). Una copia de este predicado no falla nunca de
    forma visible: el resultado sigue siendo correcto y lo único que se pierde
    es el índice parcial de ``v84``, en silencio y con el plan de vuelta al
    Parallel Seq Scan de 9,5 s.

    **La cadena tiene que ser byte-idéntica a la del índice.** Postgres solo
    usa un índice parcial cuando demuestra que el ``WHERE`` implica su
    predicado, y no normaliza variantes del ``COALESCE``. Por eso esto emite
    para ``alias='l'`` exactamente :data:`TECHNOLOGY_OBSERVED_SQL`, carácter a
    carácter (lo fija ``tests/test_scoring_universo_index.py``), y por eso el
    alias **no puede ir vacío**: una consulta sobre ``licitaciones`` sin alias
    tiene que ponerle uno, no quitarle el prefijo al predicado.

    Para el universo ancho —el que la superficie pública comparte con la
    analítica— ver :func:`universo_tecnologico_sql`; esto es sólo el primero de
    sus disyuntos.
    """
    return f"COALESCE({alias}.analysis_universe, 'technology_observed') = 'technology_observed'"


def con_concurrencia_sql(alias: str = "l") -> str:
    """Lo que cuenta para «cuántos se presentan»: todo menos los negociados sin publicidad.

    Un expediente sin procedimiento publicado cuenta: no se sabe que no lo sea.
    """
    return f"{alias}.procedimiento IS DISTINCT FROM '{NEGOCIADO_SIN_PUBLICIDAD}'"


#: Universo de las adjudicaciones observadas por NIF de empresas vigiladas. Es
#: el otro universo que eligen las métricas competitivas, y compara la columna
#: pelada, sin ``COALESCE``: una fila sin universo es legado del radar y cuenta
#: en :data:`TECHNOLOGY_OBSERVED_SQL`, no aquí. Por eso el parcial de ``v84`` no
#: le sirve; el de ``v63``, que empieza por esa columna, sí puede.
WATCHED_COMPANY_AWARDS_SQL = "l.analysis_universe = 'watched_company_awards_observed'"


#: Universos que llegan filtrados por señal tecnológica **antes** de persistir:
#: PLACSP/TED (``technology_observed``) y los RSS autonómicos, cuyo conector
#: descarta lo que no casa con el diccionario. Lo que NO está aquí es
#: ``pscp_observed``: ese conector guardaba la plataforma catalana entera
#: (reactivos, obras, limpieza) hasta el 2026-09-09. Ese censo ya se purgó
#: (medido el 2026-12-31); sus filas de tecnología entran por el disyunto de
#: ``tecnologia``.
UNIVERSOS_TECNOLOGICOS: tuple[str, ...] = (
    "technology_observed",
    "galicia_rss_recent_technology_observed",
    "euskadi_rss_recent_technology_observed",
)

#: Universo de los negativos que siembra ``db.semillas.insertar_negativos`` para
#: entrenar el clasificador SAP: sobre todo hidrantes, obras o vehículos, y TI que
#: la ingesta aún no ha visto (le pone su universo cuando la ve). No está en
#: :data:`UNIVERSOS_TECNOLOGICOS`: por universo solo lo admite
#: ``db.repositories.ml_dataset.poblacion_clasificador_sql``. Una etiqueta
#: ``ml_tecnologias`` sí mete la fila en :func:`universo_tecnologico_sql`.
UNIVERSO_NEGATIVOS_SEMBRADOS = "sap_training_negatives"

#: Filas que ``db.reparaciones_datos.retirar`` sacó del radar sin borrarlas: avisos de
#: modificación de TED guardados como licitación, fichas que PSCP ya no publica y avisos
#: cuyo CPV principal es de otro sector (``scraper.puerta_tecnologica.es_de_otro_sector``).
UNIVERSO_AVISO_MODIFICACION = "ted_contract_modification"
UNIVERSO_FICHA_RETIRADA = "pscp_ficha_retirada"
UNIVERSO_OTRO_SECTOR = "cpv_otro_sector"
#: Ningún paso que etiqueta tecnología las puntúa: una etiqueta las devolvería al
#: radar por :func:`universo_tecnologico_sql`.
UNIVERSOS_RETIRADOS: tuple[str, ...] = (
    UNIVERSO_AVISO_MODIFICACION,
    UNIVERSO_FICHA_RETIRADA,
    UNIVERSO_OTRO_SECTOR,
)


def universo_tecnologico_sql(alias: str = "l") -> str:
    """Predicado «esta fila es tecnología», escrito para un alias.

    Cuatro caminos entran: un universo filtrado en ingesta (los dos primeros
    disyuntos), una etiqueta ``tecnologia`` no vacía —que es como un expediente
    de PSCP demuestra que casó con el diccionario— o una etiqueta
    ``ml_tecnologias`` no vacía. ``NULL`` en ``analysis_universe`` cuenta como
    ``technology_observed`` por el mismo motivo que :data:`TECHNOLOGY_OBSERVED_SQL`:
    las filas anteriores al linaje sólo pudieron entrar por el filtro histórico.

    Es la definición que la superficie pública tiene que compartir con la
    analítica: hasta 2026-09 los hubs publicaban las ~400k filas de PSCP sin
    este corte, y la portada de un «radar tecnológico» abría con reactivos de
    laboratorio.

    El primer disyunto se escribe **exactamente** como :data:`TECHNOLOGY_OBSERVED_SQL`
    (para ``alias='l'`` son la misma cadena, y sale del mismo sitio:
    :func:`technology_observed_sql`) y no como un ``IN (...)`` que lo englobe:
    el índice parcial de ``v84`` sólo sirve ese texto literal, y
    ``tests/test_scoring_universo_index.py`` rechaza cualquier variante del
    ``COALESCE``. Los universos de los RSS van aparte, sin ``COALESCE``, porque
    una fila con ``NULL`` ya entró por el primer disyunto.

    **Aviso de plan**: el ``OR`` impide que Postgres use el índice parcial de
    ``v84`` para el conjunto entero (una fila con ``tecnologia`` y universo
    ``pscp_observed`` no está en ese índice). El predicado estrecho sigue
    existiendo aparte —:func:`technology_observed_sql`— justamente para las
    consultas que quieren pagar el índice y no el universo ancho.

    Regla de precedencia de la señal técnica
    ----------------------------------------
    ``tecnologia`` (regex de keywords de la ingesta) → ``ml_tecnologias``
    (clasificador) → LLM → pliego. Los dos últimos **no tienen columna propia**:
    ``db/repositories/tecnologia_pliego.py::merge_many_with_lock`` los escribe
    como filas de ``licitacion_tecnologia_score``, de la que el trigger de
    ``v136`` deriva ``licitaciones.ml_tecnologias``/``ml_tech_principal`` (T3:
    una sola verdad), así que entran al universo por el cuarto disyunto y no
    por uno quinto. Por eso este predicado no cambió con ``v136`` y la vista
    materializada no hubo que reconstruirla.

    Qué gana cuando hay conflicto: **nada, aquí**. Este fragmento decide
    pertenencia al universo, no etiqueta, y basta con que **una** señal exista
    para entrar — es un ``OR``, no una prioridad. La precedencia importa donde
    se elige *qué tecnología* mostrar, y ahí manda ``tecnologia`` sobre
    ``ml_tecnologias`` porque la primera es determinista y auditable (el término
    que casó) mientras la segunda es una probabilidad. Consecuencia práctica de
    esa asimetría: una fila con ``ml_tecnologias`` y sin ``tecnologia`` entra al
    universo desde la revisión ``v99`` (antes, la señal de ML/LLM/pliego no
    llegaba nunca a la superficie pública) y se muestra con la etiqueta de ML.

    Hasta ``v99`` el cuarto disyunto no existía, así que **este cambio amplía el
    universo**: la vista ``licitaciones_canonicas`` incorpora las filas cuya
    única señal técnica venía del clasificador, del LLM o del pliego. Cuánto
    crece sólo se puede medir contra la BD real.
    """
    canonico = technology_observed_sql(alias)
    regionales = ", ".join(f"'{u}'" for u in UNIVERSOS_TECNOLOGICOS if u != "technology_observed")
    return (
        f"({canonico} OR {alias}.analysis_universe IN ({regionales}) "
        f"OR ({alias}.tecnologia IS NOT NULL AND {alias}.tecnologia <> '') "
        f"OR ({alias}.ml_tecnologias IS NOT NULL AND {alias}.ml_tecnologias <> ''))"
    )


def universo_producto_sql(alias: str = "l") -> str:
    """Lo que el listado enseña: :func:`universo_tecnologico_sql` más lo que entró por su CPV.

    El quinto camino es ``inclusion_reason = 'cpv_ti_universe'``: un aviso que la
    ingesta guarda solo porque su CPV es de una división del universo
    (``config.constants.CPV_PREFIXES_UNIVERSO``: 48, 72 y, desde el 2026-10-30,
    32) aunque el título no case con el diccionario. El literal es el de
    ``scraper.pipeline.INCLUSION_CPV_TI``, que ``db/`` no puede importar.

    Hasta el 2026-10-31 el listado exigía ``tecnologia`` informada: enseñaba
    15.359 de las 67.572 filas publicadas desde 2025 y 528 de las 13.079 de la
    CPV 32, mientras la analítica contaba 39.668. Con este predicado son 67.473.

    Desde ``v168`` es también el de la vista ``licitaciones_canonicas``
    (superficie pública, sitemap y hubs), el de los KPIs del radar
    (``db/kpi_precompute.py``) y el de la cobertura.
    """
    return f"({universo_tecnologico_sql(alias)} OR {alias}.inclusion_reason = 'cpv_ti_universe')"


def universo_organos_sql(alias: str = "l") -> str:
    """Las licitaciones que cuentan en las cifras de un órgano y en Renovaciones.

    :func:`universo_producto_sql` sin las publicaciones agregadas de PSCP (``AGR``), que
    son listas de contratos ya celebrados. Son 69.701 filas (2026-12-31): con ellas, nueve
    de los diez órganos que más publican serían catalanes.
    """
    return f"({universo_producto_sql(alias)} AND {alias}.estado IS DISTINCT FROM 'AGR')"


def abierta_hoy_sql(alias: str = "l") -> str:
    """Se puede entrar hoy: estado no terminal y fecha límite no pasada, o un SDA que sigue vivo.

    Sin la fecha, «abierta» contaría expedientes de 2019 que nadie cerró. Sin los SDA
    (:data:`SDA_VIVOS_SQL`), un número menor que el de la lista que abre.
    """
    hoy = "to_char(now() AT TIME ZONE 'Europe/Madrid', 'YYYY-MM-DD')"
    return (
        f"(({abierta_sql(f'{alias}.estado')} AND substr({alias}.fecha_limite, 1, 10) >= {hoy}) "
        f"OR {alias}.id_externo IN ({SDA_VIVOS_SQL.replace('%s', hoy)}))"
    )


def admite_empresas_sql(alias: str = "l") -> str:
    """Es un SDA en el que hoy se entra, diga lo que diga su estado o su fecha límite."""
    return (
        f"(({alias}.sistema_contratacion = 'sda' AND {alias}.fuente <> 'ted' "
        f"AND {abierta_hoy_sql(alias)}) IS TRUE)"
    )


def fecha_sql(expr: str) -> str:
    """El día de una fecha guardada como texto ISO, o ``NULL`` si no existe (un 31 de febrero).

    La consulta sigue con las demás filas, cosa que no haría un ``::date`` a secas.
    """
    dia = f"substr({expr}, 1, 10)"
    return f"(CASE WHEN pg_input_is_valid({dia}, 'date') THEN {dia}::date END)"


# Cien años en días, el tope para las tres unidades: más no es la duración de un contrato
# y su suma a una fecha puede salirse del calendario. ``NaN`` tampoco entra en el rango.
_DURACION_LEGIBLE_SQL = "l.duracion_valor BETWEEN 0 AND 36525"

# Fecha de fin efectiva del contrato, con prioridad:
# 1. ``licitaciones.fecha_fin`` explícita (solo ~6% de las filas).
# 2. ``fecha_inicio + duracion`` (unidades CODICE: ANN/MON/DAY).
# 3. ``fecha_adjudicacion + duracion`` como último recurso.
# Una fecha o una duración ilegible cuenta como ausente. CAST a INT porque
# duracion_valor es REAL y el CAST a INTEGER es necesario para la aritmética
# de INTERVAL. Asume alias ``l`` (licitaciones) y ``a`` (adjudicaciones).
#
# Devuelve TEXT 'YYYY-MM-DD' (via to_char) y no un date, para que las
# comparaciones lexicográficas contra las columnas de fecha —que son TEXT en
# este esquema— sean equivalentes.
FECHA_FIN_SQL = f"""
to_char(COALESCE(
    {fecha_sql("l.fecha_fin")},
    CASE WHEN {_DURACION_LEGIBLE_SQL} THEN
        COALESCE({fecha_sql("l.fecha_inicio")}, {fecha_sql("a.fecha_adjudicacion")})
        + CAST(l.duracion_valor AS INTEGER) * CASE l.duracion_unidad
            WHEN 'ANN' THEN INTERVAL '1 year'
            WHEN 'MON' THEN INTERVAL '1 month'
            WHEN 'DAY' THEN INTERVAL '1 day'
        END
    END
), 'YYYY-MM-DD')
"""


#: Cuánto dura el contrato ``l``, en meses y sin prórrogas: lo que declara o, si no, lo que
#: hay entre sus fechas, con el último día dentro: del 1 de enero de 2025 al 31 de diciembre
#: de 2027 son tres años. Redondeado, para que 1.095 días sean 36 meses y no 35,98.
DURACION_MESES_SQL = f"""
round(COALESCE(
    CASE WHEN l.duracion_valor > 0 AND {_DURACION_LEGIBLE_SQL} THEN
        l.duracion_valor::numeric * CASE l.duracion_unidad
            WHEN 'ANN' THEN 12 WHEN 'MON' THEN 1 WHEN 'DAY' THEN 12 / 365.25
        END
    END,
    (SELECT extract(year FROM t) * 12 + extract(month FROM t) + extract(day FROM t) / 30.4375
     FROM (SELECT {fecha_sql("l.fecha_inicio")} AS inicio, {fecha_sql("l.fecha_fin")} AS fin) f,
          age((f.fin + 1)::timestamp, f.inicio::timestamp) t
     WHERE f.fin > f.inicio)
), 1)
"""


#: Lo que publica el expediente ``l`` y dice cuánto puede alargarse el contrato: el valor
#: estimado cuenta las prórrogas y la base no. Lo lee ``services/relicitacion.py``.
DATOS_PRORROGA_SQL = (
    "l.sistema_contratacion, l.importe_base_sin_iva, l.valor_estimado, "
    f"{DURACION_MESES_SQL} AS duracion_meses"
)


def en_prorroga_sql(dia: str = "CURRENT_DATE") -> str:
    """Si el contrato ya había acabado en ``dia`` y su prórroga podía seguir viva.

    Lo que puede alargarse se cuenta desde el inicio, así que lo ya prorrogado se
    descuenta solo. Los topes son los de ``services.relicitacion.grupo_de``, y un test
    fija que dicen lo mismo. Ni un acuerdo marco ni sus basados entran: su valor estimado
    es el de todas las compras que salgan de él.

    La primera condición evita calcular lo demás en la mayoría de las filas: sin valor
    estimado por encima de la base no hay prórroga publicada. El ``OFFSET 0`` hace que
    Postgres calcule la fecha de fin una vez, no donde se nombra.
    """
    return f"""
(l.valor_estimado > l.importe_base_sin_iva AND EXISTS (
    SELECT 1
    FROM (SELECT ({FECHA_FIN_SQL})::date AS fin, {fecha_sql("l.fecha_inicio")} AS inicio,
                 {DURACION_MESES_SQL} AS meses, l.titulo,
                 COALESCE(l.sistema_contratacion, 'ninguno') AS sistema,
                 l.valor_estimado / NULLIF(l.importe_base_sin_iva, 0) AS cociente OFFSET 0) vida,
         LATERAL (SELECT vida.meses * vida.cociente
                         - COALESCE((vida.fin - vida.inicio) / 30.4375, vida.meses) AS meses) queda
    WHERE vida.fin < {dia} AND vida.meses BETWEEN 6 AND 60 AND vida.cociente <= 6
      AND round((queda.meses / vida.meses)::numeric, 2) >= 0.15
      AND queda.meses * 30.4375 >= {dia} - vida.fin AND vida.sistema = 'ninguno'
      AND {fold_expr("vida.titulo")}
          !~ '\\m(sda|cbam)\\M|sistema dinamico|acuerdo marco|\\mcontratos? (basado|derivado)'
))
"""


def fecha_fin_sql() -> str:
    """Fragmento SQL de fecha de fin efectiva.

    Envoltorio de :data:`FECHA_FIN_SQL`. Existía para elegir dialecto entre los
    dos motores; desde ADR-021 hay uno solo, pero se conserva porque es el
    accessor que usan los call-sites y mantiene el punto único de cambio.
    """
    return FECHA_FIN_SQL


#: Lo que enseña el producto, sin ``AGR`` (:func:`universo_organos_sql`), y con de qué
#: calcular :data:`FECHA_FIN_SQL`, para las consultas que filtran por ella. Los tres
#: tramos de ``estado`` repiten el ``IS DISTINCT FROM 'AGR'`` de ese universo en la única
#: forma que entra por ``idx_estado``: sin ellos Postgres lee la tabla entera (892 ms la
#: ventana de un año en producción, frente a 585, 2026-12-31).
CON_FECHA_FIN_SQL = (
    f"{universo_organos_sql()} "
    "AND (l.estado < 'AGR' OR l.estado > 'AGR' OR l.estado IS NULL) "
    "AND (l.fecha_fin IS NOT NULL OR l.duracion_unidad IN ('ANN', 'MON', 'DAY'))"
)


# De dónde sale la fecha de fin que :data:`FECHA_FIN_SQL` devuelve. Mismas
# ramas y en el mismo orden: si una cambia allí, cambia aquí. El valor viaja
# hasta la UI, que rotula «estimada» todo lo que no sea ``real`` — el ~94% del
# horizonte de renovaciones se calcula, no se lee, y presentarlo como fecha
# firme era una de las promesas que el producto no podía sostener.
FECHA_FIN_ORIGEN_SQL = f"""
CASE
    WHEN {fecha_sql("l.fecha_fin")} IS NOT NULL THEN 'real'
    WHEN l.duracion_unidad IN ('ANN', 'MON', 'DAY') AND {_DURACION_LEGIBLE_SQL}
         AND {fecha_sql("l.fecha_inicio")} IS NOT NULL THEN 'estimada_inicio'
    WHEN l.duracion_unidad IN ('ANN', 'MON', 'DAY') AND {_DURACION_LEGIBLE_SQL}
         AND {fecha_sql("a.fecha_adjudicacion")} IS NOT NULL THEN 'estimada_adjudicacion'
    ELSE 'desconocida'
END
"""

ORIGENES_FECHA_FIN: tuple[str, ...] = (
    "real",
    "estimada_inicio",
    "estimada_adjudicacion",
    "desconocida",
)


def fecha_fin_origen_sql() -> str:
    """Accessor de :data:`FECHA_FIN_ORIGEN_SQL`, simétrico a :func:`fecha_fin_sql`."""
    return FECHA_FIN_ORIGEN_SQL


# Lo que dice que un SDA aún no admite empresas (anuncio previo, consulta) o que ya no las
# admite. ``ADJ`` no está: es como se publican las primeras admitidas, y se entra después.
_SDA_SIN_ENTRADA_SQL = ", ".join(
    f"'{estado}'" for estado in (*ESTADOS_CERRADOS, *ESTADOS_PRE_LICITACION) if estado != "ADJ"
)

#: Los ``id_externo`` de los SDA que duran al menos hasta un día (su único marcador).
#:
#: En un SDA se entra mientras dura (LCSP, art. 224), así que ni la fecha de la primera fase
#: ni las primeras empresas admitidas lo cierran. Sin fecha de fin publicada, la duración se
#: cuenta desde el inicio o, si falta, desde la publicación: el sistema empieza después, y la
#: cuenta se queda corta en vez de darlo por vivo de más. Sin ninguna de las dos no sale.
#:
#: TED queda fuera: su aviso no distingue el sistema de un contrato específico suyo, y trae
#: su propio plazo de solicitudes en ``fecha_limite``.
SDA_VIVOS_SQL = f"""
SELECT l.id_externo FROM licitaciones l
CROSS JOIN LATERAL (SELECT l.fecha_publicacion AS fecha_adjudicacion) a
WHERE l.sistema_contratacion = 'sda' AND l.fuente <> 'ted'
  AND (l.estado IS NULL OR l.estado NOT IN ({_SDA_SIN_ENTRADA_SQL}))
  AND {FECHA_FIN_SQL} >= %s
"""


def en_plazo_sql(
    alias: str = "l", *, solo_abiertas: bool = True, tipada: bool | None = None
) -> str:
    """:func:`abierta_hoy_sql` para filtrar la tabla, con el día en sus dos marcadores.

    El array lo calcula una initplan y se busca por la clave primaria: con un ``IN`` dentro
    del ``OR``, Postgres leería la tabla entera.
    """
    limite = columna_nucleo_sql("fecha_limite", alias, tipada=tipada)
    con_plazo = f"{fecha_valida_sql('fecha_limite', alias, tipada=tipada)} AND {limite} >= %s"
    if solo_abiertas:
        con_plazo = f"{abierta_sql(f'{alias}.estado')} AND {con_plazo}"
    return f"(({con_plazo}) OR {alias}.id_externo = ANY(ARRAY({SDA_VIVOS_SQL})))"


def cierre_sql(alias: str = "l") -> str:
    """Hasta cuándo se puede entrar en lo que da :func:`en_plazo_sql`, con los mismos marcadores.

    Es su fecha límite, salvo en el SDA que sigue vivo el día en que pasa: la suya, si tenía,
    era la de la primera fase. Ese cierra cuando acaba, y sin fin publicado es ``NULL``.
    """
    limite, fin = f"{alias}.fecha_limite", f"substr({alias}.fecha_fin, 1, 10)"
    dia = f"COALESCE(substr({limite}, 1, 10), '')"
    # Muchos órganos ponen de plazo el propio fin, y el plazo trae además la hora.
    return (
        f"(CASE WHEN {alias}.id_externo = ANY(ARRAY({SDA_VIVOS_SQL})) AND {dia} <= %s "
        f"AND ({fin} IS NULL OR {fin} > {dia}) THEN {fin} ELSE {limite} END)"
    )


def fecha_referencia_abierta_sql(alias: str = "l") -> str:
    """Fecha ``YYYY-MM-DD`` desde la que se mide si una licitación sigue viva.

    Sin adjudicación y sin estado terminal no significa abierta: hay
    expedientes de 2019 que nadie cierra formalmente y que ninguna fuente va a
    adjudicar ya. El batch de baja los puntuaba cada noche, y además anclaban
    la ventana de referencia del monitor de drift en 2019 (run del
    2026-09-24): el PSI comparaba el histórico entero contra una foto que no era
    la de lo que de verdad está abierto.

    La referencia es el fin del plazo de ofertas y, si falta, la publicación.
    Texto recortado a diez caracteres: la misma comparación lexicográfica sobre
    ISO que usa ``PrediccionesRepository.purgar_cerradas``. ``NULL`` si faltan
    las dos: sin fecha no se puede afirmar que un expediente esté muerto, y
    quien usa el fragmento decide qué hacer con él. El corte lo fija
    ``services.ml.features.corte_abiertas_vivas``, que es quien lo comparte
    entre la población del scoring y su purga.
    """
    return (
        f"COALESCE(substr({alias}.fecha_limite, 1, 10), substr({alias}.fecha_publicacion, 1, 10))"
    )


def round_sql(expr: str, ndigits: int) -> str:
    """``ROUND`` para expresiones sobre columnas de coma flotante.

    Postgres no tiene ``round(double precision, int)`` (solo ``round(numeric,
    int)``), así que las columnas ``real`` (p. ej. ``importe``) rompen con un
    ``UndefinedFunction``. Redondeamos casteando a ``numeric`` y devolvemos el
    resultado como ``FLOAT`` (``double precision``). El cast final es
    importante: sin él Postgres devuelve ``Decimal``, que Pydantic v2 serializa
    como *string* en JSON y rompe el frontend (``value.toFixed is not a
    function``). Solo debe recibir fragmentos SQL constantes/whitelisted (nunca
    input de usuario): ``expr`` se interpola tal cual.
    """
    return f"CAST(ROUND(CAST({expr} AS numeric), {ndigits}) AS FLOAT)"


#: Plazo común salvo que el lote publique uno propio. Alias: lotes lo, licitaciones l.
PLAZO_EFECTIVO_SQL = "COALESCE(NULLIF(BTRIM(lo.fecha_limite), ''), l.fecha_limite)"


def instante_plazo_sql(expr: str) -> str:
    """Espejo de shared.dates.instante_de_plazo. Solo expresiones SQL constantes."""
    return (
        f"CASE WHEN {expr} ~ '[T ][0-9]{{2}}:[0-9]{{2}}.*(Z|[+-][0-9]{{2}}(:?[0-9]{{2}})?)$' "
        f"THEN nucleo_iso_a_timestamptz({expr}) END"
    )


def dia_plazo_sql(expr: str) -> str:
    """Día peninsular, también cuando el texto en UTC dice la víspera."""
    return (
        f"COALESCE(to_char(({instante_plazo_sql(expr)}) AT TIME ZONE 'Europe/Madrid', "
        f"'YYYY-MM-DD'), LEFT({expr}, 10))"
    )


def plazo_vivo_sql(
    expr: str, hoy_sql: str = "to_char(now() AT TIME ZONE 'Europe/Madrid', 'YYYY-MM-DD')"
) -> str:
    """Sin zona no se supone una hora. ``hoy_sql`` es SQL constante o un parámetro."""
    return f"COALESCE(({instante_plazo_sql(expr)}) > now(), LEFT({expr}, 10) >= {hoy_sql})"


# ── C1.1 / ADR-032: la base de comparación ──────────────────────────────────
#
# Vive aquí y no en ``services/`` porque la competencia esperada de la ficha
# (``db/repositories/competencia_esperada.py``) necesita la baja típica del
# ganador: la fórmula por fila tiene que ser una sola, y ``db/`` no puede
# importarla de arriba (ADR-024).
#
# Una baja es `(presupuesto - adjudicado) / presupuesto`. Si unas filas traen el
# presupuesto CON IVA y otras SIN, la media no es una media de nada: una baja
# del 21 % puede ser exactamente el IVA.
#
# Hasta v113 la fila no decía de qué base era su `importe`. Ahora `importe_tipo`
# lo dice para todo lo ingerido desde entonces, y el histórico anterior queda
# como `desconocido` — no se puede reinterpretar sin volver a parsear el CODICE.
#
# De ahí los dos predicados de abajo, que responden preguntas distintas:

#: Excluye lo que se SABE que lleva IVA. Es la corrección disponible hoy: no
#: recupera el histórico, pero deja de mezclar lo que ya está identificado.
#: Aplicarlo no vacía nada, porque `desconocido` sigue entrando.
SIN_IVA_CONOCIDO_SQL = (
    "(CASE WHEN a.lote_id IS NOT NULL THEN lo.importe_tipo = 'sin_iva' "
    "ELSE COALESCE(l.importe_tipo, 'desconocido') <> 'con_iva' END)"
)

#: Solo filas con base sin IVA **declarada**. Es lo que hace verdad un
#: `base: "sin_iva"` en la respuesta, y hoy devuelve poco: `importe_base_sin_iva`
#: se puebla con la re-ingesta, no con la migración. Por eso es opt-in y el
#: default declara `base: "mixta"` — decir "sin IVA" sobre una población mixta
#: sería la misma mentira que el ítem vino a quitar, con otra etiqueta.
BASE_DECLARADA_SQL = (
    "(CASE WHEN a.lote_id IS NOT NULL THEN lo.importe_tipo = 'sin_iva' "
    "ELSE l.importe_tipo = 'sin_iva' AND l.importe_base_sin_iva IS NOT NULL END)"
)

#: El presupuesto del expediente entero, o ``NULL`` si lleva IVA.
BASE_DEL_EXPEDIENTE_SQL = (
    "CASE WHEN l.importe_tipo IS NULL OR l.importe_tipo <> 'con_iva' "
    "THEN COALESCE(l.importe_base_sin_iva, l.importe) END"
)

#: Presupuesto efectivo prefiriendo la base sin IVA cuando está declarada.
#: Sin base acreditada del lote no se divide por el total del expediente.
BASE_COMPARABLE_SQL = (
    "CASE WHEN a.lote_id IS NOT NULL THEN "
    "CASE WHEN lo.importe_tipo = 'sin_iva' THEN lo.importe END "
    f"ELSE {BASE_DEL_EXPEDIENTE_SQL} END"
)

#: Filas cuyo ``importe`` es un presupuesto base contra el que medir una baja.
#: TED no lo publica: su ``importe`` es el valor estimado (BT-27, con
#: prórrogas) o, sin él, el propio adjudicado (BT-161), ver
#: ``scraper/connectors/ted.py``. Contra lo adjudicado da una baja inflada o un
#: 0 por construcción: medido el 2026-11-07, el 83 % de sus pares valía 0.
CON_PRESUPUESTO_BASE_SQL = "l.fuente <> 'ted'"

#: Además, que haya habido una puja contra él: los avisos agregados (``AGR``) juntan
#: contratos ya celebrados.
CON_PUJA_SQL = f"{CON_PRESUPUESTO_BASE_SQL} AND COALESCE(l.estado, '') <> 'AGR'"

#: Un ``importe`` sin IVA que no es la base es el valor estimado o lo adjudicado
#: (``scraper/connectors/pscp.py``).
IMPORTE_ES_BASE_SQL = (
    "(l.importe_base_sin_iva IS NOT NULL OR (l.importe_tipo = 'sin_iva') IS NOT TRUE)"
)

#: Lo que se pide a cualquier adjudicación (``a``) para medirla contra su presupuesto.
#: La que no dice su lote se mide contra el expediente entero, salvo que publique dos
#: lotes o más: con uno solo es ese (``scraper/codice_parser.py``). El ``NOT EXISTS`` va
#: fuera del ``OR``: dentro, Postgres lo evalúa dos veces por fila.
PUJA_CON_PRESUPUESTO_SQL = (
    f"{CON_PUJA_SQL} AND (a.lote_id IS NOT NULL OR {IMPORTE_ES_BASE_SQL}) "
    "AND NOT EXISTS (SELECT 1 FROM lotes suyo "
    "WHERE a.lote_id IS NULL AND suyo.licitacion_id = a.licitacion_id OFFSET 1)"
)

#: Valores del campo `base` que las respuestas comparativas declaran.
BASE_SIN_IVA = "sin_iva"
BASE_MIXTA = "mixta"

#: Cuántas veces el presupuesto puede llegar a ser lo adjudicado antes de que el
#: par cuente como imposible (error de fuente o modificado mal atribuido). Una
#: sola constante para el SQL de `db/` y para las bajas que `services/` calcula
#: en Python: con el número escrito a mano en cada sitio, el Mapa de
#: competidores llegó a no filtrar nada y una fila de 87.095 € sobre un lote de
#: 100 € hundió la baja media de una empresa a -1.692 %.
TOLERANCIA_SOBRECOSTE = 1.5

#: Fracción del presupuesto por debajo de la cual lo adjudicado no es un total
#: sino un **precio unitario** (la tarifa por hora de un acuerdo marco contra el
#: presupuesto de cuatro años): la «baja» sale del 95 % o más y no describe una
#: puja. Entre el 80 % y el 95 % la distribución es rala y continua; el pico
#: está pegado al 100 %.
SUELO_PRECIO_UNITARIO = 0.05

# Para comparar una fila de adjudicación contra su presupuesto real (el del
# lote, no el del expediente completo). Antes de v65_lotes, comparar un lote
# contra l.importe sobreestimaba sistemáticamente la baja de cualquier
# expediente con más de un lote — db/repositories/pricing.py lo parcheaba
# descartando ratios > 1 en vez de corregir el denominador, perdiendo esas
# filas de la distribución en vez de arreglarlas. Usa `BASE_COMPARABLE_SQL`, no
# `COALESCE(lo.importe, l.importe)`: prefiere la base sin IVA declarada y cae
# al `importe` histórico cuando no la hay. La diferencia
# solo se nota en las filas re-ingeridas tras v113, que son las únicas que
# tienen ese dato — para el resto es el mismo número. Descarta pares sin
# importes positivos y outliers donde el adjudicado supera el presupuesto en
# más de un 50 % (errores de fuente o modificados mal atribuidos). Asume alias
# ``l`` (licitaciones), ``a`` (adjudicaciones) y ``lo`` (``LEFT JOIN lotes``).
#
# Y descarta lo que no es una puja por todo lo que mide el presupuesto (ADR-049):
# lo de `PUJA_CON_PRESUPUESTO_SQL`, los precios unitarios y la adjudicación
# parcial, que contra el total da una baja de más de la mitad sin que nadie la
# ofertara. Es parcial la que comparte unidad con otra de importe distinto o sin
# publicar (el mismo importe repetido es una UTE o un acuerdo marco).
NO_ES_PARCIAL_SQL = (
    "NOT EXISTS (SELECT 1 FROM adjudicaciones otra "
    "WHERE otra.licitacion_id = a.licitacion_id "
    "AND otra.importe_adjudicado IS DISTINCT FROM a.importe_adjudicado "
    "AND otra.lote_id IS NOT DISTINCT FROM a.lote_id)"
)
VALID_PAIR_LOTE = (
    f"({BASE_COMPARABLE_SQL}) > 0 AND a.importe_adjudicado > 0 "
    f"AND a.importe_adjudicado <= ({BASE_COMPARABLE_SQL}) * {TOLERANCIA_SOBRECOSTE} "
    f"AND a.importe_adjudicado >= ({BASE_COMPARABLE_SQL}) * {SUELO_PRECIO_UNITARIO} "
    f"AND {PUJA_CON_PRESUPUESTO_SQL} AND {NO_ES_PARCIAL_SQL}"
)

#: El presupuesto contra el que se mide la baja de una fila, o ``NULL`` si el par no
#: se puede comparar. Para quien divide en Python.
PRESUPUESTO_DE_LA_BAJA_SQL = f"CASE WHEN {VALID_PAIR_LOTE} THEN {BASE_COMPARABLE_SQL} END"

# Baja porcentual de una fila de adjudicación contra su presupuesto real.
# Único punto de esta fórmula fuera de la agregación por licitación
# (``db/repositories/ml_dataset.py``, que suma lo adjudicado por expediente
# antes de dividir).
BAJA_PCT_SQL = f"(({BASE_COMPARABLE_SQL}) - a.importe_adjudicado) / ({BASE_COMPARABLE_SQL}) * 100"


def bajas_por_lote_sql(licitaciones: str = "licitaciones", cumple: str = "TRUE") -> str:
    """Una fila por contrato y lote con baja calculable.

    Columnas: ``licitacion_id, lote_id, base, adjudicado, fecha, baja_pct, duda`` (``NULL``
    = confirmada). Al revés que en :data:`BAJA_PCT_SQL`, que mide fila a fila, un importe
    repetido cuenta una vez y los distintos se suman antes de comparar. Con varias empresas
    siempre queda en duda: la fuente no dice si van en UTE o si es un acuerdo marco con
    varios ganadores. Solo entra lo de :data:`PUJA_CON_PRESUPUESTO_SQL`, y no el lote
    con alguna adjudicación sin importe: la suma no lo cubriría.

    ``licitaciones`` es la tabla o el CTE del que salen los contratos y ``cumple``, lo que
    tiene que cumplir alguna adjudicación del lote (alias ``a`` y ``l``).
    """
    return f"""
SELECT t.licitacion_id, t.lote_id, t.base, t.adjudicado, t.fecha,
       (t.base - t.adjudicado) / t.base * 100 AS baja_pct, t.duda
FROM (
    SELECT a.licitacion_id, a.lote_id, max({BASE_COMPARABLE_SQL}) AS base,
           sum(DISTINCT a.importe_adjudicado) AS adjudicado,
           min(a.fecha_adjudicacion) AS fecha,
           CASE WHEN count(DISTINCT a.importe_adjudicado) > 1
                  OR count(DISTINCT {empresa_key_sql("a")}) > 1 THEN 'varias_adjudicaciones'
                WHEN bool_and({BASE_DECLARADA_SQL}) IS NOT TRUE THEN 'iva_desconocido' END AS duda
    FROM adjudicaciones a
    JOIN {licitaciones} l ON l.id_externo = a.licitacion_id
    LEFT JOIN lotes lo ON lo.id = a.lote_id
    WHERE {PUJA_CON_PRESUPUESTO_SQL}
    GROUP BY a.licitacion_id, a.lote_id
    HAVING bool_and(COALESCE(a.importe_adjudicado, 0) > 0) AND bool_or({cumple})
) t
WHERE t.base > 0 AND t.adjudicado <= t.base * {TOLERANCIA_SOBRECOSTE}
  AND t.adjudicado >= t.base * {SUELO_PRECIO_UNITARIO}
"""


#: Una fila por precio por hora leído de un pliego. La IA que lo leyó deja el dato en
#: ``data_json``, que es texto: uno que no sea JSON no puede tumbar la consulta. Es lo
#: leído, sin el contraste con su cita que hace ``services/rag/ficha_vigente.py`` (ADR-046).
TARIFAS_SQL = """
SELECT t.licitacion_id, x ->> 'role' AS perfil, (x ->> 'max_rate_eur_hour')::float8 AS eur_hora,
       (x #>> '{evidence,0,documento_id}')::int AS documento_id,
       (x #>> '{evidence,0,page_number}')::int AS pagina
FROM tender_fact_sheets t
CROSS JOIN LATERAL jsonb_path_query(
    CASE WHEN t.data_json IS JSON OBJECT THEN t.data_json::jsonb END,
    '$.rate_cards[*] ? (@.max_rate_eur_hour.type() == "number")'
) x
"""


def exclude_duplicados_sql(col: str = "l.id_externo") -> str:
    """Cláusula SQL para excluir filas no-canónicas en consultas analíticas.

    ``col`` es la columna que referencia a ``licitaciones.id_externo`` en la
    query llamadora (``l.id_externo``, ``a.licitacion_id``…). Centralizada
    para no repetir la subquery en cada servicio. Solo excluye duplicados
    ``confirmed``; los ``pending`` cuentan hasta que un humano los confirme.

    La lógica de dominio del dedupe (matching, marcado, cursor) sigue en
    ``services/dedupe.py``; aquí vive solo el fragmento SQL, que es lo que
    ADR-022 pide tener en ``db/`` y lo que ``db/`` necesita poder interpolar
    sin importar hacia arriba.
    """
    # S608: `col` es una referencia de columna fija escrita por los servicios
    # llamadores, nunca input de usuario; los valores siempre van con ?.
    subquery = "(SELECT licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed')"
    return f"{col} NOT IN {subquery}"


def exclude_ted_pendiente_sql(adj: str = "a", alias: str = "l") -> str:
    """Excluye el par aviso TED ``pending``-adjudicatario que su canónica ya trae.

    Se suma a :func:`exclude_duplicados_sql` donde se lee la vigencia por
    adjudicación (Renovaciones, los vencimientos de una cuenta, las etiquetas
    de retención). TED guarda la vigencia de todos sus avisos, y su
    ``pending`` apunta a otro aviso TED: si la canónica adjudica a la misma
    empresa, el contrato vencería dos veces. Si no, es otro lote u otro
    contrato y se queda: ``pending`` no basta para retirarlo de una métrica
    (ADR-026 §D23). Medido el 2026-12-01: 48 avisos TED adjudicados en
    ``pending`` con 67 pares, de los que la canónica repite el adjudicatario
    en 19.

    Vale igual para el par que ``services.dedupe_revision`` separó sin evidencia:
    la regla no dijo que fueran dos contratos, dijo que no lo sabía.
    """
    return (
        f"NOT ({alias}.fuente = 'ted' AND EXISTS ("
        "SELECT 1 FROM licitaciones_duplicados d "
        "JOIN adjudicaciones c ON c.licitacion_id = d.canonical_id "
        f"WHERE d.licitacion_id = {alias}.id_externo "
        "AND (d.status = 'pending' OR d.resolved_by = 'auto:sin_evidencia') "
        f"AND (c.empresa_id = {adj}.empresa_id OR c.nombre = {adj}.nombre)))"
    )


def exclude_duplicados_presentacion_sql(col: str = "l.id_externo") -> str:
    """Como :func:`exclude_duplicados_sql`, pero también esconde los ``pending``.

    **Es para superficies de PRESENTACIÓN, no para métricas** (ADR-026 §D23).

    La diferencia importa porque el error de cada lado es distinto:

    - En el **Radar** o en un listado, mostrar tres veces el mismo contrato
      —porque TED acuñó un ``publication-number`` por anuncio— es ruido que el
      usuario ve y no puede arreglar. Esconder de más cuesta que un expediente
      aparezca una vez en vez de tres; el original sigue ahí.
    - En **cuota de mercado o HHI**, retirar un contrato que resultó no ser
      duplicado falsea la métrica para siempre. Por eso `exclude_duplicados_sql`
      sigue mirando solo ``confirmed``, y no se toca.

    `detect_republicaciones` marca **siempre** ``pending`` y explica por qué no
    puede marcar ``confirmed``: coincidir en órgano, CPV4, año-mes y título es
    bastante para decidir qué se enseña, no para retirar un contrato de una
    métrica. Esta función es exactamente esa distinción, escrita en SQL.

    La superficie pública **no** necesita esto: colapsa por
    :func:`clave_canonica_sql`, que es la misma clave que
    ``services.dedupe.republicacion_key``, así que ya publica una sola fila por
    contrato sin consultar la tabla.
    """
    subquery = (
        "(SELECT licitacion_id FROM licitaciones_duplicados "
        "WHERE status IN ('confirmed', 'pending'))"
    )
    return f"{col} NOT IN {subquery}"


def nif_de_ute_sql(alias: str = "e") -> str:
    """El NIF de la ficha de ``empresas`` es de UTE, como ``shared.normalization.nif_de_ute``.

    Mira solo la forma: un NIF con el control mal no llega a ``nif_canonico``.
    """
    return f"(COALESCE({alias}.nif_canonico, '') ~ '^(ES)?U[0-9]{{7}}[0-9A-J]$')"


def es_ute_sql(alias: str = "e") -> str:
    """La ficha de ``empresas`` es una UTE: está marcada o su NIF es de UTE.

    El NIF cubre las fichas anteriores a que la resolución las marcara por él.
    """
    return f"({alias}.es_ute = 1 OR {nif_de_ute_sql(alias)})"


def excluir_contratos_menores_sql(col: str = "a.licitacion_id") -> str:
    """Cláusula SQL que deja fuera los contratos menores (fuente ``placsp_menores``).

    Para la analítica de competidores: un contrato menor (mediana de 4.950 € en
    la muestra del 2026-10-24) no compite con una licitación abierta, y mezclado
    en la cuota de mercado o el HHI infla el recuento de adjudicaciones de quien
    acumula menores. El prefijo del ``id_externo`` es la fuente
    (``placsp_menores:<órgano>:<expediente>``, ver
    ``scraper/connectors/placsp_menores.py``), así que no hace falta el JOIN con
    ``licitaciones``. El ``IS NULL``: con una columna NULL (lado derecho de un
    LEFT JOIN) la fila se conserva en vez de caerse en silencio (no se usa
    ``IS DISTINCT FROM 'x'``, que el test de tablas citadas lee como tabla).
    Sin placeholders: no desalinea los ``%s`` de quien la siembra.
    """
    # S608: `col` es una referencia de columna fija escrita por el llamante.
    return f"({col} IS NULL OR split_part({col}, ':', 1) <> 'placsp_menores')"


def motivo_sin_adjudicar_sql(alias: str = "l") -> str:
    """Por qué el expediente **entero** acabó sin adjudicar, según su fuente; ``NULL`` si no consta.

    Cuenta si nadie ganó nada y la fuente lo dice de todo el expediente o de todos
    sus lotes: con un lote desierto de diez, el concurso no quedó desierto, y si no se
    guardan todos (``faltan_lotes``) no se sabe. Con motivos distintos por lote,
    ``sin_adjudicar``.
    """
    # S608: `alias` es un alias de tabla fijo escrito por el llamante.
    return (
        "(SELECT CASE WHEN COUNT(DISTINCT r.motivo) = 1 THEN MIN(r.motivo) "
        "ELSE 'sin_adjudicar' END "
        f"FROM resultados_sin_adjudicar r WHERE r.licitacion_id = {alias}.id_externo "
        "HAVING NOT bool_or(r.faltan_lotes) "
        "AND (bool_or(r.lote_numero = '') OR COUNT(*) >= (SELECT NULLIF(COUNT(*), 0) "
        f"FROM lotes lo WHERE lo.licitacion_id = {alias}.id_externo)) "
        "AND NOT EXISTS (SELECT 1 FROM adjudicaciones g "
        f"WHERE g.licitacion_id = {alias}.id_externo))"
    )


def motivo_fallida_sql(alias: str = "l") -> str:
    """Por qué se cerró sin contrato: :func:`motivo_sin_adjudicar_sql` o ``anulada``; si no, ``NULL``.

    ``anulada`` solo si la fuente no detalla el resultado: PSCP pone en el expediente el
    estado de una de sus filas, y con un lote desistido de dos no se anuló el concurso.
    El SDA en el que todavía se entra no se ha cerrado, aunque conste como adjudicado.
    """
    # Como :func:`admite_empresas_sql`, pero buscando la fila: con la lista de todos los SDA
    # en cada subconsulta, el coste estimado llega al de compilar (JIT) y 0,1 s pasan a 3.
    vivos = SDA_VIVOS_SQL.replace("%s", "to_char(now() AT TIME ZONE 'Europe/Madrid', 'YYYY-MM-DD')")
    return (
        f"(CASE WHEN {alias}.estado IN ('RES', 'ADJ', 'ANUL') AND NOT EXISTS (SELECT 1 "
        f"FROM ({vivos}) sda WHERE sda.id_externo = {alias}.id_externo) THEN COALESCE("
        f"{motivo_sin_adjudicar_sql(alias)}, "
        f"CASE WHEN {alias}.estado = 'ANUL' AND NOT EXISTS (SELECT 1 FROM adjudicaciones g "
        f"WHERE g.licitacion_id = {alias}.id_externo) AND NOT EXISTS (SELECT 1 "
        f"FROM resultados_sin_adjudicar r WHERE r.licitacion_id = {alias}.id_externo) "
        "THEN 'anulada' END) END)"
    )


def motivo_de_la_anterior_sql(id_sql: str) -> str:
    """Cómo acabó la convocatoria que la licitación ``id_sql`` parece repetir; ``NULL`` si ninguna."""
    return (
        f"(SELECT {motivo_fallida_sql('ant')} FROM relanzamientos rl "
        f"JOIN licitaciones ant ON ant.id_externo = rl.anterior_id WHERE rl.licitacion_id = {id_sql})"
    )


#: La fila de ``licitaciones`` parece volver a sacar un concurso que no se adjudicó.
ES_RELANZADA_SQL = f"({motivo_de_la_anterior_sql('licitaciones.id_externo')} IS NOT NULL)"


def universo_competencia_sql() -> str:
    """Lo adjudicado que cuenta en Competencia: el ranking y el análisis de una empresa.

    :func:`universo_organos_sql` sin los contratos menores. ``AGR`` también lo son: las
    listas que publica la PSCP, con una mediana de unos 1.000 € en las 12.433 adjudicaciones
    de 2026. Un solo fragmento para las dos pantallas porque con uno cada una el resumen decía
    69 contratos de una empresa y su análisis, 41. Alias fijos: ``a`` y ``l``.
    """
    return f"({universo_organos_sql('l')} AND {excluir_contratos_menores_sql('a.licitacion_id')})"


# ── Plegado de acentos en SQL ─────────────────────────────────────────────
# Pares de `translate()` para que una tilde distinta no convierta dos valores
# iguales en dos valores distintos. Hasta 2026-09 estaban además copiados como
# `_FOLD_SRC`/`_FOLD_DST` privados en `db/repositories/aggregates.py`, con un
# comentario que pedía tocar los dos sitios a la vez; ahora hay uno solo y
# aquel módulo importa de aquí.
FOLD_SRC = "áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ"
FOLD_DST = "aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC"

#: Tabla de plegado equivalente a :data:`FOLD_SRC`/:data:`FOLD_DST` en Python.
#: La usan los llamantes que tienen que plegar el *needle* antes de mandarlo
#: como parámetro, para que la comparación se haga plegada en los dos lados.
FOLD_TABLE = str.maketrans(FOLD_SRC, FOLD_DST)


def _literal_constante_sql(valor: str) -> str:
    """``valor`` entre comillas simples, para interpolarlo como literal SQL.

    **Solo para constantes de este módulo**, nunca para nada que venga de fuera:
    no escapa, rechaza. Los tres caracteres prohibidos son los que harían que
    el mismo literal dijera cosas distintas según por dónde viaje la sentencia:
    la comilla cerraría el literal; la barra invertida sería un escape con
    ``standard_conforming_strings`` apagado; y el ``%`` lo interpreta psycopg
    como marcador en una sentencia con parámetros mientras SQLAlchemy lo dobla
    por su cuenta, así que el texto crudo y el compilado dejarían de coincidir.
    Como el valor es una constante, el fallo salta al importar el módulo, no en
    una petición.
    """
    prohibidos = sorted({"'", "\\", "%"} & set(valor))
    if prohibidos:
        raise ValueError(f"literal SQL con caracteres no admitidos: {prohibidos!r}")
    return f"'{valor}'"


#: Los dos argumentos de ``translate()`` **ya como literales SQL**, y la única
#: fuente de su texto: el plegado de ``aggregates`` (texto) y el del listado
#: (SQLAlchemy) los interpolan desde aquí.
#:
#: Que sean literales y no parámetros ligados no es estética. Un índice de
#: expresión solo se usa si la expresión de la consulta coincide con la del
#: índice, y ``translate(titulo, $1, $2)`` no coincide con
#: ``translate(titulo, 'áà…', 'aa…')``: con psycopg 3 los parámetros viajan
#: aparte (*server-side binding*), y en cuanto Postgres pasa a plan genérico
#: —sentencia preparada tras varias ejecuciones— los ``$n`` ya no se pliegan a
#: constantes y el índice deja de valer sin que falle nada. Son constantes de
#: código, así que interpolarlas no abre ninguna inyección.
FOLD_SRC_SQL = _literal_constante_sql(FOLD_SRC)
FOLD_DST_SQL = _literal_constante_sql(FOLD_DST)


def fold_expr(column: str) -> str:
    """Expresión SQL que pliega tildes y mayúsculas de ``column``.

    Aproximación de ``shared/services fold_text`` (NFKD sin tildes +
    ``casefold``) sin la extensión ``unaccent``, que no está habilitada.
    Cubre el repertorio acentuado real de los nombres de órganos españoles;
    cualquier carácter fuera del mapa queda igual (mismo resultado que
    ``fold_text`` para ASCII).

    Vive aquí y no en el repositorio que la estrenó porque tres módulos la
    necesitan —el constructor de filtros de ``aggregates``, la clave canónica
    de este mismo fichero y el ranking de órganos— y la versión de
    ``aggregates`` era privada, así que los otros dos la re-tecleaban.

    El texto emitido es **el mismo carácter a carácter** que antes de que las
    dos tablas pasaran a :data:`FOLD_SRC_SQL`/:data:`FOLD_DST_SQL`: forma parte
    de la clave canónica, y el índice de ``v101`` congela esa expresión
    (``tests/test_clave_canonica_index.py``). También es la expresión que
    indexan los GIN trigram de la búsqueda ``q`` (``v143``).
    """
    return f"lower(translate({column}, {FOLD_SRC_SQL}, {FOLD_DST_SQL}))"


def escape_like(texto: str) -> str:
    r"""``texto`` listo para ir dentro de un patrón ``LIKE``/``ILIKE`` como literal.

    Escapa los dos comodines (``%``, ``_``) **y la barra invertida, que va
    primero**. Postgres usa ``\`` como carácter de escape de ``LIKE`` aunque la
    sentencia no lleve ``ESCAPE``, así que una barra del usuario sin doblar no
    es texto: ``C:\100`` pedía «un 1 literal» y casaba con ``C:100``, no con lo
    escrito; y si quedaba al final del patrón (``%,SAP\``), Postgres rechazaba
    la consulta («LIKE pattern must not end with escape character»). Doblarla
    después de escapar los comodines tampoco vale: doblaría las barras que
    acaban de escaparlos.

    Es la única copia. Hubo seis —cuatro ``_escape_like`` privados y dos
    escritos en línea— y dos de ellos se dejaban la barra
    (``tests/test_escape_like.py``; en las reglas de vigilancia lo había
    encontrado ``tests/test_watchlist_rules_maquina_property.py``). El
    llamante compone el patrón alrededor del resultado
    (``f"%{escape_like(q)}%"``); lo que no puede hacer es recortarlo o
    transformarlo después, porque partiría un par de escape.
    """
    return texto.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


# ── Órgano por palabras ──────────────────────────────────────────────────

#: Lo que en un nombre de órgano no distingue a uno de otro: los enlaces y los
#: calificativos que la fuente pone o no («Diputación Provincial de Granada»,
#: «Cabildo Insular de Tenerife»; quien escribe se los come).
_RELLENO_ORGANO = frozenset(
    {"de", "del", "d", "la", "las", "los", "el", "l", "provincial", "insular", "foral"}
)
#: La clase de órgano tal como la escribe la fuente en otras lenguas, plegada y
#: recortada para que una raíz cubra las variantes: «Ajuntament de Barcelona»
#: (589 filas) frente a «Ayuntamiento de Barcelona» (4), medido 2026-10-17.
#: Cualquier forma del grupo trae el grupo entero.
_GRUPOS_ORGANO: tuple[tuple[str, ...], ...] = (
    ("ayuntamiento", "ajuntament", "concello", "udala"),
    ("universidad", "universitat", "universidade"),
    ("diputacio", "deputacion"),
    ("consejeria", "conselleria"),
    ("mancomunidad", "mancomunitat"),
)
_SINONIMOS_ORGANO: dict[str, tuple[str, ...]] = {
    forma: grupo for grupo in _GRUPOS_ORGANO for forma in grupo
} | {"diputacion": ("diputacio", "deputacion")}


def palabras_de_organo(nombre: str) -> list[tuple[str, ...]]:
    """Las palabras que distinguen a un órgano, plegadas y con sus variantes.

    Un órgano casa si su nombre plegado contiene **cada** palabra (alguna de
    sus variantes): quien escribe no copia el nombre de la fuente, y
    «Diputación de Granada» no está en ninguna fila mientras «Diputación
    Provincial de Granada» está en 30 (medido 2026-10-17). Lo comparten el
    órgano de la frase del Investigador y el de una regla de vigilancia, para
    que la alerta creada desde una búsqueda avise de lo que la búsqueda
    enseñaba.
    """
    palabras = []
    for palabra in nombre.translate(FOLD_TABLE).lower().split():
        palabra = re.sub(r"^[dl]['\u2019]", "", palabra.strip(".,;:"))
        if palabra and palabra not in _RELLENO_ORGANO:
            palabras.append(_SINONIMOS_ORGANO.get(palabra, (palabra,)))
    return palabras


def patron_palabra(variantes: Sequence[str]) -> str:
    """Patrón de Postgres para una palabra ya plegada, entera: «inta» no casa con «quintanar».

    Con varias formas (las de :func:`palabras_de_organo`) basta el principio, porque
    son raíces: «diputacio» es la de «diputació» y «diputación». Un símbolo en un borde
    va literal: ahí no hay palabra que delimitar.
    """
    formas = "|".join((r"\m" if v[0].isalnum() else "") + re.escape(v) for v in variantes)
    entera = len(variantes) == 1 and variantes[0][-1].isalnum()
    return f"({formas})" + (r"\M" if entera else "")


def palabras_completas_sql(columna: str, n: int) -> str:
    """``columna`` contiene ``n`` palabras: un marcador por :func:`patron_palabra`."""
    if n == 0:
        return "FALSE"
    return "(" + " AND ".join([f"{fold_expr(columna)} ~ %s"] * n) + ")"


#: Lo que en un título dice que «SAP» es el programa y no unas siglas.
_TITULO_DE_SOFTWARE = (
    r"\m(licencias?|llicencies|software|aplicacion(es)?|aplicativo|erp|modulos?|implantacion|"
    r"master|curso|formacion|docencia|consultor(ia)?|programacion|informatic[oa]s?|nominas?)\M"
)


def tecnologia_comprobada_sql(alias: str = "l", *, sap: bool = False) -> str:
    """¿La etiqueta de tecnología se sostiene, o puede ser una palabra ambigua?

    Dos marcadores: la etiqueta y sus palabras inequívocas (``text[]``). Tiene que venir
    del texto, no del modelo, y apoyarse en una de ellas o en un CPV de informática.
    A «SAP» (``sap=True``) le valen además los CPV de equipos y su mantenimiento, y un
    título que hable de software: leídos los 138 sin CPV de informática el 2026-12-30,
    unos 110 eran SAP. A las demás no, que con el 302 entran los cables Lightning.
    """
    pruebas = [
        f"string_to_array(lower(COALESCE({alias}.raw_keywords, '')), ',') && %s::text[]",
        f"COALESCE({alias}.cpv, '') ~ '^(48|72{'|302|5032' if sap else ''})'",
    ]
    if sap:
        pruebas.append(f"{fold_expr(f'{alias}.titulo')} ~ '{_TITULO_DE_SOFTWARE}'")
    etiqueta = tecnologia_en_csv_sql(f"{alias}.tecnologia", n=1)
    return f"({etiqueta} AND ({' OR '.join(pruebas)}))"


def tecnologia_tokens_sql(col: str) -> str:
    """Los códigos de tecnología de la fila como ``text[]``, sin espacios.

    ``licitaciones.tecnologia`` guarda un CSV (``"SAP,SALESFORCE"``). Esta es
    **la** expresión normalizada de ese CSV: la comparten el filtro de los
    agregados, el del listado (SQLAlchemy) y el índice GIN de ``v142``, y por eso tiene que
    seguir siendo una sola. Un índice de expresión solo se usa si la consulta
    repite su expresión; una grafía distinta —otro orden de ``replace`` y
    ``COALESCE``, un ``trim`` por elemento— no rompe ningún resultado, solo
    devuelve la consulta al escaneo secuencial en silencio.

    ``replace`` quita **todos** los espacios, no solo los de los bordes: era la
    normalización del listado, y la del agregado (``trim`` de cada código tras
    explotar el CSV) solo se distinguía en un código con un espacio *dentro*,
    que la ingesta no produce (``",".join`` de claves de
    ``config.keywords.TECHNOLOGY_KEYWORDS``, todas sin espacios). ``COALESCE``
    convierte el ``NULL`` en la lista vacía, que no solapa con nada.
    """
    return f"string_to_array(replace(COALESCE({col}, ''), ' ', ''), ',')"


def tecnologia_en_csv_sql(col: str, *, n: int, marcador: str = "%s") -> str:
    """«Alguno de estos ``n`` códigos está en el CSV de tecnologías de la fila».

    ``licitaciones.tecnologia`` no guarda un código: guarda ``"SAP,SALESFORCE"``.
    La igualdad (``l.tecnologia = %s``) se dejaba fuera todos los expedientes
    multi-tecnología, así que filtrar el ámbito por SAP escondía justo los que
    además llevan otra — y el mismo filtro daba recuentos distintos según por
    qué superficie entrara: el listado y los agregados explotaban el CSV,
    ``load_for_competitors`` comparaba por igualdad.

    **Solapamiento de arrays** (``&&``) contra :func:`tecnologia_tokens_sql`, y
    no el ``EXISTS (… unnest …)`` que hubo hasta 2026-09. La semántica es la
    misma —casa un código **entero** del CSV, nunca una subcadena: ``SAP`` no
    trae ``SAPHANA``; distingue mayúsculas, como antes; y con varios códigos
    basta uno—, pero la forma cambia lo que el planificador puede hacer: el
    ``unnest`` era un subplan por fila sin índice posible, y ``&&`` sobre una
    expresión fija es un operador que un GIN (``array_ops``) sobre esa misma
    expresión resuelve (``v142_lic_tecnologia_tokens_gin``).

    Delante va ``{col} IS NOT NULL``. No cambia el resultado —una fila sin
    tecnología da la lista vacía, que no solapa con nada—, pero implica el
    predicado de ``idx_lic_tecnologia_cubriente`` (``WHERE tecnologia IS NOT
    NULL``, v144), y cualquier btree sobre ``tecnologia`` la resuelve también.
    Sin ella, y sin el GIN, cada consulta del ámbito SAP era un Seq Scan de las
    ~713k filas (~870 MB, el 98,7 % sin etiqueta), y las vistas de Mercado con
    ``?tecnologia=SAP``, que encadenan varias, tardaban 33-41 s en producción
    (2026-09-25). Con ella el plan recorre solo las ~10k filas etiquetadas:
    medido con ``idx_lic_tecnologia``, que en producción es parcial con ese
    predicado (la cadena de Alembic, v21, lo crea sin él), el coste estimado
    baja de 229k a 11k y la consulta tarda 72 ms con la caché caliente. Con el
    índice cubriente, además, sin leer el heap.

    Los ``n`` valores van con marcadores —uno por código, como siempre, para no
    cambiar lo que los llamantes pasan en ``params``— y el ``::text[]`` fija el
    tipo del array: psycopg manda los ``str`` como ``unknown`` y así la
    resolución del operador no depende de eso.
    """
    if n <= 0:
        raise ValueError("tecnologia_en_csv_sql necesita al menos un código")
    marcadores = ",".join([marcador] * n)
    return f"({col} IS NOT NULL AND {tecnologia_tokens_sql(col)} && ARRAY[{marcadores}]::text[])"


def en_provincias_sql(prefijo: str, nombres: Sequence[str]) -> tuple[str, list[str]]:
    """``(condición, parámetros)``: la fila es de alguna de estas provincias.

    Por el nombre publicado y por el código NUTS: de las 10.287 de Barcelona con
    tecnología solo 405 traían el nombre (2026-12-31), y otras lo escriben de dos
    maneras («Valencia/València»). ``prefijo`` es ``""``, ``"l."``, ``"licitaciones."``…
    """
    provincias = {provincia_de(None, nombre) or nombre for nombre in nombres}
    publicados = list(dict.fromkeys([*nombres, *sorted(provincias)]))
    codigos = [c for nombre in sorted(provincias) for c in NUTS_POR_PROVINCIA.get(nombre, ())]
    partes = [f"{prefijo}provincia IN ({','.join(['%s'] * len(publicados))})"]
    if codigos:
        partes.append(f"{prefijo}nuts_code IN ({','.join(['%s'] * len(codigos))})")
    return f"({' OR '.join(partes)})", [*publicados, *codigos]


# ── Guarda de fecha bien formada ──────────────────────────────────────────
# Cotas del rango lexicográfico que excluye fechas claramente malformadas. Son
# constantes públicas además del fragmento porque `db/repositories/
# licitaciones.py` construye SQLAlchemy Core y necesita los extremos sueltos,
# no el texto ya compuesto.
ISO_MIN = "1900"
ISO_MAX = "3000"


def empresa_key_sql(alias: str = "a") -> str:
    """Clave de competidor de una fila de ``adjudicaciones``.

    No es una columna: ``empresas`` no tiene ninguna. Replica lo que hace
    ``services/adjudicaciones.py`` —NIF normalizado, y el nombre normalizado
    como último recurso— anteponiendo ``empresa_id``, que es la resolución de
    entidad ya hecha en ingesta, cuando la fila la trae.

    Sube aquí porque la necesitan dos consultas que no se conocen entre sí: el
    HHI de ``aggregates`` y las batallas de F3.2 en ``pursuits``. Dos
    definiciones distintas de «quién es este competidor» darían dos respuestas
    distintas a la misma pregunta, y la segunda ya nació preguntándole a
    ``empresas.empresa_key``, que no existe.
    """
    return (
        f"COALESCE({alias}.empresa_id::text, "
        f"NULLIF(upper(regexp_replace({alias}.nif, '[^A-Za-z0-9]', '', 'g')), ''), "
        f"NULLIF(upper(trim({alias}.nombre)), ''))"
    )


def normaliza_codigo(code: str) -> str:
    """Código de lista controlada CODICE listo para comparar: sin ceros a la izquierda.

    La fuente publica ``01`` y ``1`` para el mismo procedimiento según el
    emisor. Mismo criterio que ``shared/procedimientos.py`` al traducir.
    """
    limpio = code.strip()
    # `isascii`: `"²".isdigit()` es True y `int("²")` lanza; y un dígito no
    # ASCII tampoco lo trataría igual el `ltrim(..., '0')` del lado SQL.
    return str(int(limpio)) if limpio.isascii() and limpio.isdigit() else limpio


def codigo_normalizado_sql(column: str) -> str:
    """La columna de código normalizada en SQL, con la regla de :func:`normaliza_codigo`.

    ``NULLIF``+``COALESCE`` porque ``ltrim('0', '0')`` deja ``''``, que no es
    ningún código: el cero se conserva como ``'0'``.
    """
    return f"COALESCE(NULLIF(ltrim(trim({column}), '0'), ''), '0')"


def iso_guard(column: str) -> str:
    """Cláusula que excluye fechas claramente malformadas (mirror de coerce+dropna).

    Rango lexicográfico y no regex: ``~`` no puede usar el btree y obliga a
    evaluar el patrón fila a fila sobre todo lo que devuelva el índice de fecha
    (32 s medidos en prod para 217 filas de resultado). El rango es sargable y
    equivalente sobre datos ISO: el CHECK de ``v59`` valida el formato en toda
    escritura nueva y las filas legado se verificaron limpias en prod
    (0 malformadas en licitaciones/adjudicaciones, 2026-08-02).

    Nació privado en ``db/repositories/aggregates.py`` y sube aquí porque las
    mismas dos cotas estaban re-tecleadas en ``adjudicaciones`` (como dos
    condiciones sueltas), en ``agenda`` (sólo el techo) y en ``licitaciones``
    (como par de constantes para SA Core). Cuatro copias de un rango es cuatro
    sitios donde ampliarlo a ``'2999'`` sólo cambia tres.
    """
    return f"({column} >= '{ISO_MIN}' AND {column} < '{ISO_MAX}')"


#: Una marca horaria con hora y zona al final (``…10:00:00+02:00``, ``…Z``).
#: Exige la hora delante para no confundir el ``-01`` del día de
#: ``2026-01-01`` con un offset.
_CON_ZONA_RE = r"[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?\s*(Z|[+-][0-9]{2}(:?[0-9]{2})?)$"


def _ts_utc(columna: str) -> str:
    """Una fecha TEXT como ``timestamptz``, leyendo en UTC las que no traen zona.

    Es lo que hace ``pd.to_datetime(..., utc=True)``. Un ``::timestamptz`` a
    secas leería las fechas sin zona en la zona de la sesión, y con una zona
    con horario de verano un intervalo que cruza el cambio pierde una hora: el
    ``floor`` de días sale uno menos que en pandas. Una fecha que no existe es ``NULL``.
    """
    return (
        f"(CASE WHEN NOT pg_input_is_valid({columna}, 'timestamptz') THEN NULL "
        f"WHEN {columna} ~ '{_CON_ZONA_RE}' THEN {columna}::timestamptz "
        f"ELSE {columna}::timestamp AT TIME ZONE 'UTC' END)"
    )


def dias_hasta_adjudicar_sql() -> str:
    """Días completos entre publicar ``l`` y adjudicar ``a``; ``NULL`` si falta una fecha.

    ``floor`` del intervalo en UTC (lo que daba ``Timedelta.days``), no la resta de
    fechas de calendario: con horas en las dos columnas difieren en un día.
    """
    adjudicada, publicada = "a.fecha_adjudicacion", "l.fecha_publicacion"
    return (
        f"(CASE WHEN {iso_guard(adjudicada)} AND {iso_guard(publicada)} THEN "
        f"floor(extract(epoch FROM ({_ts_utc(adjudicada)} - {_ts_utc(publicada)})) / 86400) END)"
    )


# ── Lectura dual del núcleo tipado (T2, v133) ─────────────────────────────
# `v133` añade sombras tipadas de cuatro columnas de `licitaciones` y
# `db/upsert.py` las escribe desde el mismo despliegue. Leerlas es otra cosa:
# sólo es seguro cuando el backfill ha rellenado las filas viejas y la
# verificación da cero divergencias **en producción**. Hasta entonces cada
# fragmento de abajo devuelve la columna vieja carácter a carácter. El
# interruptor es uno solo, `NUCLEO_TIPADO_LECTURA` (`db/lecturas.py`), y se
# enciende y apaga sin desplegar.
#
# Lo que **no** pasa por aquí, a propósito, es la clave canónica:
# `periodo_publicacion_sql` sigue leyendo el TEXTO con el flag encendido. La
# clave está indexada (`v92`), materializada (`v101`/`v102`) y decide la URL
# del sitemap; leerla de la sombra exigiría reescribir ese índice y esas vistas,
# y además sólo es equivalente si ninguna fila tiene un offset que cruce la
# medianoche de fin de mes (la verificación del backfill lo cuenta como
# `periodo_distinto`). Lo fija `tests/test_nucleo_tipado.py`.

#: Columnas con sombra: nombre lógico → (columna vieja, sombra).
_SOMBRAS: dict[str, tuple[str, str]] = {
    "fecha_publicacion": ("fecha_publicacion", "fecha_publicacion_ts"),
    "fecha_limite": ("fecha_limite", "fecha_limite_ts"),
    "importe": ("importe", "importe_num"),
    "duracion_valor": ("duracion_valor", "duracion_valor_num"),
}


def lectura_tipada_activa() -> bool:
    """¿Se leen ya las sombras del núcleo tipado? Lo decide ``db.lecturas``."""
    return lecturas.activa("NUCLEO_TIPADO_LECTURA")


def _tipada(tipada: bool | None) -> bool:
    return lectura_tipada_activa() if tipada is None else tipada


def columna_nucleo(nombre: str, *, tipada: bool | None = None) -> str:
    """Nombre **desnudo** de la columna que hay que leer para ``nombre``.

    Lo necesitan quienes no interpolan texto: el listado y el cursor compilan
    SQLAlchemy Core (``licitaciones.c[columna_nucleo(...)]``), y un fragmento
    con alias no sirve para indexar una ``Table``. Es la misma decisión que
    :func:`columna_nucleo_sql`, que se construye encima.
    """
    vieja, sombra = _SOMBRAS[nombre]
    return sombra if _tipada(tipada) else vieja


def _calificada(columna: str, alias: str | None) -> str:
    return f"{alias}.{columna}" if alias else columna


def columna_nucleo_sql(nombre: str, alias: str | None = "l", *, tipada: bool | None = None) -> str:
    """La columna que hay que leer para ``nombre``: la vieja o su sombra.

    Para filtros y ``ORDER BY``. ``tipada=None`` sigue el setting; los tests y
    la verificación pasan ``True``/``False`` explícito.

    Ojo al compararla con parámetros: con la sombra, un parámetro
    ``'2026-01-31'`` se interpreta como ``timestamptz`` en la zona de la sesión
    —UTC por defecto en Supabase; ``db/connection.py`` no la fija, y eso hay
    que comprobarlo antes del primer call-site—, o sea la medianoche UTC de ese
    día. Con valores
    guardados en UTC eso reproduce el orden del texto: ``'2026-01-31'`` y
    ``'2026-01-31T10:00:00+00:00'`` quedan a los dos lados de un ``<=`` igual
    que antes. Deja de reproducirlo con una sesión en otra zona o con valores
    guardados con otro offset, así que el paso de lecturas se hace **consulta
    a consulta**, con su ``EXPLAIN`` y su comparación de resultados, no
    encendiendo el flag y confiando.

    ``alias`` vacío o ``None`` deja la columna sin calificar: las agregaciones
    de ``db/repositories/aggregates/`` leen de ``licitaciones`` a secas.
    """
    return _calificada(columna_nucleo(nombre, tipada=tipada), alias)


def importe_sql(alias: str | None = "l", *, tipada: bool | None = None) -> str:
    """El importe para **proyectar** en un ``SELECT``.

    Con la sombra, castea a ``double precision``: ``numeric`` llega a Python
    como ``Decimal``, que Pydantic serializa como string y rompe el frontend
    (el mismo motivo que :func:`round_sql`). Para filtrar u ordenar usá
    :func:`columna_nucleo_sql`, que no castea.
    """
    columna = columna_nucleo_sql("importe", alias, tipada=tipada)
    return f"CAST({columna} AS double precision)" if _tipada(tipada) else columna


def importe_hasta_sql(columna: str) -> str:
    """``columna`` hasta un máximo, con un marcador ``%s``. Un 0 no lo cumple.

    La fuente publica 0 cuando no informa el importe, así que queda fuera de un
    máximo igual que un ``NULL``. Un mínimo mayor que 0 ya lo descarta.
    """
    return f"{columna} > 0 AND {columna} <= %s"


def importe_select_sql(alias: str | None = "l", *, tipada: bool | None = None) -> str:
    """El importe como **elemento de una lista de SELECT**, con su nombre de siempre.

    Con el flag apagado es la columna vieja tal cual (``l.importe``), byte a
    byte lo que las consultas proyectaban antes. Encendido, la sombra casteada
    lleva ``AS importe``: sin el alias la clave del diccionario de fila sería
    ``importe_num`` —o ``float8``— y el DTO recibiría ``None``.
    """
    proyectada = importe_sql(alias, tipada=tipada)
    return f"{proyectada} AS importe" if _tipada(tipada) else proyectada


def fecha_valida_sql(nombre: str, alias: str | None = "l", *, tipada: bool | None = None) -> str:
    """Guarda de fecha bien formada para ``fecha_publicacion``/``fecha_limite``.

    Sobre el texto es exactamente :func:`iso_guard`. Sobre la sombra el rango
    lexicográfico deja de tener sentido —una sombra no nula ya es una fecha—,
    pero se conservan las **mismas cotas** como rango de ``timestamptz``: una
    fecha de publicación del año 3021 es basura aunque esté bien escrita, y la
    guarda de texto también la excluía.
    """
    if nombre not in ("fecha_publicacion", "fecha_limite"):
        raise ValueError(f"fecha_valida_sql no conoce la fecha {nombre!r}")
    columna = columna_nucleo_sql(nombre, alias, tipada=tipada)
    if not _tipada(tipada):
        return iso_guard(columna)
    return (
        f"({columna} >= TIMESTAMPTZ '{ISO_MIN}-01-01 00:00:00+00' "
        f"AND {columna} < TIMESTAMPTZ '{ISO_MAX}-01-01 00:00:00+00')"
    )


# ── Lectura dual de las fechas de v159 (fase 1 de «fechas a timestamptz») ─
# `v159` añade `<columna>_ts timestamptz` junto a catorce fechas de texto
# (`db/fechas_ts.py`). Mismo esquema que el núcleo tipado de arriba, con su
# propio interruptor, `FECHAS_TS_LECTURA`: son otra migración y otro backfill,
# y la verificación de uno no dice nada del otro. Con el flag apagado cada
# fragmento devuelve la columna de texto carácter a carácter.
#
# Encendido, la lectura **prefiere la sombra y cae al texto**:
# `COALESCE(<col>_ts, nucleo_iso_a_timestamptz(<col>))`. Así una fila que el
# backfill aún no alcanzó ordena y filtra igual que una rellenada, y ninguna
# depende de que su escritor usara `now_utc_iso()`. Solo para filtros y
# `ORDER BY` sobre conjuntos ya acotados por otra clave con índice: la
# expresión no la sirve ningún índice. Lo que se **proyecta** sigue siendo el
# texto, así que ningún DTO cambia de tipo en esta fase.

#: `tabla.columna` con sombra en `v159`. Gemelo de `db.fechas_ts.TABLAS` (lo
#: fija `tests/test_unit_fechas_ts.py`); aquí como constante para que este
#: módulo no importe `db.connection`.
FECHAS_CON_SOMBRA: frozenset[str] = frozenset(
    {
        "licitaciones.fecha_extraccion",
        "licitaciones.primera_extraccion",
        "licitaciones.fecha_inicio",
        "licitaciones.fecha_fin",
        "licitaciones.fecha_actualizacion_fuente",
        "adjudicaciones.fecha_adjudicacion",
        "licitaciones_history.captured_at",
        "documentos.created_at",
        "documentos.fetched_at",
        "documentos.updated_at",
        "pursuit_events.created_at",
        "user_notifications.created_at",
        "user_notifications.read_at",
    }
)


def fechas_ts_lectura_activa() -> bool:
    """¿Se leen ya las sombras de las fechas? Lo decide ``db.lecturas``."""
    return lecturas.activa("FECHAS_TS_LECTURA")


def instante_sql(
    tabla: str, columna: str, alias: str | None = None, *, tipada: bool | None = None
) -> str:
    """La fecha ``tabla.columna`` para filtrar u ordenar como instante.

    Apagado (``tipada=False`` o el flag apagado): la columna de texto,
    calificada con ``alias`` si lo hay. Encendido: la sombra, cayendo a la
    conversión del texto donde la sombra falte. ``tabla`` solo sirve para
    validar que la columna tiene sombra; el SQL usa ``alias``.
    """
    if f"{tabla}.{columna}" not in FECHAS_CON_SOMBRA:
        raise ValueError(f"{tabla}.{columna} no tiene sombra _ts (v159)")
    activa = fechas_ts_lectura_activa() if tipada is None else tipada
    texto = _calificada(columna, alias)
    if not activa:
        return texto
    return f"COALESCE({_calificada(columna + '_ts', alias)}, nucleo_iso_a_timestamptz({texto}))"


def param_instante_sql(*, tipada: bool | None = None) -> str:
    """El marcador de un parámetro que se compara con :func:`instante_sql`.

    Encendido, el parámetro (un ISO de ``now_utc_iso`` o de la marca de última
    visita) se castea a ``timestamptz``: comparar un instante con texto lo
    resolvería Postgres con la zona de la sesión, no con el offset que trae.
    """
    activa = fechas_ts_lectura_activa() if tipada is None else tipada
    return "%s::timestamptz" if activa else "%s"


# ── Clave canónica de un contrato ─────────────────────────────────────────
# `exclude_duplicados_sql` solo tapa lo que un humano o el job de dedupe ya
# marcaron. Los fragmentos de abajo son la otra mitad: colapsan en SQL, sin
# depender de que ningún job haya corrido, las filas que describen el mismo
# contrato. La clave —órgano + CPV4 + año-mes + título— y el criterio de
# canónica están aquí y no en el repositorio que los usa para que
# `services/dedupe.py` pueda espejar exactamente las mismas reglas en Python
# (ADR-024: services → db). Por eso los gemelos Python (`plegar_organo`,
# `periodo_canonico`) también viven aquí, pegados a la definición SQL que
# replican.
#
# Por qué NO se usa el expediente natural, que es la clave débil de
# `services.dedupe.match_key`: tanto TED como PSCP acuñan un `id_externo` por
# **anuncio**, no por **contrato** (`ted:{publication-number}`,
# `pscp:{uuid de la ficha}:{codi_expedient}`). En una republicación —el caso
# contra el que esto defiende— los expedientes naturales son distintos por
# construcción, así que esa clave no ve nada. Lo que sí se repite palabra por palabra es el título
# publicado, que además es lo que hace que dos filas sean *la misma página*
# para quien lee: el criterio de contenido duplicado de un buscador es el texto
# que sirve la URL, no el identificador interno.


def organo_normalizado_sql(alias: str = "l") -> str:
    """Órgano de contratación plegado, o ``NULL`` si no hay órgano.

    El ``NULL`` es deliberado y no un descuido: en SQL ``NULL = NULL`` no es
    verdadero, así que una fila sin órgano nunca colapsa contra ninguna otra.
    Es el equivalente exacto de que ``services.dedupe.match_key`` devuelva
    ``None`` cuando falta el órgano.

    No replica ``normalize_organo``, que además retira formas societarias con
    una tabla en Python. Esto pliega **menos** y por tanto colapsa menos, que
    es la dirección segura para un filtro cuyo error caro es esconder un
    contrato que sí existe.
    """
    recortado = f"btrim(coalesce({alias}.organo_contratacion, ''))"
    return f"nullif({fold_expr(recortado)}, '')"


def cpv4_sql(alias: str = "l") -> str:
    """CPV a 4 dígitos, o cadena vacía si no hay CPV utilizable.

    Misma granularidad que ``services.dedupe._cpv4``. La cadena vacía sí
    compara igual contra otra cadena vacía: dos filas sin CPV que coincidan en
    órgano y título son la misma página aunque ninguna declare el código.

    **Límite conocido**: si una reemisión afina el CPV (``72200000`` en el
    anuncio de licitación y ``72212000`` en el de adjudicación) el CPV4 pasa de
    ``7220`` a ``7221`` y las dos filas dejan de colapsar. Se acepta a
    sabiendas: aflojar a CPV2 taparía esos casos, pero a cambio dos contratos
    del mismo órgano con el mismo título y códigos realmente distintos dentro
    de la misma división se fundirían en uno, y el hub del código perdedor se
    quedaría sin él. Enseñar un duplicado de más es visible y medible; esconder
    un contrato que existe, no. Con datos reales delante se puede medir cuánto
    pesa cada caso y mover el corte con criterio.
    """
    return f"CASE WHEN {alias}.cpv ~ '^[0-9]{{4}}' THEN substr({alias}.cpv, 1, 4) ELSE '' END"


def titulo_normalizado_sql(alias: str = "l") -> str:
    """Título plegado a minúsculas y sin espacios en los bordes.

    Solo ``lower`` + ``btrim``, sin plegado de acentos ni colapso de espacios
    interiores: la republicación que esto persigue viene del mismo feed y
    reemite el título byte a byte, así que normalizar más solo añadiría coste
    por fila —son ~586k— y riesgo de colapsar dos contratos distintos.
    """
    return f"lower(btrim({alias}.titulo))"


def periodo_publicacion_sql(alias: str = "l") -> str:
    """Año-mes (``YYYY-MM``) de la fila, o cadena vacía si no tiene fechas.

    **Por qué la clave necesita una componente temporal.** Órgano + CPV4 +
    título describen el *objeto* del contrato, no el contrato: un órgano que
    licita cada año el mismo mantenimiento con el mismo título administrativo y
    el mismo CPV4 produce filas cuya clave coincide byte a byte. Como
    :func:`_rango_canonico_sql` prefiere la publicación más antigua, sin esta
    componente el anuncio de 2019 tapaba el de 2026 y la convocatoria **viva**
    desaparecía del listado, de ``contar``, de los dos hubs y del sitemap. Ese
    es justo el error caro que ``cpv4_sql`` dice no querer cometer —"esconder un
    contrato que existe" no es visible ni medible—, así que la clave lo corrige
    aquí y no más arriba.

    **Por qué año-mes y no año.** El corte tiene que dejar pasar la reemisión
    que sí hay que colapsar —corrigendos y anuncios de adjudicación del mismo
    expediente, que llegan en días— y separar las ediciones anuales. Un mes
    cubre la primera y no la segunda. El caso que se pierde es el corrigendo que
    cruza el cambio de mes: ahí las dos filas dejan de colapsar y la superficie
    enseña un duplicado. Es el lado barato del error, y es la misma dirección
    que eligen ``cpv4_sql`` y ``organo_normalizado_sql``.

    La cadena vacía sí compara igual contra otra cadena vacía, como en
    :func:`cpv4_sql`: dos filas sin ninguna fecha no se pueden separar por
    tiempo y seguían colapsando antes de este fragmento.

    **Por qué ``primera_extraccion`` antes que ``fecha_extraccion``** (revisión
    ``v100``). El respaldo de este fragmento tiene que ser *inmutable*: es una
    componente de la clave canónica, y la clave decide qué URL publica el
    sitemap. ``fecha_extraccion`` no lo es — ``db/upsert.py`` la reescribe en
    cada pasada, así que una fila sin ``fecha_publicacion`` cambiaba de año-mes
    sola al cruzar un mes, y con ella su clave: dejaba de agrupar con sus
    gemelas y el contrato aparecía dos veces, o cambiaba de canónica y el
    sitemap publicaba otra URL para el mismo contrato. ``primera_extraccion``
    (``v100``) guarda el primer avistamiento y no se vuelve a tocar.

    El ``coalesce`` conserva ``fecha_extraccion`` como tercer término **a
    propósito**: ``db/upsert.py`` escribe ``primera_extraccion`` solo en el
    INSERT (nunca en el UPDATE, ver el docstring de ``v100``), pero las filas
    ingeridas entre ``v100`` y ese cambio la tienen a ``NULL`` hasta que una
    migración las rellene, y sin ese respaldo perderían la componente temporal
    entera (todas caerían en la cadena vacía y volverían a colapsar ediciones de
    años distintos).
    """
    return (
        f"substr(coalesce({alias}.fecha_publicacion, {alias}.primera_extraccion, "
        f"{alias}.fecha_extraccion, ''), 1, 7)"
    )


# Gemelos en Python de los dos fragmentos que ``services/dedupe.py`` necesita
# reproducir fila a fila. Viven pegados a su definición SQL —y no en el
# servicio— porque el modo de fallo que importa es que diverjan en silencio:
# el detector marcaría pares que la proyección no colapsa, o al revés, y nadie
# se enteraría hasta ver dos veces el mismo contrato en un hub.
_TABLA_PLEGADO = str.maketrans(FOLD_SRC, FOLD_DST)


def plegar_organo(valor: str | None) -> str | None:
    """Gemelo Python de :func:`organo_normalizado_sql`. ``None`` si no hay órgano.

    Diferencia conocida y aceptada: ``str.strip()`` retira también tabuladores y
    saltos de línea, mientras que ``btrim`` de Postgres solo retira espacios. Es
    la misma asimetría —y del mismo lado— que documenta
    ``services.dedupe.normalize_titulo``: Python pliega un pelo más, así que el
    detector puede proponer a revisión un par que el SQL no colapsa. Una entrada
    de más en una cola humana es barata; esconder un contrato, no.
    """
    plegado = (valor or "").strip().translate(_TABLA_PLEGADO).lower()
    return plegado or None


def periodo_canonico(
    fecha_publicacion: str | None,
    fecha_extraccion: str | None,
    *,
    primera_extraccion: str | None = None,
) -> str:
    """Gemelo Python de :func:`periodo_publicacion_sql`.

    Espeja ``coalesce`` y no "el primer valor no vacío": ``coalesce`` solo salta
    los ``NULL``, así que una ``fecha_publicacion`` de cadena vacía gana igual en
    SQL y tiene que ganar igual aquí.

    ``primera_extraccion`` va como argumento **de palabra clave y opcional** —y
    no en la posición que le toca por el ``coalesce``— para no romper los dos
    llamantes que ya existen (``services/dedupe.py`` y sus tests) el mismo día
    que la columna nace. Omitirla reproduce exactamente el comportamiento
    anterior a ``v100``; pasarla espeja el fragmento SQL vigente. Quien lea filas
    con la columna dentro **debe** pasarla, o el detector agrupará por un
    año-mes distinto del que agrupa la proyección.
    """
    for valor in (fecha_publicacion, primera_extraccion, fecha_extraccion):
        if valor is not None:
            return str(valor)[:7]
    return ""


def es_placsp_sql(alias: str = "l") -> str:
    """Cierto si la fila es de PLACSP, que entra como ``placsp`` y como ``bulk_YYYYMM``.

    Sin paréntesis: así aparece en el cuerpo congelado de la vista de canónicas.
    Por qué ``left(..., 5)`` y no ``LIKE``: ver :func:`rango_de_fuente_sql`.
    """
    return f"{alias}.fuente = 'placsp' OR left({alias}.fuente, 5) = 'bulk_'"


#: La fuente a la que pertenece una fila de ``licitaciones``. Un lote mensual cuenta con
#: la suya (``bulk_YYYYMM`` es PLACSP y ``<conector>_bulk_YYYYMM``, su conector): el
#: upsert reescribe ``fuente`` con la del carril que refrescó la fila.
ORIGEN_DE_FUENTE_SQL = (
    "COALESCE(NULLIF(regexp_replace(fuente, '(^|_)bulk_[0-9]{6}$', ''), ''), 'placsp')"
)


def rango_de_fuente_sql(alias: str = "l") -> str:
    """Primer criterio de canónica: PLACSP (``0``) → el resto (``1``) → TED (``2``).

    **PLACSP entra con dos etiquetas.** El ATOM escribe ``placsp`` y el carril
    de ZIP mensuales ``bulk_YYYYMM``, y el upsert reescribe ``fuente`` con la
    del carril que refrescó la fila: comparar solo con ``'placsp'`` dejaba a
    PLACSP compitiendo como una fuente más en cuanto pasaba el bulk. Se
    compara el prefijo con ``left(..., 5)`` y no con ``LIKE 'bulk_%'`` por dos
    motivos: el ``_`` de un ``LIKE`` es comodín de un carácter, así que no diría
    lo mismo que ``shared.identidad_placsp.es_fuente_placsp``; y un
    ``%`` literal rompe psycopg en cuanto el fragmento viaja en una consulta con
    parámetros (``tests/test_dedupe_publico.py`` lo vigila).

    **TED al final**, por la misma razón que ``services.dedupe.FUENTE_TED``:
    republica en el DOUE lo que el comprador ya publicó en su plataforma, con
    menos detalle (sin lotes, sin pliegos, sin importes por lote). Antes solo
    perdía frente a PLACSP, así que frente a PSCP o a un RSS autonómico ganaba
    cuando era la más antigua.

    Un ``fuente`` ``NULL`` cae en el ``ELSE``, igual que en el gemelo Python
    (``None`` no es PLACSP ni TED). El ``fuente <> 'placsp'`` de antes daba
    ``NULL`` y Postgres lo ordenaba detrás de todo, Python no.
    """
    return f"CASE WHEN {es_placsp_sql(alias)} THEN 0 WHEN {alias}.fuente = 'ted' THEN 2 ELSE 1 END"


def anuncio_previo_sql(alias: str = "l") -> str:
    """``1`` si la fila anuncia una compra en vez de licitarla; ``0`` si no.

    Anuncia: un anuncio previo o una consulta preliminar
    (:data:`shared.estados.ESTADOS_PRE_LICITACION`) y cualquier fila de la
    sindicación de consultas, también la anulada. Es el **primer** criterio de
    canónica desde la revisión ``v196``: con el mismo órgano, CPV4, mes y título
    que su licitación, el anuncio se publica antes y ganaba por antigüedad, así
    que la ficha pública era la del anuncio y la licitación no tenía ninguna.

    ``estado`` ``NULL`` cuenta como licitación: ``NULL IN (...)`` no es cierto y
    el ``CASE`` cae al ``ELSE``. Los literales salen de constantes de ``shared``,
    nunca de entrada de usuario.

    El gemelo Python del detector (``services.dedupe._rango_canonico``) **no**
    lleva este criterio, a propósito: las marcas del detector no se reescriben, y
    un orden que cambia cuando la fila pasa de ``PRE`` a ``PUB`` dejaría pares
    recíprocos. El detector, en cambio, no escribe la marca que taparía a la
    licitación (``_tapa_a_una_licitacion``); la vista se recalcula entera en cada
    refresco y puede ordenar por estado.
    """
    estados = ", ".join(f"'{e}'" for e in ESTADOS_PRE_LICITACION)
    return (
        f"CASE WHEN {alias}.estado IN ({estados}) "
        f"OR {alias}.fuente = '{FUENTE_CONSULTAS}' THEN 1 ELSE 0 END"
    )


def codigo_pscp_sql(alias: str = "l") -> str:
    """El ``codi_expedient`` de una fila PSCP (``pscp:{uuid}:{codi}``); ``NULL`` si no lo lleva.

    Gemelo de ``services.dedupe._codigo_pscp``. Formato de la clave: ``v153``.
    """
    return f"substring({alias}.id_externo from '^pscp:[^:]+:(.*)$')"


def expediente_pscp_cerrado_sql(alias: str) -> str:
    """El grupo de la ficha PSCP ``alias`` tiene otra ficha cerrada de su mismo código.

    Es lo que distingue la ficha de fase que se quedó en ``PUB`` de un
    expediente vivo. Gemelo de la comprobación de ``services.dedupe._relanza_una_cerrada``.
    """
    cerrados = ", ".join(f"'{e}'" for e in ESTADOS_CERRADOS)
    return (
        f"EXISTS (SELECT 1 FROM licitaciones s WHERE {clave_canonica_sql('s')} = {clave_canonica_sql(alias)} "
        f"AND s.fuente = 'pscp' AND {codigo_pscp_sql('s')} = {codigo_pscp_sql(alias)} "
        f"AND s.estado IN ({cerrados}))"
    )


def cerrada_relanzada_sql(alias: str = "l") -> str:
    """``1`` si la fila es un expediente cerrado que su relanzamiento sustituye; ``0`` si no.

    Tercer criterio de canónica, detrás del de fuente: un expediente abierto
    gana al cerrado del mismo órgano, CPV4, mes y título. Es el relanzamiento en
    plazo (Teguise, 2026/6486 resuelto y 2026/7738 relanzado el mismo mes): por
    antigüedad la ficha pública era la del cerrado y la licitación viva no
    tenía ninguna.

    **PLACSP (``v205``)**, con sus dos etiquetas: cualquier expediente cerrado,
    porque ahí cada fila del grupo es un expediente distinto y su estado se
    refresca.

    **PSCP (``v208``)**: solo si el grupo tiene otra ficha PSCP con **otro
    código**, abierta, publicada un día posterior, no marcada como duplicada y
    cuyo expediente no tenga ya otra ficha cerrada en el grupo
    (:func:`expediente_pscp_cerrado_sql`). PSCP abre una ficha por fase del
    mismo expediente y la de la fase anterior se queda en ``PUB``: sin la
    condición del código, la ficha atrasada de ``139/2023/CMSERV2`` taparía la
    adjudicada; sin la del expediente, la ficha atrasada de otro expediente ya
    adjudicado pasaría por relanzamiento. Se busca la gemela por el índice de
    :func:`clave_canonica_sql` (``idx_lic_clave_canonica_v101``), y solo para
    las filas PSCP cerradas. La gemela no tiene que ser publicable: si no lo
    es, el cerrado cede el puesto a otra fila del grupo, si la hay.

    El resto de fuentes del rango ``1`` no entran: una copia de otra fuente trae
    un estado que no siempre se refresca y pasaría por relanzamiento; TED ya va
    al final. La marca del detector sigue esta misma regla
    (``services.dedupe._relanza_una_cerrada``), para que el Radar no esconda la
    fila que el sitemap publica.

    shortcut: cuando el relanzamiento cierra, el grupo vuelve a elegir por
    antigüedad y la ficha vuelve al primer expediente; ordenar por la
    publicación más reciente dentro de la fuente si eso se ve en el sitemap.

    shortcut: un expediente PSCP que también entra por ``placsp_agregadas``
    puede representar al grupo con la copia de agregadas, que no va detrás
    (ningún par cerrado/abierto entre las dos fuentes el 2026-12-26); tratar
    las dos como una familia, como PLACSP con ``bulk_*``, si aparece.
    """
    cerrados = ", ".join(f"'{e}'" for e in ESTADOS_CERRADOS)
    no_abiertos = ", ".join(f"'{e}'" for e in (*ESTADOS_CERRADOS, *ESTADOS_PRE_LICITACION))
    relanzamiento_pscp = (
        f"EXISTS (SELECT 1 FROM licitaciones r WHERE {clave_canonica_sql('r')} = {clave_canonica_sql(alias)} "
        f"AND r.fuente = 'pscp' AND {codigo_pscp_sql('r')} <> {codigo_pscp_sql(alias)} "
        f"AND coalesce(r.estado, '') NOT IN ({no_abiertos}) "
        f"AND left(nullif(r.fecha_publicacion, ''), 10) > left(nullif({alias}.fecha_publicacion, ''), 10) "
        f"AND {exclude_duplicados_sql('r.id_externo')} AND NOT {expediente_pscp_cerrado_sql('r')})"
    )
    return (
        f"CASE WHEN ({es_placsp_sql(alias)}) AND {alias}.estado IN ({cerrados}) THEN 1 "
        f"WHEN {alias}.fuente = 'pscp' AND {alias}.estado IN ({cerrados}) "
        f"AND {relanzamiento_pscp} THEN 1 ELSE 0 END"
    )


def _criterios_canonicos_sql(alias: str) -> str:
    """Los seis criterios de canónica, como lista separada por comas.

    Punto único de :func:`_rango_canonico_sql` (constructor de fila, para el
    ``<`` del anti-join) y :func:`orden_canonico_sql` (lista, para el
    ``ORDER BY`` del ``DISTINCT ON``). Estaban escritos dos veces, y si
    divergieran el agregado y el sitemap elegirían canónicas distintas para el
    mismo contrato sin que fallara nada.

    ``primera_extraccion`` antes que ``fecha_extraccion`` por lo mismo que en
    :func:`periodo_publicacion_sql`: el desempate tiene que ser inmutable, y el
    upsert reescribe ``fecha_extraccion`` en cada pasada. El respaldo se
    conserva mientras ``db/upsert.py`` no rellene la columna nueva.

    El primero es :func:`anuncio_previo_sql` desde la revisión ``v196``; el
    segundo, :func:`rango_de_fuente_sql` desde ``v157`` (hasta ``v102`` era
    ``fuente <> 'placsp'``); el tercero, :func:`cerrada_relanzada_sql` desde
    ``v205`` (PSCP desde ``v208``). La vista materializada congela este orden en su
    cuerpo, así que cambiarlo exige una revisión que la reconstruya
    (``tests/test_mv_canonicas_definicion.py`` falla si no).
    """
    return (
        f"{anuncio_previo_sql(alias)}, "
        f"{rango_de_fuente_sql(alias)}, {cerrada_relanzada_sql(alias)}, "
        f"coalesce({alias}.fecha_publicacion, '9999'), "
        f"coalesce({alias}.primera_extraccion, {alias}.fecha_extraccion, '9999'), "
        f"{alias}.id_externo"
    )


def _rango_canonico_sql(alias: str) -> str:
    """Tupla de orden que decide cuál de las filas gemelas es la canónica.

    Menor gana, y el orden es **total** porque termina en la clave primaria:
    sin ese último desempate, dos filas con las mismas fechas empatarían y
    Postgres podría devolver una u otra según el plan. En el sitemap eso
    significaría que la URL de un contrato cambia entre regeneraciones, que es
    justo lo que un sitemap existe para evitar.

    Primero, desde ``v196``, la licitación antes que su anuncio
    (:func:`anuncio_previo_sql`), que el detector no lleva a propósito. Luego los
    de ``_pick_canonical`` en ``services/dedupe.py``: PLACSP primero (lleva más
    detalle de adjudicación) y TED al final (republica con menos detalle), ver
    :func:`rango_de_fuente_sql`; desde ``v205``, el relanzamiento abierto antes
    que el expediente cerrado (:func:`cerrada_relanzada_sql`, que el detector
    tampoco lleva); luego la publicación más antigua, luego la extracción más
    antigua. Preferir
    la más antigua y no la más reciente es lo que mantiene quieta la URL cuando
    llegan corrigendos.
    """
    return f"({_criterios_canonicos_sql(alias)})"


def clave_canonica_sql(alias: str = "l") -> str:
    """Huella de las cuatro componentes de la clave canónica, en 32 caracteres.

    **No añade semántica**: es exactamente la conjunción de las cuatro
    igualdades de :func:`fila_canonica_sql`, comprimida para que quepa en un
    índice. Existe por una razón puramente física — sin ella el anti-join no
    tiene índice posible y la superficie pública entera muere por
    ``statement_timeout`` (incidente del 2026-08-28).

    **Por qué un hash y no las cuatro expresiones en un índice compuesto.** Una
    entrada de btree no puede pasar de ~2704 bytes, y ``titulo`` no tiene cota
    superior: ``_sustancia_sql`` solo le pone un suelo de 25 caracteres. Un
    índice sobre ``lower(btrim(titulo))`` no falla al planificar sino al
    **crearse**, en cuanto una fila trae un título largo, y con
    ``CONCURRENTLY`` deja un índice inválido detrás. El md5 mide siempre lo
    mismo, así que ese modo de fallo no existe.

    **Por qué sigue siendo correcto.** El hash entra como predicado
    *redundante*: las cuatro igualdades exactas se quedan donde estaban, así
    que una colisión de md5 no puede colapsar dos contratos distintos —el
    planificador usa el hash para descartar barato y las igualdades deciden.

    **Los NULL se propagan igual que antes, y hace falta que así sea.**
    ``organo_normalizado_sql`` devuelve NULL cuando no hay órgano, y
    ``NULL = NULL`` no es cierto: hoy dos filas sin órgano **no** colapsan.
    Concatenar propaga ese NULL a todo el hash, que vuelve a comparar como no
    cierto. Meter un ``coalesce`` aquí para "arreglar" el NULL cambiaría el
    comportamiento y colapsaría filas que hoy sobreviven.

    El separador ``chr(31)`` (unit separator) impide que un corrimiento entre
    componentes finja una clave igual. Aunque lo fingiera, lo atrapan las
    igualdades exactas.

    Si esta expresión cambia, hay que reescribir el índice de la migración
    ``v92`` en el mismo commit: divergir no rompe nada visible, solo deja el
    índice muerto y el timeout de vuelta. ``tests/test_clave_canonica_index.py``
    falla si se separan.
    """
    return (
        f"md5({organo_normalizado_sql(alias)} || chr(31) || {cpv4_sql(alias)} "
        f"|| chr(31) || {periodo_publicacion_sql(alias)} || chr(31) "
        f"|| {titulo_normalizado_sql(alias)})"
    )


def clave_canonica_agrupable_sql(alias: str = "l") -> str:
    """La clave canónica, pero garantizando que nunca es ``NULL``.

    Existe para poder **agrupar** por la clave en vez de anti-unir contra ella.
    :func:`fila_canonica_sql` resuelve "¿es esta fila la canónica?" fila a fila,
    lo que obliga a un sondeo por cada una de las ~695k: perfecto cuando hay un
    ``LIMIT`` que corta pronto (el sitemap), ruinoso cuando hay que recorrer la
    tabla entera (``contar``, los dos hubs, ``ultima_incorporacion``). Medido en
    producción el 2026-08-28: ~200 s por anti-join frente a **9,1 s** agrupando.

    **El ``coalesce`` no es cosmético: preserva la semántica de los NULL.**
    ``organo_normalizado_sql`` devuelve ``NULL`` sin órgano, y en el anti-join
    ``NULL = NULL`` no es cierto, así que ninguna fila sin órgano encuentra
    gemela y **todas** sobreviven. Un ``DISTINCT ON`` sobre la clave cruda haría
    lo contrario —``DISTINCT`` sí considera iguales dos ``NULL``— y colapsaría
    todas esas filas en una, haciendo desaparecer contratos. Sustituir el NULL
    por algo único a la fila (``id_externo`` es la clave primaria) reproduce
    exactamente el comportamiento del anti-join: cada una es su propio grupo.

    El prefijo ``'r:'`` impide que un ``id_externo`` que casualmente parezca un
    md5 colisione con una clave real.
    """
    return f"coalesce({clave_canonica_sql(alias)}, 'r:' || {alias}.id_externo)"


def orden_canonico_sql(alias: str = "l") -> str:
    """El criterio de :func:`_rango_canonico_sql`, en forma de lista ``ORDER BY``.

    Mismo orden y mismos desempates que el anti-join —de ahí que las dos salgan
    del mismo sitio—, pero como lista separada por comas en vez de constructor
    de fila, que es lo que admite un ``ORDER BY`` de ``DISTINCT ON``. Si
    divergieran, agregado y sitemap elegirían canónicas distintas para el mismo
    contrato y la cifra de la portada dejaría de describir lo que se publica.
    """
    return _criterios_canonicos_sql(alias)


def fila_canonica_sql(*, alias: str = "l", gemelo: str = "l2", filtro_gemelo: str) -> str:
    """Cláusula que solo deja pasar la fila canónica de cada contrato.

    ``filtro_gemelo`` es el predicado de publicabilidad escrito para ``gemelo``
    y **no** es opcional: si el gemelo no se filtrara igual que la fila
    exterior, una fila que no se publica podría tapar a una que sí, y la
    superficie perdería un contrato entero sin que nada fallara.

    Se escribe como un ``NOT EXISTS`` conjuntivo a propósito. La alternativa
    natural —``DISTINCT ON (clave)`` en una subconsulta— obliga a ordenar las
    ~586k filas por la clave y volver a ordenarlas por fecha para el listado;
    y meter la guarda en un ``OR`` de nivel superior impediría que Postgres
    convirtiera el ``NOT EXISTS`` en un *anti-join*, dejándolo como subplan por
    fila (586k barridos completos). Conjuntivo y con las tres igualdades
    arriba, el planificador puede resolverlo con un hash anti-join: una pasada
    para construir y otra para sondear.

    Sin índice esto **no era viable**, y no en sentido figurado: se desplegó
    así en #226 y tumbó la superficie pública entera por ``statement_timeout``
    el 2026-08-28. El índice funcional que lo sostiene es
    ``idx_lic_clave_canonica`` (revisión ``v92``), y lo que indexa es
    :func:`clave_canonica_sql` — de ahí que el hash encabece el ``WHERE`` de
    abajo. **Este fragmento no se puede usar sin ese índice**: cualquier
    superficie nueva que lo adopte hereda esa dependencia.

    Aun con índice no es gratis: las cuatro expresiones se siguen calculando en
    las dos ramas, y el listado pierde la posibilidad de resolver
    ``ORDER BY fecha_publicacion DESC LIMIT 50`` por índice — tiene que
    materializar el anti-join antes de ordenar. Se asume porque estas consultas
    las paga una revalidación ISR cacheada una hora en el CDN, no cada visita.

    La cuarta igualdad —el año-mes, ver :func:`periodo_publicacion_sql`— es lo
    que impide que una convocatoria anual recurrente esconda su propia edición
    viva detrás de la de hace siete años. Acota el grupo además de encarecerlo
    un poco: las claves pasan a ser más selectivas, así que el hash anti-join
    construye cubos más pequeños.
    """
    return (
        f"NOT EXISTS (SELECT 1 FROM licitaciones {gemelo} WHERE "
        # Primero el hash: es lo único que un índice puede cubrir (ver
        # `clave_canonica_sql`), y es redundante con las cuatro igualdades de
        # abajo, que se quedan porque son las que deciden de verdad.
        f"{clave_canonica_sql(gemelo)} = {clave_canonica_sql(alias)} "
        f"AND {organo_normalizado_sql(gemelo)} = {organo_normalizado_sql(alias)} "
        f"AND {cpv4_sql(gemelo)} = {cpv4_sql(alias)} "
        f"AND {periodo_publicacion_sql(gemelo)} = {periodo_publicacion_sql(alias)} "
        f"AND {titulo_normalizado_sql(gemelo)} = {titulo_normalizado_sql(alias)} "
        f"AND {filtro_gemelo} "
        f"AND {_rango_canonico_sql(gemelo)} < {_rango_canonico_sql(alias)})"
    )


# ── Una sola definición de «el mismo contrato» ────────────────────────────
# `fila_canonica_sql` (arriba) y `services.dedupe.detect_republicaciones` usan
# los mismos cuatro componentes —órgano, CPV4, año-mes, título— y llegaban a
# resultados distintos porque cada uno los volvía a escribir: el SQL con sus
# cuatro fragmentos y el detector con `republicacion_key`, que compone
# `plegar_organo` + `_cpv4` (suyo) + `normalize_titulo` (suyo) + el año-mes.
# El punto único son los cuatro fragmentos (`organo_normalizado_sql`,
# `cpv4_sql`, `periodo_publicacion_sql`, `titulo_normalizado_sql`).


def cpv4_rango_sql(cpv4: str, alias: str = "l") -> tuple[str, list[object]]:
    """Condición «el CPV empieza por estos cuatro dígitos» que sí usa índice, y sus parámetros.

    ``substr(cpv, 1, 4) = X`` no puede ser condición de índice y ``cpv LIKE
    'X%'`` tampoco, porque la base ordena en ``en_US.UTF-8`` y no en ``C``. El
    rango da las mismas filas: comprobado en producción sobre los 688 prefijos
    (2026-12-26). ``cpv4`` son cuatro dígitos, como los que da ``shared.cpv``.
    """
    if cpv4 == "9999":
        return f"{alias}.cpv >= %s", [cpv4]
    return f"({alias}.cpv >= %s AND {alias}.cpv < %s)", [cpv4, f"{int(cpv4) + 1:04d}"]


def clave_organo_sql(alias: str = "f") -> str:
    """Clave de agrupación de órgano, con lectura dual (C1.2, ADR-032 §C).

    ``organo_id`` cuando el maestro lo resolvió; el nombre plegado cuando no.

    La lectura dual **no es transitoria por comodidad**: el backfill no puede
    llegar al 100 % —hay fuentes que publican el órgano de formas que no
    resuelven, y expedientes antiguos sin nombre utilizable— y un expediente
    cuyo órgano no resuelve sigue siendo un expediente válido. Agrupar solo por
    `organo_id` lo dejaría fuera de la analítica; agrupar solo por texto es el
    defecto que C1.2 vino a arreglar.

    El prefijo (`id:` / `txt:`) evita que un `organo_id` de valor 42 colisione
    con un órgano cuyo nombre plegado sea literalmente "42".
    """
    return (
        f"COALESCE('id:' || {alias}.organo_id::text, "
        f"'txt:' || lower(btrim({alias}.organo_contratacion)))"
    )


#: Clave de un organismo del que la fuente solo da el nombre (TED y los RSS).
PREFIJO_POR_NOMBRE = "nombre:"


def clave_adscripcion_sql(alias: str = "l") -> str:
    """Clave del organismo de una licitación en ``organo_adscripcion``.

    Es su identificador **en la fuente**, y no ``organo_id``: el maestro junta en
    una ficha organismos con el mismo nombre que dependen de administraciones
    distintas. PSCP no publica identificador, así que su clave es el nombre. En
    TED y los RSS también, con otro prefijo: no publican jerarquía, y su fila la
    pone ``organo_adscripcion.cruzar_por_nombre`` si hay de dónde.
    """
    # shortcut: dos plataformas agregadas pueden repetir un identificador corto (1 de
    # 804 el 2026-12-30, el «207»); meter la plataforma en la clave si pasa de ahí.
    return (
        f"COALESCE({alias}.organo_ref_fuente, "
        f"CASE WHEN {alias}.fuente = 'pscp' THEN 'pscp:' ELSE '{PREFIJO_POR_NOMBRE}' END "
        f"|| {alias}.organo_contratacion)"
    )


def nombre_organo_sql(alias_licitaciones: str = "f", alias_maestro: str = "o") -> str:
    """Nombre a mostrar: el canónico del maestro, o la grafía de la fila.

    Preferir el canónico es lo que hace que el ranking deje de tener dos filas
    para «Ayuntamiento de Madrid» y «AYUNTAMIENTO DE MADRID».
    """
    return f"COALESCE({alias_maestro}.nombre_canonico, {alias_licitaciones}.organo_contratacion)"


def nombre_organo_agregado_sql(alias_licitaciones: str = "f", alias_maestro: str = "o") -> str:
    """Nombre a mostrar de un grupo formado por :func:`clave_organo_sql`.

    Con `organo_id` todas las filas del grupo comparten el canónico. Sin él, el
    grupo `txt:` junta grafías que solo difieren en mayúsculas o espacios y hay
    que enseñar una. `MAX` en `COLLATE "C"` es determinista y no ordena las
    filas del grupo (lo que costaría un `mode() WITHIN GROUP`); en orden de
    bytes gana la grafía con minúscula en la primera letra que difiere, así que
    «Ayuntamiento de X» gana a «AYUNTAMIENTO DE X», pero también la gana
    «ayuntamiento de x» si existe. El `btrim` evita que gane un espacio final.
    """
    nombre = nombre_organo_sql(alias_licitaciones, alias_maestro)
    return f'MAX(btrim({nombre}) COLLATE "C")'
