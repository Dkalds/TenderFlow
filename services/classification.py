"""Clasificación de licitaciones: CPV, tecnología, tipo de proyecto.

Lógica de dominio pura y reutilizable desde distintas capas de la aplicación.
Reutilizable desde scraper, API REST y otros servicios.

Exports principales:
    cpv_label(code)          →  str
    tecnologia_label(code)   →  str
    detect_project_type(text) →  str
    estado_label(code)       →  str
    normalizar_estado(fase)  →  str | None
    tipo_contrato_label(code) →  str
    CPV_NAMES                →  dict[str, str]
    CPV_SUGERIDOS            →  tuple[str, ...]
    TECHNOLOGY_LABELS        →  dict[str, str]
    ESTADO_LABELS            →  dict[str, str]
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

from config.keywords import TECH_CATEGORIAS
from services.normalization import fold_text

# Re-export: vive en `shared` para que `db/` (el orden de canónica) también lo lea.
from shared.estados import ESTADOS_PRE_LICITACION
from shared.procedimientos import etiqueta_tipo_contrato

__all__ = ["ESTADOS_PRE_LICITACION"]

# ── Decoder CPV ─────────────────────────────────────────────────────────
#: El vocabulario principal del CPV 2008 (Reglamento CE 213/2008), entero y con su
#: denominación oficial en español. Sale del esquema ``http://data.europa.eu/cpv/cpv``
#: (``skos:prefLabel``, ``es``) del SPARQL de la Oficina de Publicaciones de la UE.
CPV_NAMES: dict[str, str] = {
    fila["codigo"]: fila["nombre"]
    for fila in csv.DictReader(
        (Path(__file__).parent / "cpv_2008_es.csv").read_text(encoding="utf-8").splitlines()
    )
}

#: Los que un formulario sugiere al escribir: los niveles altos de lo que ingiere el producto.
CPV_SUGERIDOS = (
    "32000000",
    "48000000",
    "48100000",
    "48200000",
    "48218000",
    "48300000",
    "48331000",
    "48400000",
    "48440000",
    "48450000",
    "48460000",
    "48490000",
    "48500000",
    "48600000",
    "48700000",
    "48800000",
    "48900000",
    "51000000",
    "72000000",
    "72100000",
    "72200000",
    "72210000",
    "72220000",
    "72230000",
    "72240000",
    "72250000",
    "72260000",
    "72261000",
    "72262000",
    "72263000",
    "72265000",
    "72266000",
    "72267000",
    "72267100",
    "72268000",
    "72300000",
    "72400000",
    "72500000",
    "72510000",
    "72600000",
    "72700000",
    "72800000",
    "72900000",
    "92000000",
)


def cpv_nombre(code: str) -> str | None:
    """El nombre oficial del código o, si no lo tiene, el del grupo que lo contiene."""
    if code in CPV_NAMES:
        return CPV_NAMES[code]
    for length in (8, 7, 6, 5, 4, 3, 2):
        prefix = code[:length].ljust(8, "0")
        if prefix in CPV_NAMES:
            return CPV_NAMES[prefix]
    return None


def cpv_label(code: str | None) -> str:
    """Devuelve etiqueta legible para un código CPV."""
    if not code or not isinstance(code, str):
        return "—"
    code = code.strip()
    nombre = cpv_nombre(code)
    return f"{code} · {nombre}" if nombre else code


# ── Etiquetas de tecnología ─────────────────────────────────────────────
#
# Era una copia a mano de las trece claves de ``TECHNOLOGY_KEYWORDS``. Con las
# categorías de la taxonomía (2026-09-14) la copia habría dejado nueve labels
# sin etiqueta legible —``tecnologia_label`` los devolvería en crudo— sin que
# nada fallase. Se deriva del único mapa: ``config.keywords.TECH_CATEGORIAS``.
TECHNOLOGY_LABELS: dict[str, str] = dict(TECH_CATEGORIAS)


def tecnologia_label(code: str | None) -> str:
    """Devuelve etiqueta legible para un código de tecnología."""
    if not code:
        return "Sin clasificar"
    return TECHNOLOGY_LABELS.get(code.strip(), code.strip())


# ── Clasificador de tipo de proyecto ────────────────────────────────────
PROJECT_TYPES: dict[str, list[str]] = {
    "Mantenimiento": [r"\bmantenimien", r"\bsoporte\b", r"\bmantenance\b"],
    "Implantación": [
        r"\bimplant",
        r"\bdespliegue\b",
        r"\bmigraci[óo]n\b",
        r"\binstalaci[óo]n\b",
        r"\bpuesta en marcha\b",
    ],
    "Licencias": [
        r"\blicencia",
        r"\bsuscripci[óo]n\b",
        r"\bsubscripci[óo]n\b",
        r"\bsuministro.*licen",
    ],
    "Consultoría": [r"\bconsultor", r"\basistencia t[ée]cnica\b", r"\banalista\b"],
    "Desarrollo": [r"\bdesarroll", r"\bevoluci[óo]n\b", r"\bevolutiv", r"\bprogramaci[óo]n\b"],
    "Formación": [r"\bformaci[óo]n\b", r"\bdocencia\b", r"\bm[áa]ster\b", r"\bcurso\b"],
}
_PROJECT_TYPE_PATTERNS = {
    name: re.compile("|".join(p), re.IGNORECASE) for name, p in PROJECT_TYPES.items()
}


def detect_project_type(text: str | None) -> str:
    """Detecta el tipo de proyecto a partir del texto de la licitación."""
    if not text:
        return "Sin clasificar"
    for name, pat in _PROJECT_TYPE_PATTERNS.items():
        if pat.search(text):
            return name
    return "Sin clasificar"


# ── Decoder estados PLACSP ─────────────────────────────────────────────
# Vocabulario canónico de `licitaciones.estado`. Los seis primeros son códigos
# PLACSP; los tres últimos nacieron en la PSCP catalana, que publica fases sin
# equivalente PLACSP y que hasta el 2026-08-26 se guardaban como la etiqueta
# catalana en crudo (ver `normalizar_estado`).
ESTADO_LABELS: dict[str, str] = {
    "PUB": "Publicada",
    "EV": "Evaluación",
    "RES": "Resuelta",
    "ADJ": "Adjudicada",
    "ANUL": "Anulada",
    "PRE": "Anuncio previo",
    "CREA": "Creada",
    "AGR": "Publicación agregada",
    "EJEC": "En ejecución",
    "CPM": "Consulta preliminar",
}


def estado_label(code: str | None) -> str:
    """Devuelve etiqueta legible para un código de estado PLACSP."""
    if not code:
        return "Desconocido"
    return ESTADO_LABELS.get(code.strip(), code.strip())


# Fase de publicación de la fuente (catalán/castellano, folded) → código
# canónico. Se recorre **en orden** y gana la primera coincidencia por
# subcadena, así que lo específico va antes que lo genérico: "publicació
# agregada d'adjudicacions" es AGR, no ADJ, y por eso `adjudicaci` está abajo.
_FASE_ESTADO: tuple[tuple[str, str], ...] = (
    # Fases PSCP sin equivalente PLACSP. Van primero porque varias contienen
    # subcadenas que las genéricas de abajo capturarían por accidente.
    ("publicacio agregada", "AGR"),
    ("publicacion agregada", "AGR"),
    ("consulta preliminar", "CPM"),
    ("alerta futura", "PRE"),
    ("execucio", "EJEC"),
    ("ejecucion", "EJEC"),
    # `avaluac` y no `avaluaci`: el dato ya ingerido llegó cortado a 20
    # caracteres como 'EXPEDIENT EN AVALUAC', justo antes de esa `i`, y la
    # migración v91 usa este mismo prefijo. Que las dos rutas reconozcan el
    # valor mutilado es lo que hace que migración e ingesta coincidan.
    ("avaluac", "EV"),
    ("evaluac", "EV"),
    # Fases con equivalente PLACSP directo.
    ("anunci previ", "PRE"),
    ("previ", "PRE"),
    ("formalitzaci", "RES"),
    ("formalizaci", "RES"),
    ("adjudicaci", "ADJ"),
    ("anul", "ANUL"),
    ("desist", "ANUL"),
    ("licitaci", "PUB"),
    ("anunci", "PUB"),
)

# Fases cuyo texto es demasiado corto para buscar por subcadena sin arrastrar
# falsos positivos ("eva" aparece dentro de "elevació"). Se comparan enteras.
_FASE_ESTADO_EXACTA: dict[str, str] = {
    "eva": "EV",
    # RSS de Galicia: la licitación está abierta.
    "en curso": "PUB",
}


def normalizar_estado(fase: str | None) -> str | None:
    """Traduce la fase publicada por una fuente al código canónico de estado.

    La comparte toda la ingesta —PSCP (``fase_publicacio``) y los RSS
    regionales (``Estado:`` dentro de la descripción)—, que son las dos fuentes
    que publican etiquetas en prosa en vez de códigos. TED y CÓDICE ya emiten
    códigos y no pasan por aquí.

    **Qué se arregla aquí.** El conector PSCP hacía
    ``fase.strip().upper()[:20]`` cuando no reconocía la fase, y ese corte a 20
    caracteres es lo que dejó en producción 645.664 filas con
    ``'PUBLICACIÓ AGREGADA '`` —espacio final incluido, porque el corte cae a
    mitad de la palabra siguiente— y otras 623 con ``'EXPEDIENT EN AVALUAC'``.
    La columna no tiene límite de longitud (``db/models.py``): el truncado era
    nuestro, no de la fuente, y convertía cada fase larga en un código
    inventado que ninguna capa sabía decodificar.

    **Por qué el desconocido sigue pasando en crudo.** Devolver ``None`` para
    lo no mapeado perdería la única evidencia de que la fuente publicó algo
    nuevo, y ``shared.estados`` cuenta como abierto tanto ``NULL`` como
    cualquier código desconocido, así que tampoco protegería nada. Se devuelve
    el texto normalizado (sin acentos, en mayúsculas, sin cortar) y el llamante
    decide si además quiere avisar. Es la misma regla que
    :mod:`shared.estados`: enumerar lo conocido y dejar que lo nuevo se vea.
    """
    if not fase:
        return None
    folded = fold_text(fase).strip()
    if not folded:
        return None
    exacta = _FASE_ESTADO_EXACTA.get(folded)
    if exacta is not None:
        return exacta
    for needle, estado in _FASE_ESTADO:
        if needle in folded:
            return estado
    # Sin mapeo: se conserva la fase entera, plegada y en mayúsculas. Plegada
    # (y no `fase.upper()`) para que 'EXECUCIÓ' y 'EXECUCIO' no sean dos
    # estados distintos en el desplegable de filtros.
    return folded.upper() or None


# ── Decoder tipo de contrato ───────────────────────────────────────────
#
# El mapa vive en :mod:`shared.procedimientos`, junto al de procedimiento y
# tramitación, porque los tres salen de listas controladas de la misma fuente y
# los tres los sirve `GET /meta/filters`. La copia que vivía aquí tenía los
# códigos 40 y 50 desplazados y le faltaban cuatro.
#
# Sin catalogar devuelve el código tal cual —no ``f"Tipo {code}"``—: la consola
# distingue «esto es un código que no sabemos traducir» comparando con el
# catálogo, no parseando un prefijo.
tipo_contrato_label = etiqueta_tipo_contrato
