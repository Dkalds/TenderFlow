"""El plazo de conservación publicado y el que aplica el job son el mismo.

El aviso legal anuncia al visitante cuánto se conserva su solicitud (RGPD,
art. 13). Si el número de la página y el del job se separan, el aviso pasa a ser
una promesa falsa y no falla nada más: el job seguiría borrando por otro plazo.
"""

from __future__ import annotations

import re
from pathlib import Path

from config.settings import settings
from scheduler.retention import COLUMNA_FECHA

_LEGAL_TS = Path(__file__).resolve().parent.parent / "web" / "src" / "lib" / "legal.ts"


def test_el_plazo_publicado_es_el_que_aplica_el_job():
    match = re.search(
        r"LEGAL_MESES_RETENCION_SOLICITUDES\s*=\s*(\d+)", _LEGAL_TS.read_text(encoding="utf-8")
    )
    assert match, "web/src/lib/legal.ts ya no declara LEGAL_MESES_RETENCION_SOLICITUDES"
    assert int(match.group(1)) == settings.RETENTION_SOLICITUDES_ACCESO_MESES


def test_solicitudes_acceso_esta_en_la_politica_de_retencion():
    """Sin esta regla el aviso prometería un borrado que nadie ejecuta."""
    assert COLUMNA_FECHA["solicitudes_acceso"] == "created_at"
