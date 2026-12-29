"""Citas estructuradas de las respuestas del asistente (C5.3, D29).

El defecto que corrige
----------------------
Los fragmentos de pliego entran al prompt con su documento y su página
(``llm/prompts.py``), y la respuesta sale como **texto libre**: quien la lee no
puede comprobar de dónde viene cada afirmación sin abrir los pliegos y buscarla
a mano. El único modo que exigía referencias era el de extracción de ficha
(``evidence`` con ``documento_id``, ``page_number`` y cita literal); el modo
conversacional no exigía ninguna.

La diferencia importa más aquí que en la ficha: la ficha la revisa alguien antes
de usarla, y la respuesta del asistente se lee y se cree.

Cómo funciona
-------------
El prompt de ``licitacion`` pide marcar cada afirmación con ``[doc:N p.M]``
(``p.M`` opcional). Este módulo:

1. **Extrae** los marcadores del texto ya generado.
2. **Valida** cada uno contra los chunks que se le mandaron al modelo: un
   ``documento_id`` que no estaba en el contexto es una cita inventada y se
   descarta. Es el mismo criterio que ``_validated_evidence`` aplica en la ficha
   —la validación va contra lo que se envió, no contra lo que el modelo dice—
   porque un modelo que alucina una fuente alucina también su contenido.
3. **Declara la ausencia**: cuando no queda ninguna cita válida, el evento lo
   dice (``sin_fuentes``) en vez de omitir el campo. Omitirlo haría
   indistinguible «el pliego no lo dice» de «el evento no llegó», y la UI
   pintaría igual una respuesta fundada y una que no lo está.

Antes del SSE se comprueban por afirmación las referencias, cifras y polaridad
de condiciones críticas. Son reglas conservadoras, no una prueba semántica.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from shared.numeric import importes_en_texto
from shared.texto import sin_tildes

#: `[doc:12 p.3]`, `[doc:12, p.3]`, `[doc:12]`. Tolerante con el espaciado
#: porque el modelo lo varía; estricta con la forma, porque un marcador laxo
#: capturaría cualquier corchete de la respuesta.
_MARCADOR = re.compile(r"\[doc:\s*(\d{1,19})(?:\s*[,;]?\s*p\.?\s*(\d{1,9}))?\s*\]", re.IGNORECASE)

SIN_RESPALDO = (
    "No puedo confirmar ese dato con los pliegos disponibles. "
    "Comprueba el documento original antes de tomar una decisión."
)
INSTRUCCIONES_CITAS = (
    "Separa cada condición del pliego en una frase y termina cada una con su "
    "marcador exacto [doc:N p.M] (sin página solo si no consta). Distingue con los "
    "prefijos Obligación:, Interpretación: o Recomendación:. Si faltan pruebas o se "
    "contradicen, no afirmes la condición."
)
_PREGUNTA_DE_PLIEGO = re.compile(
    r"\b(?:pliegos?|pcap|ppt|solvencia|garantías?|garantias?|penalidad(?:es)?|penalizaci[oó]n(?:es)?|"
    r"criterios?|puntuaci[oó]n|requisitos?|cl[aá]usulas?|subcontrataci[oó]n|certificaci[oó]n(?:es)?|"
    r"visita\w*|variantes?|obligatori\w*|exig\w*|deuc|pr[oó]rrogas?|plazo de (?:ejecuci[oó]n|entrega)|"
    r"muestras?|experiencia m[ií]nima|equipo m[ií]nimo|ofertas? alternativas?)\b",
    re.IGNORECASE,
)


def requiere_cita(pregunta: str) -> bool:
    """Los datos del anuncio (importe, órgano, fecha…) no necesitan cita de pliego."""
    return bool(_PREGUNTA_DE_PLIEGO.search(pregunta))


def con_respaldo(
    stream: Iterator[str], chunks: Sequence[Mapping[str, object]], *, exigir: bool = True
) -> Iterator[str]:
    """Retiene solo las respuestas documentales hasta comprobar sus referencias.

    Una página inventada tampoco sirve: tras publicarla no se puede retirar del SSE.
    El stream vacío sigue vacío para que opere la degradación habitual.
    """
    texto = "".join(stream)
    if not texto.strip():
        return
    validas, invalidas, sin_cita = _evaluar(texto, chunks, exigir=exigir, emitir=True)
    if invalidas or sin_cita or (exigir and not validas):
        yield SIN_RESPALDO
    else:
        yield texto


#: Longitud de la cita que viaja en el evento.
#:
MAX_CITA_CHARS = 240
Naturaleza = Literal["obligacion", "interpretacion", "recomendacion", "dato"]


@dataclass(frozen=True)
class Cita:
    """Una referencia validada contra el contexto que se envió al modelo."""

    documento_id: int
    page_number: int | None
    cita: str
    afirmacion: str
    naturaleza: Naturaleza
    tipo: str | None = None
    filename: str | None = None
    #: Expediente del documento citado. Solo en preguntas cruzadas (F2.8),
    #: donde el chunk lo trae; en las de un expediente la clave no viaja.
    id_externo: str | None = None

    def as_dict(self) -> dict[str, object]:
        datos: dict[str, object] = {
            "documento_id": self.documento_id,
            "page_number": self.page_number,
            "cita": self.cita,
            "afirmacion": self.afirmacion,
            "naturaleza": self.naturaleza,
            "tipo": self.tipo,
            "filename": self.filename,
        }
        if self.id_externo is not None:
            datos["id_externo"] = self.id_externo
        return datos


def extraer_marcadores(texto: str) -> list[tuple[int, int | None]]:
    """`(documento_id, page_number)` de cada marcador, en orden y sin repetir."""
    vistos: list[tuple[int, int | None]] = []
    for doc, pagina in _MARCADOR.findall(texto or ""):
        clave = (int(doc), int(pagina) if pagina else None)
        if clave not in vistos:
            vistos.append(clave)
    return vistos


_FRASES = re.compile(r"[;|\n]+|[.!?](?=\s|$)")
_CLAUSULAS = re.compile(
    r"(?<=\])\s*(?:,|\by\b|\bpero\b)\s*|(?:,\s+| y | pero )(?=(?:la |el |se |no )?"
    r"(?:visita|variante|garantía|garantia|solvencia|exige|admite|debe|plazo|penalidad))",
    re.I,
)
_TEMA = re.compile(
    r"\b(garantia|solvencia|visita|variante|penalidad|penalizaci|subcontrat|certifica|"
    r"criterio|puntuacion|entrega|plazo|prorroga|importe|presupuesto|proyecto|deuc|experiencia|"
    r"muestra|equipo|fecha|duracion|certificado|unidad|tecnico|subrogacion)\w*"
)
_CIFRA = re.compile(
    r"\b(?:\d{1,2} (?:de )?[a-z]+ (?:de )?\d{4}|\d{1,4}[-/.:]\d{1,2}(?:[-/.]\d{1,4})?|"
    r"\d+(?:[.,]\d+)*|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|"
    r"once|doce|quince|veinte|treinta|cien|mil|millon(?:es)?)\b"
    r"(?:\s*(?:%|por ciento|dias?|mes(?:es)?|anos?|horas?|puntos?|unidades?|proyectos?|"
    r"personas?|tecnicos?|euros?|eur|€))?"
)
_NEGATIVA = re.compile(
    r"\b(?:no|sin(?! iva)|prohib\w*|opcional\w*|voluntari\w*|facultativ\w*|inadmisible\w*)\b"
)
_OBLIGA = re.compile(
    r"\b(?:oblig\w*|debe\w*|exig\w*|requiere[ns]?|requieran?|requieras|requiero|preceptiv\w*|hay que)\b"
)


def _normal(texto: str) -> str:
    return " ".join(sin_tildes(texto).casefold().split())


def _partes(texto: str) -> Iterator[str]:
    for oracion in _FRASES.split(texto):
        yield from _CLAUSULAS.split(oracion)


def _naturaleza(texto: str) -> Naturaleza:
    if re.search(r"\b(?:recomenda\w*|recomiend\w*|conviene|aconsej\w*)\b", texto):
        return "recomendacion"
    if re.search(r"\b(?:interpret\w*|parece|podria\w*|entiendo)\b", texto):
        return "interpretacion"
    return "obligacion" if _OBLIGA.search(texto) else "dato"


def _cifras(texto: str) -> set[str]:
    return {
        str(importe[0]) + "€"
        if (importe := importes_en_texto(valor))
        else valor.replace("por ciento", "%").replace(" ", "")
        for valor in _CIFRA.findall(texto)
    }


def _evidencia(
    frase: str,
    docs: Sequence[Mapping[str, object]],
    doc: int,
    pagina: int | None,
    *,
    estricta: bool,
) -> Cita | None:
    normal = _normal(re.sub(r"\[[^]]+\]", "", frase))
    literales = re.findall(r'[«“"]([^»”"]+)[»”"]', frase)
    expedientes = re.findall(r"\[([^]]+)\]", frase)
    temas = set(_TEMA.findall(normal))
    cifras = _cifras(normal)
    naturaleza = _naturaleza(normal)
    negativa = bool(_NEGATIVA.search(normal))
    elegido: Mapping[str, object] | None = None
    cita = ""
    for chunk in docs:
        if chunk.get("documento_id") != doc or not chunk.get("texto"):
            continue
        if expedientes and chunk.get("id_externo") and chunk["id_externo"] not in expedientes:
            continue
        if chunk.get("page_number") != pagina and estricta:
            continue
        for literal in _partes(str(chunk["texto"])):
            literal = literal.strip()
            fuente = _normal(literal)
            if not fuente:
                continue
            if estricta and (
                not normal
                or any(cita_literal not in literal for cita_literal in literales)
                or not temas.issubset(_TEMA.findall(fuente))
                or not cifras.issubset(_cifras(fuente))
                or ((temas or cifras) and negativa != bool(_NEGATIVA.search(fuente)))
                or (naturaleza == "obligacion" and not _OBLIGA.search(fuente))
                or (not (temas or cifras) and normal not in fuente)
            ):
                continue
            if elegido is None or chunk.get("page_number") == pagina:
                elegido, cita = chunk, literal
            break
        if elegido is not None and elegido.get("page_number") == pagina:
            break
    if elegido is None:
        return None
    # «5 % [doc:1]» hereda el tema de su cita para detectar otra garantía distinta.
    if cifras and not temas:
        temas = set(_TEMA.findall(_normal(cita)))
    # Una condición incompatible en otro fragmento no se resuelve escogiendo
    # el documento que favorece la respuesta. No cruzar expedientes.
    if temas and estricta:
        for chunk in docs:
            if chunk.get("id_externo") != elegido.get("id_externo") or not chunk.get(
                "documento_id"
            ):
                continue
            for otra in _partes(str(chunk.get("texto") or "")):
                otra = _normal(otra)
                if not temas.issubset(_TEMA.findall(otra)):
                    continue
                if negativa != bool(_NEGATIVA.search(otra)):
                    return None
                if cifras and (valores := _cifras(otra)) and not cifras.issubset(valores):
                    return None
    if len(cita) > MAX_CITA_CHARS:
        # No presentar como prueba el arranque de un párrafo que no contiene el dato.
        ancla = _CIFRA.search(cita) if cifras else _TEMA.search(_normal(cita))
        inicio = max(0, ancla.start() - 100) if ancla else 0
        cita = cita[inicio : inicio + MAX_CITA_CHARS]
        if estricta and (
            not cifras.issubset(_cifras(_normal(cita)))
            or not temas.issubset(_TEMA.findall(_normal(cita)))
        ):
            return None
    return Cita(
        documento_id=doc,
        page_number=int(str(elegido["page_number"])) if elegido.get("page_number") else None,
        cita=cita,
        afirmacion=frase,
        naturaleza=naturaleza,
        tipo=str(elegido["tipo"]) if elegido.get("tipo") else None,
        filename=str(elegido["filename"]) if elegido.get("filename") else None,
        id_externo=str(elegido["id_externo"]) if elegido.get("id_externo") else None,
    )


def _evaluar(
    texto: str, chunks: Sequence[Mapping[str, object]], *, exigir: bool, emitir: bool = False
) -> tuple[list[Cita], list[tuple[int, int | None]], bool]:
    validas: list[Cita] = []
    invalidas: list[tuple[int, int | None]] = []
    sin_cita = False
    for parte in _partes(texto):
        frase = _MARCADOR.sub("", parte).strip(" *\t-")
        marcadores = extraer_marcadores(parte)
        normal = _normal(frase)
        # El aviso prescrito por el prompt de resumen sin pliegos no es una cláusula.
        if (
            not chunks
            and not marcadores
            and normal == "los pliegos no estan disponibles o no se han procesado aun"
        ):
            continue
        obliga = bool(_OBLIGA.search(normal))
        numerica = bool(re.search(r"\d", frase))
        critica = requiere_cita(frase) or obliga or (bool(exigir or marcadores) and numerica)
        titulo = (frase.startswith("#") or frase.endswith(":")) and not (numerica or obliga)
        if critica and not marcadores and not titulo:
            sin_cita = True
        for doc, pagina in marcadores:
            cita = _evidencia(frase, chunks, doc, pagina, estricta=emitir or critica)
            if cita is None:
                invalidas.append((doc, pagina))
            else:
                validas.append(cita)
    return validas, invalidas, sin_cita


def validar(
    texto: str, chunks: Sequence[Mapping[str, object]] | None
) -> tuple[list[Cita], list[tuple[int, int | None]]]:
    """Para referencias no críticas se mantiene el fallback histórico al documento."""
    validas, invalidas, _ = _evaluar(texto, chunks or [], exigir=False)
    return validas, invalidas


def evento_sources(texto: str, chunks: Sequence[Mapping[str, object]] | None) -> dict[str, object]:
    """Evento SSE ``sources``, aditivo al stream (nunca al DTO).

    Se emite **siempre** en modo licitación, incluso vacío: `sin_fuentes` es la
    señal que la UI necesita para pintar distinto una respuesta que el pliego no
    sostiene. `descartadas` cuenta las citas inventadas — es la métrica que dice
    si el prompt está funcionando, y no se puede reconstruir después.
    """
    validas, invalidas = validar(texto, chunks)
    return {
        "sources": [c.as_dict() for c in validas],
        "sin_fuentes": not validas,
        "descartadas": len(invalidas),
    }
