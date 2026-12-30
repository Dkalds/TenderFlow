"""Qué migración puede aplicar sola la entrega automática (ADR-042).

El fallo caro es el falso «aditiva»: aplicaría en producción, sin nadie mirando,
algo que el código en servicio no aguanta. De ahí las trampas: el borrado que va
en una rama, dentro de un ``DO``, en un comentario partido o en un CTE.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scheduler.generacion_compatible import grafo_del_repo
from scripts import clasificar_migracion as cm

#: Lo que ya existía antes de la migración que se juzga.
_ANTES = 'op.create_table("licitaciones")\nCREATE UNIQUE INDEX uq_lic ON licitaciones (id)'


def _migracion(tmp_path: Path, cuerpo: str, cabecera: str = "") -> cm.Veredicto:
    anterior = tmp_path / "v1_base.py"
    anterior.write_text(_ANTES, encoding="utf-8")
    ruta = tmp_path / "v2_nueva.py"
    sangrado = "\n".join(f"    {linea}" for linea in cuerpo.strip().splitlines())
    ruta.write_text(
        f"import sqlalchemy as sa\nfrom alembic import op\n{cabecera}\n\n"
        f"def upgrade() -> None:\n{sangrado}\n",
        encoding="utf-8",
    )
    return cm.clasificar("v2_nueva", ruta, [anterior])


# ── Las migraciones reales del repo ──────────────────────────────────────────


_ADITIVAS = [
    "v174_predicciones_baja_sombra",  # tabla nueva con RLS y permisos en un DO
    "v187_fact_sheets_attempts",  # columna NOT NULL con default
    "v188_cursor_sombra_tipada",  # índice CONCURRENTLY
    "v195_lic_organo_slug_indice",  # repara un índice a medias si lo hay
    "v204_watchlist_rules_ambito",  # columnas nullable
    "v206_autovacuum_adjudicaciones",  # ajustes de almacenamiento
    "v207_adj_nif_normalizado_indice",
]

_A_MANO = [
    ("v153_rekey_pscp_id_externo", ""),
    ("v156_importes_double_precision", "cambia el tipo"),
    ("v164_identidad_placsp_rekey", ""),
    ("v166_source_health_status_disabled", "borra"),
    ("v186_resoluciones_llegada", "NOT NULL"),
    ("v197_domain_event_dispatches_lease", "reescribe filas"),
    ("v199_lic_analitica_id_externo", "renombra"),
    ("v202_retirar_feature_store", "borra: drop table feature_store"),
    ("v205_mv_canonicas_relanzamiento", "borra"),
    ("v220_retirar_mat_clusters", "borra: drop table"),
    ("v221_mv_empresas_sin_duplicados", "borra"),
]


@pytest.fixture(scope="module")
def reales() -> dict[str, cm.Veredicto]:
    """Solo las que se miran: clasificar el linaje entero cuesta segundos."""
    grafo, rutas = grafo_del_repo()
    revisiones = [*_ADITIVAS, *(revision for revision, _ in _A_MANO)]
    return {v.revision: v for v in cm.clasificar_revisiones(revisiones, grafo, rutas)}


@pytest.mark.parametrize("revision", _ADITIVAS)
def test_las_aditivas_del_repo_pueden_aplicarse_solas(
    reales: dict[str, cm.Veredicto], revision: str
) -> None:
    assert reales[revision].motivos == ()


@pytest.mark.parametrize(("revision", "motivo"), _A_MANO)
def test_las_que_cambian_o_borran_esperan_a_una_persona(
    reales: dict[str, cm.Veredicto], revision: str, motivo: str
) -> None:
    assert not reales[revision].aditiva
    assert motivo in " | ".join(reales[revision].motivos)


# ── Trampas ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE licitaciones",
        "drop/**/table licitaciones",
        "/* solo un índice */ DROP TABLE licitaciones -- aditiva",
        "SELECT 1; DROP TABLE licitaciones",
        "ALTER TABLE licitaciones DROP COLUMN titulo",
        "ALTER TABLE licitaciones ADD COLUMN a text, DROP COLUMN titulo",
        "ALTER TABLE licitaciones ALTER COLUMN importe TYPE numeric",
        "ALTER TABLE licitaciones RENAME COLUMN titulo TO nombre",
        "ALTER TABLE licitaciones RENAME TO expedientes",
        "ALTER TABLE licitaciones ALTER COLUMN titulo SET NOT NULL",
        "ALTER TABLE licitaciones ADD COLUMN a text NOT NULL",
        "ALTER TABLE licitaciones ADD COLUMN a text UNIQUE",
        "ALTER TABLE licitaciones ADD COLUMN a text CHECK (a <> '')",
        "ALTER TABLE licitaciones ADD COLUMN a uuid DEFAULT gen_random_uuid()",
        "ALTER TABLE licitaciones ADD COLUMN a text GENERATED ALWAYS AS (upper(titulo)) STORED",
        "ALTER TABLE licitaciones ADD COLUMN a bigserial",
        "ALTER TABLE licitaciones ADD CONSTRAINT c CHECK (importe > 0) NOT VALID",
        "ALTER TABLE licitaciones ENABLE ROW LEVEL SECURITY",
        "CREATE UNIQUE INDEX CONCURRENTLY uq ON licitaciones (titulo)",
        "CREATE INDEX i ON licitaciones (titulo)",
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((titulo::int))",
        # Un índice se recalcula en cada INSERT: si la expresión falla, para la ingesta.
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((1/importe))",
        "CREATE INDEX CONCURRENTLY i ON licitaciones (titulo) WHERE 1/importe > 0",
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((funcion_propia(titulo)))",
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((lower(funcion_propia (titulo))))",
        "CREATE INDEX CONCURRENTLY i ON licitaciones USING gin (to_tsvector('spanish', titulo))",
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((regexp_replace(titulo, organo, '')))",
        "CREATE INDEX CONCURRENTLY i ON licitaciones (titulo) WHERE CAST(titulo AS int) = 1",
        "DROP INDEX CONCURRENTLY idx_en_uso",
        # Llenar una tabla nueva no puede ser la excusa para tocar otra cosa.
        "CREATE TABLE n (id int); INSERT INTO n SELECT setval('users_id_seq', 1)",
        "CREATE TABLE n (id int); INSERT INTO n (id) VALUES (funcion_propia(1))",
        "CREATE TABLE n (id int); UPDATE n SET id = pg_catalog.setval('users_id_seq', 1)",
        "CREATE MATERIALIZED VIEW mv AS SELECT setval('users_id_seq', 1)",
        "CREATE VIEW v WITH (security_invoker = false) AS SELECT titulo FROM licitaciones",
        "CREATE VIEW v WITH (security_invoker = true) AS SELECT setval('users_id_seq', 1)",
        # Sin límite de espera, el ALTER encola todas las lecturas de la API.
        "SET lock_timeout = 0; ALTER TABLE licitaciones ADD COLUMN x text",
        "SET LOCAL lock_timeout TO '0'",
        "SET lock_timeout = '10min'",
        "SET lock_timeout = '31s'",
        "SET lock_timeout = 30001",
        "SET lock_timeout TO DEFAULT",
        "DELETE FROM licitaciones",
        "TRUNCATE licitaciones",
        "UPDATE licitaciones SET titulo = ''",
        "INSERT INTO licitaciones (id) VALUES (1)",
        "WITH x AS (DELETE FROM licitaciones RETURNING 1) SELECT count(*) FROM x",
        "SELECT * INTO copia FROM licitaciones",
        "SELECT pg_terminate_backend(1)",
        "DO $$ BEGIN DROP TABLE licitaciones; END $$",
        "DO $x$ BEGIN IF EXISTS (SELECT 1) THEN DELETE FROM licitaciones; END IF; END $x$",
        "DO $$ BEGIN EXECUTE 'DROP TABLE licitaciones'; END $$",
        "CREATE FUNCTION f() RETURNS void LANGUAGE sql AS 'DELETE FROM licitaciones'",
        "CREATE TABLE copia AS SELECT * FROM licitaciones",
        # Se crea «nueva» una tabla que ya estaba: IF NOT EXISTS no la crea.
        "CREATE TABLE IF NOT EXISTS licitaciones (id int); DELETE FROM licitaciones",
        # La escritura en la nueva es la tapadera de otra en la vieja.
        "CREATE TABLE n (id int); INSERT INTO n WITH x AS (DELETE FROM licitaciones RETURNING id)"
        " SELECT id FROM x",
        "CREATE TABLE n (id int); INSERT INTO n WITH x AS (UPDATE public.licitaciones l SET id = 1"
        " RETURNING id) SELECT id FROM x",
        # Tirar y recrear vale para un índice normal, no para el que sostiene un ON CONFLICT.
        "DROP INDEX uq_lic; CREATE INDEX CONCURRENTLY uq_lic ON licitaciones (id)",
        "GRANT ALL ON licitaciones TO PUBLIC",
        "VACUUM FULL licitaciones",
        "una sentencia que nadie ha visto",
    ],
)
def test_trampas_en_sql(sql: str) -> None:
    assert cm.clasificar_sql(sql, _ANTES), sql


@pytest.mark.parametrize(
    "sql",
    [
        "ALTER TABLE licitaciones ADD COLUMN a text",
        "ALTER TABLE licitaciones ADD COLUMN IF NOT EXISTS a integer NOT NULL DEFAULT 0, "
        "ADD COLUMN b varchar(20) DEFAULT 'x; DROP TABLE y'",
        "SET lock_timeout = '5s'; CREATE INDEX CONCURRENTLY i ON licitaciones (titulo)",
        "SET LOCAL lock_timeout TO '30 s'; RESET lock_timeout; SET statement_timeout = 0",
        "CREATE INDEX CONCURRENTLY i ON licitaciones USING gin (lower(titulo) gin_trgm_ops)",
        "CREATE INDEX CONCURRENTLY i ON licitaciones ((upper(regexp_replace(nif, '[^0-9]', '', 'g'))),"
        " fecha DESC NULLS LAST) INCLUDE (importe) WITH (fillfactor = 90)"
        " WHERE coalesce(titulo::text, '') <> '' AND estado IN ('a', 'b')",
        "CREATE MATERIALIZED VIEW mv AS SELECT organo, sum(importe) FROM licitaciones GROUP BY 1",
        "CREATE VIEW v WITH (security_invoker = true) AS SELECT titulo FROM licitaciones",
        "CREATE TABLE n (id int); INSERT INTO n (id) SELECT max(id) FROM licitaciones",
        "COMMENT ON TABLE licitaciones IS 'DROP TABLE; no es una sentencia'",
        "CREATE TABLE n (id int PRIMARY KEY, lic text REFERENCES licitaciones ON UPDATE CASCADE);"
        " CREATE UNIQUE INDEX uq_n ON n (lic); INSERT INTO n (id) VALUES (1);"
        " ALTER TABLE n ENABLE ROW LEVEL SECURITY",
        "DROP INDEX CONCURRENTLY IF EXISTS i; CREATE INDEX CONCURRENTLY i ON licitaciones (titulo)",
    ],
)
def test_lo_aditivo_pasa(sql: str) -> None:
    assert cm.clasificar_sql(sql, _ANTES) == []


def test_un_borrado_que_depende_de_los_datos_se_ve(tmp_path: Path) -> None:
    v = _migracion(
        tmp_path,
        """
filas = op.get_bind().execute(sa.text("SELECT 1 FROM licitaciones")).fetchone()
if filas is None:
    op.execute("DROP TABLE licitaciones")
""",
    )
    assert "borra: drop table licitaciones" in v.motivos


def test_un_borrado_tras_un_recuento_se_ve(tmp_path: Path) -> None:
    v = _migracion(
        tmp_path,
        """
n = op.get_bind().scalar(sa.text("SELECT count(*) FROM licitaciones"))
if n is not None and n > 100:
    op.drop_column("licitaciones", "titulo")
""",
    )
    assert not v.aditiva


def test_sql_construido_con_un_dato_de_la_base_no_se_entiende(tmp_path: Path) -> None:
    v = _migracion(
        tmp_path,
        """
for fila in op.get_bind().execute(sa.text("SELECT relname FROM pg_class")):
    op.execute(f"ANALYZE {fila[0]}")
""",
    )
    assert not v.aditiva


@pytest.mark.parametrize(
    ("cuerpo", "cabecera"),
    [
        ("subprocess.run(['true'])", "import subprocess"),
        ("reconstruir()", "from db.upsert import reconstruir"),
        ("try:\n    op.execute('ANALYZE licitaciones')\nexcept Exception:\n    pass", ""),
        ("raise RuntimeError('hace falta un paso previo')", ""),
        ("while op.get_bind().scalar(sa.text('SELECT 1')):\n    pass", ""),
        ("op.create_index('i', 'licitaciones', ['titulo'])", ""),
        ("op.execute('ANALYZE licitaciones')", "ENTREGA_AUTOMATICA = False"),
    ],
)
def test_lo_que_la_simulacion_no_puede_juzgar_no_es_aditivo(
    tmp_path: Path, cuerpo: str, cabecera: str
) -> None:
    assert not _migracion(tmp_path, cuerpo, cabecera).aditiva


def test_una_columna_por_la_api_de_alembic_pasa(tmp_path: Path) -> None:
    v = _migracion(
        tmp_path, 'op.add_column("licitaciones", sa.Column("a", sa.Text(), nullable=True))'
    )
    assert v.motivos == ()


def test_el_modulo_original_no_se_toca() -> None:
    """La simulación sustituye ``op`` en una copia: alembic sigue usando el suyo."""
    import alembic

    antes = alembic.op
    grafo, rutas = grafo_del_repo()
    cm.clasificar_revisiones([next(iter(grafo))], grafo, rutas)
    assert alembic.op is antes
