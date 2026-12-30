"""Lo que la base rechaza por sí sola, aunque el código que escribe se equivoque.

La RLS de las tablas corporativas la contrasta ``tests/test_rls_tenant_scope_integration.py``.
"""

from __future__ import annotations

from typing import Any, get_args

import psycopg
import pytest

from db.database import connect, now_utc_iso
from db.repositories.puntuaciones_acta import ActaStatus
from shared.sistema_contratacion import SISTEMAS
from shared.tenant_context import tenant_scope
from tests.claves import dueno_de_prueba
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion

_LIC = "placsp:10000140020261:ACTA/2026"

# ── Actas y documentos ──────────────────────────────────────────────────────


@pytest.fixture()
def acta(tmp_db: Any) -> int:
    """``documentos.id`` del acta de ``_LIC``."""
    sembrar_licitacion(_LIC, "Servicio de soporte y mantenimiento de sistemas")
    with connect() as c:
        fila = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri) "
            "VALUES (%s, 'acta', 'https://contrataciondelestado.es/acta.pdf') RETURNING id",
            (_LIC,),
        ).fetchone()
    return int(fila[0])


def _puntuacion(
    c: Any,
    documento_id: int,
    *,
    lote: str | None = None,
    licitador: str = "acme",
    criterio: str | None = None,
) -> None:
    c.execute(
        "INSERT INTO acta_puntuaciones (licitacion_id, lote_numero, licitador_nombre, "
        " licitador_normalizado, criterio, puntos, documento_id, pagina, cita) "
        "VALUES (%s, %s, 'ACME S.L.', %s, %s, 42.5, %s, 3, 'ACME S.L.  42,5')",
        (_LIC, lote, licitador, criterio, documento_id),
    )


def test_un_tipo_de_documento_desconocido_se_rechaza(acta: int) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute("UPDATE documentos SET tipo = 'otro' WHERE id = %s", (acta,))


def test_una_puntuacion_no_se_repite_aunque_lote_y_criterio_sean_nulos(acta: int) -> None:
    """``NULL <> NULL`` dejaría repetir justo la fila del total del expediente."""
    with connect() as c:
        _puntuacion(c, acta)
    with pytest.raises(psycopg.errors.UniqueViolation), connect() as c:
        _puntuacion(c, acta)
    # Lo que difiere en lote, licitador o criterio es otra fila.
    with connect() as c:
        _puntuacion(c, acta, lote="2")
        _puntuacion(c, acta, licitador="otra")
        _puntuacion(c, acta, criterio="Oferta económica")


def _extraccion(c: Any, status: str) -> None:
    c.execute(
        "INSERT INTO acta_extracciones (licitacion_id, status, extraction_version, "
        " documentos_leidos) VALUES (%s, %s, 'v', 1)",
        (_LIC, status),
    )


@pytest.mark.parametrize("status", get_args(ActaStatus))
def test_la_lectura_de_un_acta_admite_los_estados_del_repositorio(acta: int, status: str) -> None:
    with connect() as c:
        _extraccion(c, status)


def test_la_lectura_de_un_acta_rechaza_otro_estado(acta: int) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        _extraccion(c, "raro")


def test_borrar_el_acta_borra_sus_puntuaciones_y_nada_mas(acta: int) -> None:
    with connect() as c:
        _extraccion(c, "ok")
        _puntuacion(c, acta)
        c.execute("DELETE FROM documentos WHERE id = %s", (acta,))
        quedan = c.execute(
            "SELECT (SELECT count(*) FROM acta_puntuaciones), "
            "(SELECT count(*) FROM licitaciones), (SELECT count(*) FROM acta_extracciones)"
        ).fetchone()
    assert tuple(quedan) == (0, 1, 1)


# ── Vocabularios que comparten la base y el código ──────────────────────────


@pytest.mark.parametrize("sistema", SISTEMAS)
def test_el_sistema_de_contratacion_admite_su_vocabulario(tmp_db: Any, sistema: str) -> None:
    sembrar_licitacion("LIC-1", "t", sistema_contratacion=sistema)


def test_un_sistema_de_contratacion_desconocido_se_rechaza(tmp_db: Any) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        sembrar_licitacion("LIC-otro", "t", sistema_contratacion="otro")


def test_una_fuente_apagada_queda_escrita_y_el_healthcheck_la_ve_apagada(tmp_db: Any) -> None:
    """Si el ``CHECK`` rechaza ``disabled``, la fuente sale como ``sin_registro`` (#578)."""
    from db.repositories.source_health import SourceHealthRepository
    from scheduler.healthcheck import comprobar_frescura_fuentes
    from scraper.connectors.base import record_source_disabled

    record_source_disabled("placsp_agregadas", motivo="PLACSP_AGREGADAS_ATOM_URL vacía")

    filas = {fila["source"]: fila for fila in SourceHealthRepository().list_health()}
    assert filas["placsp_agregadas"]["status"] == "disabled"
    frescura = comprobar_frescura_fuentes()
    assert "placsp_agregadas" in frescura["apagadas"]
    assert "placsp_agregadas" not in frescura["sin_registro"]


def test_un_reporte_de_dato_no_acaba_en_un_estado_que_no_existe(tmp_db: Any) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, nota, source, created_at, "
            "reporte_estado) VALUES ('X', 0, '', 'reporte:importe', '2026-12-26', 'resuelto')"
        )


def test_el_nombre_de_una_cuenta_pliega_igual_en_la_base_y_en_python(tmp_db: Any) -> None:
    """Las cuentas anteriores a ``v145`` llevan la clave que calculó su SQL."""
    from db.alembic.versions.v145_cuenta_organos import _CLAVE_NOMBRE_SQL
    from db.repositories.cuentas import clave_de_nombre
    from db.sql_fragments import FOLD_SRC

    nombre = f"  AYUNTAMIENTO   de Alcalá {FOLD_SRC} "
    with connect() as c:
        fila = c.execute(
            f"SELECT {_CLAVE_NOMBRE_SQL} FROM (SELECT %s AS organo_nombre) t",  # noqa: S608 -- constante de la revisión
            (nombre,),
        ).fetchone()
    assert fila[0] == clave_de_nombre(nombre)


# ── Claves de API ───────────────────────────────────────────────────────────

_CADUCA = "2099-01-01T00:00:00+00:00"


def _insertar_clave(*, activa: int, dueno: int | None, caduca: str | None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO api_keys (key_hash, name, created_at, is_active, user_id, expires_at) "
            "VALUES (%s, 'clave', %s, %s, %s, %s)",
            ("h" * 63 + str(activa), now_utc_iso(), activa, dueno, caduca),
        )


@pytest.mark.parametrize(
    ("con_dueno", "caduca"),
    [(False, _CADUCA), (True, None), (False, None)],
    ids=["sin-dueno", "sin-caducidad", "sin-nada"],
)
def test_una_clave_activa_sin_dueno_o_sin_caducidad_no_entra(
    tmp_db: Any, con_dueno: bool, caduca: str | None
) -> None:
    dueno = dueno_de_prueba() if con_dueno else None
    with pytest.raises(psycopg.errors.CheckViolation):
        _insertar_clave(activa=1, dueno=dueno, caduca=caduca)


def test_una_clave_revocada_sin_dueno_si_entra(tmp_db: Any) -> None:
    _insertar_clave(activa=0, dueno=None, caduca=None)
    _insertar_clave(activa=1, dueno=dueno_de_prueba(), caduca=_CADUCA)


# ── Maestro de empresas ─────────────────────────────────────────────────────


def test_borrar_la_ficha_de_una_empresa_no_borra_la_decision_de_revision(tmp_db: Any) -> None:
    from db.empresas import create_empresa

    with connect() as c:
        ficha = create_empresa(c, nombre_canonico="Acme")
        c.execute(
            "INSERT INTO empresa_review_queue (nombre_original, alias_normalizado, score, "
            " status, created_at, empresa_resuelta_id) "
            "VALUES ('Acme', 'ACME', 1.0, 'rejected', now(), %s)",
            (ficha,),
        )
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (ficha,))
        filas = c.execute("SELECT empresa_resuelta_id FROM empresa_review_queue").fetchall()
    assert [f[0] for f in filas] == [None]


# ── Costes y biblioteca ─────────────────────────────────────────────────────


@pytest.fixture()
def oportunidad(tmp_db: Any) -> tuple[int, int]:
    """``(organization_id, pursuit_id)`` de una oportunidad recién creada."""
    user_id, org = crear_usuario_con_organizacion("costes@v218.test")
    sembrar_licitacion("exp-v218", "Soporte")
    with connect() as c:
        fila = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, created_by_user_id, "
            "created_at, updated_at) VALUES (%s, 'exp-v218', %s, '2026-12-26', '2026-12-26') "
            "RETURNING id",
            (org, user_id),
        ).fetchone()
    return org, int(fila[0])


def _insertar_coste(oportunidad: tuple[int, int], *importe: float | None) -> None:
    """``importe``: cantidad, coste unitario y porcentaje."""
    org, pursuit_id = oportunidad
    with tenant_scope(org), connect() as c:
        c.execute(
            "INSERT INTO pursuit_cost_lines (pursuit_id, organization_id, categoria, "
            "concepto, cantidad, coste_unitario_eur, porcentaje) "
            "VALUES (%s, %s, 'otros', 'Línea', %s, %s, %s)",
            (pursuit_id, org, *importe),
        )


def test_una_linea_de_coste_va_por_cantidad_o_por_porcentaje(oportunidad: tuple[int, int]) -> None:
    _insertar_coste(oportunidad, 100, 35.5, None)
    _insertar_coste(oportunidad, None, None, 13)


@pytest.mark.parametrize(
    "importe",
    [(100, 35.5, 13), (100, None, None), (None, None, None), (-1, 35.5, None)],
    ids=["las-dos-formas", "sin-unitario", "sin-importe", "negativa"],
)
def test_una_linea_de_coste_sin_un_unico_importe_se_rechaza(
    oportunidad: tuple[int, int], importe: tuple[float | None, ...]
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _insertar_coste(oportunidad, *importe)


def test_un_documento_no_pasa_del_tope_aunque_el_servicio_lo_olvide(
    oportunidad: tuple[int, int],
) -> None:
    org, _ = oportunidad
    with pytest.raises(psycopg.errors.CheckViolation), tenant_scope(org), connect() as c:
        c.execute(
            "INSERT INTO organization_documents (organization_id, tipo, titulo, blob_key, "
            "filename, content_type, size_bytes, sha256) "
            "VALUES (%s, 'curriculum', 'CV', 'k', 'cv.pdf', 'application/pdf', 26214401, %s)",
            (org, "a" * 64),
        )
