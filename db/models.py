"""Definiciones de tablas SQLAlchemy Core para el proyecto.

Usado exclusivamente para **construcción de queries** (compiler-only): las
expresiones SA se compilan a SQL paramétrico y se ejecutan sobre la conexión
psycopg existente. No se usa SA Engine ni Session.

Patrón de uso::

    from db.models import licitaciones, licitacion_tecnologia_score
    from sqlalchemy import select, and_

    stmt = (
        select(licitaciones.c.id_externo, licitaciones.c.titulo)
        .where(and_(
            licitaciones.c.tecnologia.isnot(None),
            licitaciones.c.ccaa == "Madrid",
        ))
        .order_by(licitaciones.c.fecha_publicacion.desc())
        .limit(50)
    )

    # Compilar a SQL paramétrico (dialecto Postgres)
    from db.models import compile_query
    sql, params = compile_query(stmt)
    rows = conn.execute(sql, params).fetchall()
"""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import psycopg2 as _pg_dialect
from sqlalchemy.sql import ClauseElement

metadata = MetaData()

# ---------------------------------------------------------------------------
# Tabla principal
# ---------------------------------------------------------------------------

licitaciones = Table(
    "licitaciones",
    metadata,
    Column("id_externo", String, primary_key=True),
    Column("titulo", Text, nullable=False),
    Column("descripcion", Text),
    Column("organo_contratacion", Text),
    Column("importe", Float),
    Column("moneda", String, default="EUR"),
    Column("cpv", String),
    Column("tipo_contrato", String),
    Column("estado", String),
    Column("fecha_publicacion", String),
    Column("fecha_limite", String),
    Column("url", Text),
    Column("raw_keywords", Text),
    Column("provincia", String),
    Column("ccaa", String),
    Column("nuts_code", String),
    Column("duracion_valor", Float),
    Column("duracion_unidad", String),
    Column("fecha_inicio", String),
    Column("fecha_fin", String),
    Column("prorroga_descripcion", Text),
    Column("ml_proba", Float),
    Column("tecnologia", String),
    Column("ml_tecnologias", Text),
    Column("ml_proba_max", Float),
    Column("ml_tech_principal", String),
    Column("filter_version", String),
    Column("classifier_model_version", String),
    Column("inclusion_reason", Text),
    Column("analysis_universe", String),
    Column("fecha_actualizacion_fuente", String),
    # v85_lic_procedimiento_tramitacion: códigos CODICE crudos + peso del
    # precio en % sobre 100 (NULL cuando la escala publicada no es deducible).
    Column("procedimiento", String),
    Column("tramitacion", String),
    Column("peso_precio_pct", Float),
    # v138_notice_type_code: `NoticeTypeCode` crudos de `ValidNoticeInfo`, CSV.
    Column("tipos_anuncio", Text),
    # v178_sistema_contratacion: marco, SDA, basado o ninguno, normalizado
    # (`shared/sistema_contratacion.py`). NULL = la fuente no lo dice.
    Column("sistema_contratacion", String),
    # v178: `id_externo` del marco del que cuelga un basado, si la fuente lo publica.
    Column("marco_ref", Text),
    # v250_lotes_fondos_y_contacto: NULL = el anuncio no lo dice. Los fondos, con
    # los códigos de CODICE en CSV (`shared/fondos_ue.py`).
    Column("max_lotes_oferta", Integer),
    Column("max_lotes_adjudicacion", Integer),
    Column("fondos_codigos", Text),
    Column("fondos_programa", Text),
    # v254_pago_y_subcontratacion: lo que dice el anuncio, tal cual.
    Column("subcontratacion", Text),
    # v259: NULL = la fuente no lo dice, o se leyó antes de guardarlo.
    Column("algun_lote_desierto", Boolean),
    # v133_nucleo_tipado_sombra (T2): sombras tipadas. Nadie proyecta la tabla
    # entera con `select(licitaciones)`; están aquí para que el listado y el
    # cursor filtren y ordenen por ellas vía `db.sql_fragments.columna_nucleo`
    # cuando `NUCLEO_TIPADO_LECTURA` está encendido. Con el flag apagado no
    # aparecen en ningún SQL compilado: una BD sin v133 no las echa de menos.
    Column("fecha_publicacion_ts", DateTime(timezone=True)),
    Column("fecha_limite_ts", DateTime(timezone=True)),
    Column("importe_num", Numeric(14, 2)),
    Column("duracion_valor_num", Numeric),
    Column("fuente", String, nullable=False, default="placsp"),
    Column("fecha_extraccion", String, nullable=False),
    # v163_identidad_placsp_fase_a: identificador del órgano en la plataforma de
    # origen (`ID_PLATAFORMA`…), tal como entra en la clave acotada por órgano
    # (`shared/identidad_placsp.py`). NULL en lo anterior a v163 y en las
    # fuentes que no lo publican.
    Column("organo_ref_fuente", Text),
    # Qué base lleva `importe`: sin_iva, con_iva o desconocido (ADR-032).
    Column("importe_tipo", Text),
    Column("importe_con_iva", Float),
    Column("valor_estimado", Float),
    Column("primera_extraccion", String),
)

# ---------------------------------------------------------------------------
# Scores de tecnología por licitación
# ---------------------------------------------------------------------------

licitacion_tecnologia_score = Table(
    "licitacion_tecnologia_score",
    metadata,
    Column("licitacion_id", String, nullable=False),
    Column("tecnologia", String, nullable=False),
    Column("probabilidad", Float, nullable=False),
    Column("threshold_aplicado", Float, nullable=False),
    Column("computed_at", String, nullable=False),
)

# ---------------------------------------------------------------------------
# Adjudicaciones
# ---------------------------------------------------------------------------

adjudicaciones = Table(
    "adjudicaciones",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("licitacion_id", String, nullable=False),
    Column("nif", String),
    Column("nombre", Text, nullable=False),
    Column("provincia", String),
    Column("ccaa", String),
    Column("nuts_code", String),
    Column("importe_adjudicado", Float),
    Column("importe_pagable", Float),
    Column("fecha_adjudicacion", String),
    Column("es_pyme", Integer),
    Column("n_ofertas_recibidas", Integer),
    Column("oferta_minima", Float),
    Column("oferta_maxima", Float),
    Column("result_code", String),
    Column("result_description", Text),
    Column("empresa_id", Integer),
    Column("lote_id", Integer),
    Column("fecha_extraccion", String, nullable=False),
    # La primera vez que se vio la fila: la reingesta re-sella `fecha_extraccion`
    # y conserva esta (v185).
    Column("primera_extraccion", String),
)

# ---------------------------------------------------------------------------
# Lotes (v65_lotes)
# ---------------------------------------------------------------------------

lotes = Table(
    "lotes",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("licitacion_id", String, nullable=False),
    Column("numero", String, nullable=False),
    Column("titulo", Text),
    Column("cpv", String),
    Column("importe", Float),
    Column("importe_tipo", Text),
    Column("fecha_limite", String),
    Column("fecha_extraccion", String, nullable=False),
)

# ---------------------------------------------------------------------------
# Etiquetas de organización aplicadas a objetos (v105, F1.6)
# ---------------------------------------------------------------------------

# Sólo las columnas que leen los filtros del listado: la tabla la escribe
# `db/repositories/cuentas.py` con SQL directo, y aquí basta lo que el `EXISTS`
# de «expedientes con esta etiqueta» necesita para compilarse.
etiquetas_aplicadas = Table(
    "etiquetas_aplicadas",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("organization_id", Integer, nullable=False),
    Column("etiqueta_id", Integer, nullable=False),
    Column("objeto_tipo", Text, nullable=False),
    Column("objeto_id", Text, nullable=False),
)

# ---------------------------------------------------------------------------
# Compiler helper
# ---------------------------------------------------------------------------

# Dialecto Postgres con paramstyle posicional (`%s`), el de psycopg3. Se nombra
# el de psycopg2 aunque el driver sea psycopg 3 y aquí solo se compile texto: el
# de psycopg 3, que es el defecto desde SQLAlchemy 2.1, añade casts según el tipo
# del valor (`%s::VARCHAR` para un `str`), y las fechas llegan como texto y se
# comparan también con las sombras `timestamptz`.
_DIALECT = _pg_dialect.dialect(paramstyle="format")  # type: ignore[no-untyped-call]  # SQLAlchemy no anota el __init__ del dialecto; el valor sí es un Dialect


def compile_query(stmt: ClauseElement) -> tuple[str, list[object]]:
    """Compila una expresión SQLAlchemy a ``(sql, params)`` para psycopg3.

    Usa el dialecto Postgres con parámetros posicionales (``%s``), que es lo
    que consume ``db.connection``.

    Args:
        stmt: Expresión SQLAlchemy Core (``Select``, ``Insert``, ``Update``, …).

    Returns:
        Tupla ``(sql, params)`` lista para pasar a ``conn.execute(sql, params)``.
    """
    compiled = stmt.compile(
        dialect=_DIALECT,
        compile_kwargs={"literal_binds": False, "render_postcompile": True},
    )
    sql: str = str(compiled)
    raw_params: dict[str, object] = compiled.params

    # El dialecto emite `%s` posicionales; el orden está en positiontup.
    position_tup: list[str] | None = getattr(compiled, "positiontup", None)
    if position_tup is not None:
        params = [raw_params[k] for k in position_tup]
    else:
        # Fallback: sin parámetros o literal_binds
        params = list(raw_params.values())

    return sql, params
