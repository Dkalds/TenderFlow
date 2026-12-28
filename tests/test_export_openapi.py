"""El export offline del schema OpenAPI (scripts/export_openapi.py).

El ratchet de respuestas opacas está en ``test_o06_contrato_api.py``.
"""

from __future__ import annotations

import json

from scripts.export_openapi import export_openapi


def test_export_openapi_produces_nonempty_paths(tmp_path):
    dest = tmp_path / "openapi.json"
    schema = export_openapi(dest)

    assert json.loads(dest.read_text(encoding="utf-8")) == schema
    paths = schema["paths"]
    # Endpoints ancla que no deberían desaparecer sin migración consciente.
    assert "/api/v1/health" in paths
    assert "/api/v1/licitaciones" in paths
    # Endpoint huérfano (sin consumidor en web/), marcado deprecated en vez de retirado.
    assert paths["/api/v1/analytics/forecast/retendering"]["get"]["deprecated"] is True

    # Los jobs de export asíncronos se retiraron: que vuelva el 202+sondeo es un
    # cambio del contrato público y exige RFC (AGENTS §5).
    assert "/api/v1/exports" not in paths
    assert "/api/v1/exports/{job_id}" not in paths
    # Exportar a PDF sigue siendo contrato, en la respuesta de la descarga síncrona.
    descarga = paths["/api/v1/exports/download"]["get"]
    assert "application/pdf" in descarga["responses"]["200"]["content"]


def test_export_openapi_is_deterministic(tmp_path):
    """La propiedad de la que depende el job CI ``codegen-drift``."""
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    export_openapi(a)
    export_openapi(b)
    assert a.read_bytes() == b.read_bytes()
