"""Tests del framework de conectores (ADR-009) y del conector TED."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from psycopg import errors as pg_errors

from db.repositories.documentos import DocumentosRepository
from db.repositories.modificaciones import ModificacionContrato
from db.repositories.organo_adscripcion import FilaAdscripcion
from db.upsert import Adjudicacion, DocumentoReferencia, Licitacion, Lote
from scraper.connectors import base
from scraper.connectors.base import ParsedTender, RawNotice, run_connector
from scraper.connectors.ted import (
    _FIELDS,
    TedConnector,
    _expediente,
    _first_lang,
    _nuts_provincial,
    _usable_url,
)
from scraper.filters import matches_technology
from services.dedupe import ReferenciaCruzada
from services.entity_resolution import HOOK_TIME_BUDGET_S
from tests.conectores_comun import parsear_ted, respuesta


class FakeConnector:
    """Conector mínimo en memoria para probar el runner."""

    source_id = "fake"

    def __init__(self, *notices, fail_fetch_after: int | None = None):
        self.notices = notices
        self.fail_fetch_after = fail_fetch_after
        self.received_cursor = "UNSET"

    def fetch(self, cursor):
        self.received_cursor = cursor
        for i, n in enumerate(self.notices):
            if i == self.fail_fetch_after:
                raise RuntimeError("fetch roto")
            yield RawNotice(natural_id=n["id"], payload=n)

    def parse(self, raw):
        if raw.payload.get("explota"):
            raise ValueError("payload corrupto")
        if raw.payload.get("descartar"):
            return None
        lic = Licitacion(
            id_externo=f"fake:{raw.natural_id}",
            titulo=raw.payload.get("titulo", "Aviso"),
            fuente="fake",
            fecha_publicacion=raw.payload.get("publicada", "2026-01-15"),
        )
        return ParsedTender(
            licitacion=lic,
            adjudicaciones=[
                Adjudicacion(
                    licitacion_id=lic.id_externo,
                    nombre="Empresa SL",
                    nif=nif,
                    importe_adjudicado=5000.0,
                    fecha_adjudicacion="2026-02-01",
                    n_ofertas_recibidas=raw.payload.get("ofertas"),
                    lote_numero_raw=lote,
                )
                for nif, lote in raw.payload.get("ganadores", [])
            ],
            documentos=[
                DocumentoReferencia(tipo=tipo, uri=uri)
                for tipo, uri in raw.payload.get("documentos", [])
            ],
            lotes=[
                Lote(licitacion_id=lic.id_externo, numero=numero)
                for numero in raw.payload.get("lotes", [])
            ],
            modificaciones=[
                ModificacionContrato(clave=clave, fuente="placsp", licitacion_id=lic.id_externo)
                for clave in raw.payload.get("modificaciones", [])
            ],
            adscripcion=raw.payload.get("adscripcion"),
        )

    def new_cursor(self):
        return {"last_seen_updated": "2026-01-31"}


def _filas(db, sql):
    with db.connect() as c:
        return [tuple(fila) for fila in c.execute(sql).fetchall()]


# ── Runner genérico ──────────────────────────────────────────────────────────


def test_runner_persiste_avanza_cursor_y_es_idempotente(db):
    notices = [
        {"id": "N1"},
        {"id": "N2", "ganadores": [(None, None)]},
        {"id": "N3", "descartar": True},
    ]
    result = run_connector(FakeConnector(*notices))

    assert result.fetched == 3
    assert result.nuevas == 2
    assert result.descartadas == 1
    assert result.adjudicaciones == 1
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"

    assert run_connector(FakeConnector(*notices)).nuevas == 0
    assert _filas(db, "SELECT id_externo, fuente FROM licitaciones ORDER BY 1") == [
        ("fake:N1", "fake"),
        ("fake:N2", "fake"),
    ]
    # La adjudicación queda enlazada al maestro por el post-ingestion hook.
    assert _filas(db, "SELECT empresa_id IS NOT NULL FROM adjudicaciones") == [(True,)]


def test_runner_deja_la_duracion_en_connector_run_done(db, monkeypatch):
    registro = MagicMock()
    monkeypatch.setattr(base, "log", registro)

    run_connector(FakeConnector({"id": "N1"}))

    (llamada,) = [c for c in registro.info.call_args_list if c.args[0] == "connector_run_done"]
    assert isinstance(llamada.kwargs["duracion_s"], float)
    assert llamada.kwargs["duracion_s"] >= 0
    assert llamada.kwargs["source_id"] == "fake"


def test_runner_parse_roto_va_a_dlq_sin_abortar(db):
    result = run_connector(FakeConnector({"id": "N1"}, {"id": "N2", "explota": True}, {"id": "N3"}))

    assert result.nuevas == 2
    assert result.errores == 1
    dlq = _filas(db, "SELECT fuente, scope, payload_ref FROM failed_extractions")
    assert ("fake", "parse", "N2") in dlq


def test_runner_fetch_roto_no_avanza_cursor(db):
    result = run_connector(FakeConnector({"id": "N1"}, {"id": "N2"}, fail_fetch_after=1))

    assert result.errores >= 1
    assert db.get_cursor("fake") is None


def _fallar_escritura(monkeypatch, funcion: str, error: Exception, *, veces: int) -> MagicMock:
    """Hace fallar las ``veces`` primeras llamadas a ``funcion``; el doble las cuenta todas."""
    original = getattr(base, funcion)

    def _escribir(*args, **kwargs):
        if doble.call_count <= veces:
            raise error
        return original(*args, **kwargs)

    doble = MagicMock(side_effect=_escribir)
    monkeypatch.setattr(base, funcion, doble)
    monkeypatch.setattr(base.time, "sleep", lambda _s: None)
    return doble


_CON_ADJUDICACION = {"id": "N1", "ganadores": [(None, None)]}


@pytest.mark.parametrize("error", [pg_errors.DeadlockDetected, pg_errors.QueryCanceled])
def test_runner_reintenta_el_lote_ante_contencion_de_postgres(db, monkeypatch, error):
    """Un deadlock pasajero no tumba la pasada, ni duplica o cuenta dos veces."""
    escribir = _fallar_escritura(
        monkeypatch, "upsert_licitaciones_with_history", error("contención"), veces=1
    )

    result = run_connector(FakeConnector(_CON_ADJUDICACION))

    assert escribir.call_count == 2
    assert (result.nuevas, result.adjudicaciones, result.errores) == (1, 1, 0)
    assert _filas(db, "SELECT COUNT(*) FROM adjudicaciones") == [(1,)]
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"


@pytest.mark.parametrize(
    ("error", "intentos"),
    [
        pytest.param(pg_errors.UndefinedColumn, 1, id="permanente_no_se_reintenta"),
        # No dice que el valor esté mal: con un solo aviso puede ser cosa de la fuente.
        pytest.param(pg_errors.ForeignKeyViolation, 1, id="integridad_no_es_del_valor"),
        pytest.param(pg_errors.DeadlockDetected, 3, id="contencion_que_no_cede_se_rinde"),
    ],
)
def test_runner_no_avanza_el_cursor_si_el_lote_no_se_escribe(db, monkeypatch, error, intentos):
    escribir = _fallar_escritura(
        monkeypatch, "replace_adjudicaciones_batch", error("no se escribe"), veces=99
    )

    result = run_connector(FakeConnector(_CON_ADJUDICACION))

    assert escribir.call_count == intentos
    assert result.fetch_failed
    assert db.get_cursor("fake") is None


#: Más de lo que cabe en un índice de Postgres, y sin repeticiones que lo compriman.
_TEXTO_ENORME = "".join(hashlib.sha512(str(i).encode()).hexdigest() for i in range(80))
_DLQ = "SELECT fuente, scope, payload_ref FROM failed_extractions"


@pytest.mark.parametrize(
    "malo",
    [
        pytest.param({"publicada": "2026-02-31"}, id="fecha-que-no-existe"),
        pytest.param({"publicada": "31/01/2026"}, id="otro-formato"),
        pytest.param({"titulo": "Aviso \ud800"}, id="texto-sin-codificacion"),
        pytest.param({"lotes": [_TEXTO_ENORME]}, id="lote-que-no-cabe-en-su-indice"),
    ],
)
def test_runner_un_aviso_que_la_base_rechaza_no_para_a_los_demas(db, malo):
    """Va a la DLQ con su referencia; los sanos se guardan y el cursor avanza."""
    avisos = [{"id": "N1", "ganadores": [(None, None)]}, {"id": "N2", **malo}, {"id": "N3"}]

    result = run_connector(FakeConnector(*avisos))

    guardadas = {i for (i,) in _filas(db, "SELECT id_externo FROM licitaciones")}
    assert guardadas - {"fake:N2"} == {"fake:N1", "fake:N3"}
    assert not result.fetch_failed
    assert (result.nuevas, result.adjudicaciones, result.errores) == (len(guardadas), 1, 1)
    assert sorted(result.inserted_ids) == sorted(guardadas)
    assert _filas(db, _DLQ) == [("fake", "licitacion", "fake:N2")]
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"

    segunda = run_connector(FakeConnector(*avisos))
    assert (segunda.nuevas, segunda.actualizadas, segunda.errores) == (0, 0, 1)
    assert len(_filas(db, _DLQ)) == 1


@pytest.mark.parametrize(
    "malo",
    [{"publicada": "2026-02-31"}, {"titulo": "Aviso \ud800"}, {"lotes": [_TEXTO_ENORME]}],
    ids=["fecha-que-no-existe", "texto-sin-codificacion", "lote-que-no-cabe-en-su-indice"],
)
def test_runner_un_unico_aviso_con_un_valor_que_no_cabe_se_aparta(db, malo):
    """El fallo es claramente suyo: esperar a que coincida con otro pararía la fuente."""
    result = run_connector(FakeConnector({"id": "N1", **malo}))

    assert (result.fetch_failed, result.errores) == (False, 1)
    assert _filas(db, _DLQ) == [("fake", "licitacion", "fake:N1")]
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"


def test_runner_no_avanza_el_cursor_si_la_base_rechaza_todos_los_avisos(db):
    """Si no entra ninguno no es cosa de un aviso: avanzar los perdería a todos."""
    result = run_connector(
        FakeConnector(*({"id": f"N{i}", "publicada": "2026-02-31"} for i in range(3)))
    )

    assert result.fetch_failed
    assert _filas(db, _DLQ) == [("fake", "fetch", None)]
    assert db.get_cursor("fake") is None


@pytest.mark.parametrize("malos", [1, 2])
def test_runner_un_ultimo_lote_rechazado_no_frena_la_pasada_que_ya_guardo_otros(
    db, monkeypatch, malos
):
    """Lo guardado antes prueba que la base y la fuente funcionan."""
    escribir = base.upsert_licitaciones_with_history

    def con_rechazo(lics, **kwargs):
        if any(lic.titulo == "Malo" for lic in lics):
            raise pg_errors.ForeignKeyViolation("boom")
        return escribir(lics, **kwargs)

    monkeypatch.setattr(base, "upsert_licitaciones_with_history", con_rechazo)
    avisos = [{"id": "N1"}, {"id": "N2"}]
    avisos += [{"id": f"M{i}", "titulo": "Malo"} for i in range(malos)]

    result = run_connector(FakeConnector(*avisos), batch_size=2)

    assert (result.fetch_failed, result.nuevas, result.errores) == (False, 2, malos)
    assert _filas(db, _DLQ) == [("fake", "licitacion", f"fake:M{i}") for i in range(malos)]
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"


def test_runner_un_identificador_que_no_cabe_en_su_indice_deja_rastro(db):
    result = run_connector(FakeConnector({"id": "N1"}, {"id": _TEXTO_ENORME}))

    assert (result.nuevas, result.errores) == (1, 1)
    ((_, scope, ref),) = _filas(db, _DLQ)
    assert scope == "licitacion"
    assert f"fake:{_TEXTO_ENORME}".startswith(ref)


def test_runner_una_adjudicacion_fuera_de_rango_no_se_lleva_a_las_demas(db):
    result = run_connector(
        FakeConnector(
            _CON_ADJUDICACION,
            {"id": "N2", "ganadores": [("B00000001", None)], "ofertas": 99_999_999_999},
        )
    )

    assert (result.nuevas, result.adjudicaciones, result.errores) == (2, 1, 0)
    assert _filas(db, "SELECT licitacion_id FROM adjudicaciones") == [("fake:N1",)]
    assert _filas(db, _DLQ) == [("fake", "adjudicacion", "fake:N2:B00000001:5000.0")]
    assert db.get_cursor("fake")["last_seen_updated"] == "2026-01-31"


def test_runner_la_relectura_aparta_el_aviso_rechazado_sin_encolarlo(db):
    """Una relectura no usa la DLQ: quien la lanza la repite si falla."""
    conector = FakeConnector({"id": "N1"}, {"id": "N2", "publicada": "2026-02-31"})
    conector.relectura = True

    result = run_connector(conector)

    assert (result.nuevas, result.errores, result.fetch_failed) == (1, 1, False)
    assert _filas(db, _DLQ) == []


def test_runner_apartar_un_aviso_no_descarta_los_que_repiten_fila(db):
    """Quitar los expedientes con varias filas sin lote es cosa de la relectura."""
    conector = FakeConnector({"id": "N1"}, {"id": "N1"}, {"id": "N2", "publicada": "2026-02-31"})
    conector.repite_filas_sin_lote = conector.cursor_advances_incrementally = True

    result = run_connector(conector)

    assert _filas(db, "SELECT id_externo FROM licitaciones") == [("fake:N1",)]
    assert (result.nuevas, result.repetidos) == (1, 0)


def _adscripcion(clave: str) -> FilaAdscripcion:
    return FilaAdscripcion(clave, "Consorcio", (), (), None, None, "2026-01-15T10:00:00+01:00")


def test_runner_lo_que_cuelga_de_un_aviso_rechazado_no_se_lleva_lo_de_los_demas(db):
    """El primer aviso no entra; las modificaciones y los organismos del resto, sí."""
    run_connector(
        FakeConnector(
            {"id": "N1", "publicada": "2026-02-31", "adscripcion": _adscripcion("org:1")},
            {"id": "N2", "modificaciones": [_TEXTO_ENORME], "adscripcion": _adscripcion("org:2")},
            {"id": "N3", "modificaciones": ["M3"], "adscripcion": _adscripcion(_TEXTO_ENORME)},
        )
    )

    assert _filas(db, "SELECT licitacion_id, clave FROM contrato_modificaciones") == [
        ("fake:N3", "M3")
    ]
    assert _filas(db, "SELECT clave FROM organo_adscripcion ORDER BY 1") == [("org:1",), ("org:2",)]


@pytest.mark.parametrize(
    ("avisos", "sanas", "malas", "avanza"),
    [
        pytest.param(0, 1, 1, True, id="una-de-dos"),
        pytest.param(0, 0, 1, True, id="una-sola"),
        pytest.param(1, 0, 2, True, id="todas-con-un-aviso-guardado"),
        pytest.param(0, 0, 2, False, id="todas-y-nada-guardado"),
    ],
)
def test_runner_una_modificacion_suelta_rechazada_no_frena_el_cursor(
    db, avisos, sanas, malas, avanza
):
    """Los avisos de modificación de TED van aparte del lote, con la misma regla."""
    claves = ["ted:1-2026"] * sanas + [f"ted:{_TEXTO_ENORME}{i}" for i in range(malas)]
    conector = FakeConnector(*({"id": f"N{i}"} for i in range(avisos)))
    conector.modificaciones_pendientes = lambda: [
        ModificacionContrato(clave=clave, fuente="ted") for clave in claves
    ]

    for _ in range(2):  # La segunda deja el aviso igual, y sigue contando como guardado.
        result = run_connector(conector)

    assert result.modificaciones_perdidas is not avanza
    assert (db.get_cursor("fake") is not None) is avanza
    assert _filas(db, "SELECT clave FROM contrato_modificaciones") == [("ted:1-2026",)] * sanas
    assert {(f, s) for f, s, _ in _filas(db, _DLQ)} == (
        {("fake", "licitacion")} if avanza else set()
    )
    assert result.errores == malas * avanza


def test_runner_pasa_cursor_al_conector(db):
    db.set_cursor("fake", last_seen_updated="2025-12-01")
    fake = FakeConnector()
    run_connector(fake)
    assert fake.received_cursor["last_seen_updated"] == "2025-12-01"


# ── Lotes y resolución lote_numero_raw -> lote_id ────────────────────────────

_MISMA_EMPRESA_DOS_LOTES = {
    "id": "N1",
    "lotes": ["1", "2"],
    "ganadores": [("B00000001", "1"), ("B00000001", "2")],
}
_ADJUDICACIONES = (
    "SELECT a.nif, a.importe_adjudicado, l.numero FROM adjudicaciones a "
    "LEFT JOIN lotes l ON l.id = a.lote_id ORDER BY l.numero"
)


def test_runner_misma_empresa_y_mismo_importe_en_dos_lotes_no_pierde_filas_al_reingerir(db):
    """Reescribir los lotes dejaba las dos filas con ``lote_id`` NULL a la vez y
    chocaban con ``uq_adjudicaciones_lic_nif_importe_sin_lote``: el lote conserva su id."""
    ids = "SELECT numero, id FROM lotes WHERE licitacion_id = 'fake:N1' ORDER BY numero"

    primera = run_connector(FakeConnector(_MISMA_EMPRESA_DOS_LOTES))
    ids_antes = _filas(db, ids)
    esperadas = [("B00000001", 5000.0, "1"), ("B00000001", 5000.0, "2")]
    assert primera.adjudicaciones == 2
    assert [numero for numero, _ in ids_antes] == ["1", "2"]
    assert _filas(db, _ADJUDICACIONES) == esperadas

    segunda = run_connector(FakeConnector(_MISMA_EMPRESA_DOS_LOTES))
    assert (segunda.errores, segunda.adjudicaciones) == (0, 2)
    assert _filas(db, ids) == ids_antes
    assert _filas(db, _ADJUDICACIONES) == esperadas


def test_runner_persiste_los_lotes_de_un_expediente_sin_adjudicar(db):
    """El caso de toda licitación abierta: los lotes no dependen de que haya adjudicación."""
    for _ in range(2):  # la reingesta reemplaza, no acumula
        run_connector(FakeConnector({"id": "N1", "lotes": ["1", "2"]}))

    assert _filas(db, "SELECT numero FROM lotes ORDER BY numero") == [("1",), ("2",)]


def test_runner_lote_que_desaparece_se_borra_con_sus_adjudicaciones(db):
    """Ponerla a ``lote_id`` NULL puede chocar con la unique ``..._sin_lote``."""
    run_connector(FakeConnector(_MISMA_EMPRESA_DOS_LOTES))
    result = run_connector(
        FakeConnector({"id": "N1", "lotes": ["1"], "ganadores": [("B00000001", "1")]})
    )

    assert result.errores == 0
    assert _filas(db, "SELECT numero FROM lotes") == [("1",)]
    assert _filas(db, _ADJUDICACIONES) == [("B00000001", 5000.0, "1")]


@pytest.mark.parametrize(
    ("lotes", "ganadores"),
    [
        # Lote único: dos filas idénticas siguen deduplicándose a una.
        pytest.param([], 2, id="sin-lotes-deduplica"),
        # Una fuente que no publica la referencia no rompe la resolución.
        pytest.param(["1"], 1, id="con-lotes-sin-referencia"),
    ],
)
def test_runner_adjudicacion_sin_lote_numero(db, lotes, ganadores):
    aviso = {"id": "N1", "lotes": lotes, "ganadores": [("B99999997", None)] * ganadores}
    result = run_connector(FakeConnector(aviso))

    assert (result.errores, result.adjudicaciones) == (0, 1)
    assert _filas(db, "SELECT nif, lote_id FROM adjudicaciones") == [("B99999997", None)]


# ── Documentos ───────────────────────────────────────────────────────────────

_CON_PLIEGOS = {
    "id": "N1",
    "documentos": [("legal", "https://x/pcap.pdf"), ("technical", "https://x/ptt.pdf")],
}


def test_runner_persiste_metadatos_de_documentos_sin_duplicar_al_reingerir(db):
    for _ in range(2):
        run_connector(FakeConnector(_CON_PLIEGOS, {"id": "N2"}))

    assert _filas(
        db, "SELECT licitacion_id, tipo, uri, status FROM documentos ORDER BY tipo, id"
    ) == [
        ("fake:N1", "legal", "https://x/pcap.pdf", "pending"),
        ("fake:N1", "technical", "https://x/ptt.pdf", "pending"),
    ]


def test_runner_documentos_persist_failure_no_aborta_el_run(db, monkeypatch):
    monkeypatch.setattr(
        DocumentosRepository, "upsert_meta_batch", MagicMock(side_effect=RuntimeError("BD caída"))
    )

    result = run_connector(FakeConnector(_CON_PLIEGOS))

    assert result.nuevas == 1
    assert _filas(db, "SELECT id_externo FROM licitaciones") == [("fake:N1",)]
    assert _filas(db, "SELECT uri FROM documentos") == []


# ── TED: helpers de mapeo ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ({"hun": ["Magyar cím"], "spa": ["Título"], "eng": ["Title"]}, "Título"),
        ({"eng": ["English"]}, "English"),
        ({"deu": ["Deutsch"]}, "Deutsch"),
        ("plano", "plano"),
        # Lo que XML no admite no se guarda: ninguna exportación podría escribirlo.
        ({"spa": ["Servicio\x0bde nube"]}, "Servicio de nube"),
        (None, None),
    ],
)
def test_first_lang_prefiere_spa(valor, esperado):
    assert _first_lang(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(["ESP", "ESP", "ES703", "ES704"], "ES703"), (["ESP"], None), (None, None)],
)
def test_nuts_provincial_ignora_pais(valor, esperado):
    assert _nuts_provincial(valor) == esperado


@pytest.mark.parametrize(
    ("url", "esperada"),
    [
        # Sin esquema: ~1 de cada 10 valores llega así.
        (
            "www.contractaciopublica.cat/ca/detall/9",
            "https://www.contractaciopublica.cat/ca/detall/9",
        ),
        # Query string basta aunque la ruta sea corta.
        ("https://x.es/p?id=7", "https://x.es/p?id=7"),
        # Raíces e idioma suelto: no identifican expediente ni perfil.
        ("https://seuelectronica.diba.cat/", None),
        ("https://portalcontratacion.navarra.es/es/", None),
        ("   ", None),
    ],
)
def test_usable_url_normaliza_y_filtra(url, esperada):
    assert _usable_url(url) == esperada


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({"internal-identifier-proc": ["EXP-1"], "internal-identifier-lot": ["L1"]}, "EXP-1"),
        # RTVM, 752237-2026: el BT-22 solo viene en el lote.
        ({"internal-identifier-lot": ["2026-0443-ING"]}, "2026-0443-ING"),
        ({"internal-identifier-lot": ["EXP-2", " EXP-2 "]}, "EXP-2"),
        # Lotes con expedientes distintos: no hay uno del procedimiento que elegir.
        ({"internal-identifier-lot": ["EXP-2-L1", "EXP-2-L2"]}, None),
        ({}, None),
    ],
)
def test_ted_el_expediente_cae_al_del_lote_si_falta_el_del_procedimiento(campos, esperado):
    assert _expediente(campos) == esperado


# ── TED: parse ───────────────────────────────────────────────────────────────

_PDF = "https://ted.europa.eu/es/notice/371218-2026/pdf"
_CATALUNYA = "https://contractaciopublica.cat/ca/perfils-contractant/detall/12628397"
_DEEPLINK = (
    "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion"
    "&idEvl=QGM1HX7Wxp16nTs9LZ9RhQ%3D%3D"
)
_ID_EVL = "QGM1HX7Wxp16nTs9LZ9RhQ=="


def test_ted_parse_contract_notice():
    parsed = parsear_ted({"estimated-value-proc": "4562500"})

    lic = parsed.licitacion
    assert lic.id_externo == "ted:371218-2026"
    assert lic.fuente == "ted"
    assert lic.estado == "PUB"
    assert lic.organo_contratacion == "Servicio Andaluz de Salud"
    assert lic.cpv == "72000000"
    assert lic.importe == 4562500.0
    assert lic.fecha_publicacion == "2026-06-01"
    assert lic.fecha_limite == "2026-06-17"
    assert lic.nuts_code == "ES618"
    assert lic.url == _PDF
    assert "SAP" in (lic.tecnologia or "")  # detectado en la descripción
    assert parsed.adjudicaciones == []


def test_ted_una_fecha_que_no_existe_queda_sin_informar():
    lic = parsear_ted(
        {
            "deadline-receipt-tender-date-lot": ["2026-06-31+02:00"],
            "contract-duration-start-date-lot": ["2026-07-01+02:00"],
            "contract-duration-end-date-lot": ["2027-02-29+01:00"],
            "duration-period-value-lot": ["INF"],
            "duration-period-unit-lot": ["month"],
        }
    ).licitacion

    assert (lic.fecha_limite, lic.fecha_inicio, lic.fecha_fin) == (None, "2026-07-01", None)
    assert (lic.duracion_valor, lic.duracion_unidad) == (None, None)


def test_ted_sin_plazo_de_ofertas_vale_el_de_pedir_participar():
    """Un restringido o un SDA solo publica ese (895051-2026 cierra así)."""
    lic = parsear_ted(
        {
            "deadline-receipt-tender-date-lot": None,
            "deadline-receipt-request-date-lot": ["2030-12-23+01:00"],
        }
    ).licitacion

    assert lic.fecha_limite == "2030-12-23"
    assert {"deadline-receipt-request-date-lot", "procedure-type"} <= set(_FIELDS)


def test_ted_parse_award_notice_crea_adjudicacion():
    parsed = parsear_ted(
        {
            "notice-type": "can-standard",
            "winner-name": {"spa": ["Minsait Sistemas S.A."]},
            "result-value-notice": "3900000",
        }
    )

    assert parsed.licitacion.estado == "RES"
    (adj,) = parsed.adjudicaciones
    assert adj.nombre == "Minsait Sistemas S.A."
    assert adj.importe_adjudicado == 3900000.0
    assert adj.licitacion_id == "ted:371218-2026"


def test_ted_parse_tipo_desconocido_descarta():
    assert parsear_ted({"notice-type": "brin-eeig"}) is None  # registro de entidades


@pytest.mark.parametrize(
    ("campos", "url"),
    [
        pytest.param({"document-url-lot": [_DEEPLINK]}, _DEEPLINK, id="pliegos-del-comprador"),
        pytest.param(
            {"document-url-lot": [_CATALUNYA, _DEEPLINK]}, _DEEPLINK, id="prefiere-placsp"
        ),
        # La home de la plataforma no acerca al pliego: mejor el PDF del anuncio.
        pytest.param(
            {"document-url-lot": ["https://www.contratacion.euskadi.eus"]}, _PDF, id="raiz"
        ),
        pytest.param({"document-restricted-url-lot": [_CATALUNYA]}, _CATALUNYA, id="restringido"),
    ],
)
def test_ted_url(campos, url):
    assert parsear_ted(campos).licitacion.url == url


# TED antepone país y CPV al BT-21 en `notice-title`: con ese prefijo la fila no
# colapsaría nunca con la de PLACSP del mismo contrato.
_PREFIJO_CPV_72 = (
    "España \u2013 Servicios TI: consultoría, desarrollo de software, Internet y apoyo \u2013 "
)


@pytest.mark.parametrize(
    ("campos", "titulo"),
    [
        pytest.param(
            {
                "notice-title": {"spa": _PREFIJO_CPV_72 + "Contratación de CPD"},
                "title-proc": {"spa": "Contratación de los servicios de CPD"},
            },
            "Contratación de los servicios de CPD",
            id="bt21",
        ),
        # Solo se cortan los dos primeros tramos; el guion corto del título real queda.
        pytest.param(
            {"notice-title": {"spa": [_PREFIJO_CPV_72 + "Suministro de licencias - Lote 1"]}},
            "Suministro de licencias - Lote 1",
            id="recorta-el-prefijo",
        ),
        pytest.param(
            {"notice-title": {"spa": ["Servicio de soporte - Lote 1 - Hospital del Mar"]}},
            "Servicio de soporte - Lote 1 - Hospital del Mar",
            id="guion-corto-no-es-prefijo",
        ),
        pytest.param({"notice-title": None}, "TED 371218-2026", id="sin-titulo"),
    ],
)
def test_ted_titulo(campos, titulo):
    assert parsear_ted(campos).licitacion.titulo == titulo


@pytest.mark.parametrize(
    ("cpvs", "tecnologia"),
    [(["79000000", "72000000"], "DESARROLLO,SAP"), (["32000000"], "DESARROLLO")],
)
def test_ted_sap_a_secas_conserva_su_etiqueta_solo_con_cpv_de_ti(cpvs, tecnologia):
    """Aviso real 748198-2026 (SEPE). Cuentan todos los CPV."""
    titulo = "Servicios de desarrollo de aplicaciones informáticas sobre SAP para el SEPE"
    parsed = parsear_ted(
        {"description-proc": None, "title-proc": {"spa": titulo}, "classification-cpv": cpvs}
    )

    assert parsed.licitacion.tecnologia == tecnologia


def test_ted_la_etiqueta_del_cpv_ya_no_etiqueta_tecnologia():
    """La etiqueta de CPV 72000000 dice «desarrollo de software»."""
    titulo = "Mantenimiento del centro de proceso de datos"
    # El prefijo sí casaba: sin esto el test pasaría por el motivo equivocado.
    assert "DESARROLLO" in matches_technology(_PREFIJO_CPV_72 + titulo)[1]

    parsed = parsear_ted(
        {
            "description-proc": None,
            "notice-title": {"spa": _PREFIJO_CPV_72 + titulo},
            "title-proc": {"spa": titulo},
        }
    )

    assert "DESARROLLO" not in (parsed.licitacion.tecnologia or "")


@pytest.mark.parametrize(
    ("campos", "referencias"),
    [
        pytest.param(
            {
                "internal-identifier-proc": " 2025/ETSAE0906/00006072E ",
                "document-url-lot": [_CATALUNYA, _DEEPLINK],
            },
            {"expediente": "2025/ETSAE0906/00006072E", "id_evl": _ID_EVL},
            id="bt22-e-idevl",
        ),
        pytest.param(
            {"internal-identifier-proc": ["EXP-9"], "document-restricted-url-lot": _DEEPLINK},
            {"expediente": "EXP-9", "id_evl": _ID_EVL},
            id="lista-y-acceso-restringido",
        ),
        pytest.param(
            {"procedure-identifier": " DF345A38-27DA-4E29-B988-94B237A04DE5 "},
            {"procedimiento": "df345a38-27da-4e29-b988-94b237a04de5"},
            id="bt04-en-minusculas",
        ),
        pytest.param({}, None, id="ninguna"),
    ],
)
def test_ted_referencias_cruzadas(campos, referencias):
    connector = TedConnector()
    parsear_ted(campos, connector)

    esperadas = {"ted:371218-2026": ReferenciaCruzada(**referencias)} if referencias else {}
    assert connector.referencias_cruzadas() == esperadas


def test_ted_pide_a_la_api_el_titulo_y_las_referencias_del_comprador():
    assert {
        "title-proc",
        "internal-identifier-proc",
        "internal-identifier-lot",
        "procedure-identifier",
    } <= set(_FIELDS)


def test_ted_query():
    connector = TedConnector(cpv_families=("48", "72"))
    q = connector._build_query("20260101")
    assert "place-of-performance IN (ESP)" in q
    assert "publication-date >= 20260101" in q
    assert "classification-cpv IN (48*)" in q and "classification-cpv IN (72*)" in q

    assert connector.new_cursor() is None  # sin fetch no avanza


# ── TED: solapamiento del cursor ─────────────────────────────────────────────
#
# TED no termina de indexar el día D antes de que aparezcan avisos de D+1: sin
# retroceder desde el máximo visto, lo pendiente de D no se consultaría nunca.


class _SesionTed:
    """API TED de mentira: aplica el `publication-date >= YYYYMMDD` y pagina."""

    def __init__(self, *avisos: tuple[str, str]):
        self.notices = [
            {
                "publication-number": numero,
                "publication-date": f"{fecha}+02:00",
                "notice-type": "cn-standard",
                "notice-title": {"spa": f"Aviso {numero}"},
            }
            for numero, fecha in avisos
        ]
        self.queries: list[str] = []

    def post(self, url, json, timeout):
        self.queries.append(json["query"])
        match = re.search(r"publication-date >= (\d{4})(\d{2})(\d{2})", json["query"])
        assert match is not None, json["query"]
        desde = "-".join(match.groups())
        vivos = [n for n in self.notices if n["publication-date"][:10] >= desde]
        page, limit = json["page"], json["limit"]
        return respuesta(
            {"notices": vivos[(page - 1) * limit : page * limit], "totalNoticeCount": len(vivos)}
        )


_CURSOR = {"last_seen_updated": "2026-06-20"}
_AL_DIA = ("222222-2026", "2026-06-20")
# TED lo indexa tarde: su fecha es anterior al watermark que dejó el run previo.
_TARDIO = ("111111-2026", "2026-06-12")


def _fetch_ids(connector):
    return [raw.natural_id for raw in connector.fetch(_CURSOR)]


def test_ted_solapamiento_recupera_avisos_indexados_tarde_sin_retroceder_el_cursor():
    session = _SesionTed(_TARDIO, _AL_DIA)
    connector = TedConnector(session=session)

    assert _fetch_ids(connector) == [_TARDIO[0], _AL_DIA[0]]
    assert "publication-date >= 20260606" in session.queries[0]  # 20-jun menos 14 días
    assert connector.new_cursor() == _CURSOR


def test_ted_sin_solapamiento_pierde_el_aviso_tardio():
    connector = TedConnector(session=_SesionTed(_TARDIO, _AL_DIA), overlap_days=0)

    assert _fetch_ids(connector) == [_AL_DIA[0]]


def test_ted_solapamiento_cubre_varias_paginas(monkeypatch):
    monkeypatch.setattr("scraper.connectors.ted._PAGE_PAUSE_S", 0)
    avisos = [(f"{i:06d}-2026", "2026-06-19") for i in range(100)]

    vistos = _fetch_ids(TedConnector(session=_SesionTed(*avisos, _TARDIO)))

    assert len(vistos) == 101
    assert _TARDIO[0] in vistos


def test_ted_desde_sigue_sobreescribiendo_since():
    """`main()` sustituye `_since` para `--desde`: el solapamiento no se aplica encima."""
    session = _SesionTed(_TARDIO)
    connector = TedConnector(session=session)
    connector._since = lambda cursor: "20260101"

    assert _fetch_ids(connector) == [_TARDIO[0]]
    assert "publication-date >= 20260101" in session.queries[0]


@pytest.mark.parametrize(
    "valor",
    [
        "2026-06-20",
        "2026-06-20 00:00:00+00:00",
        "20260620",
        date(2026, 6, 20),
        datetime(2026, 6, 20, 9, 30, tzinfo=UTC),
    ],
)
def test_ted_since_tolera_los_formatos_del_cursor(valor):
    assert TedConnector(overlap_days=5)._since({"last_seen_updated": valor}) == "20260615"


def test_ted_una_fecha_posterior_a_hoy_no_mueve_el_cursor():
    connector = TedConnector(session=_SesionTed(("333333-2026", "2099-12-31"), _AL_DIA))

    assert _fetch_ids(connector) == ["333333-2026", _AL_DIA[0]]
    assert connector.new_cursor() == _CURSOR


@pytest.mark.parametrize(
    "cursor",
    [None, {"last_seen_updated": "no-es-una-fecha"}, {"last_seen_updated": "2099-12-31"}],
)
def test_ted_since_sin_cursor_legible_cae_al_lookback(cursor):
    esperado = (datetime.now(UTC).date() - timedelta(days=30)).strftime("%Y%m%d")

    assert TedConnector(default_lookback_days=30)._since(cursor) == esperado


# ── Hook post-ingesta ────────────────────────────────────────────────────────


def test_post_ingestion_scopes_resolution_to_its_own_source(monkeypatch):
    """Sin acotar, 112 avisos de TED arrancaban un barrido del millón de filas
    pendientes de PSCP y el step moría antes de los pasos de detrás."""
    pasos = {
        destino: MagicMock()
        for destino in (
            "services.entity_resolution.resolve_all_unlinked",
            "services.dedupe.detect_duplicates",
            "services.contract_events.derive_new_events",
            "db.cache_signal.signal_cache_invalidation",
        )
    }
    for destino, doble in pasos.items():
        monkeypatch.setattr(destino, doble)

    base._post_ingestion("ted")

    resolver, dedupe, eventos, cache = pasos.values()
    resolver.assert_called_once_with(
        fuente="ted", scope_fuente="ted", resume=True, time_budget_s=HOOK_TIME_BUDGET_S
    )
    dedupe.assert_called_once_with(fuente="ted")
    eventos.assert_called_once_with()
    cache.assert_called_once_with()


class _LogQueApunta:
    """Sustituye al logger del runner y apunta cada evento en ``traza``."""

    def __init__(self) -> None:
        self.traza: list[tuple[str, dict[str, object]]] = []

    def info(self, evento: str, **campos: object) -> None:
        self.traza.append((evento, campos))

    warning = info

    def debug(self, evento: str, **campos: object) -> None:
        pass


_PASOS = {
    "empresas": "services.entity_resolution.resolve_all_unlinked",
    "dedupe": "services.dedupe.detect_duplicates",
    "dedupe_revision": "services.dedupe_revision.resolver_cola",
    "dedupe_republicaciones": "services.dedupe.detect_republicaciones",
    "dedupe_referencias": "services.dedupe.detect_duplicados_por_referencia",
    "dedupe_marcas_que_tapan": "services.dedupe.retirar_marcas_que_tapan",
    "dedupe_marcas_reciprocas": "services.dedupe.retirar_marcas_reciprocas",
    "documentos": None,  # lo da el conector, no un módulo
    "eventos_contrato": "services.contract_events.derive_new_events",
}


def _cierre_trazado(monkeypatch, *, roto: str | None = None):
    """``_post_ingestion`` con cada paso doblado; devuelve la traza intercalada.

    Los pasos apuntan ``("llamada", {"paso": ...})`` en la misma lista que el
    log, así que la traza dice también si el ``empieza`` sale antes del paso.
    """
    log = _LogQueApunta()
    monkeypatch.setattr(base, "log", log)

    def paso(nombre: str):
        def _f(*a: object, **kw: object) -> None:
            log.info("llamada", paso=nombre)
            if nombre == roto:
                raise RuntimeError(f"{nombre} roto")

        return _f

    for nombre, destino in _PASOS.items():
        if destino:
            monkeypatch.setattr(destino, paso(nombre))
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)
    monkeypatch.setattr("services.dedupe.dedupe_run_failed_total", MagicMock())

    base._post_ingestion(
        "pscp",
        referencias={"pscp:1": ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")},
        completar_documentos=paso("documentos"),
    )
    return log.traza


def test_el_cierre_del_lote_deja_en_el_log_cuanto_dura_cada_paso(monkeypatch):
    """Cada paso se anuncia **antes** de correr: si Actions mata el proceso, el
    último ``empieza`` sin su ``termina`` señala al culpable."""
    traza = _cierre_trazado(monkeypatch)

    assert [(evento, campos["paso"]) for evento, campos in traza] == [
        (evento, paso)
        for paso in _PASOS
        for evento in ("connector_paso_empieza", "llamada", "connector_paso_termina")
    ]
    terminados = [campos for evento, campos in traza if evento == "connector_paso_termina"]
    assert all(c["ok"] is True and c["source"] == "pscp" for c in terminados)
    assert all(isinstance(c["duracion_s"], float) and c["duracion_s"] >= 0 for c in terminados)


def test_un_paso_roto_se_cronometra_como_fallido_y_el_cierre_sigue(monkeypatch):
    traza = _cierre_trazado(monkeypatch, roto="dedupe")

    terminados = {c["paso"]: c["ok"] for evento, c in traza if evento == "connector_paso_termina"}
    assert terminados == {paso: paso != "dedupe" for paso in _PASOS}
    # El cronómetro no se traga la excepción: el fail-open de siempre la avisa.
    assert (
        "connector_dedupe_failed",
        {"source": "pscp", "error": "dedupe roto", "exc_info": True},
    ) in traza


def test_el_cierre_pasa_el_inicio_de_la_pasada_a_las_republicaciones(monkeypatch):
    """Sin cursor, la primera pasada no puede encolar la fuente entera."""
    for destino in filter(None, _PASOS.values()):
        monkeypatch.setattr(destino, MagicMock())
    republicaciones = MagicMock()
    monkeypatch.setattr(_PASOS["dedupe_republicaciones"], republicaciones)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", MagicMock())

    base._post_ingestion("pscp", extraidas_desde="2026-11-07T06:00:00+00:00")

    republicaciones.assert_called_once_with(
        fuente="pscp", sin_cursor_desde="2026-11-07T06:00:00+00:00"
    )


def test_el_paso_de_documentos_se_cronometra_tambien_fuera_del_cierre(monkeypatch):
    """PSCP lo corre antes del cierre (``completar_documentos_primero``)."""
    log = _LogQueApunta()
    monkeypatch.setattr(base, "log", log)

    base._completar_documentos("pscp", MagicMock(side_effect=RuntimeError("plataforma caída")))

    assert [evento for evento, _ in log.traza] == [
        "connector_paso_empieza",
        "connector_paso_termina",
        "connector_completar_documentos_failed",
    ]
    assert log.traza[1][1]["ok"] is False
