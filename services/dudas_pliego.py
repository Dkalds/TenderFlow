"""Contradicciones del pliego que merecen una pregunta al órgano (CU-48).

Reglas deterministas, sin LLM, sobre lo que ya está leído: el texto por página de
los documentos vigentes, la ficha del pliego y las condiciones del anuncio. Cada
duda enseña las dos partes que no cuadran, con su documento y su página.

La vara es **callar ante la duda**: una pregunta mal planteada la firma la
empresa ante el órgano. Por eso cada regla descarta primero las explicaciones
corrientes —un plazo ampliado, el IVA, los lotes, un expediente a medio leer— y
solo propone lo que queda sin explicar. Es dominio puro: :func:`leer_material`
es lo único que toca la base.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from hashlib import sha256
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.documentos import DocumentosRepository, PaginaDocumento, VersionPliego
from db.repositories.licitaciones import LicitacionRepository
from shared.dates import a_fecha, hoy_peninsular, instante_utc
from shared.dto import CondicionesOficiales, CriterioOficial
from shared.numeric import importes_en_texto
from shared.tender_facts import DeadlineFact, EvidenceRef, FactItem, TenderFactSheet
from shared.texto import sin_tildes

__all__ = [
    "CitaDuda",
    "CodigoDuda",
    "DudaPliego",
    "MaterialDudas",
    "PlazoPreguntas",
    "detectar_dudas",
    "leer_material",
    "plazo_para_preguntar",
]

CodigoDuda = Literal[
    "fecha_limite",
    "presupuesto_anuncio",
    "presupuesto_documentos",
    "pesos_no_suman_100",
    "peso_del_precio",
    "precio_sin_formula",
    "penalidad_sin_cuantia",
    "anexo_no_publicado",
]


class CitaDuda(BaseModel):
    """Una de las partes de la contradicción."""

    model_config = ConfigDict(extra="forbid")

    #: «PCAP.pdf», «Anuncio» o «Documentos leídos».
    fuente: str
    texto: str
    #: Página citada, si la parte sale de un documento.
    evidencia: EvidenceRef | None = None


class DudaPliego(BaseModel):
    """Una pregunta propuesta, con lo que no cuadra."""

    model_config = ConfigDict(extra="forbid")

    #: Estable mientras la contradicción sea la misma; si cambian los datos, otra.
    clave: str
    codigo: CodigoDuda
    titulo: str
    #: La pregunta, lista para copiar. Plantilla y datos: nada redactado por IA.
    texto: str
    citas: list[CitaDuda] = Field(min_length=1)


class PlazoPreguntas(BaseModel):
    """Hasta cuándo se puede preguntar, según el pliego."""

    model_config = ConfigDict(extra="forbid")

    #: Solo la fecha escrita en el pliego. Sin ella, manda ``texto``.
    fecha: date | None = None
    texto: str
    cita: EvidenceRef | None = None


@dataclass(frozen=True, slots=True)
class MaterialDudas:
    """Lo leído de la base; el cálculo ya no toca la conexión."""

    documentos: list[VersionPliego] = field(default_factory=list)
    paginas: dict[int, list[PaginaDocumento]] = field(default_factory=dict)
    ficha: TenderFactSheet | None = None
    condiciones: CondicionesOficiales | None = None
    fecha_limite: object = None
    #: Fechas límite que el anuncio tuvo antes de la actual.
    fechas_anteriores: frozenset[date] = frozenset()
    #: El presupuesto del anuncio en todas sus formas, y los importes que tuvo antes.
    importe: float | None = None
    otros_importes: tuple[float, ...] = ()
    #: El expediente en la plataforma del órgano, que es donde se pregunta.
    enlace: str | None = None

    def vigente(self, documento_id: int) -> bool:
        return any(d["id"] == documento_id for d in self.documentos)

    def nombre(self, documento_id: int) -> str:
        doc = next((d for d in self.documentos if d["id"] == documento_id), None)
        return (doc["filename"] if doc else None) or "Documento del pliego"

    @property
    def todo_leido(self) -> bool:
        """Todos los documentos con texto propio: ninguno por leer, escaneado ni caído."""
        return bool(self.documentos) and all(
            (paginas := self.paginas.get(d["id"]))
            and any(p["texto"].strip() for p in paginas)
            and not any(p["ocr"] for p in paginas)
            for d in self.documentos
        )

    @property
    def por_lotes(self) -> bool:
        lotes_ficha = len(self.ficha.lots) if self.ficha else 0
        ambitos = self.condiciones.ambitos if self.condiciones else []
        return lotes_ficha > 1 or any(a.lote_numero is not None for a in ambitos)

    def cada_pagina(self) -> Iterator[PaginaDocumento]:
        for doc in self.documentos:
            yield from self.paginas.get(doc["id"], [])


# ── Piezas comunes ──────────────────────────────────────────────────────────

_CONFIANZA: Final = 0.7
_MESES = (
    *("enero", "febrero", "marzo", "abril", "mayo", "junio"),
    *("julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"),
)


def _plegar(texto: str) -> str:
    return " ".join(sin_tildes(texto).casefold().split())


def _dia(fecha: date) -> str:
    return f"{fecha:%d/%m/%Y}"


def _eur(valor: float) -> str:
    entero = f"{valor:,.2f}".replace(",", "·").replace(".", ",").replace("·", ".")
    return f"{entero.removesuffix(',00')}\u00a0€"


def _numero(valor: float) -> str:
    return f"{valor:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _clave(codigo: CodigoDuda, *valores: object) -> str:
    huella = sha256("|".join(str(v) for v in valores).encode()).hexdigest()[:10]
    return f"p:{codigo}:{huella}"


def _donde(material: MaterialDudas, cita: EvidenceRef) -> str:
    return f"{material.nombre(cita.documento_id)}, página {cita.page_number}"


def _parte(material: MaterialDudas, cita: EvidenceRef) -> CitaDuda:
    return CitaDuda(
        fuente=material.nombre(cita.documento_id),
        texto=" ".join(cita.quote.split()),
        evidencia=cita,
    )


def _de_pagina(pagina: PaginaDocumento, desde: int, hasta: int) -> EvidenceRef:
    hasta = min(hasta, desde + 600, len(pagina["texto"]))
    base = pagina["start_offset"] or 0
    return EvidenceRef(
        documento_id=pagina["documento_id"],
        page_number=pagina["page_number"],
        quote=pagina["texto"][desde:hasta],
        start_offset=base + desde,
        end_offset=base + hasta,
        ocr=pagina["ocr"],
    )


def _cita_vigente(material: MaterialDudas, hecho: FactItem) -> EvidenceRef | None:
    """La primera cita del hecho a un documento que el órgano no ha retirado ni es OCR."""
    if hecho.confidence < _CONFIANZA:
        return None
    return next((r for r in hecho.evidence if material.vigente(r.documento_id) and not r.ocr), None)


def _fecha_escrita(fecha: date, texto: str) -> bool:
    """La fecha está en la cita: si no, la calculó el extractor y no se afirma."""
    plegado = _plegar(texto)
    mes = rf"(?:0?{fecha.month}|{_MESES[fecha.month - 1]})"
    con_anio = rf"\b0?{fecha.day}\s*(?:de |[/.\-])\s*{mes}\s*(?:del? |[/.\-])\s*(?:{fecha.year}|{fecha:%y})\b"
    return bool(re.search(con_anio, plegado)) or fecha.isoformat() in plegado


# ── Plazo para preguntar ────────────────────────────────────────────────────

_CONSULTAS_RE = re.compile(
    r"consulta|pregunta|informacion adicional|solicitud de informacion"
    r"|aclaracion(?!.*(?:oferta|proposicion|baja))"
)


def plazo_para_preguntar(
    hechos: Iterable[DeadlineFact], material: MaterialDudas
) -> PlazoPreguntas | None:
    """El hito de consultas del pliego: su fecha si está escrita y es una; si no, su texto.

    shortcut: solo lee fechas escritas; al integrar ``services/plazos_pliego.py``
    se sustituye por su ``plazo_de_consultas``, que además calcula las relativas.
    """
    hallados: list[tuple[date | None, PlazoPreguntas]] = []
    for hecho in hechos:
        if not _CONSULTAS_RE.search(_plegar(hecho.name)):
            continue
        citas = [r for r in hecho.evidence if material.vigente(r.documento_id)]
        if hecho.evidence and not citas:
            continue
        cita = citas[0] if citas else None
        escrita = (
            hecho.date_value
            if hecho.date_value and cita and _fecha_escrita(hecho.date_value, cita.quote)
            else None
        )
        hallados.append(
            (escrita, PlazoPreguntas(fecha=escrita, texto=hecho.description, cita=cita))
        )
    if not hallados:
        return None
    fechas = {fecha for fecha, _ in hallados if fecha}
    if len(fechas) > 1:
        # Dos fechas distintas para lo mismo: no se elige, se enseña el texto.
        return hallados[0][1].model_copy(
            update={"fecha": None, "texto": " / ".join(p.texto for _, p in hallados)}
        )
    return next((p for fecha, p in hallados if fecha), hallados[0][1])


# ── Reglas ──────────────────────────────────────────────────────────────────

_PRESENTACION_RE = re.compile(
    r"(?:presentacion|recepcion|entrega) de (?:las )?(?:ofertas?|proposicion(?:es)?)"
    r"|(?:plazo|limite|fin) (?:de )?(?:la )?presentacion"
)


def _fecha_limite(m: MaterialDudas) -> DudaPliego | None:
    anuncio = a_fecha(m.fecha_limite)
    if anuncio is None or m.ficha is None:
        return None
    del_pliego: dict[date, EvidenceRef] = {}
    for hecho in m.ficha.critical_deadlines:
        cita = _cita_vigente(m, hecho)
        if (
            hecho.date_value
            and cita
            and _PRESENTACION_RE.search(_plegar(hecho.name))
            and _fecha_escrita(hecho.date_value, cita.quote)
        ):
            del_pliego.setdefault(hecho.date_value, cita)
    # Un plazo «hasta las 24:00» se guarda en UTC y puede caer en el día de al lado.
    dias = {anuncio}
    if instante := instante_utc(m.fecha_limite):
        dias |= {hoy_peninsular(instante), hoy_peninsular(instante - timedelta(minutes=1))}
    # Si el anuncio tuvo esa fecha, el órgano la movió: el pliego se quedó atrás.
    if len(del_pliego) != 1 or (dias | m.fechas_anteriores) & set(del_pliego):
        return None
    [(pliego, cita)] = del_pliego.items()
    return DudaPliego(
        clave=_clave("fecha_limite", pliego, anuncio),
        codigo="fecha_limite",
        titulo="La fecha límite del pliego no es la del anuncio",
        texto=(
            f"El pliego ({_donde(m, cita)}) fija el fin del plazo de presentación de ofertas el "
            f"{_dia(pliego)}, y el anuncio de licitación, el {_dia(anuncio)}. ¿Cuál de las dos "
            "fechas es la válida?"
        ),
        citas=[_parte(m, cita), CitaDuda(fuente="Anuncio", texto=f"Fecha límite: {_dia(anuncio)}")],
    )


_PBL_RE = re.compile(r"presupuesto\s+(?:base|m[aá]ximo)\s+de\s+licitaci[oó]n", re.IGNORECASE)
#: Donde la frase deja de hablar del presupuesto total del contrato.
_OTRA_BASE_RE = re.compile(
    r"\blotes?\b|\banual|\bmensual|\bpr[oó]rroga|\bvalor\s+estimado|\bmodificaci|\bunitari"
    r"|\bpor\s+hora|\bhoras?\b|\bgarant[ií]a|\bej(?:ercicio|\.)|\bpartida",
    re.IGNORECASE,
)
_VENTANA: Final = 260
_FACTORES_IVA: Final = (1.0, 1.21, 1.10, 1.04, 1 / 1.21, 1 / 1.10, 1 / 1.04)


def _cuadran(a: float, b: float) -> bool:
    """El mismo presupuesto con otra base (IVA) o contado por anualidades."""
    if a <= 0 or b <= 0:
        return True
    mayor, menor = max(a, b), min(a, b)
    return any(
        abs(mayor / menor / (factor * anios) - 1) < 0.005
        for factor in _FACTORES_IVA
        for anios in range(1, 7)
    )


def _sin_cuotas(importes: list[float]) -> list[float]:
    """Quita la cuota de IVA de «100.000 € más 21.000 € de IVA»: no es otro presupuesto."""

    def _es_cuota(importe: float) -> bool:
        return any(
            abs(importe / base - tipo) < 0.0005
            for base in importes
            for iva in (0.21, 0.10, 0.04)
            for tipo in (iva, iva / (1 + iva))
        )

    return [i for i in importes if not _es_cuota(i)]


@dataclass(frozen=True, slots=True)
class _Presupuesto:
    importe: float
    cita: EvidenceRef


def _presupuestos(m: MaterialDudas, doc: VersionPliego) -> list[tuple[_Presupuesto, list[float]]]:
    """Cada «presupuesto base de licitación … X €» del documento y todos sus importes."""
    hallados: list[tuple[_Presupuesto, list[float]]] = []
    for pagina in m.paginas.get(doc["id"], []):
        for hallazgo in _PBL_RE.finditer(pagina["texto"]):
            ventana = pagina["texto"][hallazgo.end() : hallazgo.end() + _VENTANA]
            if otra := _OTRA_BASE_RE.search(ventana):
                ventana = ventana[: otra.start()]
            importes = _sin_cuotas(
                [i for i in importes_en_texto(" ".join(ventana.split())) if i >= 1_000]
            )
            if not importes:
                continue
            ultimo = max(ventana.rfind("€"), ventana.lower().rfind("euro") + len("euros") - 1)
            cita = _de_pagina(pagina, hallazgo.start(), hallazgo.end() + ultimo + 1)
            hallados.append((_Presupuesto(importes[0], cita), importes))
    return hallados


def _presupuesto(m: MaterialDudas) -> DudaPliego | None:
    """Presupuesto distinto entre documentos o entre el pliego y el anuncio.

    Con lotes no se juzga: cada importe puede ser de uno. Y solo si cada
    documento dice una única cifra, contadas como iguales las que solo difieren
    en el IVA o en el número de años.
    """
    if m.por_lotes:
        return None
    por_documento: list[_Presupuesto] = []
    todos: list[float] = []
    for doc in m.documentos:
        if doc["tipo"] not in ("legal", "technical") or any(
            p["ocr"] for p in m.paginas.get(doc["id"], [])
        ):
            continue
        hallados = _presupuestos(m, doc)
        if not hallados:
            continue
        importes = [i for _, lista in hallados for i in lista]
        if not all(_cuadran(hallados[0][0].importe, i) for i in importes):
            return None  # varias cifras en el mismo documento: no se sabe cuál es cuál
        por_documento.append(hallados[0][0])
        todos.extend(importes)
    if not por_documento:
        return None
    primero = por_documento[0]
    otro = next((p for p in por_documento[1:] if not _cuadran(primero.importe, p.importe)), None)
    if otro is not None:
        return DudaPliego(
            clave=_clave("presupuesto_documentos", primero.importe, otro.importe),
            codigo="presupuesto_documentos",
            titulo="Dos documentos dan un presupuesto distinto",
            texto=(
                f"El presupuesto base de licitación es de {_eur(primero.importe)} en "
                f"{_donde(m, primero.cita)}, y de {_eur(otro.importe)} en {_donde(m, otro.cita)}. "
                "¿Cuál de los dos importes es el correcto?"
            ),
            citas=[_parte(m, primero.cita), _parte(m, otro.cita)],
        )
    del_anuncio = [i for i in (m.importe, *m.otros_importes) if i]
    if m.importe is None or any(_cuadran(i, a) for i in todos for a in del_anuncio):
        return None
    return DudaPliego(
        clave=_clave("presupuesto_anuncio", primero.importe, m.importe),
        codigo="presupuesto_anuncio",
        titulo="El presupuesto del pliego no es el del anuncio",
        texto=(
            f"El pliego ({_donde(m, primero.cita)}) fija el presupuesto base de licitación en "
            f"{_eur(primero.importe)}, y el anuncio de licitación, en {_eur(m.importe)}. ¿Cuál de "
            "los dos importes es el correcto?"
        ),
        citas=[
            _parte(m, primero.cita),
            CitaDuda(fuente="Anuncio", texto=f"Presupuesto: {_eur(m.importe)}"),
        ],
    )


def _raices(m: MaterialDudas) -> list[tuple[str | None, list[CriterioOficial]]]:
    ambitos = m.condiciones.ambitos if m.condiciones else []
    return [(a.lote_numero, [c for c in a.criterios if c.padre_orden is None]) for a in ambitos]


def _pesos_no_suman_100(m: MaterialDudas) -> Iterator[DudaPliego]:
    """Los criterios del anuncio suman cerca de cien, pero no cien.

    Lejos de cien (menos de 80 o más de 120) la escala es otra, o son
    subcriterios publicados como criterios: ahí no hay nada que afirmar.
    """
    for lote, criterios in _raices(m):
        pesos = [c.peso for c in criterios]
        if len(pesos) < 2 or any(p is None for p in pesos):
            continue
        suma = sum(p or 0.0 for p in pesos)
        if not 80 <= suma <= 120 or abs(suma - 100) <= 1:
            continue
        ambito = f" del lote {lote}" if lote else ""
        lista = "; ".join(
            f"{' '.join((c.descripcion or 'Criterio sin nombre').split())[:80]}: "
            f"{_numero(c.peso or 0.0)}"
            for c in criterios
        )
        yield DudaPliego(
            clave=_clave("pesos_no_suman_100", lote, lista),
            codigo="pesos_no_suman_100",
            titulo=f"Los criterios{ambito} no suman 100",
            texto=(
                f"Los criterios de adjudicación{ambito} publicados en el anuncio suman "
                f"{_numero(suma)} puntos, y no 100 ({lista}). ¿Falta algún criterio o hay un error "
                "en alguna ponderación?"
            ),
            citas=[
                CitaDuda(fuente="Anuncio", texto=lista),
                CitaDuda(fuente="Suma de los pesos publicados", texto=f"{_numero(suma)} de 100"),
            ],
        )


def _precio_en_pliego(m: MaterialDudas) -> tuple[float, EvidenceRef] | None:
    """El peso del precio que cita el pliego, si es uno y la cita lo contiene."""
    precios = [
        c for c in (m.ficha.award_criteria if m.ficha else []) if c.criterion_type == "price"
    ]
    if len(precios) != 1 or not precios[0].weight_pct:
        return None
    peso, cita = precios[0].weight_pct, _cita_vigente(m, precios[0])
    if cita is None or not re.search(rf"(?<![\d,.]){re.escape(_numero(peso))}(?!\d)", cita.quote):
        return None
    return peso, cita


def _peso_del_precio(m: MaterialDudas) -> DudaPliego | None:
    raices = _raices(m)
    precio = _precio_en_pliego(m)
    if precio is None or len(raices) != 1 or m.por_lotes:
        return None
    oficiales = [c for c in raices[0][1] if c.es_precio]
    if len(oficiales) != 1 or oficiales[0].peso_pct is None:
        return None
    pliego, cita = precio
    anuncio = oficiales[0].peso_pct
    if abs(pliego - anuncio) < 1:
        return None
    return DudaPliego(
        clave=_clave("peso_del_precio", pliego, anuncio),
        codigo="peso_del_precio",
        titulo="El precio pesa distinto en el pliego y en el anuncio",
        texto=(
            f"El pliego ({_donde(m, cita)}) da al precio un peso de {_numero(pliego)} puntos, y el "
            f"anuncio de licitación, de {_numero(anuncio)}. ¿Cuál es la ponderación correcta?"
        ),
        citas=[
            _parte(m, cita),
            CitaDuda(
                fuente="Anuncio",
                texto=f"{' '.join((oficiales[0].descripcion or 'Precio').split())[:200]}: "
                f"{_numero(anuncio)} de 100",
            ),
        ],
    )


#: Cualquier indicio de que el pliego sí explica cómo se puntúa el precio.
_FORMULA_RE = re.compile(
    r"f[oó]rmula|proporcional|inversamente|regla\s+de\s+tres|\w\s*=\s*\S|[\u00d7\u00f7]|\btramos?\b"
    r"|puntuaci[oó]n\s+m[aá]xima\s+a\s+la\s+oferta",
    re.IGNORECASE,
)


def _leidos(m: MaterialDudas) -> str:
    return ", ".join(m.nombre(d["id"]) for d in m.documentos)


def _precio_sin_formula(m: MaterialDudas) -> DudaPliego | None:
    precio = _precio_en_pliego(m)
    if (
        precio is None
        or not m.todo_leido
        or (m.ficha and m.ficha.price_formula)
        or any(_FORMULA_RE.search(p["texto"]) for p in m.cada_pagina())
    ):
        return None
    peso, cita = precio
    return DudaPliego(
        clave=_clave("precio_sin_formula", peso),
        codigo="precio_sin_formula",
        titulo="El precio puntúa y no aparece su fórmula",
        texto=(
            f"El pliego ({_donde(m, cita)}) valora el precio con {_numero(peso)} puntos, y en los "
            "documentos publicados no figura la fórmula para repartirlos. ¿Qué fórmula se "
            "aplicará?"
        ),
        citas=[
            _parte(m, cita),
            CitaDuda(
                fuente="Documentos leídos",
                texto=f"Ninguno describe una fórmula: {_leidos(m)}",
            ),
        ],
    )


_PENALIDAD_RE = re.compile(r"penali(?:dad|za(?:ci[oó]n|r[aá]))", re.IGNORECASE)
_SLA_RE = re.compile(
    r"nivel(?:es)? de servicio|\bans\b|\bsla\b|tiempos? de (?:respuesta|resolucion|atencion)"
)
#: Una cifra, o la remisión a la ley que las fija (arts. 192 a 194 LCSP).
_CUANTIA_RE = re.compile(
    r"%|€|\beuros?\b|por\s+cien(?:to)?\b|por\s+100|\b19[2-4]\b|\bLCSP\b"
    r"|ley\s+(?:9/2017|de\s+contratos)",
    re.IGNORECASE,
)


def _penalidad_sin_cuantia(m: MaterialDudas) -> DudaPliego | None:
    """El incumplimiento del ANS se penaliza y ningún documento dice con cuánto."""
    if m.ficha is None or not m.todo_leido:
        return None
    # La cuantía puede estar en otro sitio: se mira alrededor de cada «penalidad».
    for pagina in m.cada_pagina():
        for hallazgo in _PENALIDAD_RE.finditer(pagina["texto"]):
            entorno = pagina["texto"][max(0, hallazgo.start() - 400) : hallazgo.end() + 600]
            if _CUANTIA_RE.search(entorno):
                return None
    niveles = [c for s in m.ficha.service_levels if (c := _cita_vigente(m, s))]
    penalidades = [
        c
        for p in m.ficha.penalties
        if p.amount_eur is None
        and (c := _cita_vigente(m, p))
        and _SLA_RE.search(_plegar(f"{p.description} {c.quote}"))
        and not _CUANTIA_RE.search(f"{p.description} {c.quote}")
    ]
    if not niveles or not penalidades:
        return None
    nivel, penalidad = niveles[0], penalidades[0]
    return DudaPliego(
        clave=_clave("penalidad_sin_cuantia", _plegar(penalidad.quote)),
        codigo="penalidad_sin_cuantia",
        titulo="Se penaliza el nivel de servicio sin decir con cuánto",
        texto=(
            f"El pliego fija niveles de servicio ({_donde(m, nivel)}) y prevé penalidades por "
            f"incumplirlos ({_donde(m, penalidad)}), pero en los documentos publicados no figura "
            "su cuantía. ¿Qué importe o porcentaje se aplicará?"
        ),
        citas=[_parte(m, nivel), _parte(m, penalidad)],
    )


_ANEXO_RE = re.compile(r"\banexo\s+(?:n[.ºo°]*\s*)?([ivx]{1,5}|\d{1,2})\b", re.IGNORECASE)
#: Remisión que pide el anexo («según el modelo del anexo III»), no una mención de paso.
_REMITE_RE = re.compile(
    r"(?:modelo|seg[uú]n|conforme|recogid|inclu(?:id|ye)|adjunt|figura|establecid|detalla|indica"
    r"|descri[bt]|cumpliment)[^.;]{0,60}$",
    re.IGNORECASE,
)
#: El anexo de una norma no lo publica el órgano.
_DE_NORMA_RE = re.compile(
    r"^[^.;\n]{0,40}\b(?:ley|lcsp|real\s+decreto|r\.?d\.?|decreto|reglamento|rglcap|directiva"
    r"|orden|resoluci[oó]n|convenio|norma|ens|esquema\s+nacional|rgpd|ue)\b",
    re.IGNORECASE,
)
_ROMANOS = {"i": 1, "v": 5, "x": 10}


def _ordinal(crudo: str) -> int:
    if crudo.isdigit():
        return int(crudo)
    total = 0
    valores = [_ROMANOS[c] for c in crudo.casefold()]
    for valor, siguiente in zip(valores, [*valores[1:], 0], strict=True):
        total += -valor if valor < siguiente else valor
    return total


def _anexo_no_publicado(m: MaterialDudas) -> DudaPliego | None:
    """Un anexo al que el pliego remite y que no está ni dentro ni como fichero.

    Solo si se ha localizado algún otro anexo —así se sabe que en este
    expediente se reconocen— y con todos los documentos leídos.
    """
    if not m.todo_leido:
        return None
    presentes = {
        _ordinal(n)
        for d in m.documentos
        for n in _ANEXO_RE.findall(re.sub(r"[_\-.]+", " ", d["filename"] or ""))
    }
    citados: dict[int, EvidenceRef] = {}
    como_se_cita: dict[int, str] = {}
    normas: set[int] = set()
    for pagina in m.cada_pagina():
        texto = pagina["texto"]
        for hallazgo in _ANEXO_RE.finditer(texto):
            numero = _ordinal(hallazgo[1])
            linea = texto.rfind("\n", 0, hallazgo.start()) + 1
            if not re.search(r"\w", texto[linea : hallazgo.start()]):
                presentes.add(numero)  # abre línea: es su título (o el del índice)
            elif _DE_NORMA_RE.search(texto[hallazgo.end() : hallazgo.end() + 80]):
                normas.add(numero)
            elif numero not in citados and _REMITE_RE.search(
                " ".join(texto[max(0, hallazgo.start() - 90) : hallazgo.start()].split()) + " "
            ):
                fin = texto.find(".", hallazgo.end())
                hasta = fin + 1 if 0 <= fin - hallazgo.end() < 200 else hallazgo.end()
                desde = max(texto.rfind(". ", 0, hallazgo.start()) + 1, hallazgo.start() - 250, 0)
                while texto[desde].isspace():
                    desde += 1
                citados[numero] = _de_pagina(pagina, desde, hasta)
                como_se_cita[numero] = hallazgo[1].upper()
    faltan = sorted(n for n in citados if n not in presentes | normas)
    if not faltan or not presentes:
        return None
    uno = len(faltan) == 1
    # Con el número tal como lo escribe el pliego: «III», no «3».
    numeros = [como_se_cita[n] for n in faltan]
    lista = (
        f"al anexo {numeros[0]}"
        if uno
        else f"a los anexos {', '.join(numeros[:-1])} y {numeros[-1]}"
    )
    remisiones = "; ".join(_donde(m, citados[n]) for n in faltan)
    return DudaPliego(
        clave=_clave("anexo_no_publicado", *faltan),
        codigo="anexo_no_publicado",
        titulo=f"El pliego remite {lista} y no {'está publicado' if uno else 'están publicados'}",
        texto=(
            f"El pliego remite {lista} ({remisiones}), y no {'lo' if uno else 'los'} encontramos "
            "entre los documentos publicados en el expediente. ¿Pueden "
            f"{'publicarlo' if uno else 'publicarlos'}?"
        ),
        citas=[
            *(_parte(m, citados[n]) for n in faltan[:5]),
            CitaDuda(fuente="Documentos publicados", texto=_leidos(m)),
        ],
    )


def detectar_dudas(material: MaterialDudas) -> list[DudaPliego]:
    """Todas las contradicciones que se pueden afirmar, primero las que mueven la oferta."""
    sueltas = (
        _fecha_limite(material),
        _presupuesto(material),
        *_pesos_no_suman_100(material),
        _peso_del_precio(material),
        _precio_sin_formula(material),
        _penalidad_sin_cuantia(material),
        _anexo_no_publicado(material),
    )
    return [duda for duda in sueltas if duda is not None]


# ── Lectura ─────────────────────────────────────────────────────────────────

_docs = DocumentosRepository()
_licitaciones = LicitacionRepository()


def _anteriores(snapshots: Sequence[str]) -> tuple[frozenset[date], tuple[float, ...]]:
    fechas: set[date] = set()
    importes: list[float] = []
    for crudo in snapshots:
        try:
            foto = json.loads(crudo)
        except ValueError:
            continue
        if not isinstance(foto, dict):
            continue
        if fecha := a_fecha(foto.get("fecha_limite")):
            fechas.add(fecha)
        if isinstance(foto.get("importe"), int | float):
            importes.append(float(foto["importe"]))
    return frozenset(fechas), tuple(importes)


def leer_material(licitacion_id: str, ficha: TenderFactSheet | None) -> MaterialDudas:
    """Todo lo que hace falta de la base, en lecturas acotadas a este expediente."""
    from services.condiciones_oficiales import condiciones_oficiales
    from services.dedupe import expediente_del_pliego

    pliego = expediente_del_pliego(licitacion_id)
    documentos = [d for d in _docs.versiones_del_pliego(pliego) if not d["retirado_at"]]
    fila = _licitaciones.get_by_id(pliego) or {}
    fechas, importes = _anteriores(
        [h["snapshot_json"] for h in _licitaciones.get_history(pliego, limit=200)]
    )
    base = fila.get("importe")
    otras = [fila.get(c) for c in ("importe_base_sin_iva", "importe_con_iva", "valor_estimado")]
    return MaterialDudas(
        documentos=documentos,
        paginas=_docs.paginas_de([d["id"] for d in documentos]) if documentos else {},
        ficha=ficha,
        condiciones=condiciones_oficiales(licitacion_id),
        fecha_limite=fila.get("fecha_limite"),
        fechas_anteriores=fechas,
        importe=float(base) if base else None,
        otros_importes=(*(float(i) for i in otras if i), *importes),
        enlace=fila.get("url"),
    )
