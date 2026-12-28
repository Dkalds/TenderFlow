"""El maestro de empresas contra Postgres (db/empresas.py + services/entity_resolution.py)."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

import db.connection as conexion_db
from db.database import connect, get_cursor, set_cursor
from db.empresas import apply_review, create_empresa, fetch_unlinked, resolution_stats
from services.entity_resolution import (
    reset_resolution_cursor,
    resolve_all_unlinked,
    resolve_unlinked_adjudicaciones,
)
from tests.empresas_comun import OTRA_SL, SL, adjudicar, filas

pytestmark = pytest.mark.usefixtures("tmp_db")

ACME = "ACME Consulting S.L."
CURSOR_GLOBAL = "entity_resolution_all"


@pytest.fixture()
def sin_reglas(monkeypatch):
    """La duda espera a una persona: con las reglas encendidas no llega a la cola
    (tests/test_empresas_dudosas_integration.py)."""
    from config import settings

    monkeypatch.setattr(settings, "EMPRESAS_DUDOSAS_AUTO", False)


def sin_enlazar() -> set[str]:
    return {n for (n,) in filas("SELECT nombre FROM adjudicaciones WHERE empresa_id IS NULL")}


def test_una_empresa_nueva_se_crea_se_enlaza_y_no_se_reprocesa():
    adjudicar("L1", (ACME, SL))
    assert resolve_unlinked_adjudicaciones().created == 1
    assert filas(
        "SELECT e.nif_canonico, e.nombre_canonico FROM adjudicaciones a "
        "JOIN empresas e ON e.empresa_id = a.empresa_id"
    ) == [(SL, ACME)]

    assert resolve_unlinked_adjudicaciones().fetched == 0
    assert filas("SELECT COUNT(*) FROM empresas") == [(1,)]


@pytest.mark.parametrize(
    ("una", "otra", "por_nif"),
    [
        pytest.param((ACME, SL), ("ACME CONSULTING SLU", "b-12345674"), 1, id="mismo-nif"),
        # Un IVA intracomunitario no es un NIF español, pero sí una clave estable.
        pytest.param(
            ("Nordic Systems AB", "SE556677889901"),
            ("NORDIC SYSTEMS AKTIEBOLAG", "SE556677889901"),
            1,
            id="nif-extranjero",
        ),
        pytest.param(
            ("Indra Sistemas S.A.", "A28599033"),
            ("INDRA SISTEMAS, S.A.", None),
            0,
            id="mismo-nombre-sin-nif",
        ),
    ],
)
def test_dos_variantes_del_mismo_lote_son_una_empresa(una, otra, por_nif):
    adjudicar("L1", una)
    adjudicar("L2", otra)
    stats = resolve_unlinked_adjudicaciones()

    assert (stats.created, stats.linked_nif, stats.linked_alias) == (1, por_nif, 1 - por_nif)
    assert stats.nif_invalido == 0
    assert filas("SELECT COUNT(*) FROM empresas") == [(1,)]
    assert filas("SELECT COUNT(DISTINCT empresa_id) FROM adjudicaciones") == [(1,)]


@pytest.mark.parametrize(
    ("una", "otra", "por_nif"),
    [
        pytest.param(
            ("Deloitte Consulting S.L.U.", None),
            ("DELOITTE CONSULTING SLU", "B81690471"),
            0,
            id="el-alias-completa-el-nif-que-faltaba",
        ),
        pytest.param(
            ("Bluetab Solutions SLU", "B84521269"),
            ("S.L.U.", "B84521269"),
            1,
            id="el-nif-basta-si-el-nombre-es-solo-forma-juridica",
        ),
    ],
)
def test_un_lote_posterior_enlaza_con_la_empresa_que_ya_existe(una, otra, por_nif):
    adjudicar("L1", una)
    resolve_unlinked_adjudicaciones()
    adjudicar("L2", otra)
    stats = resolve_unlinked_adjudicaciones()

    assert (stats.linked_nif, stats.linked_alias) == (por_nif, 1 - por_nif)
    assert filas("SELECT COUNT(DISTINCT empresa_id) FROM adjudicaciones") == [(1,)]
    assert filas("SELECT nif_canonico FROM empresas") == [(otra[1],)]


@pytest.mark.parametrize(
    ("una", "otra"),
    [
        pytest.param(
            ("Accenture S.L.", OTRA_SL), ("ACCENTURE SA", "A22222228"), id="nif-en-conflicto"
        ),
        pytest.param(
            ("Telefonica Soluciones de Informatica SA", None),
            ("Telefonica Soluciones de Informatic SA", None),
            id="nombre-casi-igual",
        ),
    ],
)
def test_la_duda_va_a_revision_y_no_se_enlaza(sin_reglas, una, otra):
    adjudicar("L1", una)
    adjudicar("L2", otra)
    stats = resolve_unlinked_adjudicaciones()

    assert (stats.created, stats.queued_review) == (1, 1)
    assert sin_enlazar() == {otra[0]}


@pytest.mark.parametrize(("accept", "empresas"), [(True, 1), (False, 2)])
def test_apply_review_enlaza_con_la_candidata_o_crea_otra(sin_reglas, accept, empresas):
    adjudicar("L1", ("Accenture S.L.", OTRA_SL))
    adjudicar("L2", ("ACCENTURE SA", "A22222228"))
    resolve_unlinked_adjudicaciones()
    [(revision, candidata)] = filas(
        "SELECT id, candidato_empresa_id FROM empresa_review_queue WHERE status = 'pending'"
    )
    empresa_id = apply_review(revision, accept=accept, resolved_by="test")

    assert empresa_id is not None
    assert (empresa_id == candidata) is accept
    assert filas("SELECT COUNT(*) FROM empresas") == [(empresas,)]
    assert sin_enlazar() == set()
    estado = "accepted" if accept else "rejected"
    assert filas("SELECT status FROM empresa_review_queue") == [(estado,)]


def test_apply_review_missing_returns_none():
    assert apply_review(99999, accept=True) is None


def test_ute_creates_members():
    adjudicar("L1", ("UTE INDRA SISTEMAS - MINSAIT", None))
    assert resolve_unlinked_adjudicaciones().utes == 1
    assert filas(
        "SELECT e.es_ute FROM adjudicaciones a JOIN empresas e ON e.empresa_id = a.empresa_id"
    ) == [(1,)]
    assert filas("SELECT COUNT(*) FROM ute_miembros") == [(2,)]


@pytest.mark.parametrize(
    ("nif", "contador"),
    [
        pytest.param("B12345678", "nif_invalido", id="letra-de-control-mal"),
        pytest.param("0", "nif_relleno", id="relleno"),
        pytest.param("*****0413**", "nif_relleno", id="enmascarado"),
    ],
)
def test_un_nif_que_no_es_clave_no_junta_licitadores_distintos(nif, contador):
    """Se resuelven por nombre, aunque el maestro ya tenga una ficha con ese «NIF»."""
    with connect() as c:
        previa = create_empresa(c, nombre_canonico="Ficha antigua")
        c.execute("UPDATE empresas SET nif_canonico = %s WHERE empresa_id = %s", (nif, previa))
    adjudicar("L1", (ACME, nif))
    adjudicar("L2", ("Otra Empresa S.A.", nif))
    stats = resolve_unlinked_adjudicaciones()

    assert stats.as_dict()[contador] == 2
    assert (stats.created, stats.linked_nif) == (2, 0)
    assert filas(
        "SELECT nombre_canonico, nif_canonico FROM empresas WHERE empresa_id <> %s "
        "ORDER BY empresa_id",
        previa,
    ) == [(ACME, None), ("Otra Empresa S.A.", None)]


def test_resolve_all_unlinked_drains_everything():
    vacia = resolution_stats()
    assert (vacia["adjudicaciones_total"], vacia["pct_filas"]) == (0, 0.0)
    # Nombres claramente distintos: variar solo un dígito los llevaría a la revisión fuzzy.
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
        adjudicar(f"L{i}", (nombre, f"B0000000{i}"))

    assert resolve_all_unlinked(batch_size=3).created == 7
    stats = resolution_stats()
    assert (stats["adjudicaciones_enlazadas"], stats["pct_filas"]) == (7, 100.0)
    assert stats["empresas"] == 7
    # Sin `resume`, el backfill histórico no deja cursor.
    assert get_cursor(CURSOR_GLOBAL) is None


# El hook post-ingesta de una fuente acota por ella y sigue desde su cursor: barrer
# la tabla entera desde el id 0 agotaba el timeout del step.


@pytest.fixture()
def dos_fuentes(tmp_db) -> None:
    adjudicar("L-PLACSP", ("Alfa Sistemas S.A.", OTRA_SL), fuente="placsp")
    adjudicar("L-TED", ("Beta Consulting S.L.", "B22222228"), fuente="ted")


@pytest.mark.parametrize(
    ("fuente", "nombres"),
    [
        ("ted", ["Beta Consulting S.L."]),
        (None, ["Alfa Sistemas S.A.", "Beta Consulting S.L."]),
        ("no_existe", []),
    ],
)
def test_fetch_unlinked_filters_by_fuente(dos_fuentes, fuente, nombres):
    with connect() as c:
        assert sorted(r["nombre"] for r in fetch_unlinked(c, 10, fuente=fuente)) == nombres


def test_resolver_una_fuente_no_toca_las_demas_ni_su_cursor(dos_fuentes):
    assert resolve_all_unlinked(scope_fuente="ted", resume=True).created == 1
    assert sin_enlazar() == {"Alfa Sistemas S.A."}

    cursor = get_cursor("entity_resolution_ted")
    assert cursor is not None
    assert int(cursor["last_entry_id"]) > 0
    assert get_cursor(CURSOR_GLOBAL) is None


def test_resume_salta_lo_ya_visto_y_reiniciar_el_cursor_lo_recupera(dos_fuentes):
    [(ultimo,)] = filas("SELECT MAX(id) FROM adjudicaciones")
    set_cursor(CURSOR_GLOBAL, last_entry_id=str(ultimo))
    assert resolve_all_unlinked(resume=True).fetched == 0
    assert len(sin_enlazar()) == 2

    reset_resolution_cursor()
    assert resolve_all_unlinked(resume=True).created == 2
    assert sin_enlazar() == set()


def test_corrupt_cursor_falls_back_to_zero(dos_fuentes):
    """Un cursor ilegible reinicia el recorrido; nunca deja de resolver."""
    set_cursor(CURSOR_GLOBAL, last_entry_id="no-es-un-id")
    assert resolve_all_unlinked(resume=True).created == 2


def test_time_budget_stops_after_the_current_batch(dos_fuentes):
    """Presupuesto agotado corta entre lotes, pero siempre hace al menos uno."""
    assert resolve_all_unlinked(batch_size=1, resume=True, time_budget_s=0).fetched == 1
    assert len(sin_enlazar()) == 1
    # El progreso del lote que sí corrió queda guardado para la próxima.
    assert int(get_cursor(CURSOR_GLOBAL)["last_entry_id"]) > 0


def test_los_viajes_de_un_lote_no_crecen_con_sus_filas(monkeypatch):
    """30 adjudicaciones de una empresa conocida, menos viajes que filas."""
    adjudicar("L0", (ACME, SL))
    assert resolve_unlinked_adjudicaciones().created == 1
    for i in range(1, 31):
        adjudicar(f"L{i}", ("ACME CONSULTING SLU", SL))

    viajes: list[str] = []
    conectar_de_verdad = conexion_db.connect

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

    # La transacción del lote la abre `db.connection.en_transaccion` (TID251).
    monkeypatch.setattr(conexion_db, "connect", contando)

    assert resolve_unlinked_adjudicaciones().linked_nif == 30
    assert 0 < len(viajes) < 30
    assert sin_enlazar() == set()
    assert filas("SELECT count(DISTINCT empresa_id) FROM adjudicaciones") == [(1,)]
    assert filas("SELECT alias_normalizado FROM empresa_aliases") == [("ACME CONSULTING",)]
