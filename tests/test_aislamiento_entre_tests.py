"""El aislamiento entre tests se conserva con las dos estrategias de schema.

Si se rompe no falla: **contamina**, y el síntoma aparece en otro test según el
orden. Corren con cualquier ``TF_TEST_SCHEMA_STRATEGY``: son el gate que hay que
ver en verde con ``truncate`` antes de cambiar el default. Los pares ``a``/``b`` y
``c``/``d`` dependen del orden de definición.
"""

from __future__ import annotations

import pytest
from psycopg import sql

from db.database import connect
from tests.conftest import ESTRATEGIA_SCHEMA
from tests.escenarios import sembrar_licitacion

pytestmark = pytest.mark.usefixtures("tmp_db")

_ID_FUGA = "FUGA-C3.4-no-debe-sobrevivir"

#: Los tiers que inserta `db/alembic/versions/v28_api_key_tiers.py`.
_TIERS_SEMBRADOS_V28 = frozenset({"free", "pro", "enterprise"})


def _contar_fuga() -> int:
    with connect() as c:
        fila = c.execute(
            "SELECT COUNT(*) FROM licitaciones WHERE id_externo = %s", (_ID_FUGA,)
        ).fetchone()
    return int(fila[0])


def _tabla_en_el_schema_del_test(c, tabla: str) -> tuple[str, bool]:
    """``(schema, existe)``. Por ``current_schema()`` y no por nombre a secas.

    El search_path incluye ``public``: la tabla podría estar ahí y faltar en el
    schema del test.
    """
    esquema = c.execute("SELECT current_schema()").fetchone()[0]
    fila = c.execute(
        "SELECT 1 FROM pg_tables WHERE schemaname = %s AND tablename = %s", (esquema, tabla)
    ).fetchone()
    return esquema, fila is not None


def test_a_escribe_una_fila() -> None:
    sembrar_licitacion(_ID_FUGA, "Fuga entre tests")
    assert _contar_fuga() == 1


def test_b_no_ve_la_fila_del_test_anterior() -> None:
    assert _contar_fuga() == 0, (
        f"fuga entre tests con estrategia {ESTRATEGIA_SCHEMA!r}: la fila del "
        "test anterior sobrevivió al aislamiento"
    )


def test_las_secuencias_vuelven_a_empezar() -> None:
    """`RESTART IDENTITY`: un test que asuma `id == 1` no puede depender del orden."""
    with connect() as c:
        fila = c.execute(
            "INSERT INTO ops_events (ts, event_type) VALUES (%s, %s) RETURNING id",
            ("2026-01-01T00:00:00Z", "secuencia_c3_4"),
        ).fetchone()
    assert int(fila[0]) == 1, (
        f"la secuencia de `ops_events` no reinició (id={fila[0]}) con estrategia "
        f"{ESTRATEGIA_SCHEMA!r}"
    )


def test_las_semillas_de_migracion_sobreviven() -> None:
    """`TRUNCATE` se lleva por delante lo que sembró una migración, y hay que restaurarlo."""
    with connect() as c:
        esquema, existe = _tabla_en_el_schema_del_test(c, "api_key_tiers")
        assert existe, f"api_key_tiers no existe en {esquema!r}: ¿se perdió la migración v28?"
        filas = c.execute(
            sql.SQL("SELECT tier FROM {}.api_key_tiers").format(sql.Identifier(esquema))
        ).fetchall()
    # Tier a tier: una restauración parcial también es un fallo.
    faltan = _TIERS_SEMBRADOS_V28 - {fila[0] for fila in filas}
    assert not faltan, (
        f"las semillas de migración no sobrevivieron enteras al aislamiento "
        f"{ESTRATEGIA_SCHEMA!r}: a {esquema}.api_key_tiers le faltan {sorted(faltan)}"
    )


@pytest.mark.schema_propio
def test_c_schema_propio_puede_alterar_el_ddl() -> None:
    """Un test marcado recibe su propio schema aunque la sesión use `truncate`."""
    with connect() as c:
        c.execute("CREATE TABLE tabla_de_un_solo_test_c34 (id int)")


def test_d_el_ddl_del_test_marcado_no_llega_al_siguiente() -> None:
    with connect() as c:
        esquema, existe = _tabla_en_el_schema_del_test(c, "tabla_de_un_solo_test_c34")
    assert not existe, f"el DDL del test marcado sobrevivió en {esquema!r}"


def test_e_las_semillas_no_chocan_con_su_secuencia() -> None:
    """Cada secuencia va por delante de las filas sembradas, en todas las tablas.

    `RESTART IDENTITY` las pone a 1 y las semillas vuelven con sus ids: el primer
    INSERT en una tabla sembrada chocaría.
    """
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]
        columnas = c.execute(
            "SELECT t.relname, a.attname, pg_get_serial_sequence("
            "  quote_ident(n.nspname) || '.' || quote_ident(t.relname), a.attname) "
            "FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped "
            "WHERE n.nspname = %s AND t.relkind = 'r'",
            (esquema,),
        ).fetchall()
        for tabla, columna, secuencia in columnas:
            if secuencia is None:
                continue
            maximo = c.execute(
                sql.SQL("SELECT MAX({}) FROM {}.{}").format(
                    sql.Identifier(columna), sql.Identifier(esquema), sql.Identifier(tabla)
                )
            ).fetchone()[0]
            if maximo is None:
                continue
            ultimo, llamada = c.execute(
                sql.SQL("SELECT last_value, is_called FROM {}").format(sql.SQL(secuencia))
            ).fetchone()
            siguiente = ultimo + 1 if llamada else ultimo
            assert siguiente > maximo, (
                f"{tabla}.{columna}: la secuencia daría {siguiente} y ya hay una fila "
                f"con {maximo} (estrategia {ESTRATEGIA_SCHEMA!r})"
            )
