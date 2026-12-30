"""Dedupe cross-fuente: por expediente contra Postgres y dentro de una pasada del runner."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import Mock

import pytest

from db.database import connect, connect_read
from db.repositories import dedupe as dedupe_repo
from db.repositories.mercado import cuota_mercado
from db.sql_fragments import exclude_duplicados_sql
from db.upsert import Licitacion
from scraper.connectors.base import ParsedTender, RawNotice, run_connector
from scraper.connectors.pscp import PscpConnector
from services.dedupe import (
    detect_duplicates,
    match_key,
    natural_expediente,
    normalize_organo,
)
from tests.dedupe_comun import marcas, sembrar

_FICHA = "38d06b2c-6449-44f1-b47f-60ef10cc0ff6"


def test_normalize_organo_pliega_acentos_y_formas() -> None:
    assert normalize_organo("Generalitat de Catalunya, S.A.") == "generalitat de catalunya"
    assert normalize_organo("GENERALITAT DE CATALUNYA") == "generalitat de catalunya"
    assert normalize_organo(None) is None


@pytest.mark.parametrize(
    ("id_externo", "expediente"),
    [
        ("pscp:CTTI-2026-1", "CTTI-2026-1"),
        ("EXP-PLACSP-7", "EXP-PLACSP-7"),
        # PSCP acota su código con el UUID de la ficha; el expediente es el código.
        (f"pscp:{_FICHA}:2026/18", "2026/18"),
        (f"pscp:{_FICHA}", _FICHA),
    ],
)
def test_natural_expediente_quita_namespace(id_externo: str, expediente: str) -> None:
    assert natural_expediente(id_externo) == expediente


def test_match_key() -> None:
    assert match_key("Òrgan A", "EXP-1", "72000000") == "organ a|EXP-1|7200"
    assert match_key("Òrgan A", "EXP-1", None) == "organ a|EXP-1|"
    assert match_key(None, "EXP-1", "72000000") is None


# ── Contra Postgres ─────────────────────────────────────────────────────────


def test_el_mismo_expediente_en_otra_fuente_se_confirma_y_se_cuenta_una_vez(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pscp = {"fuente": "pscp", "organo_contratacion": "DEPARTAMENT DE SALUT", "cpv": "72004000"}
    sembrar(
        {"id_externo": "EXP-2026-42", "organo_contratacion": "Departament de Salut"},
        {"id_externo": "pscp:EXP-2026-42", **pscp},
        {"id_externo": "pscp:EXP-SOLO", **pscp},
    )
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion) "
            "SELECT id_externo, 'Acme Consulting SL', 100000.0, '2026-05-01', CURRENT_TIMESTAMP "
            "FROM licitaciones WHERE id_externo LIKE %s",
            ("%EXP-2026-42",),
        )
    indice = Mock(wraps=dedupe_repo.iter_filas_de_otras_fuentes_por_expediente)
    monkeypatch.setattr(dedupe_repo, "iter_filas_de_otras_fuentes_por_expediente", indice)

    resultado = detect_duplicates(fuente="pscp")

    assert (resultado.evaluadas, resultado.confirmados, resultado.pendientes) == (2, 1, 0)
    assert marcas() == {
        "pscp:EXP-2026-42": ("EXP-2026-42", "confirmed", "departament de salut|EXP-2026-42|7200")
    }
    # El índice se acota a los expedientes de la pasada: no materializa el corpus.
    indice.assert_called_once_with("pscp", ["EXP-2026-42", "EXP-SOLO"])

    acme = [r for r in cuota_mercado() if r["empresa"] == "Acme Consulting SL"]
    assert [(r["contratos"], r["importe"]) for r in acme] == [(1, 100000.0)]

    # El cursor avanzó: la segunda pasada no reevalúa.
    assert detect_duplicates(fuente="pscp").evaluadas == 0


def test_con_otro_cpv_va_a_revision_y_no_sale_de_la_analitica_hasta_confirmarlo(db: Any) -> None:
    sembrar(
        {"id_externo": "EXP-9", "cpv": "48000000"},
        {"id_externo": "pscp:EXP-9", "fuente": "pscp", "cpv": "72000000"},
    )

    def en_analitica() -> int:
        with connect_read() as c:
            sql = f"SELECT COUNT(*) FROM licitaciones l WHERE {exclude_duplicados_sql()}"  # noqa: S608
            return int(c.execute(sql).fetchone()[0])

    resultado = detect_duplicates(fuente="pscp")

    assert (resultado.confirmados, resultado.pendientes) == (0, 1)
    assert [p["confianza"] for p in dedupe_repo.pendientes_de_revision()] == [0.8]
    assert en_analitica() == 2

    assert dedupe_repo.resolver_pendiente("pscp:EXP-9", accept=True, resolved_by="test")
    assert en_analitica() == 1
    assert dedupe_repo.pendientes_de_revision() == []


def test_indice_de_candidatas_solo_trae_los_expedientes_pedidos(db: Any) -> None:
    """El SQL extrae el expediente como ``natural_expediente``: con namespace, sin él y
    con el UUID de la ficha de PSCP."""
    acotado = f"pscp:{_FICHA}:EXP-PEDIDO"
    sembrar(
        {"id_externo": "EXP-PEDIDO"},
        {"id_externo": "ted:EXP-PEDIDO", "fuente": "ted"},
        {"id_externo": "pscp:EXP-PEDIDO", "fuente": "pscp"},
        {"id_externo": acotado, "fuente": "pscp"},
        {"id_externo": "EXP-AJENO"},
    )

    def candidatas(fuente: str, expedientes: list[str]) -> set[str]:
        filas = dedupe_repo.iter_filas_de_otras_fuentes_por_expediente(fuente, expedientes)
        return {fila["id_externo"] for fila in filas}

    assert candidatas("pscp", ["EXP-PEDIDO"]) == {"EXP-PEDIDO", "ted:EXP-PEDIDO"}
    assert candidatas("ted", ["EXP-PEDIDO"]) == {"EXP-PEDIDO", "pscp:EXP-PEDIDO", acotado}
    assert candidatas("pscp", []) == set()


# ── Dentro de una pasada del runner (`mejor_recencia`) ──────────────────────


class _ConectorDosFases:
    """Emite dos veces el mismo ``id_externo``, como PSCP: una fila por fase."""

    source_id = "fake_fases"

    def __init__(self, *, feed_asc: bool, recencias: tuple[str | None, str | None]) -> None:
        self.cursor_advances_incrementally = feed_asc
        self.recencias = recencias

    def fetch(self, cursor: Any) -> Iterator[RawNotice]:
        for estado, recencia in zip(("publicado", "adjudicada"), self.recencias, strict=True):
            yield RawNotice(
                natural_id="EXP", payload={"estado": estado, "fecha_actualizacion_fuente": recencia}
            )

    def parse(self, raw: RawNotice) -> ParsedTender:
        return ParsedTender(
            licitacion=Licitacion(
                id_externo="fake_fases:EXP",
                titulo="Contracte amb dues fases",
                fuente=self.source_id,
                fecha_publicacion="2026-05-01",
                **raw.payload,
            )
        )

    def new_cursor(self) -> None:
        return None


@pytest.mark.parametrize(
    ("feed_asc", "recencias", "estado"),
    [
        # Sin recencia manda el orden del feed: el bug de PSCP dejaba la fase más antigua.
        pytest.param(True, (None, None), "adjudicada", id="asc-gana-la-ultima"),
        pytest.param(False, (None, None), "publicado", id="newest-first-gana-la-primera"),
        pytest.param(False, ("2026-05-01", "2026-06-01"), "adjudicada", id="manda-la-recencia"),
    ],
)
def test_de_dos_fases_del_mismo_expediente_queda_la_mas_reciente(
    db: Any, feed_asc: bool, recencias: tuple[str | None, str | None], estado: str
) -> None:
    resultado = run_connector(_ConectorDosFases(feed_asc=feed_asc, recencias=recencias))

    assert (resultado.parsed, resultado.nuevas) == (2, 1)
    with connect_read() as c:
        assert [r[0] for r in c.execute("SELECT estado FROM licitaciones").fetchall()] == [estado]


@pytest.mark.parametrize(
    ("updated_at", "recencia"),
    [
        ("2026-06-11T10:23:45.000", "2026-06-11T10:23:45.000"),
        # No cumple el CHECK de v59: con él caería el INSERT del lote entero.
        ("1780000000", None),
    ],
)
def test_pscp_parse_puebla_la_recencia_con_el_updated_at(
    updated_at: str, recencia: str | None
) -> None:
    conector = PscpConnector(dataset_id="ybgg-dgi6", domain="ejemplo.cat", app_token="")
    registro = {
        "codi_expedient": "EXP-1",
        # El conector descarta lo que no tiene señal tecnológica.
        "objecte_contracte": "Servei de manteniment SAP",
        ":updated_at": updated_at,
    }

    parsed = conector.parse(RawNotice(natural_id="EXP-1", payload=registro))

    assert parsed is not None
    assert parsed.licitacion.fecha_actualizacion_fuente == recencia
