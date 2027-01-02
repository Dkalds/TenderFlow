"""Documentos de los portales que su feed no trae (``scraper.documentos_plataforma``).

El expediente de PLACSP que enlaza un aviso TED lo ingiere el propio conector:
``tests/test_placsp_esperadas_por_ted.py``. Los JSON y el HTML de ``tests/fixtures/{pscp,
andalucia,navarra}`` son recortes de respuestas reales. En la PSCP,
``detall_publicacio_expedient.json`` cita el anuncio TED 675385-2026;
``fase_formalitzacio.json`` es la última fase de un expediente cerrado, que es la que
guarda ``licitaciones.url``, y ``fase_anunci.json`` la del anuncio que enlaza su
``navegacioFases``.

Los tests unitarios doblan red y BD; los ``test_integration_*`` van contra Postgres.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pybreaker
import pytest
from psycopg import errors as pg_errors

import scraper.document_fetcher as df
import scraper.documentos_plataforma as dp
from db.database import connect, connect_read
from db.repositories import dedupe as dedupe_repo
from db.repositories.documentos import DocumentosRepository
from db.upsert import (
    CondicionesCodice,
    CondicionesDeAviso,
    DocumentoReferencia,
    Licitacion,
    UpsertResult,
    guardar_condiciones_de_avisos,
    upsert_licitaciones_with_history,
)
from scraper.connectors import base, pscp, ted
from scraper.connectors.placsp import PlacspAtomConnector, PlacspBulkConnector
from scraper.connectors.placsp_agregadas import (
    URL_SINDICACION_1044,
    PlacspAgregadasConnector,
    PlacspAgregadasHistorico,
)
from scraper.pscp_anuncio import leer_anuncio
from scraper.resilience import breaker_para_host, breaker_para_url
from services.condiciones_oficiales import condiciones_oficiales
from services.dedupe import (
    ReferenciaCruzada,
    RepublicacionesTed,
    marcar_republicaciones_ted,
    reemparejar_ted_por_id_evl,
    retirar_marcas_que_tapan,
)
from shared.object_store import document_blob_key

_FIXTURES = Path(__file__).parent / "fixtures"

# PSCP
_DETALLE_PSCP = (_FIXTURES / "pscp" / "detall_publicacio_expedient.json").read_bytes()
_FORMALITZACIO = (_FIXTURES / "pscp" / "fase_formalitzacio.json").read_bytes()
_ANUNCI = (_FIXTURES / "pscp" / "fase_anunci.json").read_bytes()
_ANUNCI_CON_LOTES = (_FIXTURES / "pscp" / "anunci_lots.json").read_bytes()
_WEB_PSCP = "https://contractaciopublica.cat/ca/detall-publicacio"
_API_PSCP = "https://contractaciopublica.cat/portal-api/detall-publicacio-expedient"
_EXPEDIENTE_PSCP = "fcd0edf9-2bd9-4f2e-9924-24b8627a96de"
_EXPEDIENTE_CERRADO = "5f414a80-c061-48ab-b865-8cc23e05e3af"
_FICHA_PSCP = f"{_WEB_PSCP}/{_EXPEDIENTE_PSCP}/300885821"
_FICHA_CERRADA = f"{_WEB_PSCP}/{_EXPEDIENTE_CERRADO}/300751065"

# Andalucía
_DETALLE_ANDALUCIA = (_FIXTURES / "andalucia" / "expediente_1036313.json").read_bytes()
_BUSQUEDA_ANDALUCIA = (_FIXTURES / "andalucia" / "busqueda_contr_2026_185738.json").read_bytes()
_APL_JUNTA = "https://www.juntadeandalucia.es/haciendayadministracionpublica/apl"
_FICHA_ANDALUCIA = (
    f"{_APL_JUNTA}/pdc_sirec/perfiles-licitaciones/detalle-licitacion.jsf?idExpediente=1036313"
)
_DESCARGA_JUNTA = f"{_APL_JUNTA}/pdc_sirec_documentacion/rest/descargar/documento/"
_PERFIL_JUNTA = (
    f"{_APL_JUNTA}/pdc_sirec/perfiles-licitaciones/"
    "detalle-perfil.jsf?perfilContratante=EICE13&organismo=CEHYFE"
)
_PETICION_1036313 = (dp._API_ANDALUCIA, {"query": {"match": {"_id": "1036313"}}})

# Navarra
_COD_NAVARRA = "2611161058079F239BBD"  # pragma: allowlist secret -- código público del anuncio
_SICP = "https://hacienda.navarra.es/sicpportal"
_FICHA_NAVARRA = f"{_SICP}/mtoAnunciosModalidad.aspx?cod={_COD_NAVARRA}"
_ANUNCIO_NAVARRA = (_FIXTURES / "navarra" / f"anuncio_{_COD_NAVARRA}.html").read_bytes()
_DESCARGA_NAVARRA = f"{_SICP}/mtoGeneraDocumento.aspx?DOA={_COD_NAVARRA}&DOL="

_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="

_completar_pscp = partial(dp.completar_documentos_pscp, pausa_s=0)
_completar_andalucia = partial(dp.completar_documentos_andalucia, pausa_s=0)
_completar_en_origen = partial(dp.completar_pliegos_ted_en_origen, pausa_s=0)


class _Portal:
    """Un portal doblado: apunta cada petición (``url``, o ``(url, cuerpo)`` si lleva JSON).

    Contesta *respuesta*: unos bytes, un error o, si depende de la URL, una función.
    """

    def __init__(self, respuesta: Any) -> None:
        self.respuesta = respuesta
        self.pedidas: list[Any] = []
        #: ``(host, timeout_s)`` de cada petición, cuando el portal suple a ``dp._obtener``.
        self.topes: list[tuple[str | None, float | None]] = []

    def __call__(
        self,
        url: str,
        cuerpo: bytes | None = None,
        *,
        host: str | None = None,
        timeout_s: float | None = None,
    ) -> bytes:
        self.pedidas.append(url if cuerpo is None else (url, json.loads(cuerpo)))
        self.topes.append((host, timeout_s))
        respuesta = self.respuesta(url) if callable(self.respuesta) else self.respuesta
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


def _expediente_cerrado(formalitzacio: Any = None, anunci: Any = None) -> _Portal:
    """La PSCP con las dos publicaciones del expediente cerrado."""
    por_publicacion = {
        "300751065": formalitzacio or json.loads(_FORMALITZACIO),
        "300719618": anunci or json.loads(_ANUNCI),
    }
    return _Portal(lambda url: json.dumps(por_publicacion[url.rsplit("/", 1)[-1]]).encode())


def _reloj(*instantes: float) -> Any:
    restantes = iter(instantes)
    return lambda: next(restantes)


# ── Anuncio TED ──────────────────────────────────────────────────────────────


def test_anuncio_ted_es_el_pdf_del_aviso_con_identidad_estable():
    ref = dp.referencia_anuncio_ted("ted:678766-2026")

    assert ref == DocumentoReferencia(
        tipo="additional",
        uri="https://ted.europa.eu/es/notice/678766-2026/pdf",
        filename="Anuncio TED 678766-2026.pdf",
        source_hash="ted-678766-2026",
    )
    # El hash es un token válido para el almacén: si no, la clave sería la de reserva.
    assert document_blob_key(ref.source_hash, fallback="sha") == "documentos/ted-678766-2026"


@pytest.mark.parametrize(
    "id_externo", ["2026/ABC", "pscp:2026/1", "ted:", "ted:678766", "ted:../../x-2026"]
)
def test_sin_numero_de_publicacion_valido_no_hay_anuncio(id_externo):
    assert dp.numero_publicacion_ted(id_externo) is None
    assert dp.referencia_anuncio_ted(id_externo) is None


@pytest.mark.parametrize(
    ("oficiales", "numeros"),
    [
        pytest.param(
            [
                {"url": "https://ted.europa.eu/en/notice/-/detail/675385-2026"},
                {"url": "https://ted.europa.eu/es/notice/675385-2026/pdf"},
                {"url": "https://ted.europa.eu/es/notice/-/detail/12-2026"},
                {"url": "https://www.boe.es/notice/1-2026"},
                {"url": None},
                None,
            ],
            ["675385-2026", "12-2026"],
            id="en-cualquier-forma-de-enlace-y-sin-repetir",
        ),
        pytest.param([], [], id="sin-ninguna"),
        pytest.param(None, [], id="sin-el-campo"),
    ],
)
def test_los_anuncios_ted_de_una_ficha_son_los_de_sus_publicaciones_oficiales(oficiales, numeros):
    """Los textos de la ficha no cuentan: pueden nombrar el aviso de otro contrato."""
    publicacion = {
        "publicacionsOficials": oficiales,
        "dadesBasiquesPublicacio": {
            "denominacio": {"text": "Continuació de https://ted.europa.eu/es/notice/99-2026/pdf"}
        },
    }

    assert dp.numeros_ted_citados(publicacion) == numeros


# ── La ficha de cada portal ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("url", "api"),
    [
        (_FICHA_PSCP, f"{_API_PSCP}/{_EXPEDIENTE_PSCP}/300885821"),
        (None, None),
        ("", None),
        # El BT-15 de los avisos TED catalanes: el perfil del comprador, no el expediente.
        ("https://contractaciopublica.cat/ca/perfils-contractant/detall/5281352", None),
        ("https://contractaciopublica.gencat.cat/perfil/TB", None),
        (f"https://evil.example/ca/detall-publicacio/{_EXPEDIENTE_PSCP}/1", None),
    ],
)
def test_url_api_de_la_ficha_de_una_publicacion_pscp(url, api):
    assert dp.url_api_pscp(url) == api


@pytest.mark.parametrize(
    ("url", "expediente"),
    [
        (_FICHA_ANDALUCIA, "1036313"),
        # La ficha nueva, a la que la web redirige la vieja.
        (
            f"{_APL_JUNTA}/pdc-front-publico/perfiles-licitaciones/"
            "detalle-licitacion?idExpediente=1036313",
            "1036313",
        ),
        (None, None),
        ("https://www.juntadeandalucia.es/temas/contratacion-publica.html", None),
        (
            "https://www.juntadeandalucia.es/x/detalle-licitacion.jsf?idExpediente=1036313/../1",
            None,
        ),
        (
            "https://www.juntadeandalucia.es/x/detalle-licitacion.jsf?idExpediente=1&idExpediente=2",
            None,
        ),
        ("https://evil.example/x/detalle-licitacion.jsf?idExpediente=1036313", None),
    ],
)
def test_id_expediente_de_la_ficha_de_la_junta(url, expediente):
    assert dp.id_expediente_andalucia(url) == expediente


@pytest.mark.parametrize(
    ("url", "codigo"),
    [
        (_FICHA_NAVARRA, _COD_NAVARRA),
        (None, None),
        ("www.contrataciones.navarra.es", None),
        (f"{_SICP}/mtoAnunciosModalidad.aspx", None),
        (f"{_SICP}/mtoAnunciosModalidad.aspx?cod=../../x", None),
        (f"{_SICP}/mtoFichaEntidad.aspx?Cod=8379", None),
        (f"https://otro.example/sicpportal/mtoAnunciosModalidad.aspx?cod={_COD_NAVARRA}", None),
    ],
)
def test_codigo_del_anuncio_de_navarra(url, codigo):
    assert dp.codigo_anuncio_navarra(url) == codigo


@pytest.mark.parametrize(
    ("leer", "ajena", "ficha", "respuesta", "peticion", "documentos"),
    [
        pytest.param(
            dp.documentos_de_pscp,
            "https://contractaciopublica.cat/ca/inici",
            _FICHA_PSCP,
            _DETALLE_PSCP,
            f"{_API_PSCP}/{_EXPEDIENTE_PSCP}/300885821",
            5,
            id="pscp",
        ),
        pytest.param(
            dp.documentos_de_andalucia,
            "https://ted.europa.eu/x",
            _FICHA_ANDALUCIA,
            _DETALLE_ANDALUCIA,
            _PETICION_1036313,
            3,
            id="andalucia",
        ),
        pytest.param(
            dp.documentos_de_navarra,
            "www.contrataciones.navarra.es",
            _FICHA_NAVARRA,
            _ANUNCIO_NAVARRA,
            _FICHA_NAVARRA,
            2,
            id="navarra",
        ),
    ],
)
def test_solo_se_pide_lo_que_es_una_ficha_del_portal(
    leer, ajena, ficha, respuesta, peticion, documentos
):
    portal = _Portal(respuesta)

    assert leer(ajena, obtener=portal) is None
    assert portal.pedidas == []

    leido = leer(ficha, obtener=portal)
    assert portal.pedidas == [peticion]
    assert len(getattr(leido, "documentos", leido)) == documentos


# ── PSCP ─────────────────────────────────────────────────────────────────────


def test_detalle_pscp_mapea_los_apartados_a_tipos_y_usa_el_hash_como_identidad():
    detalle = dp.parse_detalle_pscp(json.loads(_DETALLE_PSCP))

    por_nombre = {d.filename: d for d in detalle.documentos}
    assert por_nombre["PCAP.pdf"].tipo == "legal"
    assert por_nombre["PPT.pdf"].tipo == "technical"
    assert por_nombre["Informe de necessitat.pdf"].tipo == "additional"
    # Hash de contenido del PPT que publica el portal, no un secreto.
    huella = "BED412D30394A796A1E7F7C62352C981"  # pragma: allowlist secret
    assert por_nombre["PPT.pdf"].uri == (
        f"https://contractaciopublica.cat/portal-api/descarrega-document/302602166/{huella}"
    )
    assert por_nombre["PPT.pdf"].source_hash == huella
    assert len(detalle.documentos) == 5
    assert detalle.anuncios_ted == ["675385-2026"]


def test_detalle_pscp_descarta_documentos_con_id_o_hash_que_compondrian_otra_ruta():
    docs = [
        {"id": "1/../../x", "hash": "ABCDEF0123456789", "titol": "a"},
        {"id": 7, "hash": "AB/CD", "titol": "b"},
        {"id": 8, "hash": "ABCDEF0123456789", "titol": "  "},
    ]
    publicacion = {"dadesPublicacio": {"altresDocuments": {"docs": docs}}}

    detalle = dp.parse_detalle_pscp({"dades": {"publicacio": publicacion}})

    assert [(d.uri.rsplit("/", 2)[-2], d.filename) for d in detalle.documentos] == [("8", None)]


@pytest.mark.parametrize("datos", [{}, []])
def test_detalle_pscp_sin_publicacion_no_falla(datos):
    assert dp.parse_detalle_pscp(datos) == dp.DetallePscp(documentos=[], anuncios_ted=[])


def test_los_documentos_de_otra_fase_no_entran_como_pliego():
    """El contrato firmado de la formalización, como ``additional``, iría al RAG y a la ficha."""
    assert dp.parse_detalle_pscp(json.loads(_FORMALITZACIO)).documentos == []


def test_un_expediente_cerrado_lee_los_pliegos_de_su_anuncio():
    portal = _expediente_cerrado()

    detalle = dp.documentos_de_pscp(_FICHA_CERRADA, obtener=portal)

    assert portal.pedidas == [
        f"{_API_PSCP}/{_EXPEDIENTE_CERRADO}/300751065",
        f"{_API_PSCP}/{_EXPEDIENTE_CERRADO}/300719618",
    ]
    assert detalle is not None
    assert [(d.tipo, d.filename) for d in detalle.documentos] == [
        ("legal", "SER_NSP_2026_0002-PCAP_diligenciat.pdf"),
        ("technical", "SER_NSP_2026_0002-PPT-diligenciat.pdf"),
        ("additional", "SER_NSP_2026_0002-Informe previ.pdf"),
        ("additional", "SER_NSP_2026_0002-Decret aprovar Plecs_CA.pdf"),
    ]


def test_solo_vale_el_aviso_ted_que_cita_la_ficha_del_anuncio():
    """El de otra fase podría ser el del acuerdo marco, y se marcaría ``confirmed``."""

    def citando(crudo: bytes, numero: str) -> Any:
        datos = json.loads(crudo)
        datos["dades"]["publicacio"]["publicacionsOficials"] = [
            {"tipus": {"text": "DOUE"}, "url": f"https://ted.europa.eu/en/notice/-/detail/{numero}"}
        ]
        return datos

    portal = _expediente_cerrado(
        citando(_FORMALITZACIO, "111111-2026"), citando(_ANUNCI, "222222-2026")
    )

    detalle = dp.documentos_de_pscp(_FICHA_CERRADA, obtener=portal)

    assert detalle is not None and detalle.anuncios_ted == ["222222-2026"]


@pytest.mark.parametrize(
    "fases",
    [
        # Un negociado sin publicidad o un contrato basado en un acuerdo marco no tuvo anuncio.
        pytest.param([], id="sin-anuncio"),
        # Un id que compondría otra ruta no se pide.
        *(
            pytest.param([{"fase": 1000040, "publicacioId": p}], id=f"id-{p}")
            for p in ("1/../../x", "300719618?a=1", "", None, 12345678901234)
        ),
    ],
)
def test_sin_anuncio_valido_en_la_plataforma_no_hay_nada_mas_que_pedir(fases):
    datos = json.loads(_FORMALITZACIO)
    otras = [f for f in datos["navegacioFases"] if f["fase"] != 1000040]
    datos["navegacioFases"] = otras + fases
    portal = _expediente_cerrado(datos)

    detalle = dp.documentos_de_pscp(_FICHA_CERRADA, obtener=portal)

    assert portal.pedidas == [f"{_API_PSCP}/{_EXPEDIENTE_CERRADO}/300751065"]
    assert detalle == dp.DetallePscp(documentos=[], anuncios_ted=[])


# ── Andalucía ────────────────────────────────────────────────────────────────


def _doc_junta(**campos: Any) -> dict[str, Any]:
    return {
        "id": 7,
        "categoria": "Documento adicional",
        "nombre": "Anexo I",
        "sha256": "a" * 64,
        "estado": "Activo",
        **campos,
    }


def _expediente_junta(**campos: Any) -> dict[str, Any]:
    return {
        "numeroExpediente": "CONTR 2026 0000185738",
        "estado": {"codigo": "PUB"},
        "perfilContratante": {"codigo": "EICE13"},
        "documentos": [_doc_junta()],
        **campos,
    }


def _hits(*expedientes: dict[str, Any]) -> dict[str, Any]:
    """La respuesta del buscador con esos expedientes (``_source``)."""
    return {"hits": {"hits": [{"_source": e} for e in expedientes]}}


def test_detalle_andalucia_mapea_las_categorias_y_usa_el_sha256_como_identidad():
    crudo = json.loads(_DETALLE_ANDALUCIA)
    documentos = dp.parse_detalle_andalucia(crudo)

    assert [(d.tipo, d.uri, d.filename) for d in documentos] == [
        (
            "legal",
            f"{_DESCARGA_JUNTA}441311",
            "PCAP - Pliegos de Cláusulas Administrativas Particulares",
        ),
        ("technical", f"{_DESCARGA_JUNTA}441224", "PPT - Pliego de prescripciones técnicas"),
        ("legal", f"{_DESCARGA_JUNTA}441227", "DEUC"),
    ]
    publicados = crudo["hits"]["hits"][0]["_source"]["documentos"]
    assert [d.source_hash for d in documentos] == [doc["sha256"] for doc in publicados]


def test_detalle_andalucia_solo_trae_pliegos_activos_con_forma_valida():
    """Ni versiones sustituidas, ni actas ni adjudicación, ni un id o hash que daría otra ruta."""
    documentos = [
        _doc_junta(),
        _doc_junta(id=8, estado="Inactivo"),
        _doc_junta(id=9, categoria="Acta de la mesa de contratación"),
        _doc_junta(id=10, categoria="Resolución de adjudicación"),
        _doc_junta(id="11/../12"),
        _doc_junta(id=13, sha256="no-es-un-hash"),
        _doc_junta(),  # repetido: un solo documento
    ]

    detalle = dp.parse_detalle_andalucia(_hits({"documentos": documentos}))

    assert [(d.tipo, d.uri) for d in detalle] == [("additional", f"{_DESCARGA_JUNTA}7")]


@pytest.mark.parametrize("datos", [{}, {"hits": {"hits": []}}, {"hits": {"hits": [{}, {}]}}, None])
def test_detalle_andalucia_sin_un_expediente_no_falla(datos):
    assert dp.parse_detalle_andalucia(datos) == []


def test_andalucia_por_expediente_encuentra_el_que_ted_teclea_sin_ceros():
    """Recorte real: el DOUE publica «CONTR 2026 185738» y la Junta «CONTR 2026 0000185738»."""
    portal = _Portal(_BUSQUEDA_ANDALUCIA)

    documentos = dp.documentos_de_andalucia_por_expediente(
        "CONTR 2026 185738", perfil="EICE13", obtener=portal
    )

    # El buscador solo admite `match`: el número va también relleno a diez cifras.
    consulta = {"match": {"numeroExpediente": "CONTR 2026 185738 0000185738"}}
    assert portal.pedidas == [(dp._API_ANDALUCIA, {"query": consulta, "size": 10})]
    # Solo el expediente que casa, no los otros tres que devuelve la búsqueda.
    assert [(d.tipo, d.uri) for d in documentos] == [
        ("legal", f"{_DESCARGA_JUNTA}435839"),
        ("technical", f"{_DESCARGA_JUNTA}435838"),
        ("additional", f"{_DESCARGA_JUNTA}443804"),
    ]


_ENCONTRADO = _expediente_junta()
_DEL_ORGANO = _expediente_junta(numeroExpediente="3/2026")
_DE_2025 = _expediente_junta(numeroExpediente="CONTR 2025 0000185738")
_RESUELTO = _expediente_junta(estado={"codigo": "RES"})


@pytest.mark.parametrize(
    ("expediente", "perfil", "encontrados", "documentos"),
    [
        # Compara sin separadores ni mayúsculas.
        pytest.param("contr 2026 / 185738", None, [_ENCONTRADO], 1, id="barra"),
        pytest.param("CONTR-2026-0000185738", None, [_ENCONTRADO], 1, id="guiones"),
        # «3/2026» lo tiene cada órgano: vale con el perfil del aviso.
        pytest.param("3/2026", "EICE13", [_DEL_ORGANO], 1, id="numeracion-del-organo"),
        # Los pliegos de otro contrato no.
        pytest.param("CONTR 2026 185738", None, [_DE_2025], 0, id="otro"),
        pytest.param("CONTR 2026 185738", None, [_RESUELTO], 0, id="ya-resuelto"),
        pytest.param("CONTR 2026 185738", "COED02", [_ENCONTRADO], 0, id="de-otro-perfil"),
        pytest.param("CONTR 2026 185738", None, [_ENCONTRADO] * 2, 0, id="dos-candidatos"),
        pytest.param("CONTR 2026 185738", None, [], 0, id="ninguno"),
    ],
)
def test_andalucia_por_expediente(expediente, perfil, encontrados, documentos):
    portal = _Portal(json.dumps(_hits(*encontrados)).encode())

    refs = dp.documentos_de_andalucia_por_expediente(expediente, perfil=perfil, obtener=portal)

    assert [d.uri for d in refs] == [f"{_DESCARGA_JUNTA}7"] * documentos


@pytest.mark.parametrize("expediente", ["Contrato de Suministro", "3/2026"])
def test_andalucia_no_busca_un_expediente_que_no_identifica_el_contrato(expediente):
    """Sin número casaría con medio índice; sin perfil, solo vale la numeración corporativa."""
    portal = _Portal(json.dumps(_hits(_DEL_ORGANO)).encode())

    assert dp.documentos_de_andalucia_por_expediente(expediente, obtener=portal) == []
    assert portal.pedidas == []


@pytest.mark.parametrize(
    ("urls", "perfil"),
    [
        ([_PERFIL_JUNTA], "EICE13"),
        (
            [
                "https://www.ceh.junta-andalucia.es/haciendayadministracionpublica/apl/"
                "pdc-front-publico/perfiles-contratantes/detalle?code=capadr02&codeOrganismo=CAPADR"
            ],
            "CAPADR02",
        ),
        (["https://juntadeandalucia.es/temas/perfiles-contratante/detalle/COED02.html"], "COED02"),
        (["https://sirecbkdexp.chap.junta-andalucia.es/liciElec/web/"], None),
        # Un `code=` de otro sitio no es un perfil, ni tapa el de la Junta que va detrás.
        (["https://ted.europa.eu/x?code=abc"], None),
        (["https://ted.europa.eu/x?code=abc", _PERFIL_JUNTA], "EICE13"),
        (["https://www.ajuntadeandalucia.es/detalle?code=abc"], None),
    ],
)
def test_perfil_andalucia_del_enlace_del_aviso(urls, perfil):
    assert dp._perfil_andalucia(urls) == perfil


# ── Navarra ──────────────────────────────────────────────────────────────────


def test_detalle_navarra_lee_la_tabla_de_pliegos():
    """Recorte real del anuncio 0005-CP01-2026-000125, en su ISO-8859."""
    assert dp.parse_detalle_navarra(_ANUNCIO_NAVARRA, _COD_NAVARRA) == [
        DocumentoReferencia(
            tipo="legal",
            uri=f"{_DESCARGA_NAVARRA}1",
            filename="Pliego regulador_20261112111731_CSV.pdf",
            source_hash=f"navarra-{_COD_NAVARRA}-1",
        ),
        DocumentoReferencia(
            tipo="additional",
            uri=f"{_DESCARGA_NAVARRA}2",
            filename="espd-request.zip",
            source_hash=f"navarra-{_COD_NAVARRA}-2",
        ),
    ]


def test_detalle_navarra_solo_toma_las_descargas_de_su_anuncio():
    """Ni el adjunto de otro anuncio, ni un enlace con otra forma, ni lo de fuera de la tabla."""
    otro = "9" * 20
    pagina = f"""<html><body>
      <a href='mtoGeneraDocumento.aspx?DOA={_COD_NAVARRA}&DOL=9' name='Acta.pdf'>fuera</a>
      <table id='tblPliegos'>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={_COD_NAVARRA}&DOL=1'
                   name='SDC_2025_PCT_csv.pdf'>SDC_2025_P(...)</a></td></tr>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={otro}&DOL=1' name='Pliego.pdf'>x</a></td></tr>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={_COD_NAVARRA}&DOL=2&x=../y'>x</a></td></tr>
        <tr><td><a href='https://otro.example/pliego.pdf'>x</a></td></tr>
      </table></body></html>""".encode()

    documentos = dp.parse_detalle_navarra(pagina, _COD_NAVARRA)

    # El nombre entero sale de `name`: el texto del enlace llega cortado.
    assert [(d.tipo, d.uri, d.filename) for d in documentos] == [
        ("technical", f"{_DESCARGA_NAVARRA}1", "SDC_2025_PCT_csv.pdf")
    ]


def test_detalle_navarra_clasifica_por_el_nombre_y_no_por_la_carpeta():
    """En ISO-8859, como lo sirve el portal, y con el `cod` en minúsculas en el enlace."""
    cod = _COD_NAVARRA.lower()
    pagina = f"""<html><head>
      <meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"></head><body>
      <table id='tblPliegos'>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={cod}&DOL=1'
                   name='Pliego/Anexo I modelo de oferta económica.docx'>x</a></td></tr>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={cod}&DOL=2'
                   name='Otros/Prescripciones técnicas.pdf'>x</a></td></tr>
        <tr><td><a href='mtoGeneraDocumento.aspx?DOA={cod}&DOL=3'
                   name='Pliego/Pliego regulador.pdf'>x</a></td></tr>
      </table></body></html>""".encode("iso-8859-15")

    assert [(d.tipo, d.filename) for d in dp.parse_detalle_navarra(pagina, _COD_NAVARRA)] == [
        ("additional", "Anexo I modelo de oferta económica.docx"),
        ("technical", "Prescripciones técnicas.pdf"),
        ("legal", "Pliego regulador.pdf"),
    ]


# ── Del aviso TED al portal de origen ────────────────────────────────────────


@pytest.mark.parametrize(
    ("url", "expediente", "portal"),
    [
        # BT-15 llega a veces sin esquema.
        (_FICHA_NAVARRA.removeprefix("https://"), "CONTR 2026 185738", "navarra"),
        (_FICHA_ANDALUCIA, None, "andalucia"),  # la ficha no necesita BT-22
        (_PERFIL_JUNTA, "CONTR 2026 185738", "andalucia"),
        (_PERFIL_JUNTA, None, None),  # el perfil sin número no identifica nada
        ("https://www.ajuntadeandalucia.es/perfil", "CONTR 2026 185738", None),
        ("https://www.contratacion.euskadi.eus", "CONTR 2026 185738", None),
    ],
)
def test_el_portal_se_reconoce_por_el_enlace_al_expediente_o_por_el_host_de_la_junta(
    url, expediente, portal
):
    encontrado = dp._buscar_en_origen([url], expediente)
    assert (encontrado[0] if encontrado else None) == portal


def test_la_ficha_de_la_junta_que_enlaza_el_aviso_se_pide_por_su_id():
    encontrado = dp._buscar_en_origen([_FICHA_ANDALUCIA], None)
    assert encontrado is not None
    portal = _Portal(_DETALLE_ANDALUCIA)

    documentos = encontrado[1](portal)

    assert portal.pedidas == [_PETICION_1036313]
    assert documentos is not None and len(documentos) == 3


def test_cada_peticion_al_origen_va_al_host_de_su_portal(monkeypatch):
    portal = _Portal(b"")
    monkeypatch.setattr(dp, "_obtener", portal)
    pedir = dp._obtener_con_tope(lambda: 30.0)

    pedir(_FICHA_NAVARRA, None)
    pedir(dp._API_ANDALUCIA, b"{}")

    assert [host for host, _ in portal.topes] == ["hacienda.navarra.es", "www.juntadeandalucia.es"]


@pytest.mark.parametrize(("restante", "conexion"), [(30.0, 10.0), (2.0, 2.0)])
def test_abrir_la_conexion_espera_menos_que_leer(monkeypatch, restante, conexion):
    opciones: dict[str, Any] = {}

    def sin_respuesta(*_args: Any, **kwargs: Any) -> Any:
        opciones.update(kwargs)
        raise ConnectionError("sin respuesta")

    monkeypatch.setattr(dp, "pinned_https_request", sin_respuesta)

    with pytest.raises(ConnectionError):
        dp._obtener(_FICHA_NAVARRA, host="hacienda.navarra.es", timeout_s=restante)

    assert opciones["connect_timeout_seconds"] == conexion
    assert opciones["timeout_seconds"] == restante


def _origen(junta: Any = _BUSQUEDA_ANDALUCIA) -> _Portal:
    """Navarra y la Junta contestando sus recortes reales."""
    return _Portal({dp._API_ANDALUCIA: junta, _FICHA_NAVARRA: _ANUNCIO_NAVARRA}.__getitem__)


def _urls(portal: _Portal) -> list[str]:
    return [p if isinstance(p, str) else p[0] for p in portal.pedidas]


def _fila_ted(numero: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": f"ted:{numero}",
        "url": f"https://ted.europa.eu/es/notice/{numero}/pdf",
        "destino": f"ted:{numero}",
        "url_destino": None,
        **campos,
    }


class _RepoFalso:
    def __init__(self, filas: list[dict[str, Any]]) -> None:
        self.filas = filas
        self.escritos: dict[str, list[DocumentoReferencia]] = {}
        #: Por fila escrita: su ``origen`` y si afirmó traer la lista entera de la fuente.
        self.como: dict[str, tuple[str | None, bool]] = {}
        #: Llamadas a ``upsert_meta_batch``; las filas de ``fallan`` no se escriben.
        self.lotes = 0
        self.fallan: set[str] = set()

    def pscp_para_documentos(self, limit: int, *, dias_cambio: int | None) -> list[dict[str, Any]]:
        return self.filas[:limit]

    def ted_vigentes_sin_documentos(self, limit: int) -> list[str]:
        return [f["id_externo"] for f in self.filas][:limit]

    def andalucia_para_documentos(self, limit: int) -> list[dict[str, Any]]:
        return self.filas[:limit]

    ted_vigentes_sin_pliegos = andalucia_para_documentos

    def upsert_meta(
        self,
        licitacion_id: str,
        refs: list[DocumentoReferencia],
        *,
        origen: str | None = None,
        lista_completa: bool = False,
    ) -> int:
        self.escritos[licitacion_id] = refs
        self.como[licitacion_id] = (origen, lista_completa)
        return len(refs)

    def upsert_meta_batch(
        self,
        docs_por_lic: dict[str, list[DocumentoReferencia]],
        *,
        origen: str | None = None,
        lista_completa: bool = False,
    ) -> dict[str, Exception]:
        self.lotes += 1
        nuevos = {lic: r for lic, r in docs_por_lic.items() if lic not in self.fallan}
        self.escritos |= nuevos
        self.como |= dict.fromkeys(nuevos, (origen, lista_completa))
        return {lic: RuntimeError("roto") for lic in docs_por_lic if lic in self.fallan}


@pytest.fixture()
def repo_falso(monkeypatch):
    def instalar(*filas: dict[str, Any]) -> _RepoFalso:
        repo = _RepoFalso(list(filas))
        monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", lambda: repo)
        monkeypatch.setattr(
            "services.dedupe.marcar_republicaciones_ted", lambda *_a: RepublicacionesTed()
        )
        return repo

    return instalar


def test_los_pliegos_de_un_aviso_ted_salen_del_portal_de_origen(repo_falso):
    """Navarra por la ficha de su pareja; la Junta por el BT-22; el resto no gasta nada."""
    repo = repo_falso()
    agregada = "placsp_agregadas:S7138185I:8379_0005-CP01-2026-000125"
    filas = [
        _fila_ted("797899-2026", destino=agregada, url_destino=_FICHA_NAVARRA),
        _fila_ted("723357-2026", url=_PERFIL_JUNTA),
        _fila_ted("803365-2026"),  # Euskadi: el aviso solo enlaza la portada
    ]
    origenes = {
        "ted:797899-2026": dp.OrigenTed(
            "0005-CP01-2026-000125", ("www.contrataciones.navarra.es",)
        ),
        "ted:723357-2026": dp.OrigenTed("CONTR 2026 185738", (_PERFIL_JUNTA,)),
        "ted:803365-2026": dp.OrigenTed("2026KOES0032", ("https://www.contratacion.euskadi.eus",)),
    }
    portal = _origen()

    resumen = _completar_en_origen(filas, origenes, obtener=portal)

    assert _urls(portal) == [_FICHA_NAVARRA, dp._API_ANDALUCIA]
    # Se escriben en la fila que lee la ficha: la canónica si la hay.
    assert {lic: len(refs) for lic, refs in repo.escritos.items()} == {
        agregada: 2,
        "ted:723357-2026": 3,
    }
    # Solo Navarra da la lista entera: lo que ya no trae, se retira.
    assert repo.como == {agregada: ("navarra", True), "ted:723357-2026": ("andalucia", False)}
    assert (resumen.candidatas, resumen.con_documentos, resumen.referencias) == (2, 2, 5)


def test_dos_avisos_con_la_misma_canonica_piden_el_portal_una_vez(repo_falso):
    repo_falso()
    pareja = {"destino": "placsp_agregadas:X:1", "url_destino": _FICHA_NAVARRA}
    portal = _origen()

    _completar_en_origen(
        [_fila_ted("775188-2026", **pareja), _fila_ted("773412-2026", **pareja)],
        {},
        obtener=portal,
    )

    assert _urls(portal) == [_FICHA_NAVARRA]


def test_un_portal_caido_no_deja_sin_leer_el_otro(repo_falso):
    repo = repo_falso()
    filas = [
        *(_fila_ted(f"{i}-2026", url=_PERFIL_JUNTA) for i in range(1, 8)),
        _fila_ted("797644-2026", url=_FICHA_NAVARRA),
    ]
    origenes = {
        f["id_externo"]: dp.OrigenTed(f"CONTR 2026 {i}0000", ()) for i, f in enumerate(filas)
    }
    portal = _origen(junta=ConnectionError("la Junta no contesta"))

    resumen = _completar_en_origen(filas, origenes, obtener=portal)

    assert _urls(portal) == [dp._API_ANDALUCIA, _FICHA_NAVARRA] + [dp._API_ANDALUCIA] * 4
    assert set(repo.escritos) == {"ted:797644-2026"}
    assert (resumen.fallidas, resumen.con_documentos) == (5, 1)


def test_un_portal_que_no_contesta_no_gasta_el_presupuesto_de_los_demas(repo_falso):
    """Seis pasadas seguidas desde el 2026-12-30: dos esperas de 30 s a Navarra y nada más."""
    repo = repo_falso()
    filas = [
        *(_fila_ted(f"{i}-2026", url=_FICHA_NAVARRA) for i in range(1, 4)),
        _fila_ted("723357-2026", url=_FICHA_ANDALUCIA),
    ]
    ahora = 0.0

    def contestar(url: str) -> Any:
        nonlocal ahora
        ahora += 30.0 if url == _FICHA_NAVARRA else 1.0
        return ConnectionError("sin respuesta") if url == _FICHA_NAVARRA else _DETALLE_ANDALUCIA

    portal = _Portal(contestar)

    resumen = _completar_en_origen(filas, {}, presupuesto_s=60, obtener=portal, reloj=lambda: ahora)

    # Lo que sobra es para Navarra, por si solo falló una ficha; la tercera ya no cabe.
    assert _urls(portal) == [_FICHA_NAVARRA, dp._API_ANDALUCIA, _FICHA_NAVARRA]
    assert set(repo.escritos) == {"ted:723357-2026"}
    assert (resumen.fallidas, resumen.sin_presupuesto) == (2, True)


def test_los_pliegos_en_origen_no_pasan_de_su_presupuesto(repo_falso, monkeypatch):
    repo_falso()
    filas = [_fila_ted(f"{i}-2026", url=_FICHA_NAVARRA, destino=f"d{i}") for i in range(3)]
    portal = _Portal(_ANUNCIO_NAVARRA)
    monkeypatch.setattr(dp, "_obtener", portal)

    resumen = _completar_en_origen(
        filas, {}, presupuesto_s=10, reloj=_reloj(100.0, 100.0, 100.0, 108.0, 108.0, 111.0)
    )

    # Cada petición con lo que queda; la tercera fila ya no se pide.
    assert portal.topes == [("hacienda.navarra.es", 10.0), ("hacienda.navarra.es", 2.0)]
    assert (resumen.candidatas, resumen.sin_presupuesto) == (2, True)
    # Lo que se descarga después: las filas escritas, que no son un contador del log.
    assert resumen.escritas == ["d0", "d1"]
    assert "escritas" not in resumen.as_dict()


# ── Descarga de los pliegos recién registrados ───────────────────────────────


class _RepoDeDescargas:
    """Los pendientes de unas licitaciones y lo que se devuelve a la cola."""

    def __init__(self, pendientes: list[dict[str, Any]]) -> None:
        self.pendientes = pendientes
        self.pedidas: list[tuple[list[str], int]] = []
        self.reencolados: list[int] = []
        self.revalidar: list[dict[str, Any]] = []

    def navarra_para_revalidar(self, *, limit: int, licitaciones: Any) -> list[dict[str, Any]]:
        return self.revalidar[:limit]

    def list_pendientes_de(self, licitacion_ids: Any, limit: int = 60) -> list[dict[str, Any]]:
        self.pedidas.append((list(licitacion_ids), limit))
        return self.pendientes

    def reencolar_escaneado(self, documento_id: int) -> None:
        self.reencolados.append(documento_id)


class _Descargador:
    """Da un estado por documento (o lanza el error) y apunta los que baja."""

    def __init__(self, *estados: str | Exception) -> None:
        self.estados = iter(estados)
        self.bajados: list[int] = []

    def __call__(self, documento: Any) -> str:
        self.bajados.append(documento["id"])
        estado = next(self.estados)
        if isinstance(estado, Exception):
            raise estado
        return estado


@pytest.fixture()
def descargas(monkeypatch):
    def instalar(pendientes: int | list[dict[str, Any]], ocr: str | None = None) -> Any:
        if isinstance(pendientes, int):
            pendientes = [{"id": i, "uri": f"https://x/{i}"} for i in range(1, pendientes + 1)]
        repo = _RepoDeDescargas(pendientes)
        monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", lambda: repo)
        monkeypatch.setattr(df, "ocr_binario", lambda: ocr)
        return repo

    return instalar


def test_los_pliegos_recien_registrados_se_descargan_en_la_misma_pasada(descargas):
    repo = descargas(3)
    descargar = _Descargador("extracted", "error", "unsupported")

    assert dp.descargar_pliegos([], descargar=descargar) == {}
    assert repo.pedidas == []  # sin pliegos nuevos ni se consulta

    resultado = dp.descargar_pliegos(["ted:1-2026", "agregada:2"], descargar=descargar)

    assert repo.pedidas == [(["ted:1-2026", "agregada:2"], 60)]
    assert descargar.bajados == [1, 2, 3]
    assert resultado == {"extracted": 1, "error": 1, "unsupported": 1}


def test_la_revalidacion_respeta_el_tope_y_no_desplaza_descargas(descargas):
    repo = descargas(2)
    repo.revalidar = [{"id": i, "uri": f"https://navarra.es/{i}"} for i in (3, 4, 5)]
    descargar = _Descargador("extracted", "extracted", "extracted")

    dp.descargar_pliegos(["ted:1-2026"], descargar=descargar, limite=3)

    assert descargar.bajados == [1, 2, 3]


_OCR = "/usr/bin/ocrmypdf"


@pytest.mark.parametrize(
    ("ocr", "uri", "estado", "resultado", "reencolados"),
    [
        # ``sin_texto`` es terminal, y sin OCR nadie ha intentado leerlo.
        pytest.param(None, "a.pdf", "sin_texto", "escaneado_para_la_noche", [1], id="sin-ocr"),
        pytest.param(_OCR, "a.pdf", "sin_texto", "sin_texto", [], id="ilegible-con-ocr"),
        pytest.param(_OCR, "a.zip", "extracted", "extracted", [], id="zip-con-ocr"),
    ],
)
def test_un_escaneado_vuelve_a_la_cola_de_la_noche_solo_si_aqui_no_hay_ocr(
    descargas, ocr, uri, estado, resultado, reencolados
):
    repo = descargas([{"id": 1, "uri": f"https://x/{uri}", "filename": None}], ocr)

    assert dp.descargar_pliegos(["ted:1-2026"], descargar=_Descargador(estado)) == {resultado: 1}
    assert repo.reencolados == reencolados


def test_sin_ocr_un_zip_se_deja_entero_para_la_noche(descargas):
    """El extractor se salta las entradas escaneadas de un ZIP y lo da por ``extracted``:
    leído aquí a medias, el lote nocturno ya no lo abriría con OCR."""
    descargas(
        [
            {"id": 1, "uri": "https://x/descarga?DOL=1", "filename": "DOUE/DEUC/espd-request.ZIP"},
            {"id": 2, "uri": "https://x/pliegos.zip?v=2", "filename": None},
            {"id": 3, "uri": "https://x/descarga?DOL=3", "filename": "Pliego.pdf"},
        ]
    )
    descargar = _Descargador("extracted")

    resultado = dp.descargar_pliegos(["ted:1-2026"], descargar=descargar)

    assert descargar.bajados == [3]
    assert resultado == {"zip_para_la_noche": 2, "extracted": 1}


def test_si_no_se_puede_reencolar_el_escaneado_el_resto_sigue(descargas):
    descargas(2).reencolar_escaneado = _Portal(RuntimeError("BD caída"))

    resultado = dp.descargar_pliegos(
        ["ted:1-2026"], descargar=_Descargador("sin_texto", "extracted")
    )

    assert resultado == {"fallo_inesperado": 1, "extracted": 1}


def test_la_descarga_no_pasa_de_su_presupuesto_y_un_fallo_no_corta_el_resto(descargas):
    descargas(4)
    descargar = _Descargador(RuntimeError("PDF que tumba al extractor"), "extracted")

    resultado = dp.descargar_pliegos(
        ["ted:1-2026"],
        presupuesto_s=120,
        descargar=descargar,
        # El inicio y, por documento, cuando se mira el presupuesto y después.
        reloj=_reloj(0.0, 0.0, 5.0, 50.0, 55.0, 130.0, 130.0),
    )

    # El primero falla sin clasificar y sigue `pending`; los dos últimos no caben.
    assert descargar.bajados == [1, 2]
    assert resultado == {"fallo_inesperado": 1, "extracted": 1, "sin_presupuesto": 2}


def test_un_portal_que_tarda_deja_sus_documentos_para_el_final(descargas):
    navarra, andalucia = "https://hacienda.navarra.es/doc", "https://www.juntadeandalucia.es/doc"
    descargas(
        [  # como los da `list_pendientes_de`: los pliegos delante de los anexos
            {"id": 1, "tipo": "legal", "uri": f"{navarra}/1"},
            {"id": 2, "tipo": "technical", "uri": f"{navarra}/2"},
            {"id": 3, "tipo": "legal", "uri": f"{andalucia}/3"},
            {"id": 4, "tipo": "additional", "uri": f"{navarra}/4"},
            {"id": 5, "tipo": "additional", "uri": f"{andalucia}/5"},
            {"id": 6, "tipo": "additional", "uri": f"{navarra}/6"},
        ]
    )
    ahora = 0.0
    bajados: list[int] = []

    def descargar(documento: Any) -> str:
        nonlocal ahora
        bajados.append(documento["id"])
        ahora += 40.0 if documento["uri"].startswith(navarra) else 4.0
        return "extracted"

    resultado = dp.descargar_pliegos(
        ["ted:1-2026"], presupuesto_s=120, descargar=descargar, reloj=lambda: ahora
    )

    # Navarra cede el turno dentro de cada clase: su pliego 2 va tras el 3 de Andalucía y
    # antes que ningún anexo; su anexo 4, tras el 5; para el 6 ya no queda presupuesto.
    assert bajados == [1, 3, 2, 5, 4]
    assert resultado == {"extracted": 5, "sin_presupuesto": 1}


# ── Las pasadas de PSCP, TED y Andalucía ─────────────────────────────────────

_PSCP_1428 = "pscp:2026/6150/1428"


def test_completar_pscp_escribe_pliegos_y_empareja_el_anuncio_ted(repo_falso, monkeypatch):
    repo = repo_falso({"id_externo": _PSCP_1428, "url": _FICHA_PSCP})
    marcadas: list[tuple[str, list[str]]] = []

    def marcar(canonica: str, numeros: list[str]) -> RepublicacionesTed:
        marcadas.append((canonica, list(numeros)))
        return RepublicacionesTed(marcadas=[f"ted:{n}" for n in numeros])

    monkeypatch.setattr("services.dedupe.marcar_republicaciones_ted", marcar)

    resumen = _completar_pscp(obtener=_Portal(_DETALLE_PSCP))

    assert len(repo.escritos[_PSCP_1428]) == 5
    assert marcadas == [(_PSCP_1428, ["675385-2026"])]
    assert (resumen.candidatas, resumen.con_documentos, resumen.emparejadas) == (1, 1, 1)


def test_si_la_ficha_pscp_no_se_publica_sus_pliegos_van_al_anuncio_ted(repo_falso, monkeypatch):
    """PSCP guarda sin etiqueta lo que entra solo por CPV; TED lo publica igual."""
    repo = repo_falso({"id_externo": _PSCP_1428, "url": _FICHA_PSCP})
    monkeypatch.setattr(
        "services.dedupe.marcar_republicaciones_ted",
        lambda canonica, numeros: RepublicacionesTed(sin_canonica_visible=["ted:675385-2026"]),
    )

    resumen = _completar_pscp(obtener=_Portal(_DETALLE_PSCP))

    assert repo.escritos["ted:675385-2026"] == repo.escritos[_PSCP_1428]
    assert len(repo.escritos["ted:675385-2026"]) == 5
    assert (resumen.con_documentos, resumen.emparejadas) == (2, 0)
    # La ficha leída sin error es la lista entera de su expediente, no la del anuncio
    # TED: otra ficha PSCP podría citar el mismo y retirarle lo suyo.
    assert repo.como == {_PSCP_1428: ("pscp", True), "ted:675385-2026": ("pscp", False)}


@pytest.mark.parametrize(
    ("al_dia", "escritas"),
    [
        (False, [("pscp:A", ["1", "2"])]),
        # La fecha de lectura entra en el sellado del Go/No-Go: reescribir lo mismo lo caducaría.
        (True, []),
    ],
)
def test_completar_pscp_guarda_las_condiciones_que_no_estan_al_dia(
    repo_falso, monkeypatch, al_dia, escritas
):
    repo_falso({"id_externo": "pscp:A", "url": _FICHA_PSCP, "condiciones_al_dia": al_dia})
    guardadas: list[Any] = []

    def guardar(lote: list[Any]) -> int:
        guardadas.extend(lote)
        return len(lote)

    monkeypatch.setattr(dp, "guardar_condiciones_de_avisos", guardar)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)

    resumen = _completar_pscp(obtener=_Portal(_ANUNCI_CON_LOTES))

    assert [(a.id_externo, [lote.numero for lote in a.lotes]) for a in guardadas] == escritas
    assert (resumen.candidatas, resumen.con_condiciones) == (1, len(escritas))


@pytest.mark.parametrize(
    ("al_dia", "publicacion", "fondos"),
    [
        (False, {"dadesPublicacio": {}}, None),
        # Se relee por los pliegos: el contacto ya leído se guarda, y lo demás no se toca.
        (True, {"dadesPublicacio": {"contracteRelacionatFinanciatFonsUnioEuropea": True}}, None),
        (False, {"dadesPublicacio": {"contracteRelacionatFinanciatFonsUnioEuropea": True}}, "EU"),
    ],
    ids=["sin-condiciones", "condiciones-al-dia", "solo-fondos-y-contacto"],
)
def test_completar_pscp_guarda_el_contacto_aunque_no_haya_condiciones_que_escribir(
    repo_falso, monkeypatch, al_dia, publicacion, fondos
):
    repo_falso({"id_externo": "pscp:A", "url": _FICHA_PSCP, "condiciones_al_dia": al_dia})
    guardadas: list[Any] = []
    monkeypatch.setattr(dp, "guardar_condiciones_de_avisos", guardadas.extend)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)
    organ = {"email": "contractacio@ajuntament.example", "telefon": "935000000"}
    ficha = json.loads(_ANUNCI_CON_LOTES)
    ficha["dades"] = {"organ": organ, "publicacio": publicacion}

    _completar_pscp(obtener=_Portal(json.dumps(ficha).encode()))

    [aviso] = guardadas
    assert (aviso.contacto.email, aviso.contacto.telefono) == (organ["email"], organ["telefon"])
    assert (aviso.fondos_codigos, aviso.lotes) == (fondos, [])
    assert aviso.condiciones == CondicionesCodice()


def test_completar_pscp_un_anuncio_que_la_base_rechaza_no_se_lleva_a_los_demas(
    repo_falso, monkeypatch
):
    """Siguen siendo candidatas: sin esto, su tanda entera se quedaría sin leer cada vez."""
    repo_falso(*({"id_externo": f"pscp:{c}", "url": _FICHA_PSCP} for c in "ABC"))
    guardadas: set[str] = set()

    def guardar(lote: list[Any]) -> None:
        if any(a.id_externo == "pscp:B" for a in lote):
            raise pg_errors.NumericValueOutOfRange("fuera de rango")
        guardadas.update(a.id_externo for a in lote)

    monkeypatch.setattr(dp, "guardar_condiciones_de_avisos", guardar)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)

    resumen = _completar_pscp(obtener=_Portal(_ANUNCI_CON_LOTES))

    assert guardadas == {"pscp:A", "pscp:C"}
    assert (resumen.con_condiciones, resumen.fallidas) == (2, 1)
    assert [e for e in resumen.errores if "pscp:B" in e]


_SIN_MARCO = {"expedientIdReferencia": None, "codiExpedientReferencia": None}
_MARCO = {
    "expedientIdReferencia": "A99FF7CE-d6e4-4908-b23e-5b56c64b29c8",
    "codiExpedientReferencia": "1431-0003/2025",
}
_OTRO_MARCO = {**_MARCO, "codiExpedientReferencia": "21/25"}
_MARCO_REF = "pscp:a99ff7ce-d6e4-4908-b23e-5b56c64b29c8:1431-0003/2025"


@pytest.mark.parametrize(
    ("basicas", "lotes", "falta", "escritos"),
    [
        (_MARCO, [_SIN_MARCO], True, [_MARCO_REF]),
        (_SIN_MARCO, [_MARCO, _MARCO], True, [_MARCO_REF]),
        (_SIN_MARCO, [_MARCO, _OTRO_MARCO], True, []),
        (_SIN_MARCO, [_SIN_MARCO], True, []),
        # Ya lo tiene, o no es un contrato basado.
        (_MARCO, [], False, []),
    ],
)
def test_completar_pscp_guarda_el_marco_de_un_basado_sin_anuncio(
    repo_falso, monkeypatch, basicas, lotes, falta, escritos
):
    """El marco va en la fase que enlaza la ficha, aquí la formalización."""
    repo_falso({"id_externo": "pscp:A", "url": _FICHA_PSCP, "falta_marco": falta})
    guardadas: list[Any] = []
    monkeypatch.setattr(dp, "guardar_condiciones_de_avisos", guardadas.extend)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)
    publicacion = {"dadesBasiquesPublicacio": basicas, "dadesPublicacioLot": lotes}

    _completar_pscp(
        obtener=_Portal(
            json.dumps({"fase": 1000043, "dades": {"publicacio": publicacion}}).encode()
        )
    )

    assert [a.marco_ref for a in guardadas] == escritos


def test_el_marco_citado_lleva_la_clave_con_la_que_se_guarda_su_expediente():
    ficha = (
        f"https://contractaciopublica.cat/ca/detall-publicacio/{_MARCO['expedientIdReferencia']}/1"
    )
    fila = {"enllac_publicacio": {"url": ficha}, "codi_expedient": "1431-0003/2025"}
    assert f"pscp:{pscp._natural_id(fila)}" == _MARCO_REF


def test_si_fallan_las_condiciones_los_documentos_se_escriben_igual(repo_falso, monkeypatch):
    repo = repo_falso({"id_externo": _PSCP_1428, "url": _FICHA_PSCP})
    guardar = _Portal(RuntimeError("caída"))
    monkeypatch.setattr(dp, "guardar_condiciones_de_avisos", guardar)
    detalle = json.loads(_DETALLE_PSCP)
    lotes = json.loads(_ANUNCI_CON_LOTES)["dades"]["publicacio"]["dadesPublicacioLot"]
    detalle["dades"]["publicacio"]["dadesPublicacioLot"] = lotes

    resumen = _completar_pscp(obtener=_Portal(json.dumps(detalle).encode()))

    assert len(guardar.pedidas) == 1
    assert len(repo.escritos[_PSCP_1428]) == 5
    assert resumen.con_condiciones == 0


def test_si_no_llega_la_ficha_del_anuncio_cuenta_como_fallo_y_no_escribe(repo_falso):
    repo = repo_falso({"id_externo": "pscp:cerrada", "url": _FICHA_CERRADA})
    caida = ConnectionError("plataforma caída")

    resumen = _completar_pscp(
        obtener=_Portal(lambda url: caida if url.endswith("/300719618") else _FORMALITZACIO)
    )

    assert (resumen.candidatas, resumen.fallidas, repo.escritos) == (1, 1, {})


@pytest.mark.parametrize(
    ("completar", "ficha"),
    [(_completar_pscp, _FICHA_PSCP), (_completar_andalucia, _FICHA_ANDALUCIA)],
    ids=["pscp", "andalucia"],
)
def test_la_pasada_corta_tras_cinco_fallos_seguidos(repo_falso, completar, ficha):
    repo_falso(*({"id_externo": f"x:{i}", "url": ficha} for i in range(20)))
    portal = _Portal(ConnectionError("plataforma caída"))

    resumen = completar(obtener=portal)

    assert (len(portal.pedidas), resumen.fallidas) == (5, 5)
    assert len(resumen.as_dict()["errores"]) == 5


@pytest.mark.parametrize(
    ("completar", "ficha", "respuesta", "host"),
    [
        (_completar_pscp, _FICHA_PSCP, _DETALLE_PSCP, "contractaciopublica.cat"),
        (_completar_andalucia, _FICHA_ANDALUCIA, _DETALLE_ANDALUCIA, "www.juntadeandalucia.es"),
    ],
    ids=["pscp", "andalucia"],
)
def test_ni_la_pasada_ni_una_peticion_pasan_del_presupuesto(
    repo_falso, monkeypatch, completar, ficha, respuesta, host
):
    """El tope de cada petición es lo que queda, no el ``REQUEST_TIMEOUT`` entero."""
    repo_falso(*({"id_externo": f"x:{i}", "url": ficha} for i in range(3)))
    portal = _Portal(respuesta)
    monkeypatch.setattr(dp, "_obtener", portal)

    # Inicio; y por fila, la comprobación del presupuesto y el tope de su petición.
    resumen = completar(presupuesto_s=10, reloj=_reloj(100.0, 100.0, 100.0, 108.0, 108.0, 111.0))

    assert portal.topes == [(host, 10.0), (host, 2.0)]
    assert (resumen.candidatas, resumen.sin_presupuesto) == (2, True)


def test_la_ficha_del_anuncio_solo_tiene_lo_que_dejo_la_primera(repo_falso, monkeypatch):
    """Un expediente cerrado pide dos fichas; el tope de la segunda descuenta la primera."""
    repo_falso({"id_externo": "pscp:cerrada", "url": _FICHA_CERRADA})
    portal = _expediente_cerrado()
    monkeypatch.setattr(dp, "_obtener", portal)

    resumen = _completar_pscp(presupuesto_s=10, reloj=_reloj(100.0, 100.0, 100.0, 107.0))

    assert [tope for _, tope in portal.topes] == [10.0, 3.0]
    assert (resumen.con_documentos, resumen.referencias) == (1, 4)


def test_completar_ted_da_el_anuncio_a_cada_candidata_y_cuenta_la_que_falla(repo_falso):
    repo = repo_falso(*({"id_externo": f"ted:{i}-2026"} for i in (1, 2, 3)))
    repo.fallan = {"ted:2-2026"}

    resumen = dp.completar_documentos_ted()

    assert {lic: [r.uri for r in refs] for lic, refs in repo.escritos.items()} == {
        f"ted:{i}-2026": [f"https://ted.europa.eu/es/notice/{i}-2026/pdf"] for i in (1, 3)
    }
    assert (resumen.con_documentos, resumen.referencias, resumen.fallidas) == (2, 2, 1)
    assert resumen.errores == ["ted:2-2026: roto"]
    assert repo.lotes == 1  # una escritura para todas, no una por fila


@pytest.mark.parametrize(
    ("estado", "lista_completa"),
    [
        ("PUB", True),
        # Al resolverse, la Junta pasa a ``Inactivo`` todos los pliegos: no es una rectificación.
        ("RES", False),
    ],
)
def test_completar_andalucia_escribe_los_pliegos_de_cada_vigente(
    repo_falso, estado, lista_completa
):
    expediente = "placsp_agregadas:EICE21:EXPT26-00040"
    repo = repo_falso(
        {"id_externo": expediente, "url": _FICHA_ANDALUCIA},
        {"id_externo": "placsp_agregadas:X:sin-ficha", "url": "https://otra.example/"},
    )
    datos = json.loads(_DETALLE_ANDALUCIA)
    datos["hits"]["hits"][0]["_source"]["estado"]["codigo"] = estado

    resumen = _completar_andalucia(obtener=_Portal(json.dumps(datos).encode()))

    assert len(repo.escritos[expediente]) == 3
    assert repo.como == {expediente: ("andalucia", lista_completa)}
    assert (resumen.candidatas, resumen.con_documentos, resumen.referencias) == (2, 1, 3)


# ── Conector TED ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("falla", [False, True], ids=["sano", "con-fallos"])
def test_ted_completa_en_orden_sin_descargar_y_un_fallo_no_salta_el_resto(monkeypatch, falla):
    """``completar_documentos`` corre delante de los eventos de contrato y del registro
    de la pasada: la descarga, que es lo más largo, no va ahí. Solo apunta qué registró."""
    orden: list[str] = []
    registrados = ["placsp_agregadas:NA:1", "ted:2-2026"]

    def paso(nombre: str) -> Any:
        def correr(*_a: Any, **_kw: Any) -> dp.ResumenDocumentos:
            orden.append(nombre)
            if falla:
                raise ConnectionError(f"{nombre}: caído")
            return dp.ResumenDocumentos(escritas=registrados if nombre == "origen" else [])

        return correr

    monkeypatch.setattr("services.dedupe.reemparejar_ted_por_id_evl", paso("reemparejar"))
    monkeypatch.setattr(ted.TedConnector, "reemparejar_vigentes", paso("vigentes"))
    monkeypatch.setattr(ted.TedConnector, "emparejar_rectificaciones", paso("rectificaciones"))
    monkeypatch.setattr(ted.TedConnector, "pliegos_en_origen", paso("origen"))
    monkeypatch.setattr(dp, "completar_documentos_ted", paso("anuncios"))
    monkeypatch.setattr(dp, "descargar_pliegos", paso("descarga"))
    conector = ted.TedConnector()

    conector.completar_documentos()

    # Los pliegos del portal van tras emparejar (se escriben en la canónica) y
    # antes del anuncio, que es solo para quien se queda sin nada.
    assert orden == ["reemparejar", "vigentes", "rectificaciones", "origen", "anuncios"]
    assert conector._con_pliegos == ([] if falla else registrados)


def test_ted_descarga_los_pliegos_con_la_pasada_ya_cerrada(monkeypatch):
    """Si el step se corta en la descarga, el cursor, los eventos y la salud ya están escritos."""
    orden: list[Any] = []

    def run_connector(connector: Any) -> str:
        connector._con_pliegos = ["placsp_agregadas:NA:1"]  # lo que deja el cierre del lote
        orden.append("pasada cerrada")
        return "resultado"

    def descargar(licitaciones: Any) -> dict[str, int]:
        orden.append(list(licitaciones))
        raise ConnectionError("portal caído")  # fail-open: la pasada ya está hecha

    class Repo:
        """Lo que otra pasada registró y no bajó; una de ellas se ha vuelto a escribir en esta."""

        def ted_con_pliegos_en_cola(self, prefijos_uri: Any) -> list[str]:
            assert prefijos_uri == dp.DESCARGAS_EN_ORIGEN
            return ["placsp_agregadas:NA:1", "ted:7-2026"]

    def leer_condiciones(self: Any) -> dict[str, int]:
        orden.append("condiciones")
        raise ConnectionError("TED caído")  # tampoco tumba la descarga que va detrás

    monkeypatch.setattr(base, "run_connector", run_connector)
    monkeypatch.setattr(ted.TedConnector, "leer_condiciones", leer_condiciones)
    monkeypatch.setattr(dp, "descargar_pliegos", descargar)
    monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", Repo)

    assert ted.ejecutar() == "resultado"
    assert orden == ["pasada cerrada", "condiciones", ["placsp_agregadas:NA:1", "ted:7-2026"]]


class _RespuestaTed:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _ApiTed:
    """API de TED que contesta ``publication-number IN (…)`` con los avisos que tiene."""

    def __init__(self, avisos: dict[str, dict[str, Any]]) -> None:
        self.avisos = avisos
        self.pedidos: list[list[str]] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> _RespuestaTed:
        numeros = json["query"].removeprefix("publication-number IN (").removesuffix(")").split()
        self.pedidos.append(numeros)
        return _RespuestaTed({"notices": [self.avisos[n] for n in numeros if n in self.avisos]})


def test_ted_reempareja_las_vigentes_releyendo_sus_referencias(monkeypatch):
    """BT-22 y BT-04 no se guardan: se le piden de nuevo a la API, por lotes."""
    monkeypatch.setattr(ted, "_PAGE_SIZE", 2)
    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    excluidas: list[list[str]] = []

    def vigentes(limit: int, *, excluir: list[str]) -> list[str]:
        excluidas.append(list(excluir))
        todas = ["ted:111-2026", "ted:222-2026", "ted:333-2026", "ted:mal", "ted:999-2026"]
        return [i for i in todas if i not in excluir]

    monkeypatch.setattr("db.repositories.dedupe.ted_vigentes_sin_pareja", vigentes)
    api = _ApiTed(
        {
            "111-2026": {"publication-number": "111-2026", "internal-identifier-proc": "EJIE-1"},
            "222-2026": {"publication-number": "222-2026"},
            "333-2026": {"publication-number": "333-2026", "procedure-identifier": "AB-CD"},
        }
    )
    recibidas: dict[str, ReferenciaCruzada] = {}

    def detectar(*, fuente: str, referencias: dict[str, ReferenciaCruzada]) -> Any:
        assert fuente == "ted"
        recibidas.update(referencias)
        return dp.ResumenDocumentos()

    monkeypatch.setattr("services.dedupe.detect_duplicados_por_referencia", detectar)
    connector = ted.TedConnector(session=api)
    # La pasada ya releyó 999: su referencia se evaluó en el cierre del lote.
    connector._referencias["ted:999-2026"] = ReferenciaCruzada(expediente="X")

    connector.reemparejar_vigentes()

    # Lo ya evaluado se quita en la consulta, antes de su LIMIT, no después.
    assert excluidas == [["ted:999-2026"]]
    assert api.pedidos == [["111-2026", "222-2026"], ["333-2026"]]
    assert recibidas == {
        "ted:111-2026": ReferenciaCruzada(expediente="EJIE-1"),
        "ted:333-2026": ReferenciaCruzada(procedimiento="ab-cd"),
    }


def test_ted_reemparejo_no_pasa_de_su_presupuesto(monkeypatch):
    """Corre dentro del cierre del lote: lo que no pide esta pasada lo pide la siguiente."""
    monkeypatch.setattr(ted, "_PAGE_SIZE", 1)
    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    monkeypatch.setattr(
        "db.repositories.dedupe.ted_vigentes_sin_pareja",
        lambda limit, excluir: ["ted:111-2026", "ted:222-2026"],
    )
    monkeypatch.setattr(
        "services.dedupe.detect_duplicados_por_referencia", lambda **kw: dp.ResumenDocumentos()
    )
    api = _ApiTed({})

    ted.TedConnector(session=api).reemparejar_vigentes(reloj=_reloj(0.0, 0.0, 61.0))

    assert api.pedidos == [["111-2026"]]


@pytest.fixture()
def en_origen(repo_falso, monkeypatch):
    """Dos convocatorias TED sin pliegos; devuelve lo que recibe el paso."""
    repo_falso(_fila_ted("111-2026"), _fila_ted("222-2026", url=_FICHA_NAVARRA))
    recibido: dict[str, Any] = {}

    def completar(filas: Any, origenes: Any) -> dp.ResumenDocumentos:
        recibido.update(filas=[f["id_externo"] for f in filas], origenes=origenes)
        return dp.ResumenDocumentos(candidatas=len(filas))

    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    monkeypatch.setattr(dp, "completar_pliegos_ted_en_origen", completar)
    return recibido


def test_ted_relee_del_aviso_el_expediente_y_los_enlaces_al_portal(en_origen):
    """Ni el BT-22 ni el perfil del comprador se guardan: salen de la API en la misma pasada."""
    perfil = "https://juntadeandalucia.es/perfil"
    api = _ApiTed(
        {
            "111-2026": {
                "publication-number": "111-2026",
                "internal-identifier-proc": "CONTR 2026 185738",
                "document-url-lot": [_PERFIL_JUNTA, _PERFIL_JUNTA],
                "buyer-profile": perfil,
            }
        }
    )

    resumen = ted.TedConnector(session=api).pliegos_en_origen()

    assert api.pedidos == [["111-2026", "222-2026"]]
    assert en_origen == {
        "filas": ["ted:111-2026", "ted:222-2026"],
        "origenes": {"ted:111-2026": dp.OrigenTed("CONTR 2026 185738", (_PERFIL_JUNTA, perfil))},
    }
    assert resumen.candidatas == 2


def test_sin_la_api_de_ted_el_portal_se_pide_con_lo_que_hay_en_la_bd(en_origen):
    """La ficha de Navarra sale de la ``url`` guardada: no depende de releer el aviso."""

    class _ApiCaida:
        def post(self, url: str, json: Any, timeout: float) -> Any:
            raise ConnectionError("API de TED caída")

    ted.TedConnector(session=_ApiCaida()).pliegos_en_origen()

    assert en_origen == {"filas": ["ted:111-2026", "ted:222-2026"], "origenes": {}}


# ── Runner: cuándo corre el paso de documentos ───────────────────────────────


@pytest.fixture()
def cierre(monkeypatch) -> list[str]:
    """Los pasos del cierre del lote, doblados: la lista dice en qué orden corren."""
    orden: list[str] = []

    def paso(nombre: str) -> Any:
        return lambda **_kw: orden.append(nombre)

    for nombre, destino in {
        "empresas": "services.entity_resolution.resolve_all_unlinked",
        "dedupe": "services.dedupe.detect_duplicates",
        "republicaciones": "services.dedupe.detect_republicaciones",
        "referencias": "services.dedupe.detect_duplicados_por_referencia",
        "eventos": "services.contract_events.derive_new_events",
        "cache": "db.cache_signal.signal_cache_invalidation",
    }.items():
        monkeypatch.setattr(destino, paso(nombre))
    return orden


@pytest.fixture()
def runner_sin_bd(monkeypatch):
    """``run_connector`` sin Postgres: cursor, salud de la fuente y un upsert que lo da por nuevo."""
    monkeypatch.setattr(base, "get_cursor", lambda source_id: None)
    monkeypatch.setattr(base, "record_source_started", lambda source_id: None)
    monkeypatch.setattr(base, "_record_source_completed", lambda result: None)
    monkeypatch.setattr(
        base,
        "upsert_licitaciones_with_history",
        lambda lics, source: UpsertResult(
            inserted=[lic.id_externo for lic in lics], modified=[], unchanged=[]
        ),
    )


class _Conector:
    """Un lote de *filas* avisos y un paso de documentos que llama a *completar*."""

    def __init__(self, completar: Any, *, filas: int = 1, primero: bool = False) -> None:
        self.source_id = "fake"
        self.filas = filas
        self.completar_documentos = completar
        if primero:
            self.completar_documentos_primero = True

    def fetch(self, cursor: Any) -> Any:
        return (base.RawNotice(natural_id=str(i), payload={}) for i in range(self.filas))

    def parse(self, raw: Any) -> Any:
        return base.ParsedTender(
            licitacion=Licitacion(
                id_externo=f"fake:{raw.natural_id}",
                titulo="Suministro de licencias de software de gestión documental",
                fuente="fake",
                fecha_publicacion=_dia(-1),
            )
        )

    def new_cursor(self) -> None:
        return None


def test_post_ingestion_completa_documentos_tras_el_dedupe_y_es_fail_open(cierre, monkeypatch):
    def republicaciones(**_kw: object) -> None:
        cierre.append("republicaciones")
        raise RuntimeError("BD caída")

    def completar() -> None:
        cierre.append("documentos")
        raise RuntimeError("plataforma caída")

    monkeypatch.setattr("services.dedupe.detect_republicaciones", republicaciones)

    base._post_ingestion(
        "ted",
        referencias={"ted:1-2026": ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")},
        completar_documentos=completar,
    )

    antes = ["empresas", "dedupe", "republicaciones", "referencias"]
    assert cierre == [*antes, "documentos", "eventos", "cache"]


def test_completar_documentos_es_opt_in_por_atributo():
    class _Sin:
        source_id = "x"

    assert base._completar_documentos_de(_Sin()) is None  # type: ignore[arg-type]
    assert base._completar_documentos_de(ted.TedConnector()) is not None
    assert base._completar_documentos_de(pscp.PscpConnector()) is not None


@pytest.mark.parametrize("roto", [False, True])
def test_sin_filas_nuevas_el_runner_completa_documentos_igual(runner_sin_bd, cierre, roto):
    """El paso lee de la BD las convocatorias vigentes: no depende del lote, y casi todas
    las pasadas de PSCP son de cero filas. Si revienta, no tumba la pasada."""

    def completar() -> None:
        cierre.append("documentos")
        if roto:
            raise RuntimeError("plataforma caída")

    resultado = base.run_connector(_Conector(completar, filas=0))

    assert (resultado.fetched, resultado.parsed, resultado.errores) == (0, 0, 0)
    assert not resultado.fetch_failed
    # Sin lote no hay empresas que resolver ni filas que deduplicar.
    assert cierre == ["documentos"]


class _CorteDelStep(BaseException):
    """El ``timeout-minutes`` del step: mata el proceso, así que nada del runner lo atrapa."""


def test_con_lote_pscp_lee_las_fichas_antes_de_que_el_step_corte_el_cierre(
    runner_sin_bd, cierre, monkeypatch
):
    """La resolución de empresas puede comerse el step, y el paso no lee nada de lo que
    ella y los dedupes escriben: PSCP lo pide **antes**."""

    def empresas(**_kw: object) -> None:
        cierre.append("empresas")
        raise _CorteDelStep

    monkeypatch.setattr("services.entity_resolution.resolve_all_unlinked", empresas)

    with pytest.raises(_CorteDelStep):
        base.run_connector(_Conector(lambda: cierre.append("documentos"), primero=True))

    assert cierre == ["documentos", "empresas"]


@pytest.mark.parametrize(
    ("primero", "orden"),
    [
        # Va antes del cierre, y no se repite dentro.
        (True, ["documentos", "empresas", "dedupe", "republicaciones", "eventos", "cache"]),
        # TED: un aviso recién emparejado lee los pliegos de su canónica, y el paso lo
        # sabe por la marca que el dedupe acaba de escribir.
        (False, ["empresas", "dedupe", "republicaciones", "documentos", "eventos", "cache"]),
    ],
)
def test_con_lote_el_paso_va_donde_lo_declara_el_conector(runner_sin_bd, cierre, primero, orden):
    resultado = base.run_connector(_Conector(lambda: cierre.append("documentos"), primero=primero))

    assert resultado.parsed == 1
    assert cierre == orden


def test_pscp_y_agregadas_piden_el_paso_de_documentos_antes_del_cierre():
    conectores = (
        pscp.PscpConnector(),
        PlacspAgregadasConnector(URL_SINDICACION_1044),
        ted.TedConnector(),
        PlacspAtomConnector(),
        PlacspBulkConnector(2026, 9),
    )
    primeros = [getattr(c, "completar_documentos_primero", False) for c in conectores]
    assert primeros == [True, True, False, False, False]


@pytest.mark.parametrize(
    ("crear", "llamadas"),
    [
        (
            lambda: PlacspAgregadasConnector(URL_SINDICACION_1044),
            ["andalucia", "actas-euskadi", "actas-andalucia"],
        ),
        # El histórico no relee las fichas en cada mes.
        (lambda: PlacspAgregadasHistorico(2026, 9), []),
    ],
    ids=["agregadas", "historico"],
)
def test_solo_la_pasada_de_agregadas_lee_las_fichas_de_sus_portales(monkeypatch, crear, llamadas):
    hechas: list[str] = []
    monkeypatch.setattr(
        "scraper.actas_plataforma.completar_actas",
        lambda portal, **_: hechas.append(f"actas-{portal}"),
    )

    def completar() -> dp.ResumenDocumentos:
        hechas.append("andalucia")
        return dp.ResumenDocumentos()

    monkeypatch.setattr(dp, "completar_documentos_andalucia", completar)

    crear().completar_documentos()

    assert hechas == llamadas


def test_el_conector_pscp_acota_el_paso_con_su_presupuesto(monkeypatch):
    recibido: dict[str, Any] = {}

    def completar(**kw: Any) -> dp.ResumenDocumentos:
        recibido.update(kw)
        return dp.ResumenDocumentos()

    monkeypatch.setattr(dp, "completar_documentos_pscp", completar)
    actas: list[str] = []
    monkeypatch.setattr("scraper.actas_plataforma.completar_actas", actas.append)

    pscp.PscpConnector().completar_documentos()

    assert actas == ["pscp"]
    assert recibido["presupuesto_s"] == pscp.PRESUPUESTO_DOCUMENTOS_S
    # Holgura para la resolución de empresas y los dedupes que vienen detrás,
    # dentro de los 10 minutos del step.
    assert 0 < pscp.PRESUPUESTO_DOCUMENTOS_S <= 180


# ── Red: un circuito por plataforma ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("host", "nombre"),
    [
        ("ted.europa.eu", "ted"),
        ("contractaciopublica.cat", "pscp"),
        ("www.juntadeandalucia.es", "andalucia"),
        ("hacienda.navarra.es", "navarra"),
        ("www.contratacion.euskadi.eus", "euskadi"),
        ("contratos-publicos.comunidad.madrid", "madrid"),
        ("contrataciondelestado.es", "placsp"),
        ("www.contrataciondelestado.es", "placsp"),
        ("eviltd.europa.eu.example", "placsp"),
        (None, "placsp"),
    ],
)
def test_breaker_por_host(host, nombre):
    assert breaker_para_host(host).name == nombre


@pytest.mark.parametrize(
    ("url", "nombre"),
    [
        ("https://contrataciondelestado.es/wps/wcm/connect/x?DocumentIdParam=1", "placsp_wcm"),
        ("https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet", "placsp"),
        ("https://contractaciopublica.cat/wps/wcm/connect/x", "pscp"),
    ],
)
def test_los_enlaces_que_placsp_rechaza_no_abren_el_circuito_de_los_demas(url, nombre):
    assert breaker_para_url(url).name == nombre


def test_la_descarga_pasa_por_el_circuito_de_su_plataforma(monkeypatch):
    url = "https://ted.europa.eu/es/notice/1-2026/pdf"
    pdf = (b"%PDF", "application/pdf")
    usados: list[str] = []

    def breaker(url: str) -> pybreaker.CircuitBreaker:
        usados.append(url)
        return pybreaker.CircuitBreaker()

    monkeypatch.setattr(df, "breaker_para_url", breaker)
    monkeypatch.setattr(df, "_download_bytes_con_reintentos", lambda uri: pdf)

    assert df._download_bytes(url) == pdf
    assert usados == [url]


# ── Recorrido real contra Postgres ───────────────────────────────────────────

_TIC = {"analysis_universe": "pscp_observed", "tecnologia": "SAP"}


def _dia(desplazamiento: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=desplazamiento)).isoformat()


def _insertar(c: Any, id_externo: str, **campos: Any) -> None:
    fila: dict[str, Any] = {
        "id_externo": id_externo,
        "titulo": "Suministro de licencias de software de gestión documental",
        "organo_contratacion": "Ajuntament d'Esplugues de Llobregat",
        "cpv": "48000000",
        "importe": 120000.0,
        "fecha_publicacion": _dia(-3),
        "fecha_limite": _dia(20),
        "estado": "PUB",
        "fuente": id_externo.split(":", 1)[0] if ":" in id_externo else "placsp",
        "fecha_extraccion": _dia(0),
        "analysis_universe": "technology_observed",
        **campos,
    }
    c.execute(
        f"INSERT INTO licitaciones ({', '.join(fila)}) "  # noqa: S608 — columnas fijas del test
        f"VALUES ({', '.join(['%s'] * len(fila))})",
        tuple(fila.values()),
    )


def _documento(c: Any, licitacion_id: str, uri: str | None = None, **campos: Any) -> int:
    fila = {
        "licitacion_id": licitacion_id,
        "tipo": "legal",
        "uri": uri or f"https://contrataciondelestado.es/{licitacion_id}.pdf",
        **campos,
    }
    insertada = c.execute(
        f"INSERT INTO documentos ({', '.join(fila)}) "  # noqa: S608 — columnas fijas del test
        f"VALUES ({', '.join(['%s'] * len(fila))}) RETURNING id",
        tuple(fila.values()),
    ).fetchone()
    return int(insertada[0])


def _condicion(c: Any, licitacion_id: str, *, leida: int = 0) -> None:
    """Una condición oficial, leída en el día *leida* (0 es hoy)."""
    c.execute(
        "INSERT INTO licitacion_solvencia (licitacion_id, orden, clase, fecha_extraccion) "
        "VALUES (%s, 1, 'economica', %s)",
        (licitacion_id, f"{_dia(leida)}T12:00:00+00:00"),
    )


def _marcar(
    c: Any,
    licitacion_id: str,
    canonica: str,
    status: str = "confirmed",
    resuelta: str | None = None,
) -> None:
    c.execute(
        "INSERT INTO licitaciones_duplicados "
        "(licitacion_id, canonical_id, clave_match, confianza, status, resolved_at) "
        "VALUES (%s, %s, 'x', 0.9, %s, %s)",
        (licitacion_id, canonica, status, resuelta),
    )


def _marcas() -> dict[str, tuple[str, str]]:
    """``{licitación: (canónica, status)}`` de todas las marcas."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id, canonical_id, status FROM licitaciones_duplicados"
        ).fetchall()
    return {f[0]: (f[1], f[2]) for f in filas}


def test_integration_ted_vigentes_sin_documentos(db) -> None:
    with connect() as c:
        _insertar(c, "ted:1-2026")  # vigente, sin nada: entra
        _insertar(c, "ted:2-2026")
        _documento(c, "ted:2-2026")  # ya tiene documentos
        _insertar(c, "EXP-CANON")
        _insertar(c, "ted:3-2026")
        _marcar(c, "ted:3-2026", "EXP-CANON")
        _insertar(c, "ted:4-2026", fecha_limite=_dia(-1))  # plazo vencido
        _insertar(c, "ted:5-2026", estado="RES")  # adjudicación
        _insertar(c, "ted:6-2026", estado="PRE", fecha_limite=None)  # previo reciente: entra
        _insertar(c, "ted:7-2026", estado="PRE", fecha_limite=None, fecha_publicacion=_dia(-200))

    assert set(DocumentosRepository().ted_vigentes_sin_documentos()) == {"ted:1-2026", "ted:6-2026"}


def test_integration_ted_vigentes_sin_pliegos(db) -> None:
    """Las que van al portal de origen: su ficha no enseña más que, como mucho, el anuncio."""
    with connect() as c:
        _insertar(c, "ted:1-2026", url="https://ted.europa.eu/es/notice/1-2026/pdf")  # sin nada
        _insertar(c, "ted:2-2026")  # solo el anuncio: sigue sin pliegos
        _documento(c, "ted:2-2026", tipo="additional", source_hash="ted-2-2026")
        _insertar(c, "ted:3-2026")
        _documento(c, "ted:3-2026")  # pliegos propios
        # Pareja navarra sin documentos: se piden para ella.
        _insertar(c, "placsp_agregadas:NA:1", url=_FICHA_NAVARRA)
        _insertar(c, "ted:4-2026")
        _marcar(c, "ted:4-2026", "placsp_agregadas:NA:1")
        # Pareja con pliegos: la ficha ya los enseña.
        _insertar(c, "placsp:O:2")
        _documento(c, "placsp:O:2")
        _insertar(c, "ted:5-2026")
        _marcar(c, "ted:5-2026", "placsp:O:2")
        # Pareja sin confirmar: la ficha lee los suyos, que no tiene.
        _insertar(c, "ted:6-2026")
        _marcar(c, "ted:6-2026", "placsp:O:2", "pending")
        _insertar(c, "ted:7-2026", fecha_limite=_dia(-1))  # plazo vencido
        _insertar(c, "ted:8-2026", estado="PRE", fecha_limite=None)  # un previo no tiene pliegos
        _insertar(c, "ted:9-2026", estado="RES")

    filas = {f["id_externo"]: f for f in DocumentosRepository().ted_vigentes_sin_pliegos()}

    assert {i: (f["destino"], f["url_destino"]) for i, f in filas.items()} == {
        "ted:1-2026": ("ted:1-2026", None),
        "ted:2-2026": ("ted:2-2026", None),
        "ted:4-2026": ("placsp_agregadas:NA:1", _FICHA_NAVARRA),
        "ted:6-2026": ("ted:6-2026", None),
    }
    assert filas["ted:1-2026"] == _fila_ted("1-2026")


def test_integration_ted_revisa_un_adjunto_y_conserva_la_version_sustituida(db) -> None:
    lic = "ted:1-2026"
    with connect() as c:
        _insertar(c, lic, url=_FICHA_NAVARRA, fecha_limite=_dia(1))
    repo = DocumentosRepository()
    ref = DocumentoReferencia(
        tipo="legal", uri="https://hacienda.navarra.es/doc?DOL=1", source_hash="navarra-a-1"
    )
    repo.upsert_meta_batch({lic: [ref]}, origen="navarra", lista_completa=True)
    assert repo.list_by_licitacion(lic)[0]["listado_comprobado_at"]
    assert not repo.ted_vigentes_sin_pliegos()
    anterior = repo.list_by_licitacion(lic)[0]["id"]
    repo.mark_extracted(anterior, texto="anterior", sha256="a", pages=["anterior"])
    with connect() as c:
        c.execute("UPDATE licitaciones SET documentos_comprobado_at = now() - interval '5 hours'")
    assert [f["destino"] for f in repo.ted_vigentes_sin_pliegos()] == [lic]
    assert repo.navarra_para_revalidar(limit=1)[0]["id"] == anterior
    nuevo = repo.comprobar_navarra(anterior, "a", "b")
    assert nuevo and nuevo != anterior
    assert repo.comprobar_navarra(anterior, "a", "b") is None
    repo.upsert_meta_batch({lic: [ref]}, origen="navarra", lista_completa=True)
    assert [d["id"] for d in repo.list_by_licitacion(lic)] == [nuevo]
    assert repo.paginas_de([anterior])[anterior][0]["texto"] == "anterior"
    assert [bool(d["retirado_at"]) for d in repo.versiones_del_pliego(lic)] == [True, False]


def test_integration_los_pendientes_de_unas_licitaciones_con_el_pliego_por_delante(db) -> None:
    una, otra = pedidas = ["ted:1-2026", "placsp_agregadas:NA:1"]
    with connect() as c:
        for lic in (una, otra, "ted:9-2026"):
            _insertar(c, lic)
        anexo = _documento(c, una, "https://x/deuc.zip", tipo="additional")
        pcap = _documento(c, una, "https://x/pcap.pdf")
        ppt = _documento(c, otra, "https://x/ppt.pdf", tipo="technical")
        leido = _documento(c, otra, "https://x/ya.pdf", status="extracted")
        _documento(c, otra, "https://x/acta.pdf", tipo="acta")
        _documento(c, "ted:9-2026")  # de una licitación que no se pide
        escaneado = _documento(c, una, "https://x/e.pdf", tipo="technical", status="sin_texto")

    repo = DocumentosRepository()

    # Los dos pliegos de todas antes que ningún anexo; ni actas ni lo ya leído.
    assert [d["id"] for d in repo.list_pendientes_de(pedidas)] == [pcap, ppt, anexo]
    assert repo.list_pendientes_de([]) == []

    repo.reencolar_escaneado(escaneado)
    # Solo toca un `sin_texto`: lo que la noche o la ficha ya leyeron entretanto no vuelve.
    repo.reencolar_escaneado(leido)

    assert [d["id"] for d in repo.list_pendientes_de(pedidas)] == [pcap, ppt, escaneado, anexo]

    # El escaneado de verdad ya se bajó una vez: espera `pending` al OCR de la noche, y
    # la ingesta, que no lo tiene, no lo vuelve a pedir en cada pasada.
    with connect() as c:
        c.execute("UPDATE documentos SET fetched_at = '2026-11-19' WHERE id = %s", (escaneado,))

    assert [d["id"] for d in repo.list_pendientes_de(pedidas)] == [pcap, ppt, anexo]


def test_integration_con_pliego_a_mano(db) -> None:
    from db.database import connect
    from db.repositories.documentos import DocumentosRepository

    servlet = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x="
    casos = {
        "por-bajar": ("legal", "pending", None, False),
        "leido": ("technical", "extracted", "2026-11-19", False),
        "acta": ("acta", "extracted", "2026-11-19", False),
        "espera-ocr": ("legal", "pending", "2026-11-19", False),
        "con-error": ("legal", "error", None, False),
        "sin-publicar": ("legal", "pending", None, True),
    }
    with connect() as c:
        for lic, (tipo, status, bajado, anunciado) in casos.items():
            _insertar(c, lic)
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, status, fetched_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (lic, tipo, servlet + lic, status, bajado),
            )
            if anunciado:
                c.execute(
                    "UPDATE licitaciones SET estado = 'PUB', tipos_anuncio = 'DOC_CN' "
                    "WHERE id_externo = %s",
                    (lic,),
                )
        _insertar(c, "sin-documentos")

    repo = DocumentosRepository()

    assert repo.con_pliego_a_mano([*casos, "sin-documentos"]) == {"por-bajar", "leido"}
    assert repo.con_pliego_a_mano([]) == set()


def test_integration_ted_con_pliegos_en_cola(db) -> None:
    """Lo que una pasada registró en el portal de origen y no llegó a bajar."""
    navarra, junta = "https://hacienda.navarra.es/", "https://www.juntadeandalucia.es/"
    with connect() as c:
        _insertar(c, "ted:1-2026")
        _documento(c, "ted:1-2026", f"{navarra}1")
        _documento(c, "ted:1-2026", f"{navarra}2")  # una sola vez
        # Con pareja confirmada los pliegos están en la canónica, y es ella la que vuelve.
        _insertar(c, "placsp_agregadas:NA:1")
        _documento(c, "placsp_agregadas:NA:1", f"{junta}7")
        _insertar(c, "ted:2-2026")
        _marcar(c, "ted:2-2026", "placsp_agregadas:NA:1")
        _insertar(c, "ted:3-2026")  # ya bajado
        _documento(c, "ted:3-2026", f"{navarra}3", status="extracted")
        _insertar(c, "ted:4-2026")  # pendiente, pero de otra plataforma: es del lote nocturno
        _documento(c, "ted:4-2026")
        _insertar(c, "ted:5-2026", fecha_limite=_dia(-1))  # plazo vencido
        _documento(c, "ted:5-2026", f"{navarra}5")
        _insertar(c, "placsp:O:9")  # pendiente del portal, pero no es una convocatoria TED
        _documento(c, "placsp:O:9", f"{junta}9")
        _insertar(c, "ted:6-2026")  # escaneado que la ingesta devolvió a la cola: es de la noche
        _documento(c, "ted:6-2026", f"{navarra}6", fetched_at="2026-11-19")

    en_cola = DocumentosRepository().ted_con_pliegos_en_cola((navarra, junta))

    assert en_cola == ["placsp_agregadas:NA:1", "ted:1-2026"]


def test_integration_ted_vigentes_sin_pareja(db) -> None:
    """Lo que re-empareja cada pasada: vigentes sin pareja decidida, tengan o no el anuncio."""
    with connect() as c:
        _insertar(c, "EXP-CANON")
        _insertar(c, "ted:1-2026")  # vigente sin pareja: entra
        _insertar(c, "ted:2-2026")
        _documento(c, "ted:2-2026")  # con el anuncio puesto: entra igual
        _insertar(c, "ted:3-2026")
        _marcar(c, "ted:3-2026", "EXP-CANON")
        _insertar(c, "ted:4-2026")
        _marcar(c, "ted:4-2026", "EXP-CANON", "pending")  # sin decidir: entra
        _insertar(c, "ted:5-2026")
        _marcar(c, "ted:5-2026", "EXP-CANON", "rejected", _dia(0))  # alguien dijo que no
        _insertar(c, "ted:6-2026", fecha_limite=_dia(-1))
        _insertar(c, "ted:7-2026", estado="RES")

    assert set(dedupe_repo.ted_vigentes_sin_pareja()) == {"ted:1-2026", "ted:2-2026", "ted:4-2026"}
    # Lo que la pasada ya evaluó se quita antes del LIMIT: si no, se comería el hueco.
    assert dedupe_repo.ted_vigentes_sin_pareja(limit=1, excluir=["ted:1-2026"]) == ["ted:2-2026"]


def test_integration_ted_esperando_placsp(db) -> None:
    """Lo que avisa el healthcheck: vigentes con `idEvl`, sin pareja y desde antes del corte."""
    espera = {
        "url": f"{_DEEPLINK}abc",
        "primera_extraccion": "2026-11-01T01:00:00.000000+00:00",
    }
    with connect() as c:
        _insertar(c, "EXP-CANON")
        _insertar(c, "ted:1-2026", **espera)  # entra
        # Su expediente ya llegó y no se emparejó: entra, marcada como en BD.
        # PLACSP escapa el `=` del base64 y el aviso TED no: es el mismo idEvl.
        _insertar(c, "ted:8-2026", **{**espera, "url": f"{_DEEPLINK}xyz="})
        _insertar(c, "placsp:1:EXP-8", url=f"{_DEEPLINK}xyz%3D")
        reciente = {**espera, "primera_extraccion": "2026-11-20T01:00:00+00:00"}
        _insertar(c, "ted:2-2026", **reciente)
        _insertar(c, "ted:3-2026", **espera)
        _marcar(c, "ted:3-2026", "EXP-CANON")
        _insertar(c, "ted:4-2026", **{**espera, "url": None})  # sin enlace a PLACSP
        _insertar(c, "ted:5-2026", **espera, fecha_limite=_dia(-1))
        _insertar(c, "ted:6-2026", **espera, estado="RES")

    filas = dedupe_repo.ted_esperando_placsp("2026-11-15T00:00:00+00:00")

    assert [(f["id_externo"], f["en_bd"]) for f in filas] == [
        ("ted:1-2026", False),
        ("ted:8-2026", True),
    ]
    assert filas[0]["fecha_publicacion"] == _dia(-3)


def test_integration_andalucia_para_documentos(db) -> None:
    ficha = {"url": _FICHA_ANDALUCIA}
    eice = "placsp_agregadas:EICE21"
    with connect() as c:
        _insertar(c, f"{eice}:SIN-DOCS", **ficha)
        _insertar(c, f"{eice}:RECIENTE", **ficha)
        _documento(c, f"{eice}:RECIENTE")
        _insertar(c, f"{eice}:LEIDA", **ficha, fecha_publicacion=_dia(-40))
        _documento(c, f"{eice}:LEIDA")
        _insertar(c, f"{eice}:ADJ", **ficha, estado="ADJ")
        _insertar(c, f"{eice}:VENCIDA", **ficha, fecha_limite=_dia(-1))
        _insertar(c, "placsp_agregadas:X:M", url="https://contratos-publicos.comunidad.madrid/x")
        _insertar(c, "placsp:1:EXP", **ficha)
        _insertar(c, f"{eice}:DUPLICADA", **ficha)
        _marcar(c, f"{eice}:DUPLICADA", "placsp:1:EXP")

    filas = DocumentosRepository().andalucia_para_documentos()

    assert [f["id_externo"] for f in filas] == [f"{eice}:SIN-DOCS", f"{eice}:RECIENTE"]


def test_integration_completar_ted_pone_el_anuncio_una_sola_vez(db) -> None:
    with connect() as c:
        _insertar(c, "ted:678766-2026")

    primera = dp.completar_documentos_ted()
    segunda = dp.completar_documentos_ted()

    assert (primera.con_documentos, segunda.candidatas) == (1, 0)
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id, tipo, uri, source_hash, status FROM documentos"
        ).fetchall()
    assert [tuple(f) for f in filas] == [
        (
            "ted:678766-2026",
            "additional",
            "https://ted.europa.eu/es/notice/678766-2026/pdf",
            "ted-678766-2026",
            "pending",
        )
    ]


def _cambio(dias: int) -> dict[str, str]:
    """``fecha_actualizacion_fuente`` como la escribe Socrata."""
    return {"fecha_actualizacion_fuente": f"{_dia(dias)}T09:00:15.740Z"}


def test_integration_pscp_para_documentos(db) -> None:
    with connect() as c:
        _insertar(c, "pscp:SIN-DOCS", **_TIC)
        _insertar(c, "pscp:RECIENTE", **_TIC)
        _documento(c, "pscp:RECIENTE")
        _insertar(c, "pscp:YA-LEIDA", **_TIC, fecha_publicacion=_dia(-40))
        _documento(c, "pscp:YA-LEIDA")
        _condicion(c, "pscp:YA-LEIDA")
        sin_etiqueta = {**_TIC, "tecnologia": None}
        _insertar(c, "pscp:LIMPIEZA", **sin_etiqueta)
        # Solo por CPV 48/72: no se publica, pero su anuncio TED sí.
        _insertar(c, "pscp:SOLO-CPV", **sin_etiqueta, inclusion_reason="cpv_ti_universe")
        # Cerradas: la ficha guarda su última fase, y los pliegos están en la del anuncio.
        _insertar(c, "pscp:CERRADA", **_TIC, estado="ADJ")  # sin cambio que fechar
        _insertar(c, "pscp:RESUELTA", **_TIC, estado="RES", **_cambio(-1))
        _insertar(c, "pscp:VENCIDA", **_TIC, fecha_limite=_dia(-5), **_cambio(-2))
        _insertar(c, "pscp:LEIDA", **_TIC, estado="RES", **_cambio(-1))
        _documento(c, "pscp:LEIDA")
        _condicion(c, "pscp:LEIDA")
        _insertar(c, "pscp:AGREGADA", **_TIC, estado="AGR", **_cambio(-1))
        _insertar(c, "pscp:VIEJA", **_TIC, estado="RES", **_cambio(-30))
        _insertar(c, "pscp:SIN-ESTADO", **_TIC, estado=None, **_cambio(-3))
        # Republicación de una agregada de PLACSP: su ficha lee los pliegos de la canónica.
        _insertar(c, "placsp_agregadas:1:X", **_TIC, estado="ADJ")
        _insertar(c, "pscp:DUPLICADA", **_TIC, estado="ADJ", **_cambio(-1))
        _marcar(c, "pscp:DUPLICADA", "placsp_agregadas:1:X")

    repo = DocumentosRepository()
    pasada = [f["id_externo"] for f in repo.pscp_para_documentos()]
    barrido = [f["id_externo"] for f in repo.pscp_para_documentos(dias_cambio=None)]

    # Las vigentes delante (sin documentos primero), para que un retoque masivo del
    # dataset no deje sin presupuesto su refresco; las cerradas, solo si cambiaron
    # en la última semana. La vigente leída hace 40 días no se vuelve a pedir.
    assert pasada == [
        "pscp:SIN-DOCS",
        "pscp:SOLO-CPV",
        "pscp:RECIENTE",
        "pscp:RESUELTA",
        "pscp:VENCIDA",
        "pscp:SIN-ESTADO",
    ]
    # El barrido lee todas las cerradas sin documentos.
    assert barrido == [*pasada, "pscp:VIEJA", "pscp:CERRADA"]


def test_integration_pscp_relee_lo_que_no_tiene_condiciones_al_dia(db) -> None:
    antigua = {**_TIC, "fecha_publicacion": _dia(-40), **_cambio(-1)}
    with connect() as c:
        for id_externo in ("pscp:SIN-CONDICIONES", "pscp:AL-DIA", "pscp:CAMBIADA"):
            _insertar(c, id_externo, **antigua)
            _documento(c, id_externo)
        _condicion(c, "pscp:AL-DIA")
        _condicion(c, "pscp:CAMBIADA", leida=-5)  # antes de que la fuente la cambiara
        # Cerrada: cambia de fase, no lo que pedía el anuncio.
        _insertar(c, "pscp:RESUELTA", **antigua, estado="RES")
        _documento(c, "pscp:RESUELTA")
        _condicion(c, "pscp:RESUELTA", leida=-5)

    filas = DocumentosRepository().pscp_para_documentos()

    assert {f["id_externo"]: f["condiciones_al_dia"] for f in filas} == {
        "pscp:SIN-CONDICIONES": False,
        "pscp:CAMBIADA": False,
    }


def test_integration_pscp_relee_el_basado_hasta_saber_su_marco(db) -> None:
    ref = "pscp:a99ff7ce:1431-0003/2025"
    basado = {**_TIC, "estado": "RES", **_cambio(-1), "sistema_contratacion": "basado_marco"}
    with connect() as c:
        _insertar(c, "pscp:BASADO", **basado)
        _insertar(c, "pscp:NINGUNO", **{**basado, "sistema_contratacion": "ninguno"})
        for id_externo in ("pscp:BASADO", "pscp:NINGUNO"):
            _documento(c, id_externo)
            _condicion(c, id_externo)
        # Sin pliegos nunca deja de ser candidata: delante, taparía al basado.
        _insertar(c, "pscp:SIN-PLIEGOS", **{**basado, "sistema_contratacion": None})
    repo = DocumentosRepository()
    assert [(f["id_externo"], f["falta_marco"]) for f in repo.pscp_para_documentos()] == [
        ("pscp:BASADO", True),
        ("pscp:SIN-PLIEGOS", False),
    ]

    aviso = CondicionesDeAviso("pscp:BASADO", CondicionesCodice(), marco_ref=ref)
    guardar_condiciones_de_avisos([aviso])
    assert [f["id_externo"] for f in repo.pscp_para_documentos()] == ["pscp:SIN-PLIEGOS"]

    # Ni otra lectura de la ficha ni la del dataset, que no lo traen, lo borran.
    guardar_condiciones_de_avisos([replace(aviso, marco_ref=None)])
    upsert_licitaciones_with_history(
        [Licitacion(id_externo="pscp:BASADO", titulo="Suport", estado="RES", fuente="pscp")],
        source="pscp",
    )
    with connect() as c:
        guardado = c.execute(
            "SELECT marco_ref, (SELECT count(*) FROM licitacion_solvencia k "
            "WHERE k.licitacion_id = l.id_externo) FROM licitaciones l "
            "WHERE id_externo = 'pscp:BASADO'"
        ).fetchone()
    assert tuple(guardado) == (ref, 1)


def test_integration_pscp_lee_antes_lo_que_no_tiene_condiciones(db) -> None:
    with connect() as c:
        for id_externo, dias in (("pscp:YA-LEIDA", -1), ("pscp:SIN-LEER", -30)):
            _insertar(c, id_externo, **_TIC, **_cambio(dias))
            _documento(c, id_externo)
        _condicion(c, "pscp:YA-LEIDA")

    filas = DocumentosRepository().pscp_para_documentos()

    assert [f["id_externo"] for f in filas] == ["pscp:SIN-LEER", "pscp:YA-LEIDA"]


def test_integration_las_condiciones_de_la_pscp_se_sirven_y_sobreviven_a_la_reingesta(db) -> None:
    ident = "pscp:LOTS"
    with connect() as c:
        _insertar(c, ident, **_TIC)
    aviso = leer_anuncio(ident, json.loads(_ANUNCI_CON_LOTES)["dades"]["publicacio"])
    guardar_condiciones_de_avisos([aviso])
    guardar_condiciones_de_avisos([aviso])

    leidas = condiciones_oficiales(ident)
    assert leidas is not None
    assert (leidas.fuente, leidas.licitacion_id) == ("pscp", ident)
    assert [(a.lote_numero, len(a.criterios), len(a.garantias)) for a in leidas.ambitos] == [
        ("1", 4, 1),
        ("2", 4, 1),
    ]
    assert leidas.ambitos[0].lote_titulo == "Premi d'acceleració categoria júnior"

    # El dataset vuelve a traer la fila cada día, sin nada de esto.
    upsert_licitaciones_with_history(
        [Licitacion(id_externo=ident, titulo="Premis", estado="PUB", fuente="pscp")],
        source="pscp",
    )
    assert condiciones_oficiales(ident) == leidas


def test_integration_reempareja_los_ted_antiguos_por_id_evl(db) -> None:
    url = f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D"
    with connect() as c:
        _insertar(c, "2025/EXP-1", url=url, organo_contratacion="Ministerio")
        _insertar(c, "ted:400000-2026", url=url.replace("%2F", "%2f"), fecha_publicacion=_dia(-60))
        _insertar(c, "ted:400001-2026", url="https://ted.europa.eu/es/notice/400001-2026/pdf")

    assert reemparejar_ted_por_id_evl().confirmados == 1
    assert _marcas() == {"ted:400000-2026": ("2025/EXP-1", "confirmed")}
    # Lo ya emparejado sale de la consulta: reejecutar no evalúa nada.
    assert reemparejar_ted_por_id_evl().evaluadas == 0


def test_integration_el_ted_que_enlaza_un_expediente_anulado_cuelga_de_su_republicacion(
    db,
) -> None:
    """El aviso TED enlaza la versión anulada; los pliegos están en la nueva.

    Solo tras confirmar la marca anulada → republicación: la ``pending`` de
    republicaciones es una heurística que dos lotes también cumplen.
    """
    anulada = f"{_DEEPLINK}xtu3AOou8yMS7pcxhTeWOg%3D%3D"
    marcas = {
        "2020/204": ("2026/204", "pending"),
        # La republicación también está escondida.
        "2020/300": ("2026/300", "confirmed"),
        "2026/300": ("2026/301", "confirmed"),
        # No está anulada.
        "2020/400": ("2026/400", "confirmed"),
        # Un mismo idEvl lleva a dos canónicas.
        "2020/500": ("2026/500", "confirmed"),
        "2020/501": ("2026/501", "confirmed"),
        # La canónica es otro aviso TED.
        "2020/600": ("ted:600-2026", "confirmed"),
    }
    with connect() as c:
        _insertar(c, "2020/204", url=anulada, estado="ANUL", organo_contratacion="FUNDAE")
        _insertar(c, "2026/204", url=f"{_DEEPLINK}NUEVA", organo_contratacion="FUNDAE")
        _insertar(c, "ted:829396-2026", url=anulada)
        for numero, evl in ((300, "OCULTA"), (400, "PUB"), (500, "AMBIGUA"), (600, "HACIA-TED")):
            _insertar(c, f"ted:{numero}000-2026", url=f"{_DEEPLINK}{evl}")
        for anterior, evl, estado in (
            ("2020/300", "OCULTA", "ANUL"),
            ("2020/400", "PUB", "PUB"),
            ("2020/500", "AMBIGUA", "ANUL"),
            ("2020/501", "AMBIGUA", "ANUL"),
            ("2020/600", "HACIA-TED", "ANUL"),
        ):
            _insertar(c, anterior, url=f"{_DEEPLINK}{evl}", estado=estado)
        for nueva in ("2026/300", "2026/301", "2026/400", "2026/500", "2026/501", "ted:600-2026"):
            _insertar(c, nueva)
        for dup, (canonica, status) in marcas.items():
            _marcar(c, dup, canonica, status)

    assert reemparejar_ted_por_id_evl().confirmados == 0

    # Una persona confirma la republicación en la cola de revisión.
    with connect() as c:
        c.execute(
            "UPDATE licitaciones_duplicados SET status = 'confirmed', resolved_at = now() "
            "WHERE licitacion_id = '2020/204'"
        )

    assert reemparejar_ted_por_id_evl().confirmados == 1
    assert _marcas() == {
        **marcas,
        "2020/204": ("2026/204", "confirmed"),
        "ted:829396-2026": ("2026/204", "confirmed"),
    }


def test_integration_el_relanzamiento_en_plazo_vuelve_a_verse_y_se_lleva_su_aviso_ted(
    db,
) -> None:
    """2026/7738 relanza 2026/6486, ya resuelto, y la republicación lo escondía."""
    viva = f"{_DEEPLINK}0RTZXM9ru4owYTJJ03sHog%3D%3D"
    tapada_por = {
        "2026/7738": "2026/6486",
        "ted:823496-2026": "2026/6486",
        "pscp:copia": "2026/6486",
        "2026/9001": "2026/6486",
        "2026/9002": "2026/sin-fecha",
        "2026/9003": "2026/6486",
        "pscp:mismo-dia": "pscp:cerrada",
        "pscp:u2:X1.1": "pscp:u1:X1",
        "pscp:u3:X1": "pscp:u1:X1",
        "pscp:u4:Z": "pscp:u1:X1",
    }
    with connect() as c:
        for id_externo, estado, publicada, url in (
            ("2026/6486", "RES", "2026-11-10", f"{_DEEPLINK}CERRADA"),
            ("2026/7738", "PUB", "2026-11-26", viva),
            ("ted:823496-2026", "PUB", "2026-11-26", viva),
            # Copia de otra fuente, posterior y con el estado atrasado (la `pending` del
            # mismo expediente sin CPV que escribe `detect_duplicates`): se queda.
            ("pscp:copia", "PUB", "2026-11-12", None),
            # Decidida por una persona: se queda.
            ("2026/9000", "PUB", "2026-11-30", None),
            # En PLACSP las fechas no cuentan, como en la vista de canónicas (v205): el
            # mismo día, en evaluación o con la canónica sin fecha, se va.
            ("2026/9001", "EV", "2026-11-10T10:11:12+01:00", None),
            ("2026/sin-fecha", "RES", None, None),
            ("2026/9002", "PUB", "2026-11-30", None),
            # Un anuncio previo no relanza nada: se queda.
            ("2026/9003", "PRE", "2026-11-30", None),
            # En PSCP, como en la vista (v208), relanza otro código publicado un día
            # posterior: la del mismo día y la ficha de fase del mismo código se quedan.
            ("pscp:cerrada", "RES", "2026-11-10", None),
            ("pscp:mismo-dia", "PUB", "2026-11-10", None),
            ("pscp:u1:X1", "ANUL", "2026-11-12", None),
            ("pscp:u2:X1.1", "PUB", "2026-11-16", None),
            ("pscp:u3:X1", "PUB", "2026-11-16", None),
            # Otro código en PUB, pero su expediente ya está adjudicado: fase atrasada.
            ("pscp:u4:Z", "PUB", "2026-11-16", None),
            ("pscp:u5:Z", "ADJ", "2026-11-16", None),
        ):
            _insertar(c, id_externo, estado=estado, fecha_publicacion=publicada, url=url)
        for dup, canonica in tapada_por.items():
            _marcar(c, dup, canonica, "pending")
        _marcar(c, "2026/9000", "2026/6486", "pending", "2026-12-01T00:00:00+00:00")

    assert retirar_marcas_que_tapan() == 4
    # El aviso TED enlaza la licitación viva: la referencia exacta lo lleva detrás de ella.
    assert reemparejar_ted_por_id_evl().confirmados == 1
    assert _marcas() == {
        "ted:823496-2026": ("2026/7738", "confirmed"),
        "pscp:copia": ("2026/6486", "pending"),
        "2026/9000": ("2026/6486", "pending"),
        "2026/9003": ("2026/6486", "pending"),
        "pscp:mismo-dia": ("pscp:cerrada", "pending"),
        "pscp:u3:X1": ("pscp:u1:X1", "pending"),
        "pscp:u4:Z": ("pscp:u1:X1", "pending"),
    }


@pytest.mark.parametrize(
    ("tecnologia", "resultado", "marcas"),
    [
        (
            "SAP",
            RepublicacionesTed(marcadas=["ted:675385-2026"]),
            {"ted:675385-2026": (_PSCP_1428, "confirmed")},
        ),
        # Fuera del universo tecnológico la superficie pública no sirve la ficha PSCP:
        # el TED no se esconde tras ella.
        (None, RepublicacionesTed(sin_canonica_visible=["ted:675385-2026"]), {}),
    ],
    ids=["se-publica", "no-se-publica"],
)
def test_integration_la_ficha_pscp_empareja_su_anuncio_ted(
    db, tecnologia, resultado, marcas
) -> None:
    with connect() as c:
        _insertar(c, _PSCP_1428, analysis_universe="pscp_observed", tecnologia=tecnologia)
        _insertar(c, "ted:675385-2026")

    # 999-2026 no está en la BD.
    assert marcar_republicaciones_ted(_PSCP_1428, ["675385-2026", "999-2026"]) == resultado
    assert _marcas() == marcas


@pytest.mark.parametrize(
    "titulo",
    # Con un título tan corto la superficie pública no sirve la ficha, pero se lee igual.
    ["Subministrament de divers programari", "Llicències SAP"],
    ids=["se-publica", "no-se-publica"],
)
def test_integration_el_aviso_de_otro_contrato_ni_se_empareja_ni_recibe_los_pliegos(
    db, titulo
) -> None:
    ajeno = "ted:675385-2026"
    with connect() as c:
        _insertar(
            c,
            _PSCP_1428,
            titulo=titulo,
            url=_FICHA_PSCP,
            analysis_universe="pscp_observed",
            tecnologia="SAP",
            valor_estimado=150000.0,
        )
        _insertar(
            c,
            ajeno,
            titulo="Mantenimiento del equipamiento electromédico",
            organo_contratacion="Servicio Madrileño de Salud",
            valor_estimado=9000000.0,
        )

    resumen = _completar_pscp(obtener=_Portal(_DETALLE_PSCP))

    assert _marcas() == {}
    assert DocumentosRepository().list_by_licitacion(ajeno) == []
    # Los de la propia ficha se guardan igual.
    assert (resumen.con_documentos, resumen.emparejadas, resumen.errores) == (1, 0, [])


@pytest.mark.parametrize("filas", [1, 0], ids=["con_lote", "sin_lote"])
def test_integration_el_paso_de_documentos_corre_una_vez_por_pasada(db, filas) -> None:
    """Con lote va dentro de ``_post_ingestion``; sin lote, directo. Nunca dos veces."""
    completadas: list[str] = []

    resultado = base.run_connector(_Conector(lambda: completadas.append("x"), filas=filas))

    assert resultado.parsed == filas
    assert completadas == ["x"]
