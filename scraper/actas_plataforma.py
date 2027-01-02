"""Quién se presentó a un expediente, leído de la ficha que publica el portal del comprador.

PLACSP enlaza las actas de la mesa en su feed (``scraper/codice_parser.py``) y las lee
un modelo (``services/puntuaciones_acta.py``). Los expedientes de la PSCP y los que
PLACSP solo agrega llegan sin ellas, pero la ficha pública del portal las tiene. Este
módulo la pide una vez, cuando el contrato ya está adjudicado y hubo más de una oferta:

- **PSCP** (Cataluña). El mismo JSON del que salen los pliegos trae, en la fase de
  evaluación, cada licitador por lote con sus puntos y su oferta.
- **Euskadi**. La ficha HTML lista las «Empresas Licitadoras» con su lote, sin puntos ni
  precio, y enlaza las actas y los informes.
- **Andalucía**. El JSON del buscador no dice quién se presentó: solo enlaza las actas.

Lo que el portal da como dato se guarda sin modelo, con la misma regla que lo demás
(ADR-014): la ficha queda como un documento ``acta`` de una página, con una línea por
licitador, y cada puntuación cita su línea. Lo que solo está en un PDF queda enlazado y
lo lee el modelo de noche (``scheduler/jobs/documentos_embeddings.py``).

Quedan fuera Madrid y Galicia, cuyo ``robots.txt`` prohíbe descargar esos ficheros, y
Navarra, que no los publica en la ficha.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urlparse

from lxml import html as lxml_html

from db.repositories.documentos import TIPO_ACTA, DocumentosRepository
from db.repositories.puntuaciones_acta import (
    PORTALES,
    ActaStatus,
    LoteDelExpediente,
    Portal,
    PuntuacionesActaRepository,
    PuntuacionNueva,
)
from db.upsert import DocumentoReferencia
from observability import get_logger
from scraper.documentos_plataforma import (
    _API_ANDALUCIA,
    _FALLOS_SEGUIDOS_MAX,
    _HOST_ANDALUCIA,
    _HOST_PSCP,
    HOST_EUSKADI,
    _expedientes_andalucia,
    _obtener_con_tope,
    documento_andalucia,
    id_expediente_andalucia,
    referencias_por_apartado_pscp,
    url_api_pscp,
    urls_de_fase_pscp,
)
from shared.normalization import fold_text, normalize_company
from shared.numeric import numero_publicado

log = get_logger(__name__)

#: Pide *url* al portal: GET, o POST si lleva cuerpo JSON.
Pedir = Callable[..., bytes]

_PREFIJOS: Final[dict[Portal, str]] = {
    "pscp": f"https://{_HOST_PSCP}/",
    "euskadi": f"https://{HOST_EUSKADI}/",
    "andalucia": f"https://{_HOST_ANDALUCIA}/",
}
_NOMBRE_DEL_PORTAL: Final[dict[Portal, str]] = {
    "pscp": "la Plataforma de Serveis de Contractació Pública",
    "euskadi": "la Plataforma de Contratación Pública en Euskadi",
    "andalucia": "el Perfil de Contratante de la Junta de Andalucía",
}

#: Lo que se publica de una adjudicación y dice quién se presentó, sobre texto plegado.
_ACTA_RE = re.compile(
    r"(?<![a-z])actas?(?![a-z])|valoraci|juicios? de valor|licitador|clasificaci|adjudicaci|informe"
)
#: Y lo que se le parece por el nombre y es de otra fase del expediente.
_NO_ACTA_RE = re.compile(
    r"pliego|criterios de adjudicaci|designaci|aclarator|aprobaci|memoria|necesidad"
    r"|insuficiencia|juridic|fiscaliz|modelo|(?<![a-z])deuc(?![a-z])"
)


@dataclass(frozen=True)
class Presentado:
    """Un licitador en un lote, tal como lo publica la ficha."""

    nombre: str
    #: Como lo escribe el portal («1», «LOTE 1»); ``None`` si el contrato no se divide.
    lote: str | None = None
    #: ``(criterio, es_precio, puntos)``.
    criterios: tuple[tuple[str, bool, float], ...] = ()
    total: float | None = None
    oferta: float | None = None
    excluida: bool = False


@dataclass(frozen=True)
class Ficha:
    """Lo que dice la ficha de un expediente adjudicado."""

    #: Página pública donde se lee, y su identidad como documento.
    url: str
    source_hash: str
    presentados: list[Presentado] = field(default_factory=list)
    actas: list[DocumentoReferencia] = field(default_factory=list)
    #: Etiqueta del lote en el portal → su título.
    titulos: dict[str, str] = field(default_factory=dict)


def _es_acta(texto: str) -> bool:
    plegado = fold_text(texto)
    return bool(_ACTA_RE.search(plegado)) and not _NO_ACTA_RE.search(plegado)


def _limpio(texto: object) -> str:
    return " ".join(str(texto or "").split())


# ── PSCP ─────────────────────────────────────────────────────────────────────

_FASE_EVALUACION_PSCP = "1008286"
_FASE_ADJUDICACION_PSCP = "1000042"
_APARTADOS_ACTA_PSCP = frozenset(
    {"informesActesMesesContractacio", "informesValoracio", "resolucioAdjudicacio"}
)
#: Campo del JSON → criterio y si es el precio. ``puntuacioCriterisAutomatics`` son las
#: fórmulas que no son el precio: ``suma…`` las junta con él.
_CRITERIOS_PSCP = (
    ("puntuacioOfertaEconomica", "Oferta económica", True),
    ("puntuacioCriterisAutomatics", "Otros criterios automáticos", False),
    ("sumaPuntuacioCriterisJudiciValor", "Juicio de valor", False),
)


def leer_pscp(url: str, pedir: Pedir) -> Ficha | None:
    """La evaluación de la ficha catalana y, si no nombra a nadie, la adjudicación.

    ``licitaciones.url`` lleva a la última fase publicada; ``navegacioFases`` enlaza las
    demás. Son dos o tres peticiones.
    """
    api = url_api_pscp(url)
    if api is None:
        return None
    de_la_url = json.loads(pedir(api))
    ficha = Ficha(url=url, source_hash="")
    for fase in (_FASE_EVALUACION_PSCP, _FASE_ADJUDICACION_PSCP):
        datos = de_la_url
        if str(datos.get("fase")) != fase:
            enlaces = urls_de_fase_pscp(api, de_la_url, fase)
            if not enlaces:
                continue
            datos = json.loads(pedir(enlaces[0]))
        ficha = replace(_evaluacion_pscp(datos, api), actas=ficha.actas + _actas_pscp(datos))
        if ficha.presentados:
            break
    return ficha


def _actas_pscp(datos: Mapping[str, object]) -> list[DocumentoReferencia]:
    referencias = {
        referencia.uri: replace(referencia, tipo=TIPO_ACTA)
        for apartado, referencia in referencias_por_apartado_pscp(datos.get("dades"))
        if apartado in _APARTADOS_ACTA_PSCP
    }
    return list(referencias.values())


def _evaluacion_pscp(datos: dict[str, Any], api: str) -> Ficha:
    # Diferido: las reglas arrastran el cliente del modelo.
    from services.puntuaciones_acta_reglas import dice_exclusion

    publicacion = str(datos.get("publicacioId") or "")
    presentados: list[Presentado] = []
    lotes = ((datos.get("dades") or {}).get("publicacio") or {}).get("dadesPublicacioLot")
    for lote in lotes or []:
        for empresa in lote.get("identitatEmpresa") or []:
            total = _numero(empresa.get("puntuacioTotal"))
            observaciones = str((empresa.get("observacions") or {}).get("text") or "")
            presentados.append(
                Presentado(
                    nombre=_limpio(empresa.get("empresa")),
                    lote=_limpio(lote.get("numeroLot")) or None,
                    criterios=tuple(
                        (criterio, es_precio, puntos)
                        for campo, criterio, es_precio in _CRITERIOS_PSCP
                        if (puntos := _numero(empresa.get(campo))) is not None
                    ),
                    total=total,
                    oferta=_numero(empresa.get("ofertaEconomica")),
                    excluida=bool(
                        empresa.get("noOberta") or (not total and dice_exclusion(observaciones))
                    ),
                )
            )
    expediente = api.rsplit("/", 2)[-2]
    return Ficha(
        url=f"https://{_HOST_PSCP}/ca/detall-publicacio/{expediente}/{publicacion}",
        source_hash=f"pscp-{publicacion}",
        presentados=presentados,
    )


def _numero(valor: object) -> float | None:
    return numero_publicado(valor) if isinstance(valor, int | float) else None


# ── Euskadi ──────────────────────────────────────────────────────────────────

_RUTA_EUSKADI = re.compile(r"/anuncio_contratacion/(exp\w{1,40})/es_doc/index\.html$")
_FICHERO_EUSKADI = re.compile(r"descargarFichero\('?(\d{1,15})'?\)")
_DESCARGA_EUSKADI = (
    f"https://{HOST_EUSKADI}/ac70cPublicidadWar/downloadDokusiREST/descargaFicheroPorIdFichero"
    "?idFichero={id}&R01HNoPortal=true"
)
#: Fila de la ficha: un ``div.row`` con la etiqueta y el valor en dos columnas.
_FILA_EUSKADI = "div[contains(concat(' ', normalize-space(@class), ' '), ' row ')]"


def leer_euskadi(url: str, pedir: Pedir) -> Ficha | None:
    """Las «Empresas Licitadoras» de la ficha vasca y los enlaces a sus actas."""
    ruta = _RUTA_EUSKADI.search(urlparse(url).path)
    if ruta is None:
        return None
    pagina = lxml_html.fromstring(pedir(url))
    presentados: list[Presentado] = []
    for etiqueta, valor in _pares_euskadi(pagina, "tabs-8"):
        if etiqueta == "Razón Social":
            presentados.append(Presentado(nombre=valor))
        elif etiqueta == "Lote" and presentados:
            presentados[-1] = replace(presentados[-1], lote=valor)
    titulos: dict[str, str] = {}
    identificador = ""
    for etiqueta, valor in _pares_euskadi(pagina, "tabs-6"):
        if etiqueta == "Identificador":
            identificador = valor
        elif etiqueta == "Objeto del contrato" and identificador:
            titulos.setdefault(identificador, valor)
    return Ficha(
        url=url,
        source_hash=f"euskadi-ficha-{ruta.group(1)}",
        presentados=presentados,
        actas=_actas_euskadi(pagina),
        titulos=titulos,
    )


def _pares_euskadi(pagina: lxml_html.HtmlElement, pestana: str) -> Iterable[tuple[str, str]]:
    for fila in pagina.xpath(f"//*[@id='{pestana}']//{_FILA_EUSKADI}"):
        columnas = [_limpio(c.text_content()) for c in fila.xpath("./div")]
        if len(columnas) == 2:
            yield columnas[0], columnas[1]


def _actas_euskadi(pagina: lxml_html.HtmlElement) -> list[DocumentoReferencia]:
    referencias: dict[str, DocumentoReferencia] = {}
    for enlace in pagina.xpath("//a[contains(@onclick, 'descargarFichero')]"):
        fichero = _FICHERO_EUSKADI.search(str(enlace.get("onclick")))
        filas = enlace.xpath(f"ancestor::{_FILA_EUSKADI}[1]")
        if fichero is None or not filas:
            continue
        detras = filas[0].xpath("following-sibling::div[1]/div")
        es_tipo = len(detras) == 2 and _limpio(detras[0].text_content()) == "Tipo de fichero"
        tipo = _limpio(detras[1].text_content()) if es_tipo else ""
        nombre = _limpio(enlace.text_content())
        if not _es_acta(f"{tipo} {nombre}"):
            continue
        uri = _DESCARGA_EUSKADI.format(id=fichero.group(1))
        referencias.setdefault(
            uri,
            DocumentoReferencia(
                tipo=TIPO_ACTA,
                uri=uri,
                # El orden de lectura sale del nombre, y el fichero puede llamarse «1234.pdf».
                filename=nombre if _es_acta(nombre) else f"{tipo} - {nombre}",
                source_hash=f"euskadi-{fichero.group(1)}",
            ),
        )
    return list(referencias.values())


# ── Andalucía ────────────────────────────────────────────────────────────────


def leer_andalucia(url: str, pedir: Pedir) -> Ficha | None:
    """Las actas, valoraciones y resoluciones que enlaza la ficha de la Junta."""
    identificador = id_expediente_andalucia(url)
    if identificador is None:
        return None
    cuerpo = json.dumps({"query": {"match": {"_id": identificador}}}).encode()
    referencias: dict[str, DocumentoReferencia] = {}
    for expediente in _expedientes_andalucia(json.loads(pedir(_API_ANDALUCIA, cuerpo))):
        documentos = expediente.get("documentos")
        for doc in documentos if isinstance(documentos, list) else []:
            leido = documento_andalucia(doc)
            if leido and _es_acta(f"{leido[0]} {leido[1].filename or ''}"):
                referencias.setdefault(leido[1].uri, replace(leido[1], tipo=TIPO_ACTA))
    return Ficha(url=url, source_hash="", actas=list(referencias.values()))


_LECTORES: Final[dict[Portal, Callable[[str, Pedir], Ficha | None]]] = {
    "pscp": leer_pscp,
    "euskadi": leer_euskadi,
    "andalucia": leer_andalucia,
}


# ── De la ficha a las filas ──────────────────────────────────────────────────

#: Lo que se admite entre la oferta publicada y lo adjudicado sin IVA: redondeos.
_MARGEN_OFERTA = 0.005


def _numero_del_lote(
    etiqueta: str | None, ficha: Ficha, lotes: Sequence[LoteDelExpediente]
) -> str | None:
    """El número con que la base guarda ese lote, para casar con su adjudicatario.

    Euskadi lo llama «LOTE 1» en la ficha y «652036» en lo que manda a PLACSP, y no en el
    mismo orden: se casan por el título, si no lo comparten dos.
    """
    from services.puntuaciones_acta_reglas import normalizar_lote

    titulo = fold_text(_limpio(ficha.titulos.get(etiqueta or "")))
    mismos = {
        lote["numero"] for lote in lotes if titulo and fold_text(_limpio(lote["titulo"])) == titulo
    }
    return normalizar_lote(mismos.pop() if len(mismos) == 1 else etiqueta)


def filas_de(
    ficha: Ficha, portal: Portal, lotes: Sequence[LoteDelExpediente]
) -> tuple[str, list[PuntuacionNueva]]:
    """El texto de la ficha, una línea por licitador y lote, y las filas que lo citan.

    ``documento_id`` queda a 0: lo pone quien guarda el documento.
    """
    from services.puntuaciones_acta_reglas import normalizar_lote

    adjudicado: dict[str | None, list[float]] = defaultdict(list)
    for lote in lotes:
        if lote["adjudicado"]:
            adjudicado[normalizar_lote(lote["numero"])].append(lote["adjudicado"])

    por_lote: dict[str | None, dict[str, Presentado]] = {}
    for presentado in ficha.presentados:
        normalizado = normalize_company(presentado.nombre)
        if normalizado:
            por_lote.setdefault(presentado.lote, {}).setdefault(normalizado, presentado)

    lineas = [f"Licitadores publicados en {_NOMBRE_DEL_PORTAL[portal]}"]
    filas: list[PuntuacionNueva] = []
    vistas: set[tuple[str | None, str]] = set()
    for etiqueta, licitadores in por_lote.items():
        numero = _numero_del_lote(etiqueta, ficha, lotes)
        importes = (
            adjudicado.get(numero) or adjudicado.get(None)
            if numero
            else [importe for todos in adjudicado.values() for importe in todos]
        )
        # El campo de la oferta trae a veces el importe con IVA y a veces los puntos: solo
        # vale si la de alguien es lo que se adjudicó.
        con_oferta = any(
            p.oferta and abs(p.oferta - importe) <= importe * _MARGEN_OFERTA
            for p in licitadores.values()
            for importe in importes or []
        )
        # Una columna a cero para todos es un criterio que este contrato no tenía.
        puntuados = Counter(
            criterio for p in licitadores.values() for criterio, _, puntos in p.criterios if puntos
        )
        con_total = any(p.total for p in licitadores.values())
        for normalizado, p in licitadores.items():
            if (numero, normalizado) in vistas:
                continue
            vistas.add((numero, normalizado))
            criterios = [c for c in p.criterios if c[0] in puntuados]
            total = p.total if con_total else None
            oferta = p.oferta if con_oferta and p.oferta else None
            cita = " · ".join(
                [
                    *(
                        [etiqueta if "lot" in fold_text(etiqueta) else f"Lote {etiqueta}"]
                        if etiqueta
                        else []
                    ),
                    p.nombre,
                    *(f"{criterio}: {_cifra(puntos)} puntos" for criterio, _, puntos in criterios),
                    *([f"Total: {_cifra(total)} puntos"] if total is not None else []),
                    *([f"Oferta: {_cifra(oferta)} €"] if oferta else []),
                    *(["Excluida"] if p.excluida else []),
                ]
            )
            lineas.append(cita)

            def nueva(
                criterio: str | None, es_precio: bool | None, puntos: float | None
            ) -> PuntuacionNueva:
                return {
                    "lote_numero": numero,  # noqa: B023 — se llama dentro de esta vuelta
                    "licitador_nombre": p.nombre,  # noqa: B023
                    "licitador_normalizado": normalizado,  # noqa: B023
                    "criterio": criterio,
                    "puntos": puntos,
                    "puntos_max": None,
                    "es_precio": es_precio,
                    "oferta": oferta if criterio is None else None,  # noqa: B023
                    "excluida": p.excluida,  # noqa: B023
                    "documento_id": 0,
                    "pagina": 1,
                    "cita": cita,  # noqa: B023
                }

            filas += [nueva(*criterio) for criterio in criterios]
            filas.append(nueva(None, None, total))
    return "\n".join(lineas), filas


def _cifra(valor: float) -> str:
    """Como la escribiría un acta: «52.406» o «88,33»."""
    entero, _, decimales = f"{valor:,.2f}".partition(".")
    return entero.replace(",", ".") + (f",{decimales}" if decimales != "00" else "")


# ── El paso ──────────────────────────────────────────────────────────────────


@dataclass
class ResumenActas:
    """Contadores de una pasada, para el log y para los tests."""

    candidatas: int = 0
    con_licitadores: int = 0
    con_actas: int = 0
    sin_nada: int = 0
    fallidas: int = 0
    sin_presupuesto: bool = False
    #: El portal no responde o no es su hora: insistir ahora no sirve.
    cortada: bool = False
    errores: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {**asdict(self), "errores": self.errores[:5]}


def _en_horario(portal: Portal, ahora: datetime) -> bool:
    """La PSCP pide a los robots que lean de 18:00 a 07:00 (``Visit-time``, en UTC)."""
    return portal != "pscp" or not 7 <= ahora.hour < 18


def buscar_actas_atrasadas(
    presupuesto_s: float = 30.0,
    *,
    pausa_s: float = 1.0,
    obtener: Pedir | None = None,
    ahora: datetime | None = None,
) -> tuple[bool, bool, dict[str, int]]:
    """Un rato de cada portal: ``(terminado, por hoy no más, fichas leídas de cada uno)``."""
    resumenes = {
        portal: completar_actas(
            portal, presupuesto_s=presupuesto_s, pausa_s=pausa_s, obtener=obtener, ahora=ahora
        )
        for portal in PORTALES
    }
    cortadas = any(r.cortada for r in resumenes.values())
    leidas: dict[str, int] = {portal: r.candidatas for portal, r in resumenes.items()}
    return not cortadas and not any(leidas.values()), cortadas, leidas


def completar_actas(
    portal: Portal,
    *,
    limite: int = 200,
    presupuesto_s: float = 60.0,
    pausa_s: float = 1.0,
    obtener: Pedir | None = None,
    reloj: Callable[[], float] = time.monotonic,
    ahora: datetime | None = None,
) -> ResumenActas:
    """Lee las fichas que tocan de un portal y guarda quién se presentó y sus actas.

    Cada ficha se lee una vez (``PuntuacionesActaRepository.fichas_por_leer``); una que
    falla vuelve otro día, hasta tres veces. La pausa es entre peticiones: la PSCP pide una
    por segundo (``Crawl-delay``). *obtener*, *reloj* y *ahora* existen para los tests.

    shortcut: un acta que el portal publica después de leída su ficha no se recoge; volver
    a pedir las ``sin_acta`` recientes si resultan ser muchas.
    """
    from services.puntuaciones_acta import EXTRACTION_VERSION

    resumen = ResumenActas()
    if not _en_horario(portal, ahora or datetime.now(UTC)):
        resumen.cortada = True
        return resumen
    repo = PuntuacionesActaRepository()
    inicio = reloj()
    base = obtener or _obtener_con_tope(lambda: presupuesto_s - (reloj() - inicio))

    def pedir(*peticion: object) -> bytes:
        try:
            return base(*peticion)
        finally:
            if pausa_s:
                time.sleep(pausa_s)

    def guardar(
        licitacion_id: str,
        status: ActaStatus,
        filas: Sequence[PuntuacionNueva] = (),
        error_detail: str | None = None,
    ) -> None:
        repo.guardar(
            licitacion_id,
            status=status,
            extraction_version=EXTRACTION_VERSION,
            model=portal,
            documentos_leidos=1 if filas else 0,
            error_detail=error_detail,
            filas=filas,
        )

    fallos_seguidos = 0
    for pendiente in repo.fichas_por_leer(
        portal, prefijo=_PREFIJOS[portal], extraction_version=EXTRACTION_VERSION, limit=limite
    ):
        if presupuesto_s - (reloj() - inicio) <= 0:
            resumen.sin_presupuesto = True
            break
        if fallos_seguidos >= _FALLOS_SEGUIDOS_MAX:
            resumen.cortada = True
            break
        resumen.candidatas += 1
        licitacion_id = pendiente["licitacion_id"]
        try:
            ficha = _LECTORES[portal](pendiente["url"], pedir)
            texto, filas = (
                filas_de(ficha, portal, repo.lotes_del_expediente(licitacion_id))
                if ficha
                else ("", [])
            )
            if ficha and (filas or ficha.actas):
                documento_id = _registrar(licitacion_id, ficha, texto if filas else None)
                resumen.con_actas += bool(ficha.actas)
            if filas:
                for fila in filas:
                    fila["documento_id"] = documento_id
                guardar(licitacion_id, "ok", filas)
                resumen.con_licitadores += 1
            elif not ficha or not ficha.actas:
                guardar(licitacion_id, "sin_acta")
                resumen.sin_nada += 1
        except Exception as e:
            fallos_seguidos += 1
            resumen.fallidas += 1
            resumen.errores.append(f"{licitacion_id}: {e}")
            guardar(licitacion_id, "error", error_detail=str(e)[:500])
        else:
            fallos_seguidos = 0
    log.info("actas_de_portal", portal=portal, **resumen.as_dict())
    return resumen


def _registrar(licitacion_id: str, ficha: Ficha, texto: str | None) -> int:
    """Guarda las actas y, si hay *texto*, la ficha como documento leído; devuelve su id.

    Sin ``origen``: la pasada de los pliegos da de baja lo suyo que la fuente ya no lista,
    y estas no están en su lista.
    """
    repo = DocumentosRepository()
    propia = DocumentoReferencia(
        tipo=TIPO_ACTA,
        uri=ficha.url,
        filename="Licitadores publicados en la plataforma",
        source_hash=ficha.source_hash,
    )
    repo.upsert_meta(licitacion_id, [*([propia] if texto else []), *ficha.actas])
    if not texto:
        return 0
    documento_id = next(
        d["id"] for d in repo.list_by_licitacion(licitacion_id) if d["uri"] == ficha.url
    )
    repo.mark_extracted(
        documento_id,
        texto=texto,
        sha256=hashlib.sha256(texto.encode()).hexdigest(),
        pages=[texto],
        content_type="text/html",
    )
    return documento_id
