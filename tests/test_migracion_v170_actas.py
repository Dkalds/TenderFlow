"""v170: ``documentos.tipo`` admite ``'acta'`` y nacen las tablas de puntuaciones del acta.

Lo que se fija: que la base migrada a ``head`` hace lo que la revisión dice
—acepta el tipo, rechaza los demás, protege la unicidad aunque ``lote_numero`` y
``criterio`` sean ``NULL`` y borra en cascada—.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

_LIC = "placsp:10000140020261:ACTA/2026"


def _sembrar_acta(c: Any) -> int:
    """Una licitación con su acta; devuelve el ``documentos.id`` del acta."""
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
        (_LIC, "Servicio de soporte y mantenimiento de sistemas", "2026-11-01"),
    )
    fila = c.execute(
        "INSERT INTO documentos (licitacion_id, tipo, uri) VALUES (%s, 'acta', %s) RETURNING id",
        (_LIC, "https://contrataciondelestado.es/acta-mesa.pdf"),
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


def _cuenta(c: Any, tabla: str) -> int:
    return int(c.execute(f"SELECT count(*) FROM {tabla}").fetchone()[0])  # noqa: S608 -- tabla fijada por el test


def test_documentos_admite_tipo_acta(tmp_db: Any) -> None:
    from db.database import connect

    with connect() as c:
        _sembrar_acta(c)
    with connect() as c:
        assert c.execute("SELECT tipo FROM documentos").fetchone()[0] == "acta"


def test_documentos_sigue_rechazando_tipos_desconocidos(tmp_db: Any) -> None:
    from db.database import connect

    with connect() as c:
        _sembrar_acta(c)
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri) VALUES (%s, 'otro', 'https://x/y')",
            (_LIC,),
        )


def test_acta_puntuaciones_unicidad_con_lote_y_criterio_nulos(tmp_db: Any) -> None:
    """``NULL <> NULL`` dejaría repetir justo la fila del total del expediente."""
    from db.database import connect

    with connect() as c:
        documento = _sembrar_acta(c)
        _puntuacion(c, documento)
    with pytest.raises(psycopg.errors.UniqueViolation), connect() as c:
        _puntuacion(c, documento)
    # Lo que difiere en lote, licitador o criterio es otra fila.
    with connect() as c:
        _puntuacion(c, documento, lote="2")
        _puntuacion(c, documento, licitador="otra")
        _puntuacion(c, documento, criterio="Oferta económica")
        assert _cuenta(c, "acta_puntuaciones") == 4


def test_acta_extracciones_status_cerrado(tmp_db: Any) -> None:
    from db.database import connect

    with connect() as c:
        _sembrar_acta(c)
        c.execute(
            "INSERT INTO acta_extracciones (licitacion_id, status, extraction_version, "
            " documentos_leidos) VALUES (%s, 'ok', 'acta-puntuaciones-v1', 1)",
            (_LIC,),
        )
        for status in ("sin_tabla", "sin_acta", "error"):
            c.execute("UPDATE acta_extracciones SET status = %s", (status,))
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute("UPDATE acta_extracciones SET status = 'raro'")


def test_borrar_documento_borra_sus_puntuaciones(tmp_db: Any) -> None:
    from db.database import connect

    with connect() as c:
        documento = _sembrar_acta(c)
        c.execute(
            "INSERT INTO acta_extracciones (licitacion_id, status, extraction_version, "
            " documentos_leidos) VALUES (%s, 'ok', 'acta-puntuaciones-v1', 1)",
            (_LIC,),
        )
        _puntuacion(c, documento)
        _puntuacion(c, documento, criterio="Oferta económica")
    with connect() as c:
        c.execute("DELETE FROM documentos WHERE id = %s", (documento,))
        assert _cuenta(c, "acta_puntuaciones") == 0
        # La licitación y su estado de extracción no dependen del documento.
        assert _cuenta(c, "licitaciones") == 1
        assert _cuenta(c, "acta_extracciones") == 1


def test_acta_puntuaciones_tiene_indice_por_documento(tmp_db: Any) -> None:
    from db.database import connect

    with connect() as c:
        indices = {
            fila[0]
            for fila in c.execute(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'acta_puntuaciones'"
            ).fetchall()
        }
    assert "idx_acta_puntuaciones_documento" in indices
