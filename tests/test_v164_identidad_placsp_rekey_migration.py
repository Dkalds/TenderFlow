"""v164 (re-key de PLACSP): qué tablas tendría que repuntar la próxima re-key de ``licitaciones``.

El runbook es ``docs/runbooks/rekey-placsp-organo.md``; que los escritores ya usan la
clave nueva y que un id viejo se resuelve, ``tests/test_identidad_placsp_fase_b.py``.
"""

from __future__ import annotations

from typing import Any

from db.alembic.versions.v164_identidad_placsp_rekey import _REFERENCIAS
from db.database import connect

#: FK a ``licitaciones`` nacidas después de v164, que es append-only y no las conoce.
_POSTERIORES_A_V164 = {
    "acta_extracciones.licitacion_id",
    "acta_puntuaciones.licitacion_id",
    "predicciones_baja_sombra.licitacion_id",
    "contrato_modificaciones.licitacion_id",
    "predicciones_retencion_historico.licitacion_id",
    "licitacion_contacto.licitacion_id",
    "resultados_sin_adjudicar.licitacion_id",
    "relanzamientos.licitacion_id",
    "relanzamientos.anterior_id",
}


def test_cubre_todas_las_fk_a_licitaciones(tmp_db: Any) -> None:
    """Una tabla nueva con FK tiene que entrar en la lista de la próxima re-key."""
    cubiertas = {f"{tabla}.{columna}" for tabla, columna, _ in _REFERENCIAS} | _POSTERIORES_A_V164
    with connect() as c:
        fks = {
            f"{tabla}.{columna}"
            for tabla, columna in c.execute(
                "SELECT r.relname, a.attname FROM pg_constraint k "
                "JOIN pg_class r ON r.oid = k.conrelid "
                "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = ANY (k.conkey) "
                "WHERE k.contype = 'f' AND k.confrelid = 'licitaciones'::regclass"
            ).fetchall()
        }
    assert fks <= cubiertas, fks - cubiertas
