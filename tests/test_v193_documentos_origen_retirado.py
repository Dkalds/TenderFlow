"""v193: ``documentos.origen``, ``documentos.retirado_at`` e identidad nueva de Navarra.

Lo que se fija: la migración encadena con ``v192`` y añade dos columnas
anulables; el relleno atribuye cada fila a la pasada que la escribió (y deja en
``NULL`` lo que no sabe), sin tocar nada al repetirse; el hash nuevo de Navarra
que calcula el SQL es el mismo que el del parser; y ``upsert_meta`` guarda el
``origen`` de las filas que inserta.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v193_documentos_origen_retirado.py"
)
_COD = "2611161058079F239BBD"  # pragma: allowlist secret - código público del anuncio
_JUNTA = (
    "https://www.juntadeandalucia.es/haciendayadministracionpublica/apl/"
    "pdc_sirec_documentacion/rest/descargar/documento/"
)
_PSCP = "https://contractaciopublica.cat/portal-api/descarrega-document/"


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v193_documentos_origen_retirado", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_encadena_con_v192_y_anade_dos_columnas_anulables() -> None:
    modulo = _cargar()
    assert modulo.down_revision == "v192_api_keys_validar_dueno"
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        modulo.upgrade()
    columnas = {c.args[1].name: c.args[1] for c in op_falso.add_column.call_args_list}
    assert set(columnas) == {"origen", "retirado_at"}
    assert all(c.nullable for c in columnas.values())


def test_la_lista_de_origenes_es_la_del_repositorio() -> None:
    from typing import get_args

    from db.repositories.documentos import Origen

    assert set(_cargar().ORIGENES) == set(get_args(Origen))


#: ``(licitacion_id, uri, source_hash, filename, origen esperado)``.
_CASOS: list[tuple[str, str, str | None, str | None, str | None]] = [
    ("ted:1-2026", "https://ted.europa.eu/es/notice/1-2026/pdf", "ted-1-2026", None, "ted"),
    ("placsp:1", "https://www.tacrc.es/r.pdf", "tacrc-1-2026", None, "tacrc"),
    (
        "placsp_agregadas:N:1",
        f"https://hacienda.navarra.es/sicpportal/mtoGeneraDocumento.aspx?DOA={_COD}&DOL=1",
        f"navarra-{_COD}-1",
        "Pliego regulador_20261112111731_CSV.pdf",
        "navarra",
    ),
    ("placsp_agregadas:J:1", f"{_JUNTA}101", "a" * 64, None, "andalucia"),
    ("ted:2-2026", f"{_JUNTA}102", "b" * 64, None, "andalucia"),
    ("pscp:x:1", f"{_PSCP}1/ABC12345", "ABC12345", None, "pscp"),
    ("ted:3-2026", f"{_PSCP}2/DEF12345", "DEF12345", None, "pscp"),
    # Alojado en la PSCP pero llegado por el ATOM: es de PLACSP, no de la pasada de la PSCP.
    ("placsp_agregadas:C:1", f"{_PSCP}3/GHI12345", None, None, "placsp"),
    (
        "placsp:2",
        "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=1",
        "hashcodice",
        None,
        "placsp",
    ),
    (
        "ted:4-2026",
        "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=2",
        "otrohash",
        None,
        "placsp",
    ),
    ("ted:5-2026", "https://otro.example/pliego.pdf", "zzz", None, None),
]


def _sembrar() -> None:
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [Licitacion(id_externo=lic, titulo="Contrato") for lic in {c[0] for c in _CASOS}]
    )
    with connect() as c:
        for lic, uri, huella, nombre, _ in _CASOS:
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, filename, source_hash) "
                "VALUES (%s, 'legal', %s, %s, %s)",
                (lic, uri, nombre, huella),
            )


def _origenes() -> dict[str, str | None]:
    with connect() as c:
        return {u: o for u, o in c.execute("SELECT uri, origen FROM documentos").fetchall()}


@pytest.mark.usefixtures("tmp_db")
def test_el_relleno_atribuye_cada_fila_a_su_pasada_y_se_puede_repetir() -> None:
    modulo = _cargar()
    _sembrar()

    with connect() as c:
        c.execute(modulo.RELLENO_ORIGEN)
    primero = _origenes()
    with connect() as c:
        c.execute(modulo.RELLENO_ORIGEN)

    assert primero == {uri: origen for _, uri, _, _, origen in _CASOS}
    assert _origenes() == primero


@pytest.mark.usefixtures("tmp_db")
def test_el_hash_nuevo_de_navarra_es_el_del_parser_y_no_se_aplica_dos_veces() -> None:
    from scraper.documentos_plataforma import parse_detalle_navarra

    modulo = _cargar()
    _sembrar()
    fixture = Path(__file__).parent / "fixtures" / "navarra" / f"anuncio_{_COD}.html"
    del_parser = parse_detalle_navarra(fixture.read_bytes(), _COD)[0].source_hash

    with connect() as c:
        c.execute(modulo.REHASH_NAVARRA)
        c.execute(modulo.REHASH_NAVARRA)
        hashes = [
            h
            for (h,) in c.execute(
                "SELECT source_hash FROM documentos WHERE starts_with(source_hash, 'navarra-')"
            ).fetchall()
        ]

    assert hashes == [del_parser]


@pytest.mark.usefixtures("tmp_db")
def test_upsert_meta_guarda_el_origen_de_lo_que_inserta_y_no_pisa_el_de_lo_existente() -> None:
    from db.repositories.documentos import DocumentosRepository
    from db.upsert import DocumentoReferencia, Licitacion, upsert_licitaciones

    upsert_licitaciones([Licitacion(id_externo="ted:9-2026", titulo="Contrato")])
    repo = DocumentosRepository()
    pliego = DocumentoReferencia(tipo="legal", uri=f"{_PSCP}9/H1234567", source_hash="H1234567")

    repo.upsert_meta("ted:9-2026", [pliego], origen="pscp")
    repo.upsert_meta(
        "ted:9-2026",
        [pliego, DocumentoReferencia(tipo="technical", uri=f"{_JUNTA}9", source_hash="c" * 64)],
        origen="andalucia",
    )

    assert _origenes() == {f"{_PSCP}9/H1234567": "pscp", f"{_JUNTA}9": "andalucia"}


@pytest.mark.usefixtures("tmp_db")
def test_una_version_sustituida_se_retira_una_vez_y_deja_de_leerse_como_pliego() -> None:
    from db.repositories.documentos import DocumentosRepository
    from db.upsert import DocumentoReferencia, Licitacion, upsert_licitaciones

    upsert_licitaciones([Licitacion(id_externo="pscp:x:9", titulo="Contrato")])
    repo = DocumentosRepository()
    vieja = DocumentoReferencia(tipo="legal", uri=f"{_PSCP}1/VIEJA123", source_hash="VIEJA123")
    nueva = DocumentoReferencia(tipo="legal", uri=f"{_PSCP}2/NUEVA123", source_hash="NUEVA123")
    repo.upsert_meta("pscp:x:9", [vieja], origen="pscp", lista_completa=True)

    repo.upsert_meta("pscp:x:9", [nueva], origen="pscp", lista_completa=True)
    with connect() as c:
        primera = c.execute(
            "SELECT retirado_at FROM documentos WHERE source_hash = 'VIEJA123'"
        ).fetchone()[0]
    repo.upsert_meta("pscp:x:9", [nueva], origen="pscp", lista_completa=True)
    with connect() as c:
        segunda = c.execute(
            "SELECT retirado_at FROM documentos WHERE source_hash = 'VIEJA123'"
        ).fetchone()[0]

    assert primera is not None and segunda == primera  # la pasada repetida no la mueve
    vigentes = [d["uri"] for d in repo.list_by_licitacion("pscp:x:9")]
    todos = repo.list_by_licitacion("pscp:x:9", incluir_retirados=True)
    assert vigentes == [nueva.uri]
    assert [(d["uri"], d["retirado_at"] is not None) for d in todos] == [
        (nueva.uri, False),
        (vieja.uri, True),
    ]
    assert [d["uri"] for d in repo.list_pendientes_de(["pscp:x:9"])] == [nueva.uri]

    # La PSCP vuelve a publicarla: se reactiva.
    repo.upsert_meta("pscp:x:9", [vieja, nueva], origen="pscp", lista_completa=True)
    assert len(repo.list_by_licitacion("pscp:x:9")) == 2
