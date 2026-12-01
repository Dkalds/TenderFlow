"""v194: ``documentos.origen`` y ``documentos.retirado_at``, y lo que hace con ellos.

Lo que se fija: la migración encadena con ``v193``, añade dos columnas anulables
y pone el ``lock_timeout`` antes del primer ``ALTER``; el backfill por lotes
atribuye cada fila a la pasada que la escribió (y deja nulo lo que no sabe), sin
tocar nada al repetirse; ``upsert_meta`` guarda el ``origen`` de lo que inserta;
y una versión retirada se marca una vez, deja de leerse como pliego —también en
los fragmentos que buscan el asistente y la búsqueda— y vuelve si la fuente la
lista otra vez.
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
    / "v194_documentos_origen_retirado.py"
)
_JUNTA = (
    "https://www.juntadeandalucia.es/haciendayadministracionpublica/apl/"
    "pdc_sirec_documentacion/rest/descargar/documento/"
)
_PSCP = "https://contractaciopublica.cat/portal-api/descarrega-document/"


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v194_documentos_origen_retirado", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_encadena_con_v193_y_anade_dos_columnas_anulables_con_el_limite_de_espera_antes() -> None:
    modulo = _cargar()
    assert modulo.down_revision == "v193_acta_attempts_licitador"
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        modulo.upgrade()
    columnas = {c.args[1].name: c.args[1] for c in op_falso.add_column.call_args_list}
    assert set(columnas) == {"origen", "retirado_at"}
    assert all(c.nullable for c in columnas.values())
    llamadas = op_falso.method_calls
    limite = next(
        i for i, c in enumerate(llamadas) if c[0] == "execute" and "lock_timeout" in c.args[0]
    )
    assert limite < [c[0] for c in llamadas].index("add_column")
    # Solo esquema: el relleno va por lotes fuera de la transacción de alembic.
    assert not any("UPDATE" in str(c.args[0]) for c in op_falso.execute.call_args_list)


def test_la_lista_de_origenes_es_la_del_repositorio() -> None:
    from typing import get_args

    from db.repositories.documentos import Origen

    assert set(_cargar().ORIGENES) == set(get_args(Origen))


#: ``(licitacion_id, uri, source_hash, origen esperado)``.
_CASOS: list[tuple[str, str, str | None, str | None]] = [
    ("ted:1-2026", "https://ted.europa.eu/es/notice/1-2026/pdf", "ted-1-2026", "ted"),
    ("placsp:1", "https://www.tacrc.es/r.pdf", "tacrc-1-2026", "tacrc"),
    (
        "placsp_agregadas:N:1",
        "https://hacienda.navarra.es/sicpportal/mtoGeneraDocumento.aspx?DOA=ABCDEF0123456789&DOL=1",
        "navarra-ABCDEF0123456789-1",
        "navarra",
    ),
    ("placsp_agregadas:J:1", f"{_JUNTA}101", "a" * 64, "andalucia"),
    ("ted:2-2026", f"{_JUNTA}102", "b" * 64, "andalucia"),
    ("pscp:x:1", f"{_PSCP}1/ABC12345", "ABC12345", "pscp"),
    ("ted:3-2026", f"{_PSCP}2/DEF12345", "DEF12345", "pscp"),
    # Alojado en la PSCP pero llegado por el ATOM: es de PLACSP, no de la pasada de la PSCP.
    ("placsp_agregadas:C:1", f"{_PSCP}3/GHI12345", None, "placsp"),
    (
        "placsp:2",
        "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=1",
        "hashcodice",
        "placsp",
    ),
    (
        "ted:4-2026",
        "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=2",
        "otrohash",
        "placsp",
    ),
    ("ted:5-2026", "https://otro.example/pliego.pdf", "zzz", None),
]


def _sembrar() -> None:
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [Licitacion(id_externo=lic, titulo="Contrato") for lic in {c[0] for c in _CASOS}]
    )
    with connect() as c:
        for lic, uri, huella, _ in _CASOS:
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, source_hash) "
                "VALUES (%s, 'legal', %s, %s)",
                (lic, uri, huella),
            )


def _origenes() -> dict[str, str | None]:
    with connect() as c:
        return {u: o for u, o in c.execute("SELECT uri, origen FROM documentos").fetchall()}


@pytest.mark.usefixtures("tmp_db")
def test_el_backfill_atribuye_cada_fila_a_su_pasada_por_lotes_y_se_puede_repetir() -> None:
    from scripts.backfill_documentos_origen import rellenar

    _sembrar()

    escritas = rellenar(lote=3)  # varios lotes, también uno incompleto
    primero = _origenes()

    assert escritas == sum(1 for c in _CASOS if c[3] is not None)
    assert primero == {uri: origen for _, uri, _, origen in _CASOS}
    assert rellenar(lote=3) == 0
    assert _origenes() == primero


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


def _retirada_pscp() -> tuple[Any, Any, Any]:
    from db.repositories.documentos import DocumentosRepository
    from db.upsert import DocumentoReferencia, Licitacion, upsert_licitaciones

    upsert_licitaciones([Licitacion(id_externo="pscp:x:9", titulo="Contrato")])
    repo = DocumentosRepository()
    vieja = DocumentoReferencia(tipo="legal", uri=f"{_PSCP}1/VIEJA123", source_hash="VIEJA123")
    nueva = DocumentoReferencia(tipo="legal", uri=f"{_PSCP}2/NUEVA123", source_hash="NUEVA123")
    repo.upsert_meta("pscp:x:9", [vieja], origen="pscp", lista_completa=True)
    return repo, vieja, nueva


def _retirado_at(huella: str) -> Any:
    with connect() as c:
        return c.execute(
            "SELECT retirado_at FROM documentos WHERE source_hash = %s", (huella,)
        ).fetchone()[0]


@pytest.mark.usefixtures("tmp_db")
def test_una_version_sustituida_se_retira_una_vez_y_deja_de_leerse_como_pliego() -> None:
    repo, vieja, nueva = _retirada_pscp()

    repo.upsert_meta("pscp:x:9", [nueva], origen="pscp", lista_completa=True)
    primera = _retirado_at("VIEJA123")
    repo.upsert_meta("pscp:x:9", [nueva], origen="pscp", lista_completa=True)

    assert primera is not None and _retirado_at("VIEJA123") == primera  # no se mueve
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
    assert _retirado_at("VIEJA123") is None


@pytest.mark.usefixtures("tmp_db")
def test_los_fragmentos_de_una_version_retirada_no_llegan_al_asistente_ni_a_la_busqueda() -> None:
    repo, _, nueva = _retirada_pscp()
    with connect() as c:
        id_viejo = c.execute("SELECT id FROM documentos WHERE source_hash = 'VIEJA123'").fetchone()[
            0
        ]
    repo.replace_chunks(
        id_viejo, ["Plazo de ejecución: doce meses."], [[0.1] * 384], embedding_version="v-test"
    )
    assert [f["documento_id"] for f in repo.list_chunks_by_licitacion("pscp:x:9")] == [id_viejo]

    repo.upsert_meta("pscp:x:9", [nueva], origen="pscp", lista_completa=True)

    assert repo.list_chunks_by_licitacion("pscp:x:9") == []
    assert repo.search_chunks_fts("plazo de ejecución", licitacion_id="pscp:x:9") == []
    assert repo.search_chunks_fts("plazo de ejecución") == []
