"""Tests para el maestro de empresas (db/empresas.py + services/entity_resolution.py)."""

from __future__ import annotations

import pytest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_db):
    """Devuelve el módulo db tras inicializar la BD."""
    db_mod, _ = tmp_db
    return db_mod


def make_licitacion(id_externo="LIC-001", **kwargs):
    from db.upsert import Licitacion

    defaults = {
        "id_externo": id_externo,
        "titulo": "Implantación SAP",
        "fecha_publicacion": "2024-01-15",
    }
    defaults.update(kwargs)
    return Licitacion(**defaults)


def insert_adj(db, nombre, nif=None, lic_id="LIC-001", importe=100000.0):
    """Inserta una adjudicación directa (sin pasar por el parser)."""
    from db.upsert import Adjudicacion, replace_adjudicaciones_batch

    adj = Adjudicacion(licitacion_id=lic_id, nombre=nombre, nif=nif, importe_adjudicado=importe)
    total, _dropped, failed = replace_adjudicaciones_batch({lic_id: [adj]})
    assert failed == 0
    return total


def setup_lic(db, lic_id="LIC-001", **kwargs):
    from db.upsert import upsert_licitaciones

    upsert_licitaciones([make_licitacion(lic_id, **kwargs)])


# ---------------------------------------------------------------------------
# Migración v35 — schema
# ---------------------------------------------------------------------------


def test_v35_tables_exist(db):
    from db.database import connect

    sql = "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"

    with connect() as c:
        tables = {r[0] for r in c.execute(sql).fetchall()}
    assert {
        "empresas",
        "empresa_aliases",
        "grupos_empresariales",
        "ute_miembros",
        "empresa_review_queue",
    } <= tables


def test_v35_adjudicaciones_has_empresa_id(db):
    from db.database import connect, get_table_columns

    with connect() as c:
        cols = set(get_table_columns(c, "adjudicaciones"))
    assert "empresa_id" in cols


# ---------------------------------------------------------------------------
# Cadena de resolución
# ---------------------------------------------------------------------------


def test_new_company_created_and_linked(db):
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db)
    insert_adj(db, "ACME Consulting S.L.", nif="B12345674")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 1
    from db.database import connect

    with connect() as c:
        nif, nombre = c.execute(
            "SELECT e.nif_canonico, e.nombre_canonico FROM adjudicaciones a "
            "JOIN empresas e ON e.empresa_id = a.empresa_id"
        ).fetchone()
    assert nif == "B12345674"
    assert nombre == "ACME Consulting S.L."


def test_nif_match_links_to_existing(db):
    """Variantes del mismo NIF se agrupan en una sola empresa."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "ACME Consulting S.L.", nif="B12345674", lic_id="LIC-001")
    insert_adj(db, "ACME CONSULTING SLU", nif="b-12345674", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 1
    assert stats.linked_nif == 1
    from db.database import connect

    with connect() as c:
        n_empresas = c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0]
        n_distinct = c.execute("SELECT COUNT(DISTINCT empresa_id) FROM adjudicaciones").fetchone()[
            0
        ]
    assert n_empresas == 1
    assert n_distinct == 1


def test_alias_match_without_nif(db):
    """Mismo nombre normalizado sin NIF enlaza con la empresa existente."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Indra Sistemas S.A.", nif="A28599033", lic_id="LIC-001")
    insert_adj(db, "INDRA SISTEMAS, S.A.", nif=None, lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 1
    assert stats.linked_alias == 1


def test_alias_match_adds_missing_canonical_nif(db):
    """Un alias conocido completa el NIF canónico cuando llega posteriormente."""
    from db.database import connect
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Deloitte Consulting S.L.U.", lic_id="LIC-001")
    resolve_unlinked_adjudicaciones()
    insert_adj(db, "DELOITTE CONSULTING SLU", nif="B81690471", lic_id="LIC-002")

    stats = resolve_unlinked_adjudicaciones()

    assert stats.linked_alias == 1
    with connect() as c:
        assert c.execute("SELECT nif_canonico FROM empresas").fetchone()[0] == "B81690471"


def test_nif_match_links_when_name_normalizes_to_empty(db):
    """Un NIF exacto prevalece aunque el nombre recibido sea solo forma jurídica."""
    from db.database import connect
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Bluetab Solutions SLU", nif="B84521269", lic_id="LIC-001")
    resolve_unlinked_adjudicaciones()
    insert_adj(db, "S.L.U.", nif="B84521269", lic_id="LIC-002")

    stats = resolve_unlinked_adjudicaciones()

    assert stats.linked_nif == 1
    with connect() as c:
        assert c.execute("SELECT COUNT(DISTINCT empresa_id) FROM adjudicaciones").fetchone()[0] == 1


def test_nif_conflict_goes_to_review(db, sin_reglas):
    """Mismo nombre normalizado con NIF distinto no se enlaza: cola de revisión."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Accenture S.L.", nif="B11111119", lic_id="LIC-001")
    insert_adj(db, "ACCENTURE SA", nif="A22222228", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 1
    assert stats.queued_review == 1
    from db.database import connect

    with connect() as c:
        unlinked = c.execute(
            "SELECT COUNT(*) FROM adjudicaciones WHERE empresa_id IS NULL"
        ).fetchone()[0]
    assert unlinked == 1


def test_fuzzy_near_match_goes_to_review(db, sin_reglas):
    """Nombre casi idéntico (typo) va a revisión, nunca enlace automático."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Telefonica Soluciones de Informatica SA", lic_id="LIC-001")
    insert_adj(db, "Telefonica Soluciones de Informatic SA", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 1
    assert stats.queued_review == 1


def test_distinct_companies_not_merged(db):
    """Nombres claramente distintos crean empresas separadas."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Everis Spain S.L.", lic_id="LIC-001")
    insert_adj(db, "Capgemini España S.L.", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.created == 2
    assert stats.queued_review == 0


def test_ute_creates_members(db):
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db)
    insert_adj(db, "UTE INDRA SISTEMAS - MINSAIT")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.utes == 1
    from db.database import connect

    with connect() as c:
        es_ute = c.execute(
            "SELECT e.es_ute FROM adjudicaciones a JOIN empresas e ON e.empresa_id = a.empresa_id"
        ).fetchone()[0]
        n_members = c.execute("SELECT COUNT(*) FROM ute_miembros").fetchone()[0]
    assert es_ute == 1
    assert n_members == 2


def test_resolution_idempotent(db):
    """Segunda pasada no crea duplicados ni reprocesa filas enlazadas."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db)
    insert_adj(db, "ACME Consulting S.L.", nif="B12345674")
    resolve_unlinked_adjudicaciones()
    stats2 = resolve_unlinked_adjudicaciones()

    assert stats2.fetched == 0
    from db.database import connect

    with connect() as c:
        assert c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 1


# ---------------------------------------------------------------------------
# Cola de revisión — apply_review
# ---------------------------------------------------------------------------


def _make_review(db):
    """Genera una entrada de revisión real vía conflicto de NIF."""
    from db.database import connect
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Accenture S.L.", nif="B11111119", lic_id="LIC-001")
    insert_adj(db, "ACCENTURE SA", nif="A22222228", lic_id="LIC-002")
    resolve_unlinked_adjudicaciones()
    with connect() as c:
        review_id, candidato = c.execute(
            "SELECT id, candidato_empresa_id FROM empresa_review_queue WHERE status='pending'"
        ).fetchone()
    return int(review_id), int(candidato)


def test_apply_review_accept_links_to_candidate(db, sin_reglas):
    from db.database import connect
    from db.empresas import apply_review

    review_id, candidato = _make_review(db)
    empresa_id = apply_review(review_id, accept=True, resolved_by="test")

    assert empresa_id == candidato
    with connect() as c:
        unlinked = c.execute(
            "SELECT COUNT(*) FROM adjudicaciones WHERE empresa_id IS NULL"
        ).fetchone()[0]
        status_ = c.execute(
            "SELECT status FROM empresa_review_queue WHERE id = %s", (review_id,)
        ).fetchone()[0]
    assert unlinked == 0
    assert status_ == "accepted"


def test_apply_review_reject_creates_new_company(db, sin_reglas):
    from db.database import connect
    from db.empresas import apply_review

    review_id, candidato = _make_review(db)
    empresa_id = apply_review(review_id, accept=False, resolved_by="test")

    assert empresa_id != candidato
    with connect() as c:
        n_empresas = c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0]
        unlinked = c.execute(
            "SELECT COUNT(*) FROM adjudicaciones WHERE empresa_id IS NULL"
        ).fetchone()[0]
    assert n_empresas == 2
    assert unlinked == 0


def test_apply_review_missing_returns_none(db):
    from db.empresas import apply_review

    assert apply_review(99999, accept=True) is None


# ---------------------------------------------------------------------------
# Backfill completo + stats
# ---------------------------------------------------------------------------


def test_resolve_all_unlinked_drains_everything(db):
    from db.empresas import resolution_stats
    from services.entity_resolution import resolve_all_unlinked

    # Nombres claramente distintos: variar solo un dígito los haría caer
    # (correctamente) en la cola de revisión fuzzy.
    nombres = [
        "Aguas del Norte S.A.",
        "Construcciones Velez S.L.",
        "Informatica El Corte Ingles",
        "Viewnext S.A.",
        "Babel Sistemas de Informacion",
        "Seidor Consulting",
        "Sopra Steria España",
    ]
    for i, nombre in enumerate(nombres, start=1):
        setup_lic(db, f"LIC-{i:03d}")
        insert_adj(db, nombre, nif=f"B0000000{i}", lic_id=f"LIC-{i:03d}")

    total = resolve_all_unlinked(batch_size=3)
    assert total.created == 7

    stats = resolution_stats()
    assert stats["adjudicaciones_enlazadas"] == 7
    assert stats["pct_filas"] == 100.0
    assert stats["empresas"] == 7


def test_resolution_stats_empty_db(db):
    from db.empresas import resolution_stats

    stats = resolution_stats()
    assert stats["adjudicaciones_total"] == 0
    assert stats["pct_filas"] == 0.0


# ---------------------------------------------------------------------------
# Ámbito por fuente + cursor persistido
#
# El hook post-ingesta de cada conector barría la tabla entera desde el id 0:
# ingerir 112 avisos de TED arrancaba un recorrido del millón de filas
# pendientes de PSCP y agotaba el timeout del step. Estos tests fijan las dos
# mitades del arreglo — acotar por fuente y no reempezar desde cero.
# ---------------------------------------------------------------------------


def _setup_dos_fuentes(db):
    """Una adjudicación de 'placsp' y otra de 'ted', cada una en su licitación."""
    setup_lic(db, "LIC-PLACSP", fuente="placsp")
    setup_lic(db, "LIC-TED", fuente="ted")
    insert_adj(db, "Alfa Sistemas S.A.", nif="B11111119", lic_id="LIC-PLACSP")
    insert_adj(db, "Beta Consulting S.L.", nif="B22222228", lic_id="LIC-TED")


def _unlinked_nombres(db):
    from db.database import connect

    with connect() as c:
        return {
            r[0]
            for r in c.execute(
                "SELECT nombre FROM adjudicaciones WHERE empresa_id IS NULL"
            ).fetchall()
        }


def test_fetch_unlinked_filters_by_fuente(db):
    from db.database import connect
    from db.empresas import fetch_unlinked

    _setup_dos_fuentes(db)
    with connect() as c:
        solo_ted = fetch_unlinked(c, 10, fuente="ted")
        todas = fetch_unlinked(c, 10)

    assert [r["nombre"] for r in solo_ted] == ["Beta Consulting S.L."]
    assert len(todas) == 2


def test_fetch_unlinked_unknown_fuente_returns_nothing(db):
    from db.database import connect
    from db.empresas import fetch_unlinked

    _setup_dos_fuentes(db)
    with connect() as c:
        assert fetch_unlinked(c, 10, fuente="no_existe") == []


def test_resolve_scoped_leaves_other_sources_untouched(db):
    """El hook de una fuente no debe tocar el backlog de las demás."""
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    total = resolve_all_unlinked(scope_fuente="ted")

    assert total.created == 1
    assert _unlinked_nombres(db) == {"Alfa Sistemas S.A."}


def test_resolve_unscoped_still_drains_everything(db):
    """Sin `scope_fuente` sigue siendo un barrido global (lo que usa el backfill)."""
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    total = resolve_all_unlinked()

    assert total.created == 2
    assert _unlinked_nombres(db) == set()


def test_resume_persists_cursor_per_scope(db):
    from db.database import get_cursor
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    resolve_all_unlinked(scope_fuente="ted", resume=True)

    cursor = get_cursor("entity_resolution_ted")
    assert cursor is not None
    assert int(cursor["last_entry_id"]) > 0
    # El ámbito global es un cursor distinto y no se tocó.
    assert get_cursor("entity_resolution_all") is None


def test_without_resume_no_cursor_is_written(db):
    """El backfill histórico y los tests siguen arrancando en 0 por defecto."""
    from db.database import get_cursor
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    resolve_all_unlinked()

    assert get_cursor("entity_resolution_all") is None


def test_resume_skips_rows_below_the_cursor(db):
    from db.database import connect, set_cursor
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    with connect() as c:
        max_id = c.execute("SELECT MAX(id) FROM adjudicaciones").fetchone()[0]
    set_cursor("entity_resolution_all", last_entry_id=str(max_id))

    total = resolve_all_unlinked(resume=True)

    assert total.fetched == 0
    assert len(_unlinked_nombres(db)) == 2


def test_reset_resolution_cursor_recovers_the_tail(db):
    from db.database import connect, set_cursor
    from services.entity_resolution import reset_resolution_cursor, resolve_all_unlinked

    _setup_dos_fuentes(db)
    with connect() as c:
        max_id = c.execute("SELECT MAX(id) FROM adjudicaciones").fetchone()[0]
    set_cursor("entity_resolution_all", last_entry_id=str(max_id))

    reset_resolution_cursor()
    total = resolve_all_unlinked(resume=True)

    assert total.created == 2
    assert _unlinked_nombres(db) == set()


def test_corrupt_cursor_falls_back_to_zero(db):
    """Un cursor ilegible reinicia el recorrido; nunca deja de resolver."""
    from db.database import set_cursor
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    set_cursor("entity_resolution_all", last_entry_id="no-es-un-id")

    total = resolve_all_unlinked(resume=True)

    assert total.created == 2


def test_time_budget_stops_after_the_current_batch(db):
    """Presupuesto agotado corta entre lotes, pero siempre hace al menos uno."""
    from db.database import get_cursor
    from services.entity_resolution import resolve_all_unlinked

    _setup_dos_fuentes(db)
    total = resolve_all_unlinked(batch_size=1, resume=True, time_budget_s=0)

    assert total.fetched == 1
    assert len(_unlinked_nombres(db)) == 1
    # El progreso del lote que sí corrió queda guardado para la próxima.
    assert int(get_cursor("entity_resolution_all")["last_entry_id"]) > 0


def test_nif_con_control_incorrecto_no_casa_por_nif(db):
    """Un CIF con la letra de control mal se resuelve por nombre, no por NIF.

    Casar por un NIF erróneo uniría dos erratas distintas o crearía una
    empresa que no existe. La adjudicación entra igual (por alias) y el
    contador ``nif_invalido`` deja constancia para corregir el origen.
    """
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "ACME Consulting S.L.", nif="B12345674", lic_id="LIC-001")
    insert_adj(db, "Otra Empresa S.A.", nif="B12345678", lic_id="LIC-002")  # control mal
    stats = resolve_unlinked_adjudicaciones()

    assert stats.nif_invalido == 1
    assert stats.created == 2
    from db.database import connect

    with connect() as c:
        nifs = {
            r[0]
            for r in c.execute("SELECT nif_canonico FROM empresas ORDER BY empresa_id").fetchall()
        }
    # La errata no se convierte en NIF canónico de nadie.
    assert "B12345678" not in nifs


def test_identificador_extranjero_sigue_casando_por_nif(db):
    """Un IVA intracomunitario no es NIF español, pero sí clave opaca estable."""
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "Nordic Systems AB", nif="SE556677889901", lic_id="LIC-001")
    insert_adj(db, "NORDIC SYSTEMS AKTIEBOLAG", nif="SE556677889901", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.nif_invalido == 0
    assert stats.created == 1
    assert stats.linked_nif == 1


def test_nif_de_relleno_no_junta_licitadores_distintos(db):
    """El NIF ``0`` reunía 106 adjudicaciones con 36 nombres en una empresa (2026-12-01)."""
    from db.database import connect
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    setup_lic(db, "LIC-001")
    setup_lic(db, "LIC-002")
    insert_adj(db, "ACME Consulting S.L.", nif="0", lic_id="LIC-001")
    insert_adj(db, "Otra Empresa S.A.", nif="0", lic_id="LIC-002")
    stats = resolve_unlinked_adjudicaciones()

    assert stats.nif_relleno == 2
    assert stats.created == 2
    assert stats.linked_nif == 0
    with connect() as c:
        nifs = {r[0] for r in c.execute("SELECT nif_canonico FROM empresas").fetchall()}
    assert "0" not in nifs


# ---------------------------------------------------------------------------
# Viajes a la BD por lote
# ---------------------------------------------------------------------------
#
# Medido el 2026-10-03 sobre el lote real de PSCP (5.000 adjudicaciones, 4.904
# por NIF exacto): 10.126 escrituras, una por viaje. La CPU de todo el lote eran
# 2 s; desde un runner de GitHub en EE. UU. (95-150 ms por viaje a la BD de
# París) el lote tardaba 16 minutos o más, no cabía en los 10 del step de PSCP y
# dejaba sin enlazar el 91 % de sus adjudicaciones.


class _ConexionQueAnota:
    """Conexión de mentira que anota cada viaje a la BD: una llamada, un viaje."""

    def __init__(self) -> None:
        self.viajes: list[tuple[str, list[tuple]]] = []

    def execute(self, sql, params=()):
        self.viajes.append((" ".join(sql.split()), [tuple(params)]))
        return self

    def executemany(self, sql, seq):
        self.viajes.append((" ".join(sql.split()), [tuple(p) for p in seq]))

    def fetchone(self):
        return None

    def fetchall(self):
        return []


def test_un_lote_escribe_alias_y_enlaces_en_dos_viajes_y_no_en_dos_por_fila(monkeypatch):
    from contextlib import contextmanager

    import services.entity_resolution as er
    from db.empresas import EmpresaCaches

    conexion = _ConexionQueAnota()

    @contextmanager
    def conectar():
        yield conexion

    # La transacción del lote la abre `db.empresas.en_transaccion` (TID251).
    monkeypatch.setattr("db.empresas.connect", conectar)
    monkeypatch.setattr(
        er,
        "load_caches",
        lambda conn: EmpresaCaches(
            nif={"B12345674": 7, "A28599033": 9},
            alias={},
            alias_by_length={},
            nif_canonico={7: "B12345674", 9: "A28599033"},
        ),
    )
    monkeypatch.setattr(er, "pending_review_keys", lambda conn: set())
    monkeypatch.setattr(
        er,
        "fetch_unlinked",
        lambda conn, limit, after_id, fuente=None: [
            {"id": 101, "nombre": "ACME Consulting S.L.", "nif": "B12345674", "es_pyme": None},
            {"id": 102, "nombre": "Indra Sistemas S.A.", "nif": "A28599033", "es_pyme": None},
            {"id": 103, "nombre": "ACME CONSULTING SLU", "nif": "b-12345674", "es_pyme": None},
            {"id": 104, "nombre": "ACME Consulting S.L.", "nif": "B12345674", "es_pyme": None},
        ],
    )

    stats = er.resolve_unlinked_adjudicaciones(fuente="pscp", scope_fuente="pscp")

    assert stats.linked_nif == 4
    assert stats.last_id == 104
    # Dos viajes para todo el lote, tenga cuatro filas o cinco mil.
    assert len(conexion.viajes) == 2
    enlaces = next(p for sql, p in conexion.viajes if sql.startswith("UPDATE adjudicaciones"))
    # Cada enlace lleva la hora del enlace como `primera_extraccion` (v185), la misma en el lote.
    assert [(e, a) for e, _hora, a in enlaces] == [(7, 101), (9, 102), (7, 103), (7, 104)]
    assert len({hora for _e, hora, _a in enlaces}) == 1
    alias = next(p for sql, p in conexion.viajes if sql.startswith("INSERT INTO empresa_aliases"))
    # La misma variante vista tres veces en el lote se escribe una.
    assert [fila[:4] for fila in alias] == [
        (7, "ACME CONSULTING", "B12345674", "pscp"),
        (9, "INDRA SISTEMAS", "A28599033", "pscp"),
    ]


def test_integration_los_viajes_de_un_lote_no_crecen_con_sus_filas(db, monkeypatch):
    """Con Postgres de verdad: 30 adjudicaciones de una empresa conocida, menos viajes que filas."""
    from contextlib import contextmanager

    import services.entity_resolution as er
    from db.database import connect

    setup_lic(db, "LIC-000")
    insert_adj(db, "ACME Consulting S.L.", nif="B12345674", lic_id="LIC-000")
    assert er.resolve_unlinked_adjudicaciones().created == 1
    for i in range(1, 31):
        setup_lic(db, f"LIC-{i:03d}")
        insert_adj(db, "ACME CONSULTING SLU", nif="B12345674", lic_id=f"LIC-{i:03d}")

    import db.empresas as empresas_db

    viajes: list[str] = []
    conectar_de_verdad = empresas_db.connect

    class _Contando:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, params=()):
            viajes.append(sql)
            return self._conn.execute(sql, params)

        def executemany(self, sql, seq):
            viajes.append(sql)
            return self._conn.executemany(sql, seq)

    @contextmanager
    def contando():
        with conectar_de_verdad() as conn:
            yield _Contando(conn)

    # La transacción del lote la abre `db.empresas.en_transaccion` (TID251).
    monkeypatch.setattr(empresas_db, "connect", contando)

    stats = er.resolve_unlinked_adjudicaciones()

    assert stats.linked_nif == 30
    assert len(viajes) < 30
    with connect() as c:
        empresas, sin_enlazar = c.execute(
            "SELECT count(DISTINCT empresa_id), count(*) FILTER (WHERE empresa_id IS NULL) "
            "FROM adjudicaciones"
        ).fetchone()
        alias = [
            r[0] for r in c.execute("SELECT alias_normalizado FROM empresa_aliases").fetchall()
        ]
    assert (empresas, sin_enlazar) == (1, 0)
    assert alias == ["ACME CONSULTING"]


@pytest.fixture()
def sin_reglas(monkeypatch):
    """La duda espera a una persona: con las reglas encendidas no llega a la cola
    (tests/test_empresas_dudosas_integration.py)."""
    from config import settings

    monkeypatch.setattr(settings, "EMPRESAS_DUDOSAS_AUTO", False)
