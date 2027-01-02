"""Quién se presentó, leído de la ficha del portal del comprador (``scraper.actas_plataforma``).

Las fichas son fragmentos de las reales, con empresas inventadas.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pytest

from db.database import connect
from db.repositories.documentos import TIPO_ACTA, DocumentosRepository
from db.repositories.puntuaciones_acta import (
    ActaStatus,
    LoteDelExpediente,
    Portal,
    PuntuacionesActaRepository,
)
from scheduler.reprocesos import _buscar_actas
from scraper import actas_plataforma as ap
from services.puntuaciones_acta import EXTRACTION_VERSION, puntuaciones_de_licitacion
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion, sembrar_lote

_NOCHE = datetime(2027, 1, 4, 20, tzinfo=UTC)
_FICHA_PSCP = (
    "https://contractaciopublica.cat/ca/detall-publicacio/00000000-1111-2222-3333-444444444444"
)
_URL_PSCP = f"{_FICHA_PSCP}/300000002"
_URL_EUSKADI = (
    "https://www.contratacion.euskadi.eus/webkpe00-kpeperfi/es/contenidos/anuncio_contratacion/"
    "expjaso700001/es_doc/index.html"
)
_URL_ANDALUCIA = (
    "https://www.juntadeandalucia.es/haciendayadministracionpublica/apl/pdc-front-publico/"
    "perfiles-licitaciones/detalle-licitacion?idExpediente=000001000001"
)
_HUELLA = "0123456789abcdef0123456789abcdef"  # pragma: allowlist secret


def _empresa(nombre: str, **campos: Any) -> dict[str, Any]:
    return {
        "empresa": nombre,
        "noOberta": False,
        "observacions": None,
        "ofertaEconomica": 0,
        "puntuacioOfertaEconomica": None,
        "puntuacioCriterisAutomatics": None,
        "sumaPuntuacioCriterisJudiciValor": None,
        "puntuacioTotal": None,
        **campos,
    }


def _fase(codigo: int, publicacion: int, *lotes: dict[str, Any], **publicado: Any) -> Any:
    return {
        "fase": codigo,
        "publicacioId": publicacion,
        "navegacioFases": [
            {"fase": 1008286, "publicacioId": 300000001},
            {"fase": 1000042, "publicacioId": 300000002},
        ],
        "dades": {"publicacio": {"dadesPublicacioLot": list(lotes), **publicado}},
    }


_EVALUACION = _fase(
    1008286,
    300000001,
    {
        "numeroLot": "1",
        "identitatEmpresa": [
            _empresa(
                "ALFA SISTEMES, S.L.",
                ofertaEconomica=52406.0,
                puntuacioOfertaEconomica=88.33,
                puntuacioCriterisAutomatics=0,
                sumaPuntuacioCriterisJudiciValor=5,
                puntuacioTotal=93.33,
            ),
            _empresa(
                "BETA DADES, S.A.",
                ofertaEconomica=61000.5,
                puntuacioOfertaEconomica=70,
                puntuacioCriterisAutomatics=0,
                sumaPuntuacioCriterisJudiciValor=10,
                puntuacioTotal=80,
            ),
            _empresa(
                "GAMMA NUVOL, S.L.", observacions={"text": "Exclosa: l'oferta NO APTA al sobre B"}
            ),
        ],
    },
    {"numeroLot": "2", "identitatEmpresa": [_empresa("ALFA SISTEMES, S.L.")]},
    informesActesMesesContractacio={
        "docs": [{"id": 300001, "titol": "Acta de la mesa.pdf", "hash": _HUELLA}]
    },
    altraDocumentacio={"docs": [{"id": 300002, "titol": "Plec.pdf", "hash": _HUELLA}]},
)
_ADJUDICACION = _fase(1000042, 300000002, {"numeroLot": "1"})
_PSCP = {"/300000002": _ADJUDICACION, "/300000001": _EVALUACION}


def _servir(respuestas: dict[str, Any]) -> Callable[..., bytes]:
    """El portal: responde al primer trozo de URL que casa, y falla con lo demás."""

    def obtener(url: str, cuerpo: bytes | None = None) -> bytes:
        for trozo, respuesta in respuestas.items():
            if trozo in url:
                return (respuesta if isinstance(respuesta, str) else json.dumps(respuesta)).encode()
        raise OSError(f"404 {url}")

    return obtener


def _campo(etiqueta: str, valor: str) -> str:
    return (
        f'<div class="row"><div class="col-xs-12 col-sm-4">{etiqueta}</div>'
        f'<div class="col-xs-6 col-md-8"><p>{valor}</p></div></div>'
    )


def _fichero(numero: int, nombre: str, tipo: str) -> str:
    enlace = f"<a onclick=\"descargarFichero('{numero}')\"><i>{nombre}</i></a>"
    return _campo("Nombre del fichero", enlace) + _campo("Tipo de fichero", tipo)


_EUSKADI = f"""<html><body>
<div id="tabs-5">
{_fichero(501, "DEUC.zip", "DEUC")}
{_fichero(502, "1- Memoria justificativa.pdf", "Otros")}
{_fichero(503, "11-_Propuesta_Mesa_signed.pdf", "Acta de la mesa")}
{_fichero(504, "Informe_Tecnico.pdf", "Otros")}
</div>
<div id="tabs-6">
{_campo("Identificador", "LOTE 1")}{_campo("Objeto del contrato", "Licencias de red")}
{_campo("Identificador", "LOTE 2")}{_campo("Objeto del contrato", "Licencias de correo")}
</div>
<div id="tabs-8">
{_campo("Raz&oacute;n Social", "ALFA SISTEMAS SL")}{_campo("Lote", "LOTE 1")}
{_campo("Email ", "ventas@alfa.example")}
{_campo("Raz&oacute;n Social", "UTE BETA-GAMMA")}{_campo("Lote", "LOTE 2")}
{_campo("Raz&oacute;n Social", "ALFA SISTEMAS SL")}{_campo("Lote", "LOTE 2")}
</div></body></html>"""


def _andaluz(nombre: str, categoria: str, estado: str = "Activo") -> dict[str, str]:
    return {
        "id": f"00000{abs(hash(nombre)) % 9000 + 1000}",
        "nombre": nombre,
        "categoria": categoria,
        "estado": estado,
        "sha256": f"{abs(hash(nombre)):064x}"[:64],
    }


_ANDALUCIA = {
    "hits": {
        "hits": [
            {
                "_source": {
                    "documentos": [
                        _andaluz("PCAP.pdf", "Pliego de cláusulas administrativas"),
                        _andaluz("Extracto acta 2.pdf", "Actas del órgano de asistencia"),
                        _andaluz("Certificado licitadores", "Documento adicional"),
                        _andaluz("Designación de la mesa", "Documento adicional"),
                        _andaluz("Acta vieja", "Actas del órgano de asistencia", "Inactivo"),
                    ]
                }
            }
        ]
    }
}


def _lote(numero: str | None, titulo: str | None, adjudicado: float | None) -> LoteDelExpediente:
    return {"numero": numero, "titulo": titulo, "adjudicado": adjudicado}


# ── Lo que se lee de cada portal ─────────────────────────────────────────────


def test_pscp_trae_la_evaluacion_aunque_la_ficha_sea_de_la_adjudicacion() -> None:
    ficha = ap.leer_pscp(_URL_PSCP, _servir(_PSCP))
    assert ficha is not None
    assert (ficha.url, ficha.source_hash) == (f"{_FICHA_PSCP}/300000001", "pscp-300000001")
    assert [(a.tipo, a.filename) for a in ficha.actas] == [(TIPO_ACTA, "Acta de la mesa.pdf")]

    texto, filas = ap.filas_de(ficha, "pscp", [_lote("1", None, 52406.0), _lote("2", None, None)])
    totales = {
        (f["lote_numero"], f["licitador_nombre"]): (f["puntos"], f["oferta"], f["excluida"])
        for f in filas
        if f["criterio"] is None
    }
    assert totales == {
        ("1", "ALFA SISTEMES, S.L."): (93.33, 52406.0, False),
        ("1", "BETA DADES, S.A."): (80, 61000.5, False),
        ("1", "GAMMA NUVOL, S.L."): (None, None, True),
        ("2", "ALFA SISTEMES, S.L."): (None, None, False),
    }
    # El criterio que nadie puntúa no existe en este contrato.
    assert [(f["criterio"], f["es_precio"]) for f in filas if f["criterio"]] == [
        ("Oferta económica", True),
        ("Juicio de valor", False),
    ] * 2
    assert "Lote 1 · GAMMA NUVOL, S.L. · Excluida" in texto.splitlines()
    assert all(f["cita"] in texto.splitlines() for f in filas)


@pytest.mark.parametrize("adjudicado", [63411.26, None])
def test_una_oferta_que_no_cuadra_con_lo_adjudicado_no_se_ensena(adjudicado: float | None) -> None:
    """El mismo campo trae a veces el importe con IVA, o los puntos."""
    ficha = ap._evaluacion_pscp(_EVALUACION, "https://x/expedient/300000001/300000001")
    _, filas = ap.filas_de(ficha, "pscp", [_lote("1", None, adjudicado)])
    assert {f["oferta"] for f in filas} == {None}


def test_el_nif_que_el_portal_escribe_en_el_nombre_no_se_guarda() -> None:
    ficha = ap.Ficha(
        url="https://x",
        source_hash="x",
        presentados=[
            ap.Presentado("MARÍA EJEMPLO PÉREZ (NIF 12.345.678-Z)"),
            ap.Presentado("ALFA SISTEMES, S.L. - B12345674"),
        ],
    )
    texto, filas = ap.filas_de(ficha, "euskadi", [])
    assert [f["licitador_normalizado"] for f in filas] == ["MARIA EJEMPLO PEREZ", "ALFA SISTEMES"]
    assert texto.splitlines()[1:] == ["MARÍA EJEMPLO PÉREZ", "ALFA SISTEMES, S.L."]


def test_euskadi_casa_sus_lotes_por_el_titulo() -> None:
    ficha = ap.leer_euskadi(_URL_EUSKADI, _servir({"expjaso700001": _EUSKADI}))
    assert ficha is not None
    assert [a.filename for a in ficha.actas] == [
        "Acta de la mesa - 11-_Propuesta_Mesa_signed.pdf",
        "Informe_Tecnico.pdf",
    ]
    lotes = [_lote("652036", "Licencias de Red", 1.0), _lote("652029", "Licencias de correo", 2.0)]
    texto, filas = ap.filas_de(ficha, "euskadi", lotes)
    assert [(f["lote_numero"], f["licitador_nombre"]) for f in filas] == [
        ("652036", "ALFA SISTEMAS SL"),
        ("652029", "UTE BETA-GAMMA"),
        ("652029", "ALFA SISTEMAS SL"),
    ]
    assert "alfa.example" not in texto
    # Sin título que los case, el número que escribe el portal.
    assert ap.filas_de(ficha, "euskadi", [])[1][0]["lote_numero"] == "1"


def test_andalucia_solo_enlaza_lo_que_dice_quien_se_presento() -> None:
    ficha = ap.leer_andalucia(_URL_ANDALUCIA, _servir({"/apl/": _ANDALUCIA}))
    assert ficha is not None
    assert ficha.presentados == []
    assert [(a.tipo, a.filename) for a in ficha.actas] == [
        (TIPO_ACTA, "Extracto acta 2.pdf"),
        (TIPO_ACTA, "Certificado licitadores"),
    ]


# ── El paso ──────────────────────────────────────────────────────────────────

_REPO = PuntuacionesActaRepository()


def _leer(portal: Portal, respuestas: dict[str, Any], **opciones: Any) -> ap.ResumenActas:
    opciones = {"ahora": _NOCHE, "pausa_s": 0, **opciones}
    return ap.completar_actas(portal, obtener=_servir(respuestas), **opciones)


def _de_mercado(**opciones: Any) -> list[str]:
    """Los expedientes cuyas actas en PDF le tocan al modelo."""
    return _REPO.actas_de_mercado(extraction_version=EXTRACTION_VERSION, limit=10, **opciones)


@pytest.fixture
def _bd(tmp_db: object) -> None:
    """Un expediente adjudicado, con varias ofertas, en cada portal."""
    for licitacion_id, url, fuente in (
        ("pscp:1", _URL_PSCP, "pscp"),
        ("agregada:euskadi", _URL_EUSKADI, "placsp_agregadas"),
        ("agregada:andalucia", _URL_ANDALUCIA, "placsp_agregadas"),
    ):
        sembrar_licitacion(licitacion_id, "Soporte", url=url, fuente=fuente, estado="ADJ")
        sembrar_adjudicacion(
            licitacion_id, "ALFA SISTEMES, S.L.", n_ofertas_recibidas=3, importe_adjudicado=52406.0
        )


@pytest.mark.usefixtures("_bd")
def test_lo_publicado_se_guarda_con_su_cita_y_no_se_vuelve_a_pedir() -> None:
    resumen = _leer("pscp", _PSCP)
    assert (resumen.candidatas, resumen.con_licitadores, resumen.con_actas) == (1, 1, 1)

    vista = puntuaciones_de_licitacion("pscp:1")
    assert vista is not None
    uno = next(lote for lote in vista.lotes if lote.lote_numero == "1")
    assert [(f.licitador, f.oferta) for f in uno.filas] == [
        ("ALFA SISTEMES, S.L.", 52406.0),
        ("BETA DADES, S.A.", 61000.5),
        ("GAMMA NUVOL, S.L.", None),
    ]
    documentos = {d["uri"]: d for d in DocumentosRepository().list_by_licitacion("pscp:1")}
    propia = documentos[f"{_FICHA_PSCP}/300000001"]
    assert (propia["tipo"], propia["status"], len(documentos)) == (TIPO_ACTA, "extracted", 2)
    (pagina,) = DocumentosRepository().list_pages_by_licitacion(
        "pscp:1", tipos=frozenset({TIPO_ACTA})
    )
    assert all(f["cita"] in pagina["texto"] for f in _REPO.list_puntuaciones("pscp:1"))

    assert _leer("pscp", _PSCP).candidatas == 0


@pytest.mark.usefixtures("_bd")
def test_con_solo_actas_en_pdf_queda_para_el_modelo() -> None:
    assert _leer("andalucia", {"/apl/": _ANDALUCIA}).con_actas == 1
    assert _REPO.get_extraccion("agregada:andalucia") is None
    assert _de_mercado() == ["agregada:andalucia"]
    assert _leer("andalucia", {}).candidatas == 0


@pytest.mark.usefixtures("_bd")
def test_con_los_nombres_y_sin_cifras_tambien_lo_lee_el_modelo() -> None:
    _leer("euskadi", {"expjaso700001": _EUSKADI})
    assert _de_mercado() == ["agregada:euskadi"]
    # La del portal no gasta modelo al cambiar de versión: la relee el portal.
    ids = _REPO.expedientes_pendientes(extraction_version="otra", limit=10)
    assert ids == []
    assert _REPO.fichas_por_leer(
        "euskadi", prefijo="https://www.contratacion", extraction_version="otra", limit=10
    )


@pytest.mark.usefixtures("_bd")
def test_una_ficha_sin_nada_consta_como_sin_acta() -> None:
    vacia = _fase(1008286, 300000002)
    del vacia["navegacioFases"]
    assert _leer("pscp", {"/300000002": vacia}).sin_nada == 1
    extraccion = _REPO.get_extraccion("pscp:1")
    assert extraccion is not None
    assert (extraccion["status"], extraccion["model"]) == ("sin_acta", "pscp")
    assert _leer("pscp", {"/300000002": vacia}).candidatas == 0


@pytest.mark.usefixtures("_bd")
def test_una_ficha_que_falla_vuelve_otro_dia() -> None:
    resumen = _leer("pscp", {})
    assert (resumen.candidatas, resumen.fallidas) == (1, 1)
    assert _leer("pscp", {}).candidatas == 0
    _pasa_un_dia()
    assert _leer("pscp", {}).candidatas == 1


def _pasa_un_dia() -> None:
    ayer = datetime.now(UTC) - timedelta(days=1)
    with connect() as conn:
        conn.execute("UPDATE acta_extracciones SET updated_at = %s", (ayer,))


@pytest.mark.usefixtures("_bd")
@pytest.mark.parametrize(
    ("status", "version"), [("error", EXTRACTION_VERSION), ("sin_acta", "otra"), ("ok", "otra")]
)
def test_una_ficha_que_ya_solo_enlaza_actas_no_se_pide_sin_fin(
    status: ActaStatus, version: str
) -> None:
    """Lo que constaba de ella se va: la lee el modelo, y el portal no vuelve a pedirla."""
    _REPO.guardar(
        "agregada:andalucia",
        status=status,
        extraction_version=version,
        model="andalucia",
        documentos_leidos=0,
        error_detail=None,
        filas=[],
    )
    _pasa_un_dia()
    assert _leer("andalucia", {"/apl/": _ANDALUCIA}).con_actas == 1
    assert _leer("andalucia", {"/apl/": _ANDALUCIA}).candidatas == 0
    assert _REPO.get_extraccion("agregada:andalucia") is None
    assert _de_mercado() == ["agregada:andalucia"]


_DE_DIA = datetime(2027, 1, 4, 12, tzinfo=UTC)


@pytest.mark.usefixtures("_bd")
def test_la_pscp_solo_se_lee_en_el_horario_que_pide() -> None:
    assert _leer("pscp", {}, ahora=_DE_DIA).candidatas == 0
    assert _leer("euskadi", {"expjaso700001": _EUSKADI}, ahora=_DE_DIA).candidatas == 1


@pytest.mark.usefixtures("_bd")
def test_de_dia_el_modelo_tampoco_baja_las_actas_de_la_pscp() -> None:
    acta = {"docs": [{"id": 300001, "titol": "Acta.pdf", "hash": _HUELLA}]}
    con_solo_actas = _fase(1008286, 300000002, informesActesMesesContractacio=acta)
    del con_solo_actas["navegacioFases"]
    assert _leer("pscp", {"/300000002": con_solo_actas}).con_actas == 1
    _leer("andalucia", {"/apl/": _ANDALUCIA})

    assert ap.prefijo_en_pausa(_NOCHE) is None
    assert sorted(_de_mercado()) == ["agregada:andalucia", "pscp:1"]
    assert _de_mercado(sin_prefijo=ap.prefijo_en_pausa(_DE_DIA)) == ["agregada:andalucia"]


@pytest.mark.usefixtures("_bd")
def test_el_atraso_termina_cuando_no_queda_ninguna_ficha() -> None:
    """``buscar-actas`` no se da por hecho mientras la PSCP esté fuera de su horario."""
    todo = {**_PSCP, "expjaso700001": _EUSKADI, "/apl/": _ANDALUCIA}
    buscar = partial(ap.buscar_actas_atrasadas, obtener=_servir(todo), pausa_s=0)
    # Mientras otro portal tenga trabajo, la PSCP no para la noche.
    assert buscar(ahora=_DE_DIA) == (False, False, {"pscp": 0, "euskadi": 1, "andalucia": 1}, [])
    assert buscar(ahora=_DE_DIA)[:2] == (False, True)
    assert buscar(ahora=_NOCHE) == (False, False, {"pscp": 1, "euskadi": 0, "andalucia": 0}, [])
    assert buscar(ahora=_NOCHE)[:2] == (True, False)


def _sembrar_ocho_de_la_pscp() -> None:
    for n in range(2, 9):
        sembrar_licitacion(f"pscp:{n}", "Soporte", url=_URL_PSCP, fuente="pscp", estado="ADJ")
        sembrar_adjudicacion(f"pscp:{n}", "ALFA SISTEMES, S.L.", n_ofertas_recibidas=3)


@pytest.mark.usefixtures("_bd")
def test_un_portal_caido_no_gasta_los_intentos_de_todos() -> None:
    _sembrar_ocho_de_la_pscp()
    resumen = _leer("pscp", {})
    assert (resumen.fallidas, resumen.cortada) == (5, True)


@pytest.mark.usefixtures("_bd")
def test_un_portal_caido_no_para_a_los_demas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ni gasta cinco intentos más en cada trozo: el cursor recuerda que hoy no responde."""
    _sembrar_ocho_de_la_pscp()
    todo = {"expjaso700001": _EUSKADI, "/apl/": _ANDALUCIA}
    monkeypatch.setattr(
        ap,
        "buscar_actas_atrasadas",
        partial(ap.buscar_actas_atrasadas, obtener=_servir(todo), pausa_s=0, ahora=_NOCHE),
    )
    primero = _buscar_actas("")
    assert (primero.terminado, primero.pausa) == (False, False)
    assert primero.contadores == {"pscp": 5, "euskadi": 1, "andalucia": 1}

    segundo = _buscar_actas(primero.cursor)
    assert (segundo.terminado, segundo.pausa) == (False, True)
    assert segundo.contadores == {"euskadi": 0, "andalucia": 0}

    # Otro día se vuelve a probar: quedaban tres de las ocho.
    assert _buscar_actas("2026-01-01 pscp").contadores["pscp"] == 3


@pytest.mark.usefixtures("_bd")
def test_sin_presupuesto_no_se_pide_nada() -> None:
    resumen = _leer("euskadi", {}, presupuesto_s=0)
    assert (resumen.candidatas, resumen.sin_presupuesto) == (0, True)


@pytest.mark.usefixtures("_bd")
def test_solo_entran_las_adjudicadas_con_mas_de_una_oferta() -> None:
    por_leer = partial(
        _REPO.fichas_por_leer,
        "pscp",
        prefijo="https://contractaciopublica.cat/",
        extraction_version=EXTRACTION_VERSION,
        limit=10,
    )
    sembrar_licitacion("pscp:2", "Sola", url=_URL_PSCP, fuente="pscp", estado="ADJ")
    sembrar_adjudicacion("pscp:2", "ALFA SISTEMES, S.L.", n_ofertas_recibidas=1)
    sembrar_licitacion("pscp:3", "Gemela", url=_URL_PSCP, fuente="pscp", estado="ADJ")
    sembrar_adjudicacion("pscp:3", "ALFA SISTEMES, S.L.", n_ofertas_recibidas=4)
    with connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES ('pscp:3', 'pscp:1', 'expediente', 1, 'confirmed')"
        )
    assert [f["licitacion_id"] for f in por_leer()] == ["pscp:1"]
    # La ficha no promete leer las que no entran.
    faltan = [lic for lic in ("pscp:1", "pscp:2", "pscp:3") if _REPO.falta_leer_su_ficha(lic)]
    assert faltan == ["pscp:1"]


@pytest.mark.usefixtures("_bd")
def test_los_lotes_del_expediente_traen_lo_adjudicado() -> None:
    lote_id = sembrar_lote("pscp:1", "1", "Xarxa")
    sembrar_adjudicacion("pscp:1", "BETA DADES, S.A.", lote_id=lote_id, importe_adjudicado=10.0)
    assert sorted(_REPO.lotes_del_expediente("pscp:1"), key=lambda fila: fila["numero"] or "") == [
        _lote(None, None, 52406.0),
        _lote("1", "Xarxa", 10.0),
    ]
