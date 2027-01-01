"""El ejecutor de SQL libre, contra Postgres y conectado como el rol del MCP.

Cada test usa ``rol_mcp``: el rol es el que impone la solo-lectura y la
visibilidad, así que aquí se prueba la frontera de seguridad de verdad (y no
una réplica con el dueño del schema).
"""

from __future__ import annotations

import json
import re
import time
import tracemalloc
from collections.abc import Callable
from types import ModuleType
from typing import Any

import psycopg
import pytest

from config.settings import mcp_database_url
from db import consulta_libre
from db.consulta_libre import (
    MAX_CHARS_CELDA,
    MAX_CHARS_RESPUESTA,
    PISTAS,
    ErrorConsulta,
    ResultadoConsulta,
    ejecutar_select,
    explicar_select,
)
from db.upsert import Licitacion, upsert_licitaciones
from tests.test_rls_tenant_scope_integration import _sembrar


def _err(sql: str, *, clientes: bool = False) -> ErrorConsulta:
    with pytest.raises(ErrorConsulta) as exc:
        ejecutar_select(sql, clientes=clientes)
    return exc.value


def test_select_devuelve_filas(rol_mcp: str) -> None:
    r = ejecutar_select("SELECT 1 AS a")
    assert r.columnas == ["a"]
    assert r.filas == [[1]]
    assert r.n_filas == 1
    assert not r.truncado


def test_columna_inexistente_dice_las_columnas_legibles_de_la_tabla(rol_mcp: str) -> None:
    sql = "SELECT u.correo FROM users u JOIN licitaciones l ON true"
    e = _err(sql, clientes=True)
    assert e.sqlstate == "42703"
    pista = e.pista or ""
    assert "users: id" in pista
    # Por la tool de mercado, las columnas de una tabla de cliente tampoco se nombran.
    assert "users: " not in (_err(sql).pista or "")
    assert "licitaciones: " in pista and "organo_contratacion" in pista
    # Lo que el rol no puede leer no se nombra, ni en la ayuda.
    assert "password_hash" not in pista


def test_explain_tambien_dice_las_columnas(rol_mcp: str) -> None:
    with pytest.raises(ErrorConsulta) as exc:
        explicar_select("SELECT plazo FROM licitaciones")
    assert "fecha_limite" in (exc.value.pista or "")


def test_un_error_que_cita_un_valor_largo_va_recortado(rol_mcp: str) -> None:
    err = _err("SELECT repeat('x', 5000)::int")
    assert (err.sqlstate, err.pista) == ("22P02", PISTAS["22P02"])
    completo = f'invalid input syntax for type integer: "{"x" * 5000}"'
    assert err.mensaje == f"{completo[:300]}…[+{len(completo) - 300}]"


def test_tope_de_filas(rol_mcp: str) -> None:
    r = ejecutar_select("SELECT g FROM generate_series(1, 600) g")
    assert r.n_filas == 500
    assert len(r.filas) == 500
    assert r.truncado


# Las tres tablas de casos (esta, ``CODIGO_ESCONDIDO`` y ``NO_CODIGO``) comparten un
# ``rol_mcp`` cada una: montar el rol cuesta más que las consultas.
def test_sintaxis_admitida(rol_mcp: str, subtests: pytest.Subtests) -> None:
    casos: list[tuple[str, object]] = [
        ("SELECT 1 AS a -- fin", 1),
        ("SELECT 1 AS a; ", 1),
        ("SELECT 1 AS a; -- fin", 1),
        ("SELECT 1 AS a;\n/* fin */\n", 1),
        ("SELECT 1 AS a -- uno\n; -- dos\n/* tres */ ;", 1),
        ("WITH x AS (SELECT 2 AS b) SELECT b FROM x", 2),
        ("SELECT 'abc' LIKE '%b%' AS ok", True),
        # Exactamente el tope: sin marca de recorte.
        (f"SELECT repeat('x', {MAX_CHARS_CELDA}) AS t", "x" * MAX_CHARS_CELDA),
    ]
    for sql, valor in casos:
        with subtests.test(sql=sql[:60]):
            assert ejecutar_select(sql).filas == [[valor]]


@pytest.mark.parametrize("clientes", [False, True], ids=["mercado", "clientes"])
@pytest.mark.parametrize(
    ("sql", "sqlstates"),
    [
        ("SELECT 1; DROP TABLE licitaciones", {"42601"}),
        (
            "INSERT INTO licitaciones (id_externo) VALUES ('x') RETURNING 1",
            {"25006", "42501", "42601"},
        ),
        (
            "WITH i AS (INSERT INTO licitaciones (id_externo) VALUES ('x') RETURNING 1) "
            "SELECT * FROM i",
            {"25006", "42501", "0A000"},
        ),
        # Parsea dentro del envoltorio y solo falla por ``default_transaction_read_only``.
        ("SELECT lo_create(0)", {"25006"}),
        ("SELECT * FROM api_keys", {"42501"}),
        ("SELECT password_hash FROM users", {"42501"}),
        ("SELECT * FROM users", {"42501"}),
        ("SELECT pg_sleep(5)", {"57014"}),
    ],
    ids=[
        "varias_sentencias",
        "insert",
        "escritura_en_cte",
        "funcion_que_escribe",
        "tabla_oculta",
        "columna_excluida",
        "estrella_de_users",
        "timeout",
    ],
)
def test_lo_prohibido_falla_con_su_sqlstate(
    rol_mcp: str, sql: str, sqlstates: set[str], clientes: bool
) -> None:
    err = _err(sql, clientes=clientes)
    assert err.sqlstate in sqlstates
    if len(sqlstates) == 1:
        assert err.pista


def test_escape_del_envoltorio_rechazado(rol_mcp: str, db: ModuleType) -> None:
    """Cerrar el subselect y abrir otro no puede colar una segunda sentencia."""
    escape = "SELECT 1) AS x; DROP TABLE licitaciones; SELECT (1"
    assert _err(escape).sqlstate == "42601"
    # La ejecución admite una sola sentencia, además de lo que mira `normalizar_sql`.
    pool = consulta_libre._get_pool(mcp_database_url())
    with (
        pool.connection() as conn,
        pytest.raises(psycopg.errors.SyntaxError, match="multiple commands"),
    ):
        consulta_libre._ejecutar_en_conexion(conn, escape, 1)
    # Nada más allá de una sentencia llegó a ejecutarse.
    with db.connect() as c:
        assert c.execute("SELECT to_regclass('licitaciones')").fetchone()[0] is not None


@pytest.fixture()
def una_sola_conexion(rol_mcp: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pool de una conexión: la segunda llamada reutiliza por fuerza la primera."""
    monkeypatch.setattr("db.consulta_libre._POOL_MAX", 1)


def _en_el_pool(sql: str) -> tuple[Any, ...]:
    """Ejecuta ``sql`` en una conexión del pool del MCP **sin** pasar por el veto.

    ``set_config`` está vetado en ``ejecutar_select`` (R17); el reinicio de
    sesión del pool es la otra defensa y se prueba aquí por separado.
    """
    pool = consulta_libre._get_pool(mcp_database_url())
    with pool.connection() as conn:
        fila = conn.execute(sql).fetchone()
    assert fila is not None
    return tuple(fila)


def test_el_pool_se_recupera_en_cuanto_el_rol_tiene_hueco(
    rol_mcp: str, db: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el rol lleno (un deploy) falla; al liberarse, la siguiente consulta entra ya."""
    monkeypatch.setattr(consulta_libre, "_POOL_TIMEOUT", 2.0)
    with db.connect() as c:
        c.execute(f'ALTER ROLE "{rol_mcp}" CONNECTION LIMIT 1')
    with psycopg.connect(mcp_database_url()):  # la instancia vieja
        for _ in range(2):  # el pool reintenta a 0, 1, 3 y 7 s: el siguiente queda lejos
            assert "couldn't get a connection" in _err("SELECT 1 AS a").mensaje
    time.sleep(0.2)  # Postgres tarda un instante en dar por cerrada la sesión
    assert ejecutar_select("SELECT 1 AS a").filas == [[1]]


@pytest.mark.parametrize(
    ("parametro", "debil", "sql", "sqlstate"),
    [
        ("statement_timeout", "0", "SELECT pg_sleep(5)", "57014"),
        ("default_transaction_read_only", "off", "SELECT lo_create(0)", "25006"),
    ],
)
def test_set_config_no_sobrevive_al_pool(
    una_sola_conexion: None, parametro: str, debil: str, sql: str, sqlstate: str
) -> None:
    """Una consulta no puede debilitar la sesión que usará la siguiente."""
    valor, pid = _en_el_pool(
        f"SELECT set_config('{parametro}', '{debil}', false), pg_backend_pid()"
    )
    assert valor == debil
    assert _err(sql).sqlstate == sqlstate
    # Mismo proceso de Postgres: la segunda llamada reutilizó la conexión.
    assert ejecutar_select("SELECT pg_backend_pid() AS pid").filas == [[pid]]


def test_real_exacto_aunque_el_servidor_redondee(
    una_sola_conexion: None, rol_mcp: str, db: ModuleType
) -> None:
    """``11782155::real`` no puede llegar como 11782200 (6 cifras significativas).

    Al rol se le pone ``extra_float_digits = 0``, el valor de Supabase, para que
    sea el que restaura ``RESET ALL`` y el ejecutor tenga que corregirlo él solo.
    """
    with db.connect() as c:
        c.execute(f'ALTER ROLE "{rol_mcp}" SET extra_float_digits = 0')
    consulta_libre.cerrar_pool_mcp()

    assert _en_el_pool("SHOW extra_float_digits")[0] == "3"
    # La segunda consulta reutiliza la conexión tras el RESET ALL del pool: sigue exacto.
    for _ in range(2):
        assert ejecutar_select("SELECT 11782155::real AS importe").filas == [[11782155]]
    assert _en_el_pool("SHOW extra_float_digits")[0] == "3"


def test_lee_lo_de_todas_las_organizaciones_y_las_columnas_permitidas(
    rol_mcp: str, db: ModuleType
) -> None:
    _sembrar(db)
    r = ejecutar_select("SELECT id, email, is_admin FROM users ORDER BY id", clientes=True)
    assert r.columnas == ["id", "email", "is_admin"]
    assert [fila[1] for fila in r.filas] == ["rls-a@example.test", "rls-b@example.test"]
    orgs = ejecutar_select("SELECT DISTINCT organization_id FROM pursuits", clientes=True)
    assert orgs.n_filas == 2


def test_el_rol_de_clientes_no_sobrevive_a_su_consulta(
    una_sola_conexion: None, db: ModuleType
) -> None:
    """Con una sola conexión en el pool: ni tras un éxito ni tras un error se queda puesto."""
    _sembrar(db)
    sql = "SELECT count(*) FROM pursuits"
    assert _err(sql).sqlstate == "42501"
    assert ejecutar_select(sql, clientes=True).n_filas == 1
    assert _err(sql).sqlstate == "42501"
    assert _err("SELECT 1/0 FROM pursuits", clientes=True).sqlstate == "22012"
    assert _err(sql).sqlstate == "42501"


def test_el_sql_no_puede_asumir_el_rol_de_clientes(rol_mcp: str) -> None:
    escalada = f"SELECT set_config('role', '{rol_mcp}_clientes', true)"
    assert "set_config" in _err(escalada).mensaje
    _err(f'SET ROLE "{rol_mcp}_clientes"')
    assert ejecutar_select("SELECT current_user::text").filas == [[rol_mcp]]


def test_tipos_reales(rol_mcp: str) -> None:
    r = ejecutar_select(
        "SELECT '{\"a\":1}'::jsonb AS j, ARRAY[1,2] AS arr, gen_random_uuid() AS u, "
        "'\\x00'::bytea AS b, now() AS ahora, interval '1 day' AS iv, "
        "'NaN'::numeric AS nan, NULL AS nada, 1.50::numeric AS dec, "
        "'[1,2,3]'::vector AS v"
    )
    ((estructura, array, uuid, binario, ahora, *resto, vector),) = r.filas
    assert (estructura, array, binario) == ({"a": 1}, [1, 2], None)
    assert isinstance(uuid, str) and isinstance(ahora, str)
    assert resto == ["P1D", None, None, 1.5]
    assert vector is not None
    json.dumps(r.como_dict())


def test_sin_url_configurada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_DATABASE_URL", raising=False)
    err = _err("SELECT 1")
    assert err.sqlstate is None
    assert "MCP_DATABASE_URL" in err.mensaje


# ── Funciones vetadas contra Postgres de verdad (R17) ──────────────────────

#: Plantillas en las que, para Postgres, ``{f}(1)`` es **código** aunque un
#: léxico ingenuo lo crea dentro de un literal o de un comentario.
CODIGO_ESCONDIDO = [
    "SELECT E'a''\\'' , {f}(1) --'",
    "SELECT 1 --x\r, {f}(1)\n",
    "SELECT E'a'\n'\\'' , {f}(1) --'",
    "SELECT E'a' -- c\n  '\\'' , {f}(1) --'",
    "SELECT $\U0001f600$'$\U0001f600$, {f}(1), 'x'",
]

#: Plantillas en las que ``{f}(1)`` vive en un literal o un comentario.
NO_CODIGO = [
    "SELECT 'a{f}(1)' AS t",
    "SELECT E'\\'{f}(1)' AS t",
    "SELECT $$ {f}(1) $$ AS t",
    "SELECT 1 AS t -- {f}(1)",
    "SELECT 1 AS t /* {f}( /* anidado */ */",
    "SELECT 'a'\n'{f}(1)' AS t",
]


def test_postgres_lee_codigo_donde_el_veto_lo_ve(rol_mcp: str, subtests: pytest.Subtests) -> None:
    """Contraste con el léxico real: Postgres intenta llamar a la función.

    Con un nombre inexistente Postgres responde ``42883`` (la llamó: era
    código) y con el vetado el ejecutor lo rechaza antes de tocar la base.
    """
    for plantilla in CODIGO_ESCONDIDO:
        with subtests.test(plantilla=plantilla):
            assert _err(plantilla.format(f="funcion_inexistente_mcp")).sqlstate == "42883"
            err = _err(plantilla.format(f="pg_advisory_lock"))
            assert err.sqlstate is None
            assert "pg_advisory_lock" in err.mensaje


def test_nombre_vetado_en_literal_o_comentario_se_ejecuta(
    rol_mcp: str, subtests: pytest.Subtests
) -> None:
    for plantilla in NO_CODIGO:
        with subtests.test(plantilla=plantilla):
            assert ejecutar_select(plantilla.format(f="pg_advisory_lock")).n_filas == 1


def test_cerrojo_de_la_cadena_de_auditoria_no_se_puede_tomar(rol_mcp: str, db: ModuleType) -> None:
    """El SQL del LLM no puede tomar el cerrojo con que ``db/audit.py`` serializa ``audit_log``."""
    clave = "hashtext('tenderflow.audit_log.chain.v1')"
    for sql in (
        f"SELECT pg_advisory_lock({clave}), pg_sleep(0.5)",
        f'SELECT "pg_catalog"."pg_advisory_lock"({clave})',
        f"SELECT pg_try_advisory_lock({clave})",
        f"SELECT 1 FROM pg_advisory_lock({clave}) AS x",  # noqa: S608 — clave constante
    ):
        err = _err(sql)
        assert err.sqlstate is None and "advisory" in err.mensaje
    # Ninguno de los intentos lo dejó tomado: la aplicación lo consigue. No vale
    # ``pg_try_advisory_xact_lock`` esperando ``True``: el cerrojo es de la BD y
    # no del schema, así que bajo xdist otro worker que esté escribiendo
    # auditoría lo tiene un instante (#573). Se espera con tope: uno que se
    # hubiera quedado tomado agota el ``lock_timeout`` y el test falla igual.
    with db.connect() as c:
        c.execute("SET LOCAL lock_timeout = '15s'")
        c.execute(f"SELECT pg_advisory_xact_lock({clave})")


def test_deja_de_leer_cuando_la_respuesta_ya_no_cabe(rol_mcp: str) -> None:
    """Filas enormes: se para en cuanto se pasa del tope, sin cargar las 500.

    A partir de la fila 300 cada fila divide por cero: si el ejecutor leyera
    todo (``fetchall``) la consulta fallaría con ``22012``. El tope de 100 000
    caracteres se alcanza hacia la fila 100, así que nunca se piden.
    """
    inicio = time.perf_counter()
    r = ejecutar_select(
        "SELECT repeat('x', 100000) || CASE WHEN g > 300 THEN (1 / (g - g))::text "
        "ELSE '' END AS t FROM generate_series(1, 500) AS g"
    )
    assert r.truncado
    assert 0 < r.n_filas < 300
    assert len(json.dumps(r.como_dict())) <= MAX_CHARS_RESPUESTA
    assert time.perf_counter() - inicio < 5


def test_las_celdas_de_texto_llegan_recortadas_desde_el_servidor(rol_mcp: str) -> None:
    """La celda gigante se recorta en Postgres, con la marca exacta y los nombres originales."""
    r = ejecutar_select(
        "SELECT repeat('x', 5000000) AS t, 7 AS n, 'corto'::varchar AS t, "
        "'<a/>'::xml AS x, '{\"k\": 1}'::jsonb AS j"
    )
    assert r.columnas == ["t", "n", "t", "x", "j"]
    ((largo, n, corto, xml, j),) = r.filas
    assert largo == "x" * MAX_CHARS_CELDA + f"…[+{5_000_000 - MAX_CHARS_CELDA}]"
    assert (n, corto, xml, j) == (7, "corto", "<a/>", {"k": 1})


def test_una_estructura_desmedida_llega_recortada_desde_el_servidor(rol_mcp: str) -> None:
    """``jsonb_agg``/``array_agg`` gigantes llegan como texto recortado; las normales, como estructura."""
    r = ejecutar_select(
        "SELECT jsonb_agg(g) AS j, array_agg(g) AS a, ARRAY[1, 2] AS corto, "
        "'[\"x\"]'::json AS js FROM generate_series(1, 200000) AS g"
    )
    ((j, a, corto, js),) = r.filas
    for celda in (j, a):
        assert isinstance(celda, str)
        assert len(celda) < MAX_CHARS_CELDA + 20 and "…[+" in celda
    assert (corto, js) == ([1, 2], ["x"])


def _memoria_mb(ejecutar: Callable[[str], ResultadoConsulta], sql: str) -> float:
    """Pico de memoria del proceso mientras se lee el resultado de ``sql``."""
    ejecutar("SELECT 1 AS a")  # el pool y los imports no cuentan
    tracemalloc.start()
    try:
        ejecutar(sql)
        return tracemalloc.get_traced_memory()[1] / 1e6
    finally:
        tracemalloc.stop()


def test_una_celda_enorme_no_se_carga_en_el_proceso_sea_del_tipo_que_sea(
    rol_mcp: str, db: ModuleType, subtests: pytest.Subtests
) -> None:
    upsert_licitaciones([Licitacion(id_externo="FILA-1", titulo="t", descripcion="x" * 2_000_000)])
    for sql in (
        "SELECT repeat('x', 2000000)::bpchar AS t",
        "SELECT repeat('x', 2000000)::refcursor AS t",
        "SELECT ROW(repeat('x', 2000000)) AS t",
        "SELECT ARRAY[ROW(repeat('x', 2000000))] AS t",
        "SELECT l AS t FROM licitaciones l",
        "SELECT ARRAY[l] AS t FROM licitaciones l",
        "SELECT repeat('3', 100000)::numeric AS t FROM generate_series(1, 20)",
    ):
        with subtests.test(sql=sql):
            assert _memoria_mb(ejecutar_select, sql) < 0.5
            celda = ejecutar_select(sql).filas[0][0]
            assert isinstance(celda, str)
            assert re.fullmatch(rf"(?s).{{{MAX_CHARS_CELDA}}}…\[\+\d+\]", celda)


def test_el_plan_se_lee_linea_a_linea_y_recortado(rol_mcp: str) -> None:
    rama = "SELECT 1 AS a WHERE repeat('x', 1000000) = current_user"
    sql = " UNION ALL ".join([rama] * 12)
    assert _memoria_mb(explicar_select, sql) < 6
    lineas = [str(fila[0]) for fila in explicar_select(sql).filas]
    assert sum("…[+" in linea for linea in lineas) == 12
    assert max(map(len, lineas)) < MAX_CHARS_CELDA + 20


def test_el_plan_tiene_tope_de_lineas(rol_mcp: str) -> None:
    r = explicar_select(" UNION ALL ".join(["SELECT random()"] * 600))
    assert (r.n_filas, r.truncado) == (500, True)


def test_los_valores_normales_llegan_tal_cual(rol_mcp: str, subtests: pytest.Subtests) -> None:
    """Recortar en el servidor no cambia la forma ni el tipo de lo que cabe."""
    mil_doscientas = "1" + "0" * 1200
    casos: list[tuple[str, object]] = [
        ("1::numeric", 1.0),
        ("1234567.89::numeric(12,2)", 1234567.89),
        ("sum(3.3)", 3.3),
        ("'NaN'::numeric", None),
        ("'Infinity'::numeric", None),
        ("NULL::numeric", None),
        # Miles de decimales siguen siendo un número; lo que no cabe en `float`, texto.
        ("('0.' || repeat('3', 3000))::numeric", 0.3333333333333333),
        ("(repeat('9', 300) || '.' || repeat('1', 900))::numeric", 1e300),
        ("10::numeric ^ 400", "1" + "0" * 400),
        (f"{mil_doscientas}::numeric", mil_doscientas[:1000] + "…[+201]"),
        ("ARRAY[1.5, 2]", [1.5, 2]),
        ("ARRAY[ROW(1, 'a')]", [{"f1": 1, "f2": "a"}]),
        ("""'{"a": 1.50, "b": [null]}'::jsonb""", {"a": 1.5, "b": [None]}),
        ("NULL::int[]", None),
        ("DATE '2026-01-02'", "2026-01-02"),
        ("TIMESTAMP '2026-01-02 03:04'", "2026-01-02T03:04:00"),
        ("INTERVAL '25 hours'", "P1DT1H"),
        ("'1.2.3.4'::inet", "1.2.3.4"),
        ("1::oid", 1),
        ("1.1::float8", 1.1),
        ("true", True),
        ("pg_sleep(0)", ""),
        ("'pg_class'::regclass", "pg_class"),
        ("NULL::text", None),
        ("NULL::licitaciones", None),
    ]
    for expresion, esperado in casos:
        with subtests.test(expresion=expresion[:60]):
            ((valor,),) = ejecutar_select(f"SELECT {expresion} AS v").filas
            assert (valor, type(valor)) == (esperado, type(esperado))


def test_tope_de_tiempo_es_de_la_consulta_entera(rol_mcp: str) -> None:
    """Con el cursor, ``statement_timeout`` vale por ``FETCH``: el plazo es del total.

    El rol de los tests tiene 1 s. Cada lote de 50 filas tarda 0,75 s (menos
    que el tope por sentencia) y las 501 filas, 7,5 s: debe cortarse cerca de 1 s.
    """
    inicio = time.perf_counter()
    err = _err("SELECT pg_sleep(0.015) AS s FROM generate_series(1, 501)")
    assert err.sqlstate == "57014"
    assert err.pista
    assert time.perf_counter() - inicio < 3
