"""Repository de renovaciones: contratos adjudicados que vencen próximamente.

La fecha de fin efectiva se calcula en SQL con esta prioridad:

1. ``licitaciones.fecha_fin`` explícita (solo ~6% de las filas).
2. ``fecha_inicio + duracion`` (unidades CODICE: ANN/MON/DAY).
3. ``fecha_adjudicacion + duracion`` como último recurso.

Este módulo nace moviendo aquí el SQL del listado, que vivía en
``services/competitive/renovaciones.py`` — una de las entradas del ratchet
TID251 de ``pyproject.toml``. ADR-022: todo el SQL vive en ``db/``. Los
dos agregados de la ventana (:func:`resumen_por_empresa` y
:func:`totales_ventana`) bajaron también el 2026-10-25, y con ellos el servicio
salió del ratchet.

**Orden por oportunidad.** El listado se puede pedir ordenado por proximidad
del vencimiento (``order_by="fecha"``, el histórico) o por *score de
oportunidad* (``order_by="score"``). El score es ``riesgo x importe x
urgencia`` y se calcula **en SQL** para que un ``LIMIT N`` devuelva el top-N
real del dataset y no el top-N de la primera página por fecha de fin, que es
lo que veía el usuario cuando la tabla se reordenaba en cliente sobre las
1000 filas más próximas a vencer.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Literal, TypedDict

from sqlalchemy import ARRAY, Text, any_, literal, select, union_all

from db.database import connect_read
from db.models import compile_query, licitaciones
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.licitaciones.filtros import Clausula
from db.sql_fragments import (
    CON_FECHA_FIN_SQL,
    exclude_duplicados_sql,
    exclude_ted_pendiente_sql,
    fecha_fin_origen_sql,
    fecha_fin_sql,
    importe_hasta_sql,
    tecnologia_en_csv_sql,
)

OrderBy = Literal["fecha", "score", "importe"]

# Días por mes con los que se convierte el horizonte de la consulta en la
# escala de urgencia del score. Es el mismo 30 que usa la vista
# (`web/src/app/(dashboard)/renovaciones/page.tsx`: `Number(meses) * 30`) al
# pintar el badge de oportunidad: si los dos números se separan, el orden que
# sirve el backend y el número que enseña la tabla dejan de contar la misma
# historia. La constante no pretende ser un calendario, solo una escala
# estable.
DIAS_POR_MES = 30

# Horizonte máximo de Renovaciones, en meses (5 años). Una sola constante para
# tres usos que tienen que coincidir: el tope que admite ``GET /renovaciones``
# (el ``le=`` de ``api/routes/competitive.py``), el clamp de dominio de
# :func:`proximas_renovaciones` —el valor viaja siempre como placeholder— y el
# horizonte por defecto con el que ``services.ml.scoring`` puntúa
# ``predicciones_retencion``. Si la vista admitiera más meses de los que el
# batch puntúa, lo que quedara fuera saldría con ``riesgo_cambio`` NULL y score
# 0 en el orden «score»: pasó hasta 2026-09, con el batch en 12 meses y la ruta
# en 60. La ventana del batch replica :func:`rango_vencimiento_sql`
# (``services.ml.retencion_labels.ventana_vencimientos``).
HORIZONTE_RENOVACIONES_MAX_MESES = 60
MAX_LIMIT = 1000


class FilaRenovacion(TypedDict):
    """Una fila de :func:`proximas_renovaciones`: un contrato-adjudicatario."""

    licitacion_id: str
    titulo: str | None
    organo_contratacion: str | None
    cpv: str | None
    ccaa: str | None
    url: str | None
    sistema_contratacion: str | None
    empresa_id: int | None
    empresa: str | None
    es_ute: int | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    duracion_valor: float | None
    duracion_unidad: str | None
    fecha_fin_efectiva: str | None
    dias_restantes: int | None
    fecha_fin_origen: str | None
    #: El JSON de la ficha como texto, o ``None`` si no se pidió o no hay ficha.
    ficha_json: str | None
    riesgo_cambio: float | None
    retencion_model_version: int | None


class CarteraEmpresaFila(TypedDict):
    """Una fila de :func:`resumen_por_empresa`."""

    empresa_id: int | None
    empresa: str | None
    contratos_venciendo: int
    importe_en_juego: float
    proximo_vencimiento: str | None


class TotalesVentanaFila(TypedDict):
    """La fila de :func:`totales_ventana`."""

    contratos_venciendo: int
    importe_en_juego: float
    importe_alto_riesgo: float
    calientes: int


def rango_vencimiento_sql() -> str:
    """``BETWEEN`` de vencimiento: hoy y hoy + N meses (parámetro ``%s``).

    Produce TEXT 'YYYY-MM-DD' para comparar contra ``fecha_fin_sql()``, que
    usa el mismo formato.
    """
    return (
        "BETWEEN to_char(CURRENT_DATE, 'YYYY-MM-DD') "
        "AND to_char(CURRENT_DATE + (%s * INTERVAL '1 month'), 'YYYY-MM-DD')"
    )


def dias_restantes_sql(fecha_fin_expr: str) -> str:
    """Días restantes hasta el vencimiento, como entero."""
    return f"(({fecha_fin_expr})::date - CURRENT_DATE)"


# ── Score de oportunidad ──────────────────────────────────────────────────
# La fórmula tiene dos encarnaciones que DEBEN coincidir: esta (SQL, la que
# ordena) y la de `web/src/lib/opportunity-score.ts` (TS, la que pinta el
# badge relativo). `score_oportunidad()`, justo debajo, es el port Python de
# ambas: existe para poder fijar la equivalencia en un test unitario sin
# Postgres delante (tests/test_renovaciones_score.py).


def urgencia_oportunidad(dias_restantes: float | None, horizonte_dias: float) -> float:
    """Urgencia normalizada 0..1.

    Vale 1 cuando el contrato vence ya (o venció) y decae linealmente hasta 0
    al final del horizonte. Port de ``urgency()`` en
    ``web/src/lib/opportunity-score.ts``.
    """
    if dias_restantes is None:
        return 0.0
    if horizonte_dias <= 0:
        return 1.0 if dias_restantes <= 0 else 0.0
    return min(1.0, max(0.0, 1.0 - dias_restantes / horizonte_dias))


def score_oportunidad(
    *,
    riesgo_cambio: float | None,
    importe: float | None,
    dias_restantes: float | None,
    horizonte_dias: float,
) -> float:
    """``riesgo_cambio x importe x urgencia``.

    Devuelve 0 cuando falta el riesgo o el importe: sin esos dos números no
    se puede priorizar, y un contrato sin score se va al fondo del orden en
    vez de colarse arriba por defecto. Port de ``opportunityScore()`` en
    ``web/src/lib/opportunity-score.ts``.
    """
    if riesgo_cambio is None or importe is None or importe <= 0:
        return 0.0
    return riesgo_cambio * importe * urgencia_oportunidad(dias_restantes, horizonte_dias)


def score_oportunidad_sql(dias_restantes_expr: str) -> str:
    """Expresión SQL del score; lleva **un** placeholder: el horizonte en días.

    Traducción literal de :func:`score_oportunidad`. Los tres ``NULL`` que
    allí devuelven 0.0 se comprueban aquí explícitamente porque en SQL
    cualquier operando NULL propagaría NULL al producto y el orden pasaría a
    depender de ``NULLS FIRST/LAST`` en vez de la fórmula.

    La rama ``horizonte <= 0`` del port no se traduce: el único llamador
    calcula el horizonte como ``months_ahead * DIAS_POR_MES`` con
    ``months_ahead >= 1``, así que el divisor nunca es 0 ni negativo.
    """
    return (
        "CASE WHEN pr.riesgo_cambio IS NULL "
        "       OR a.importe_adjudicado IS NULL "
        "       OR a.importe_adjudicado <= 0 "
        f"      OR ({dias_restantes_expr}) IS NULL "
        "     THEN 0.0 "
        "     ELSE pr.riesgo_cambio * a.importe_adjudicado "
        "          * LEAST(1.0, GREATEST(0.0, "
        f"                 1.0 - ({dias_restantes_expr})::float / %s::float)) "
        "END"
    )


def _ventana_sql() -> str:
    """Qué es un contrato que vence en la ventana. Un ``%s``: los meses.

    Lo comparten el listado, sus dos agregados y los avisos por segmento: con
    una copia en cada uno, el correo contaría contratos que la pantalla no
    enseña.
    """
    return (
        f"{fecha_fin_sql()} {rango_vencimiento_sql()} AND {CON_FECHA_FIN_SQL} "
        f"AND {exclude_duplicados_sql()} AND {exclude_ted_pendiente_sql()}"
    )


def _filtros_sql(
    *,
    tecnologias: list[str] | None,
    min_importe: float | None,
    max_importe: float | None,
    segmento: Sequence[Clausula],
) -> tuple[str, list[object]]:
    """Los filtros comunes al listado y a sus agregados, como `` AND …``.

    El importe es el de la **adjudicación** (sin IVA), no el de licitación: es
    el del contrato que vence. ``segmento`` son cláusulas sobre ``licitaciones``
    —las de una regla de seguimiento, ``services/segmento_renovaciones.py``— y
    entran como subconsulta porque nombran la tabla sin alias.
    """
    sql = ""
    params: list[object] = []
    tecnologias = [t for t in (tecnologias or []) if t]
    if tecnologias:
        # En el CSV de la fila, no con `IN`: «ERP,SAP» también es SAP.
        sql += f" AND {tecnologia_en_csv_sql('l.tecnologia', n=len(tecnologias))}"
        params.extend(tecnologias)
    if min_importe is not None:
        sql += " AND a.importe_adjudicado >= %s"
        params.append(min_importe)
    if max_importe is not None:
        sql += f" AND {importe_hasta_sql('a.importe_adjudicado')}"
        params.append(max_importe)
    if segmento:
        subconsulta, valores = compile_query(select(licitaciones.c.id_externo).where(*segmento))
        sql += f" AND l.id_externo IN ({subconsulta})"
        params.extend(valores)
    return sql, params


def proximas_renovaciones(
    *,
    months_ahead: int = 6,
    empresa_id: int | None = None,
    empresa_ids: Sequence[int] = (),
    ccaa: str | None = None,
    tecnologias: list[str] | None = None,
    min_importe: float | None = None,
    max_importe: float | None = None,
    segmento: Sequence[Clausula] = (),
    order_by: OrderBy = "fecha",
    limit: int = 200,
    offset: int = 0,
    con_ficha: bool = False,
) -> list[FilaRenovacion]:
    """Contratos cuya fecha de fin efectiva cae en los próximos N meses.

    Cada fila es un par contrato-adjudicatario con la empresa canónica del
    maestro.

    ``order_by``:

    - ``"fecha"`` (por defecto): proximidad del vencimiento, ascendente. Es
      el orden que asume ``services/pursuits_agenda.py`` para quedarse con la fila
      más próxima a vencer de una UTE.
    - ``"score"``: score de oportunidad descendente, con el vencimiento como
      desempate. Con este orden ``limit`` recorta el **top-N real**.
    - ``"importe"``: los contratos más grandes primero.

    ``empresa_ids`` son las identidades de una misma empresa que el maestro aún
    no ha fusionado, las mismas que suma su perfil.

    Coste: los dos órdenes son expresiones calculadas, así que ninguno se
    resuelve por índice y ambos ordenan la ventana filtrada entera antes del
    ``LIMIT``. El score no empeora eso —``fecha_fin_efectiva`` ya era una
    expresión— y a cambio el llamador puede pedir 200 filas en vez de 1000.
    """
    months_ahead = max(1, min(int(months_ahead), HORIZONTE_RENOVACIONES_MAX_MESES))
    fecha_fin = fecha_fin_sql()
    # `fecha_fin_origen` dice de qué rama salió la fecha (real o estimada), y
    # viaja siempre: es una etiqueta corta y la UI deja de presentar el 94% de
    # fechas calculadas como si la fuente las hubiera publicado.
    #
    # `ficha_json` es la ficha entera del pliego —de ahí lee el servicio la
    # prórroga prevista— y por eso va bajo `con_ficha`: sólo el listado la
    # necesita. La agenda de Mi Pipeline pide 60 filas y descarta ese campo,
    # así que arrastrarlo siempre sería leer 60 documentos JSON para nada.
    ficha_col = "tf.data_json AS ficha_json," if con_ficha else "NULL AS ficha_json,"
    ficha_join = (
        "LEFT JOIN tender_fact_sheets tf ON tf.licitacion_id = a.licitacion_id "
        "     AND tf.status IN ('extracted', 'needs_review')"
        if con_ficha
        else ""
    )
    sql = f"""
        SELECT a.licitacion_id,
               l.titulo,
               l.organo_contratacion,
               l.cpv,
               l.ccaa,
               l.url,
               l.sistema_contratacion,
               a.empresa_id,
               COALESCE(e.nombre_canonico, a.nombre) AS empresa,
               e.es_ute,
               a.importe_adjudicado,
               a.fecha_adjudicacion,
               l.duracion_valor,
               l.duracion_unidad,
               {fecha_fin} AS fecha_fin_efectiva,
               {dias_restantes_sql(fecha_fin)} AS dias_restantes,
               {fecha_fin_origen_sql()} AS fecha_fin_origen,
               {ficha_col}
               pr.riesgo_cambio,
               pr.model_version AS retencion_model_version
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
        LEFT JOIN predicciones_retencion pr ON pr.licitacion_id = a.licitacion_id
                                           AND pr.empresa_id = a.empresa_id
        {ficha_join}
        WHERE {_ventana_sql()}
    """
    params: list[object] = [months_ahead]
    if empresa_id is not None:
        sql += " AND a.empresa_id = %s"
        params.append(empresa_id)
    if empresa_ids:
        sql += " AND a.empresa_id = ANY(%s)"
        params.append(list(empresa_ids))
    if ccaa:
        sql += " AND l.ccaa = %s"
        params.append(ccaa)
    filtros, valores = _filtros_sql(
        tecnologias=tecnologias,
        min_importe=min_importe,
        max_importe=max_importe,
        segmento=segmento,
    )
    sql += filtros
    params.extend(valores)
    if order_by == "score":
        # `a.id` cierra el desempate: sin él dos filas con el mismo score y el
        # mismo vencimiento pueden alternar de página en página bajo LIMIT/OFFSET.
        sql += (
            f" ORDER BY ({score_oportunidad_sql(dias_restantes_sql(fecha_fin))}) DESC,"
            " fecha_fin_efectiva ASC, a.id ASC"
        )
        # float y no int: el horizonte es el divisor de la urgencia, y mandarlo
        # ya tipado evita depender de que Postgres resuelva el cast int→float8
        # del placeholder.
        params.append(float(months_ahead * DIAS_POR_MES))
    elif order_by == "importe":
        sql += " ORDER BY a.importe_adjudicado DESC NULLS LAST, fecha_fin_efectiva ASC, a.id ASC"
    else:
        sql += " ORDER BY fecha_fin_efectiva ASC"
    sql += " LIMIT %s OFFSET %s"
    params.extend([max(1, min(int(limit), MAX_LIMIT)), max(0, int(offset))])

    with connect_read() as c:
        return typed_rows(FilaRenovacion, rows_to_dicts(c.execute(sql, params)))


def resumen_por_empresa(
    *,
    months_ahead: int = 12,
    tecnologias: list[str] | None = None,
    min_importe: float | None = None,
    max_importe: float | None = None,
    segmento: Sequence[Clausula] = (),
) -> list[CarteraEmpresaFila]:
    """Vencimientos de la ventana agregados por empresa (top 100 por importe).

    SQL de ``services.competitive.renovaciones.resumen_renovaciones``, que bajó
    aquí el 2026-10-25 junto con :func:`totales_ventana` (ADR-022).
    """
    months_ahead = max(1, min(int(months_ahead), HORIZONTE_RENOVACIONES_MAX_MESES))
    fecha_fin = fecha_fin_sql()
    sql = f"""
        SELECT a.empresa_id,
               COALESCE(e.nombre_canonico, a.nombre) AS empresa,
               COUNT(*) AS contratos_venciendo,
               COALESCE(SUM(a.importe_adjudicado), 0) AS importe_en_juego,
               MIN({fecha_fin}) AS proximo_vencimiento
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
        WHERE {_ventana_sql()}
    """
    filtros, valores = _filtros_sql(
        tecnologias=tecnologias,
        min_importe=min_importe,
        max_importe=max_importe,
        segmento=segmento,
    )
    params: list[object] = [months_ahead, *valores]
    sql += filtros
    sql += """
        GROUP BY a.empresa_id, empresa
        ORDER BY importe_en_juego DESC
        LIMIT 100
    """
    with connect_read() as c:
        return typed_rows(CarteraEmpresaFila, rows_to_dicts(c.execute(sql, params)))


def totales_ventana(
    *,
    months_ahead: int,
    tecnologias: list[str] | None,
    riesgo_alto: float,
    dias_caliente: int,
    min_importe: float | None = None,
    max_importe: float | None = None,
    segmento: Sequence[Clausula] = (),
) -> list[TotalesVentanaFila]:
    """Las cuatro cifras del panel sobre el dataset completo (cero o una fila).

    ``riesgo_alto`` y ``dias_caliente`` son la definición de «contrato
    caliente», que es de dominio y vive en ``services/competitive/renovaciones.py``
    (ADR-014); aquí solo entran como parámetros.
    """
    months_ahead = max(1, min(int(months_ahead), HORIZONTE_RENOVACIONES_MAX_MESES))
    fecha_fin = fecha_fin_sql()
    dias_restantes = dias_restantes_sql(fecha_fin)
    sql = f"""
        SELECT COUNT(*) AS contratos_venciendo,
               COALESCE(SUM(a.importe_adjudicado), 0) AS importe_en_juego,
               COALESCE(
                   SUM(a.importe_adjudicado) FILTER (WHERE pr.riesgo_cambio >= %s), 0
               ) AS importe_alto_riesgo,
               COUNT(*) FILTER (
                   WHERE pr.riesgo_cambio >= %s AND {dias_restantes} <= %s
               ) AS calientes
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        LEFT JOIN predicciones_retencion pr ON pr.licitacion_id = a.licitacion_id
                                           AND pr.empresa_id = a.empresa_id
        WHERE {_ventana_sql()}
    """
    filtros, valores = _filtros_sql(
        tecnologias=tecnologias,
        min_importe=min_importe,
        max_importe=max_importe,
        segmento=segmento,
    )
    sql += filtros
    params: list[object] = [riesgo_alto, riesgo_alto, dias_caliente, months_ahead, *valores]
    with connect_read() as c:
        return typed_rows(TotalesVentanaFila, rows_to_dicts(c.execute(sql, params)))


# ── Vencimientos por segmento ─────────────────────────────────────────────
# La ventana entera en una consulta y, aparte, qué regla casa con qué contratos.
# La piden `services/avisos_renovacion_segmento.py`, una vez al día, y
# `services/vencimientos_de_reglas.py`, que la guarda precalculada.


class VencimientoVentana(TypedDict):
    """Un contrato-adjudicatario de :func:`vencimientos_de_la_ventana`."""

    licitacion_id: str
    titulo: str | None
    organo: str | None
    empresa: str | None
    importe_adjudicado: float | None
    fecha_fin: str
    fecha_fin_origen: str


def vencimientos_de_la_ventana(
    *, months_ahead: int, licitacion_ids: Sequence[str] | None = None
) -> list[VencimientoVentana]:
    """**Todos** los contratos que vencen en la ventana, sin tope ni paginación.

    Es el mismo conjunto que :func:`totales_ventana` cuenta: lo que enseña
    el producto con de qué calcular la fecha, unos 7.200 contratos a un año
    (2026-12-31). El ``LIMIT`` del listado dejaría sin aviso a los últimos.
    Con ``licitacion_ids``, los de esa lista.
    """
    suyos = "" if licitacion_ids is None else "AND a.licitacion_id = ANY(%s)"
    sql = f"""
        SELECT a.licitacion_id,
               l.titulo,
               l.organo_contratacion AS organo,
               COALESCE(e.nombre_canonico, a.nombre) AS empresa,
               a.importe_adjudicado,
               {fecha_fin_sql()} AS fecha_fin,
               {fecha_fin_origen_sql()} AS fecha_fin_origen
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
        WHERE {_ventana_sql()} {suyos}
        ORDER BY fecha_fin, a.licitacion_id, a.id
    """
    params: list[object] = [max(1, min(int(months_ahead), HORIZONTE_RENOVACIONES_MAX_MESES))]
    if licitacion_ids is not None:
        params.append(list(licitacion_ids))
    with connect_read() as c:
        return typed_rows(VencimientoVentana, rows_to_dicts(c.execute(sql, params)))


def casan_con_segmentos(
    segmentos: Sequence[Sequence[Clausula]], licitacion_ids: Collection[str]
) -> list[set[str]]:
    """Cuáles de ``licitacion_ids`` casan con cada segmento, en una consulta.

    Un ``UNION ALL`` con una rama por segmento, acotadas todas por clave a los
    expedientes de la ventana: sin esa cota cada rama buscaría en todo el corpus.
    Un segmento sin cláusulas (solo importe) casa con todos.
    """
    if not segmentos or not licitacion_ids:
        return [set() for _ in segmentos]
    # Un array y no un `IN`: un marcador por expediente y rama agotaría los
    # 65.535 parámetros de una sentencia.
    ids = literal(list(licitacion_ids), ARRAY(Text))
    casan: list[set[str]] = [set() for _ in segmentos]
    ramas = [
        select(literal(i).label("segmento"), licitaciones.c.id_externo).where(
            licitaciones.c.id_externo == any_(ids), *clausulas
        )
        for i, clausulas in enumerate(segmentos)
    ]
    sql, params = compile_query(union_all(*ramas) if len(ramas) > 1 else ramas[0])
    with connect_read() as c:
        for indice, id_externo in c.execute(sql, params).fetchall():
            casan[int(indice)].add(str(id_externo))
    return casan


def cartera_con_aviso(
    organization_ids: Collection[int], licitacion_ids: Collection[str]
) -> set[tuple[int, str]]:
    """Pares ``(organización, contrato)`` de la cartera propia cuyo fin avisa a alguien.

    ``pursuit.cartera_vence`` sale de la fecha de fin de la cartera y va solo al
    responsable de la oportunidad: sin fecha, sin responsable o con uno que ya
    no está en la organización, ese aviso no le llega a nadie del equipo.
    """
    if not organization_ids or not licitacion_ids:
        return set()
    with connect_read() as c:
        filas = c.execute(
            "SELECT cc.organization_id, cc.licitacion_id FROM contratos_cartera cc "
            "JOIN pursuits p ON p.id = cc.pursuit_id "
            "JOIN organization_memberships m ON m.organization_id = cc.organization_id "
            " AND m.user_id = p.responsible_user_id AND m.status = 'active' "
            "WHERE cc.organization_id = ANY(%s) AND cc.licitacion_id = ANY(%s) "
            "  AND cc.fecha_fin_efectiva IS NOT NULL",
            (list(organization_ids), list(licitacion_ids)),
        ).fetchall()
    return {(int(org), str(lic)) for org, lic in filas}
