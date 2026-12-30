"""``GET /api/v1/pursuits/{pursuit_id}/ficha.pdf``: el PDF y quién lo baja.

``tests/test_ficha_pdf.py`` prueba la maqueta llamando a ``construir_pdf``; aquí
se fija lo que añade la ruta: el PDF llega al owner y una organización ajena
recibe el mismo 403 que en ``GET /pursuits/{id}``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from types import ModuleType

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from services.pursuits import create_pursuit
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.usuarios import autenticado_como, crear_usuario_con_organizacion, principal_de_sesion

_LICITACION = "LIC-FICHA-PDF-RUTA"


@pytest.fixture()
def oportunidad(client: TestClient) -> Iterator[int]:
    """Una oportunidad del usuario con sesión, en su organización."""
    owner, organizacion = crear_usuario_con_organizacion("owner-ficha-pdf@example.test")
    # Sin CPV no hay segmento comparable, y la ficha se imprime igual.
    plazo = "2026-12-01T12:00:00+00:00"
    sembrar_licitacion(_LICITACION, "Mantenimiento de la plataforma", cpv=None, fecha_limite=plazo)
    creado, _ = create_pursuit(
        owner, PursuitCreate(licitacion_id=_LICITACION, organization_id=organizacion)
    )
    client.params = {"organization_id": organizacion}
    with autenticado_como(principal_de_sesion(owner)):
        yield int(creado.id)


def _texto(pdf: bytes) -> str:
    return " ".join(pagina.extract_text() or "" for pagina in PdfReader(io.BytesIO(pdf)).pages)


def test_el_owner_baja_la_ficha_en_pdf(client: TestClient, oportunidad: int) -> None:
    respuesta = client.get(f"/api/v1/pursuits/{oportunidad}/ficha.pdf")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["content-type"] == "application/pdf"
    assert respuesta.headers["content-disposition"] == (
        f'inline; filename="oportunidad-{oportunidad}.pdf"'
    )
    assert respuesta.content.startswith(b"%PDF")
    # Va a dirección: las fases con su nombre, no con el código de la base.
    texto = _texto(respuesta.content)
    assert "Identificada" in texto and "Pendiente" in texto
    assert "2026-12-01 a las 13:00" in texto
    assert "identified" not in texto and "pending" not in texto


def test_los_importes_de_la_ficha_van_en_formato_espanol(
    client: TestClient, db: ModuleType, oportunidad: int
) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE pursuits SET offer_price_eur = 1234567.5 WHERE id = %s", (oportunidad,)
        )
        conn.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, importe_adjudicado, fecha_extraccion) "
            "VALUES (%s, 'Consultora Uno', 1100000, '2026-07-30T10:00:00+00:00')",
            (_LICITACION,),
        )

    texto = _texto(client.get(f"/api/v1/pursuits/{oportunidad}/ficha.pdf").content)

    assert "1.234.567,50 €" in texto
    assert "1.100.000,00 €" in texto


@pytest.mark.parametrize("recurso", ["/ficha.pdf", ""], ids=["ficha", "detalle"])
def test_una_organizacion_ajena_recibe_403_como_en_el_detalle(
    client: TestClient, oportunidad: int, recurso: str
) -> None:
    extrano, _ = crear_usuario_con_organizacion("extrano-ficha-pdf@example.test")
    with autenticado_como(principal_de_sesion(extrano)):
        respuesta = client.get(f"/api/v1/pursuits/{oportunidad}{recurso}")

    assert respuesta.status_code == 403, respuesta.text
