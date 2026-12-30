"""Diario de reparaciones: qué anota, qué conserva y qué deshace (``v234``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db import diario_reparaciones
from db.connection import _PgConnAdapter
from db.database import connect
from db.diario_reparaciones import Deshecho, activar, cambios, deshacer
from db.empresas import add_alias, create_empresa, enqueue_review
from db.retention import purgar_por_fecha
from db.upsert import Licitacion, upsert_licitaciones

pytestmark = pytest.mark.usefixtures("tmp_db")

CORRIDA = "prueba:v1"


def filas(sql: str, *parametros: object) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, parametros).fetchall()]


def renombrar(conn: _PgConnAdapter, empresa_id: int, nombre: str) -> None:
    conn.execute(
        "UPDATE empresas SET nombre_canonico = %s WHERE empresa_id = %s", (nombre, empresa_id)
    )


# ── Anotar ───────────────────────────────────────────────────────────────────


def test_sin_activar_no_anota_nada() -> None:
    with connect() as c:
        empresa_id = create_empresa(c, nombre_canonico="Acme")
        renombrar(c, empresa_id, "Acme SL")
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (empresa_id,))
    assert filas("SELECT count(*) FROM diario_reparaciones") == [(0,)]


def test_activado_anota_alta_cambio_y_borrado() -> None:
    with connect() as c:
        activar(c, CORRIDA)
        empresa_id = create_empresa(c, nombre_canonico="Acme")
        renombrar(c, empresa_id, "Acme SL")
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (empresa_id,))
        alta, cambio, borrado = cambios(c)

    assert [(x.tabla, x.op) for x in (alta, cambio, borrado)] == [
        ("empresas", "I"),
        ("empresas", "U"),
        ("empresas", "D"),
    ]
    assert alta.antes is None and borrado.despues is None
    assert cambio.columnas() == {"nombre_canonico"}
    assert borrado.antes is not None and borrado.antes["nombre_canonico"] == "Acme SL"
    assert filas("SELECT DISTINCT corrida, clave FROM diario_reparaciones") == [
        (CORRIDA, {"empresa_id": empresa_id})
    ]


def test_solo_ve_los_cambios_de_su_transaccion() -> None:
    for _ in range(2):
        with connect() as c:
            activar(c, CORRIDA)
            create_empresa(c, nombre_canonico="Acme")
            assert len(cambios(c)) == 1


def test_no_se_queda_activado_en_la_conexion_del_pool() -> None:
    with connect() as c:
        activar(c, CORRIDA)
        create_empresa(c, nombre_canonico="Acme")
    for _ in range(3):
        with connect() as c:
            create_empresa(c, nombre_canonico="Otra")
    assert filas("SELECT count(*) FROM diario_reparaciones") == [(1,)]


# ── Purga ────────────────────────────────────────────────────────────────────


def test_la_purga_conserva_lo_borrado_sin_datos_personales() -> None:
    viejo = datetime.now(UTC) - timedelta(days=31)
    with connect() as c:
        for tabla, op, deshecho in (
            ("licitaciones_history", "D", None),
            ("licitaciones_history", "D", viejo),
            ("empresa_aliases", "D", None),
            ("empresas", "U", None),
            ("empresas", "I", None),
        ):
            c.execute(
                "INSERT INTO diario_reparaciones "
                "(corrida, tabla, clave, op, registrado_at, deshecho_at) "
                "VALUES (%s, %s, '{}', %s, %s, %s)",
                (CORRIDA, tabla, op, viejo, deshecho),
            )
    resultado = purgar_por_fecha(
        [("diario_reparaciones", "registrado_at", 30)], dlq_days=0, apply=True
    )
    assert resultado["diario_reparaciones"] == 4
    assert filas("SELECT tabla, op, deshecho_at FROM diario_reparaciones") == [
        ("licitaciones_history", "D", None)
    ]


# ── Deshacer ─────────────────────────────────────────────────────────────────

TABLAS = {
    "empresas": "empresa_id",
    "adjudicaciones": "id",
    "empresa_aliases": "id",
    "ute_miembros": "ute_empresa_id, miembro_empresa_id",
    "empresa_review_queue": "id",
    "predicciones_retencion": "licitacion_id, empresa_id",
    "predicciones_retencion_historico": "licitacion_id, empresa_id, model_version",
}


def foto() -> dict[str, list[tuple[Any, ...]]]:
    return {t: filas(f"SELECT * FROM {t} ORDER BY {k}") for t, k in TABLAS.items()}  # noqa: S608 -- constantes


def adjudicada(lic: str, empresa_id: int) -> None:
    """Una adjudicación de la empresa, con su predicción y el histórico de esta."""
    upsert_licitaciones([Licitacion(id_externo=lic, titulo="Soporte")])
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, importe_adjudicado, fecha_extraccion, empresa_id) "
            "VALUES (%s, 'Acme', 1234.56, '2026-01-15', %s)",
            (lic, empresa_id),
        )
        c.execute(
            "INSERT INTO predicciones_retencion "
            "(licitacion_id, empresa_id, prob_retencion, riesgo_cambio, computed_at) "
            "VALUES (%s, %s, 0.123456789, 0.5, '2026-01-15')",
            (lic, empresa_id),
        )
        c.execute(
            "INSERT INTO predicciones_retencion_historico "
            "(licitacion_id, empresa_id, model_version, prob_retencion, computed_at) "
            "VALUES (%s, %s, 0, 0.1, '2026-01-15')",
            (lic, empresa_id),
        )


def test_deshacer_deja_las_tablas_como_estaban() -> None:
    with connect() as c:
        a = create_empresa(c, nombre_canonico="Acme", nif_canonico="B12345674")
        ute = create_empresa(c, nombre_canonico="UTE Acme", es_ute=True)
        add_alias(c, a, "ACME", fuente="nif")
        c.execute("INSERT INTO ute_miembros VALUES (%s, %s)", (ute, a))
        enqueue_review(
            c,
            nombre_original="Acmé",
            alias_normalizado="ACMÉ",
            nif=None,
            candidato_empresa_id=a,
            score=0.9,
        )
    adjudicada("LIC-1", a)
    antes = foto()

    with connect() as c:
        activar(c, CORRIDA)
        nueva = create_empresa(c, nombre_canonico="Acme Dos")
        add_alias(c, nueva, "DOS", fuente="nif")
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (nueva,))
        c.execute("UPDATE predicciones_retencion_historico SET empresa_id = %s", (nueva,))
        c.execute("DELETE FROM predicciones_retencion")
    with connect() as c:
        activar(c, CORRIDA)
        renombrar(c, nueva, "Acme Tres")
        # Se lleva por delante alias, miembro de la UTE y revisión en cola.
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (a,))
    assert foto() != antes

    assert deshacer(CORRIDA).conservadas == 0
    assert foto() == antes


def test_deshacer_solo_toca_la_corrida_pedida() -> None:
    with connect() as c:
        activar(c, "otra:v1")
        create_empresa(c, nombre_canonico="Acme")
    assert deshacer(CORRIDA) == Deshecho(0, 0)
    assert filas("SELECT nombre_canonico FROM empresas") == [("Acme",)]


def test_deshacer_respeta_lo_que_alguien_cambio_despues() -> None:
    with connect() as c:
        a, b = (create_empresa(c, nombre_canonico=n) for n in ("A", "B"))
    with connect() as c:
        activar(c, CORRIDA)
        c.execute("UPDATE empresas SET nif_canonico = 'X' || empresa_id, nombre_canonico = 'mal'")
    with connect() as c:
        renombrar(c, a, "Corregida a mano")

    assert deshacer(CORRIDA) == Deshecho(revertidas=1, conservadas=1)
    assert filas("SELECT nombre_canonico, nif_canonico FROM empresas ORDER BY empresa_id") == [
        ("Corregida a mano", f"X{a}"),
        ("B", None),
    ]
    assert b


def test_una_fila_corregida_despues_no_se_deshace_a_medias() -> None:
    with connect() as c:
        a = create_empresa(c, nombre_canonico="A")
    with connect() as c:
        activar(c, CORRIDA)
        c.execute("UPDATE empresas SET nif_canonico = 'X1'")
        renombrar(c, a, "mal")
    with connect() as c:
        renombrar(c, a, "Corregida a mano")

    assert deshacer(CORRIDA) == Deshecho(revertidas=0, conservadas=2)
    assert filas("SELECT nombre_canonico, nif_canonico FROM empresas") == [
        ("Corregida a mano", "X1")
    ]


def test_un_deshacer_cortado_recuerda_lo_que_ya_dejo_como_estaba() -> None:
    with connect() as c:
        a = create_empresa(c, nombre_canonico="A")
    with connect() as c:
        activar(c, CORRIDA)
        c.execute("UPDATE empresas SET nif_canonico = 'X1'")
    with connect() as c:
        activar(c, CORRIDA)
        renombrar(c, a, "mal")
    with connect() as c:
        renombrar(c, a, "Corregida a mano")

    with connect() as c:
        condicion = diario_reparaciones._apuntan_a_empresas(c)
    # La segunda transacción no llega a empezar.
    corte = [condicion, psycopg.OperationalError("corte")]
    with (
        patch.object(diario_reparaciones, "_apuntan_a_empresas", side_effect=corte),
        pytest.raises(psycopg.OperationalError),
    ):
        deshacer(CORRIDA)

    assert deshacer(CORRIDA) == Deshecho(revertidas=0, conservadas=1)
    assert filas("SELECT nombre_canonico, nif_canonico FROM empresas") == [
        ("Corregida a mano", "X1")
    ]


def test_un_contrato_movido_a_mano_no_frena_al_resto_de_su_ficha() -> None:
    with connect() as c:
        a, b = (create_empresa(c, nombre_canonico=n) for n in ("A", "B"))
    adjudicada("LIC-1", a)
    adjudicada("LIC-2", a)
    with connect() as c:
        activar(c, CORRIDA)
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (b,))
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = NULL WHERE licitacion_id = 'LIC-1'")

    assert deshacer(CORRIDA) == Deshecho(revertidas=1, conservadas=1)
    assert filas("SELECT empresa_id FROM adjudicaciones ORDER BY licitacion_id") == [(None,), (a,)]


def test_no_borra_una_empresa_creada_que_alguien_ya_sigue() -> None:
    with connect() as c:
        activar(c, CORRIDA)
        nueva = create_empresa(c, nombre_canonico="Acme")
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_empresas (user_key, empresa_id, created_at) "
            "VALUES ('u', %s, '2026-01-15')",
            (nueva,),
        )
    assert deshacer(CORRIDA) == Deshecho(revertidas=0, conservadas=1)
    assert filas("SELECT empresa_id FROM watchlist_empresas") == [(nueva,)]


def test_no_borra_una_empresa_creada_con_adjudicaciones_posteriores() -> None:
    """``adjudicaciones.empresa_id`` no tiene clave foránea que lo impida."""
    with connect() as c:
        activar(c, CORRIDA)
        nueva = create_empresa(c, nombre_canonico="Acme")
    upsert_licitaciones([Licitacion(id_externo="LIC-1", titulo="Soporte")])
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion, empresa_id) "
            "VALUES ('LIC-1', 'Acme', '2026-01-15', %s)",
            (nueva,),
        )
    assert deshacer(CORRIDA) == Deshecho(revertidas=0, conservadas=1)


def test_lo_que_choca_con_un_dato_posterior_se_conserva_y_el_resto_se_deshace() -> None:
    with connect() as c:
        a = create_empresa(c, nombre_canonico="A", nif_canonico="B12345674")
        b = create_empresa(c, nombre_canonico="B")
    with connect() as c:
        activar(c, CORRIDA)
        renombrar(c, b, "mal")
        c.execute("UPDATE empresas SET nif_canonico = NULL WHERE empresa_id = %s", (a,))
    with connect() as c:
        otra = create_empresa(c, nombre_canonico="Otra", nif_canonico="B12345674")

    assert deshacer(CORRIDA) == Deshecho(revertidas=1, conservadas=1)
    assert filas("SELECT nombre_canonico, nif_canonico FROM empresas ORDER BY empresa_id") == [
        ("A", None),
        ("B", None),
        ("Otra", "B12345674"),
    ]
    assert otra


def test_lo_que_colgaba_de_una_empresa_que_no_vuelve_se_cuenta_como_conservado() -> None:
    with connect() as c:
        a = create_empresa(c, nombre_canonico="A", nif_canonico="B12345674")
        add_alias(c, a, "A", fuente="nif")
    with connect() as c:
        activar(c, CORRIDA)
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (a,))
    with connect() as c:
        create_empresa(c, nombre_canonico="Otra", nif_canonico="B12345674")
    assert deshacer(CORRIDA) == Deshecho(revertidas=0, conservadas=2)


def test_deshacer_dos_veces_no_hace_nada() -> None:
    for n in range(3):
        with connect() as c:
            activar(c, CORRIDA)
            create_empresa(c, nombre_canonico=f"Acme {n}")
    assert deshacer(CORRIDA) == Deshecho(3, 0)
    assert deshacer(CORRIDA) == Deshecho(0, 0)
    assert filas("SELECT count(*) FROM empresas") == [(0,)]
