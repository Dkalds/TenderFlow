"""Identidad PLACSP, fase B: los escritores con la clave acotada y los alias.

RFC ``docs/rfc/2026-10-24-rfc-identidad-placsp-organo-expediente.md``. La migración
de re-key tiene los suyos en ``tests/test_v164_identidad_placsp_rekey_migration.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import quote

import pytest
from lxml import etree

from db.database import connect
from db.upsert import upsert_licitaciones
from scraper.codice_parser import clave_de_entry
from scraper.connectors.base import RawNotice
from scraper.connectors.placsp import PlacspAtomConnector, PlacspBulkConnector
from shared.identidad_placsp import clave_placsp
from tests.codice_comun import FIXTURES
from tests.dedupe_comun import marcas, sembrar
from tests.identidad_comun import NUEVO, ORGANO, VIEJO, sembrar_con_alias

_OTRO_ORGANO = "11778670221627"
_EXP = "CONT94/2026"
_CLAVE = f"placsp:{ORGANO}:{_EXP}"


def _xml(*, organo: str = ORGANO, sin_esquemas: tuple[str, ...] = ()) -> bytes:
    """El expediente real, con otro ``organo`` o sin alguno de sus identificadores."""
    texto = (FIXTURES / "03_sin_fecha_limite.xml").read_text(encoding="utf-8")
    for esquema in sin_esquemas:
        texto = re.sub(
            rf'<cac:PartyIdentification>\s*<cbc:ID schemeName="{esquema}">[^<]+</cbc:ID>\s*'
            r"</cac:PartyIdentification>",
            "",
            texto,
        )
    return texto.replace(f">{ORGANO}<", f">{organo}<").encode("utf-8")


def _entry(**kwargs: Any) -> Any:
    return etree.fromstring(_xml(**kwargs))


@pytest.fixture(autouse=True)
def _sin_ml() -> Iterator[None]:
    """El rescate ML depende de un modelo en disco."""
    with patch("scraper.pipeline._ml_classify_entry", return_value=None):
        yield


def _parse_vivo(**kwargs: Any) -> tuple[PlacspAtomConnector, Any]:
    conector = PlacspAtomConnector()
    aviso = RawNotice("n", (_entry(**kwargs), "2026-10-26T10:00:00+02:00"))
    return conector, conector.parse(aviso)


def test_el_feed_vivo_y_el_zip_escriben_la_misma_clave() -> None:
    """El prefijo es de la familia, no del carril (RFC §1)."""
    _, vivo = _parse_vivo()
    bulk = PlacspBulkConnector(2026, 10).parse(RawNotice("f", (_entry(), None)))

    assert vivo is not None and bulk is not None
    assert vivo.licitacion.id_externo == bulk.licitacion.id_externo == _CLAVE
    assert (vivo.licitacion.fuente, bulk.licitacion.fuente) == ("placsp", "bulk_202610")
    assert vivo.licitacion.organo_ref_fuente == ORGANO
    # Las hijas cuelgan de la clave nueva, no del expediente suelto.
    assert {a.licitacion_id for a in vivo.adjudicaciones} <= {_CLAVE}
    assert {lote.licitacion_id for lote in vivo.lotes} <= {_CLAVE}


def test_sin_organo_la_entrada_se_descarta_y_se_cuenta() -> None:
    conector, parsed = _parse_vivo(sin_esquemas=("ID_PLATAFORMA", "NIF"))

    assert parsed is None
    assert conector.contadores_de_descarte()["placsp_sin_identificador_de_organo"] == 1


def test_sin_id_plataforma_la_clave_cae_al_nif_y_se_cuenta() -> None:
    conector, parsed = _parse_vivo(sin_esquemas=("ID_PLATAFORMA",))

    assert parsed is not None
    assert parsed.licitacion.id_externo == clave_placsp("placsp", "Q3800402D", _EXP)
    contadores = conector.contadores_de_descarte()
    assert contadores["placsp_organo_por_respaldo_nif"] == 1
    assert contadores["placsp_sin_identificador_de_organo"] == 0


def test_la_clave_rapida_del_reproceso_es_la_del_conector() -> None:
    assert clave_de_entry(_entry()) == _CLAVE
    assert clave_de_entry(_entry(sin_esquemas=("ID_PLATAFORMA", "NIF"))) is None


def test_seed_negatives_escribe_la_clave_y_el_organo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Su ``ON CONFLICT DO NOTHING`` tiene que reconocer la fila que el radar ya tiene."""
    from scraper import seed_negatives

    feed = b'<feed xmlns="http://www.w3.org/2005/Atom">' + _xml() + b"</feed>"
    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_k: Path("x.zip"))
    monkeypatch.setattr(
        "scraper.bulk_downloader.iter_xml_files", lambda _p: iter([("a.atom", feed)])
    )
    filas, descargadas, _ = seed_negatives._collect_negatives_from_month(
        2026, 10, 10, include_ti=False
    )

    assert descargadas == 1
    assert (filas[0][0], filas[0][-1]) == (_CLAVE, ORGANO)


def test_integration_dos_organos_con_el_mismo_expediente_conviven_por_el_conector(
    tmp_db: object,
) -> None:
    """Por el camino de producción: parseo del conector + upsert real."""
    _, a = _parse_vivo()
    _, b = _parse_vivo(organo=_OTRO_ORGANO)
    assert upsert_licitaciones([a.licitacion, b.licitacion]) == (2, 0)
    # Republicar la misma entrada repite su par: actualiza, no duplica.
    _, a2 = _parse_vivo()
    assert upsert_licitaciones([a2.licitacion]) == (0, 1)

    with connect() as c:
        filas = c.execute(
            "SELECT id_externo, organo_ref_fuente FROM licitaciones ORDER BY 1"
        ).fetchall()
    assert [tuple(f) for f in filas] == [
        (f"placsp:{_OTRO_ORGANO}:{_EXP}", _OTRO_ORGANO),
        (_CLAVE, ORGANO),
    ]


def test_integration_ted_casa_por_expediente_con_la_fila_que_escribe_el_conector(
    tmp_db: object,
) -> None:
    from services.dedupe import ReferenciaCruzada, detect_duplicados_por_referencia

    _, a = _parse_vivo()
    # La canónica tiene que ser publicable (sustancia y universo tecnológico).
    a.licitacion.cpv = "48000000"
    a.licitacion.importe = 120000.0
    upsert_licitaciones([a.licitacion])
    ted = "ted:533989-2026"
    # El fixture es un anuncio previo (`PRE`) y la fila TED, también: con una
    # licitación en TED el par no se marcaría (`_tapa_a_una_licitacion`).
    copiados = ("titulo", "organo_contratacion", "cpv", "importe", "estado")
    sembrar({"id_externo": ted, "fuente": "ted", **{c: getattr(a.licitacion, c) for c in copiados}})

    resultado = detect_duplicados_por_referencia(
        fuente="ted", referencias={ted: ReferenciaCruzada(expediente=_EXP)}
    )
    assert resultado.confirmados == 1
    assert marcas()[ted][:2] == (_CLAVE, "confirmed")


@pytest.mark.parametrize(
    "sufijo", ["tecnologias", "tech-scores", "eventos", "condiciones-oficiales"]
)
def test_integration_las_rutas_de_la_fase_b_resuelven_el_id_viejo(
    client: Any, auth: dict[str, str], sufijo: str
) -> None:
    sembrar_con_alias()

    r = client.get(f"/api/v1/licitaciones/{quote(VIEJO, safe='/')}/{sufijo}", headers=auth)
    assert r.status_code == 200, r.text
    assert r.headers["Deprecation"] == "true"
    assert f"/api/v1/licitaciones/{NUEVO}" in r.headers["Link"]

    r = client.get(f"/api/v1/licitaciones/{quote(NUEVO, safe='/:')}/{sufijo}", headers=auth)
    assert r.status_code == 200, r.text
    assert "Deprecation" not in r.headers


def test_integration_un_id_viejo_en_el_cuerpo_se_guarda_con_el_vigente(
    client: Any, auth: dict[str, str]
) -> None:
    sembrar_con_alias()

    r = client.post("/api/v1/radar/dismissals", json={"id_externo": VIEJO}, headers=auth)
    assert r.status_code == 201, r.text
    assert r.json()["ids"] == [NUEVO]
    assert r.headers["Deprecation"] == "true"

    # Y se deshace con el id viejo en la ruta.
    r = client.delete(f"/api/v1/radar/dismissals/{quote(VIEJO, safe='')}", headers=auth)
    assert r.status_code == 204
    assert client.get("/api/v1/radar/dismissals", headers=auth).json()["ids"] == []


def test_integration_la_ficha_publica_con_ref_vieja_devuelve_la_ref_vigente(client: Any) -> None:
    """La página compara la ``ref`` devuelta con la pedida y responde 308."""
    from db.repositories.publico import refrescar_vista_canonicas
    from shared.public_ref import codificar_ref

    sembrar_con_alias()
    refrescar_vista_canonicas()

    r = client.get(f"/api/v1/publico/licitaciones/{codificar_ref(VIEJO)}")
    assert r.status_code == 200, r.text
    assert r.json()["ref"] == codificar_ref(NUEVO)
    # Lo que el visitante ve como expediente no cambia con la clave nueva.
    assert r.json()["expediente"] == VIEJO
