"""Medición del solape autonómico y allowlist de documentos derivada del inventario."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from config import settings
from db.repositories.cobertura import organos_por_fuente, solape_por_ccaa
from db.upsert import Licitacion, upsert_licitaciones
from scraper.connectors import REGISTERED_SOURCES
from scripts.medir_solape_agregados import CCAA_D16, render_markdown
from shared.ssrf import validate_outbound_url

_HOY = datetime.now(UTC).date()
_HACE_UN_ANO = _HOY - timedelta(days=365)


def _lic(id_externo: str, ccaa: str, dias: int = 30, **campos: str | None) -> Licitacion:
    return Licitacion(
        id_externo=id_externo,
        titulo=f"Expediente {id_externo}",
        ccaa=ccaa,
        fecha_publicacion=(_HOY - timedelta(days=dias)).isoformat(),
        **{
            "organo_contratacion": "Ayuntamiento de Prueba",
            "fuente": "placsp",
            "estado": "PUB",
            "tecnologia": "SAP",
            "analysis_universe": "technology_observed",
            **campos,
        },
    )


@pytest.fixture()
def corpus(tmp_db) -> None:
    pscp = {"fuente": "pscp", "analysis_universe": "pscp_observed"}
    comunidad = {"organo_contratacion": "Comunidad de Madrid"}
    upsert_licitaciones(
        [
            # Madrid: dos TI directas por PLACSP, una TI agregada, una fuera del universo.
            _lic("MAD-1", "Madrid"),
            _lic("MAD-2", "Madrid", **comunidad),
            _lic("MAD-3", "Madrid", estado="AGR", **comunidad),
            _lic("MAD-4", "Madrid", tecnologia=None, **pscp),
            # Andalucía: una TI agregada, una antigua fuera de ventana.
            _lic("AND-1", "Andalucía", estado="AGR"),
            _lic("AND-2", "Andalucía", dias=800),
            # Cataluña vía PSCP con etiqueta: entra al universo por `tecnologia`.
            _lic("CAT-1", "Cataluña", **pscp),
        ]
    )


@pytest.mark.usefixtures("corpus")
def test_solape_por_ccaa_cuenta_universo_y_agregados() -> None:
    filas = {f.ccaa: f for f in solape_por_ccaa(desde=_HACE_UN_ANO)}

    madrid = filas["Madrid"]
    assert madrid.total == 4
    assert madrid.universo_ti == 3
    assert madrid.universo_ti_agregados == 1
    assert madrid.pct_agregados == pytest.approx(33.3)
    assert madrid.universo_ti_por_fuente == {"placsp": 3}

    andalucia = filas["Andalucía"]
    assert andalucia.total == 1  # la de hace 800 días queda fuera de la ventana
    assert andalucia.universo_ti_agregados == 1
    assert andalucia.pct_agregados == 100.0

    assert filas["Cataluña"].universo_ti == 1
    assert filas["Cataluña"].universo_ti_por_fuente == {"pscp": 1}


@pytest.mark.usefixtures("corpus")
def test_organos_por_fuente_agrupa_por_texto_sin_maestro() -> None:
    organos = organos_por_fuente(ccaa="Madrid", desde=_HACE_UN_ANO, limit=15)
    assert [o.organo for o in organos] == ["Comunidad de Madrid", "Ayuntamiento de Prueba"]
    assert organos[0].expedientes == 2
    assert organos[0].fuentes == {"placsp": 2}


@pytest.mark.usefixtures("tmp_db")
def test_sin_filas_devuelve_listas_vacias() -> None:
    assert solape_por_ccaa(desde=date(2020, 1, 1)) == []
    assert organos_por_fuente(ccaa="Madrid", desde=date(2020, 1, 1)) == []


def test_render_markdown_es_legible_sin_bd() -> None:
    texto = render_markdown(
        desde=date(2025, 9, 1),
        filas=[
            {
                "ccaa": "Madrid",
                "total": 10,
                "universo_ti": 4,
                "universo_ti_agregados": 3,
                "pct_agregados": 75.0,
                "universo_ti_por_fuente": {"placsp": 4},
            }
        ],
        organos={
            "Madrid": [],
            "Andalucía": [{"organo": "Junta", "expedientes": 2, "fuentes": {"placsp": 2}}],
        },
    )
    assert "| Madrid | 10 | 4 | 3 | 75.0 % | placsp 4 |" in texto
    assert "_Sin expedientes TI en la ventana._" in texto
    assert "| Junta | 2 | placsp 2 |" in texto
    assert CCAA_D16 == ("Madrid", "Andalucía", "Comunidad Valenciana")


def test_la_allowlist_de_documentos_es_la_del_inventario_y_rechaza_lo_demas() -> None:
    """``config/`` no puede importar ``scraper/``, así que el literal de settings se
    mantiene a mano: una fuente nueva que falte en él falla aquí y no en producción."""
    inventario = dict.fromkeys(
        dominio
        for fuente in REGISTERED_SOURCES
        if fuente.estado != "fuera_de_alcance"
        for dominio in fuente.dominios_documentos
    )
    literal = [h.strip() for h in settings.DOCUMENT_ALLOWED_HOSTS.split(",") if h.strip()]
    assert literal == list(inventario)

    with pytest.raises(ValueError, match="allowlist"):
        validate_outbound_url(
            "https://portal-ajeno.example/pliego.pdf", allowed_hosts=tuple(inventario)
        )
