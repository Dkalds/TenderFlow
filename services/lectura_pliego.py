"""¿Es de informática lo que compra un pliego? Leído del pliego, con su CPV borrado.

El CPV decide los casos de prueba (``db/repositories/modelos_llm.py``), así que el
modelo no puede verlo: si lo leyera, la batería mediría si sabe leer un código.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from collections.abc import Sequence
from itertools import chain, islice, zip_longest
from typing import Final

from pydantic import BaseModel, ValidationError

from config.keywords import TECH_DEFINICIONES
from db.repositories.documentos import PaginaConCita
from llm.client import stream_llm_response
from llm.json_utils import extract_json_object
from services.llm_tech_labeling import RespuestaVaciaError, cita_verificable, normalizar_cita

_MAX_CHARS: Final = 6_000
_MAX_TOKENS: Final = 300
#: Tope de la respuesta entera, no de cada espera.
_TOPE_SEGUNDOS: Final = 90.0

#: El apartado del objeto, no su línea del índice («Objeto ........ 3»). La numeración
#: no se vuelve a repartir (``*+``): buscarlo cuesta lo que mide el renglón.
_OBJETO: Final = re.compile(
    r"^[ \t]*(?:cl[aá]usula[ \t]+\S+[ \t]*)?(?:\d[\d.]*+[.)ºª-]*[ \t]*)?objeto\b(?![^\n]*(?:\.[ .]*){4})",
    re.IGNORECASE | re.MULTILINE,
)
#: «48000000-8», y también «48.000.000», «48 000 000» y «72.26.71.00». Una fecha no casa.
_CODIGO_CPV: Final = re.compile(
    r"\b(?:\d{8}|\d{2}(?:[. ]\d{3}){2}|\d{2}(?:[. ]\d{2}){3})(?:[ \t]?-[ \t]?\d)?\b"
)

_PREGUNTA: Final = """
Estos fragmentos son del pliego técnico de un contrato público. Contesta una sola pregunta de sí o no:
es_ti: true si lo que se paga es tecnología de la información: programas y sus licencias, desarrollo o soporte de aplicaciones, consultoría o personal informático, nube, servidores, redes de datos, copias de seguridad, seguridad informática, análisis de datos u ordenadores y periféricos. false si es otra cosa (obras, limpieza, alimentos, transporte, mobiliario, material sanitario...), aunque la informática aparezca de pasada.
cita: copia literal, de 5 a 20 palabras, de la frase del pliego que dice qué se compra.
Si los fragmentos no permiten decidirlo, pon null en es_ti.
Responde solo con este JSON, sin Markdown:
{"es_ti": true, "cita": "<frase literal>"}
""".strip()


#: Con «true» si se parece, un modelo daría por buena la mención de pasada, que es
#: justo lo que se mide.
_PREGUNTA_TECNOLOGIAS: Final = """
Estos fragmentos son del pliego técnico de un contrato público. Para cada tecnología de esta lista, contesta si forma parte de lo que se contrata:
{definiciones}
forma_parte: true si lo que se compra, instala, desarrolla, integra, aloja, mantiene o soporta es esa tecnología. false si no aparece, o si solo se nombra de pasada: el formato de un fichero, cómo se presenta o se firma la oferta, una obligación que lleva cualquier contrato, un ejemplo o el nombre de otra cosa.
cita: si forma_parte es true, copia literal, de 5 a 20 palabras, de la frase del pliego que lo dice. Si no, null.
Si los fragmentos no permiten decidirlo, pon null en forma_parte.
Responde solo con este JSON, sin Markdown, con una entrada por tecnología:
{{"tecnologias": [{{"tecnologia": "<CÓDIGO>", "forma_parte": true, "cita": "<frase literal>"}}]}}
""".strip()
#: Letras a cada lado de una mención, y menciones por tecnología que se enseñan.
_ENTORNO: Final = 200
_MENCIONES: Final = 2
_OBJETO_CON_MENCIONES: Final = 3_000
#: Por debajo del contexto del modo (8.000), que si no lo corta sin avisar.
_MAX_CON_MENCIONES: Final = 7_500


class _Respuesta(BaseModel):
    es_ti: bool | None
    cita: str | None = None


class _Tecnologia(BaseModel):
    tecnologia: str
    forma_parte: bool | None
    cita: str | None = None


class _RespuestaTecnologias(BaseModel):
    tecnologias: list[_Tecnologia]


def texto_del_pliego(paginas: Sequence[PaginaConCita]) -> str:
    """Desde el apartado del objeto, o desde el principio si no se encuentra."""
    texto = "\n".join(p["texto"] for p in paginas)
    objeto = _OBJETO.search(texto)
    desde = objeto.start() if objeto else 0
    return _CODIGO_CPV.sub("", texto[desde : desde + _MAX_CHARS]).strip()


def texto_con_menciones(
    paginas: Sequence[PaginaConCita], menciones: Sequence[re.Pattern[str]]
) -> str:
    """El objeto, más corto, y el entorno de las primeras menciones de cada patrón.

    Lo que puso la etiqueta puede estar en la página 40: sin enseñarlo, los lectores dirían
    que no de lo que no han visto. Los patrones van de más a menos importante, porque puede
    que no quepan todos: quien llama comprueba cuáles se ven.
    """
    # NFC: el texto de un PDF llega a menudo con la tilde como signo aparte.
    texto = unicodedata.normalize("NFC", "\n".join(p["texto"] for p in paginas))
    objeto = _OBJETO.search(texto)
    desde = objeto.start() if objeto else 0
    hasta = desde + _OBJETO_CON_MENCIONES
    por_patron = [
        list(islice((m for m in p.finditer(texto) if not desde <= m.start() < hasta), _MENCIONES))
        for p in menciones
    ]
    tramos = [(desde, hasta)]
    # La primera de cada una antes que la segunda de ninguna, por si no caben todas.
    for m in chain.from_iterable(zip_longest(*por_patron)):
        if m and not any(a <= m.start() and m.end() <= b for a, b in tramos):
            tramos.append((max(0, m.start() - _ENTORNO), m.end() + _ENTORNO))
    trozos = [texto[a:b] for a, b in tramos]
    return _CODIGO_CPV.sub("", "\n[...]\n".join(trozos)).strip()[:_MAX_CON_MENCIONES]


def leer(texto: str, *, model: str) -> bool | None:
    """La respuesta del modelo, o ``None`` si no decide o su cita no está en el texto.

    Lanza ``RespuestaVaciaError`` sin respuesta, ``TimeoutError`` si no acaba a
    tiempo y ``ValueError`` si lo que llega no se entiende.
    """
    r = _preguntar(_PREGUNTA, texto, _Respuesta, model=model, max_tokens=_MAX_TOKENS)
    return r.es_ti if cita_verificable(r.cita or "", normalizar_cita(texto)) else None


def leer_tecnologias(
    texto: str, tecnologias: Sequence[str], *, model: str
) -> dict[str, bool | None]:
    """Cuáles de ``tecnologias`` se contratan. Falla como :func:`leer`.

    ``None`` si no decide, si no contesta por ella o si un «sí» no trae una cita que esté
    en el texto. Un «no» no se puede citar: por eso se controla a los lectores aparte
    (``services/muestra_tecnologias.py``).
    """
    r = _preguntar(
        _PREGUNTA_TECNOLOGIAS.format(
            definiciones="\n".join(f"- {t}: {TECH_DEFINICIONES[t]}" for t in tecnologias)
        ),
        texto,
        _RespuestaTecnologias,
        model=model,
        max_tokens=_MAX_TOKENS + 80 * len(tecnologias),
    )
    normalizado = normalizar_cita(texto)
    dicho = {
        t.tecnologia: t.forma_parte
        for t in r.tecnologias
        if t.forma_parte is False or cita_verificable(t.cita or "", normalizado)
    }
    return {t: dicho.get(t) for t in tecnologias}


def _preguntar[R: BaseModel](
    pregunta: str, texto: str, forma: type[R], *, model: str, max_tokens: int
) -> R:
    parada = threading.Event()
    reloj = threading.Timer(_TOPE_SEGUNDOS, parada.set)
    reloj.daemon = True
    reloj.start()
    partes: list[str] = []
    try:
        for parte in stream_llm_response(
            question=pregunta,
            docs=[
                {
                    "id_externo": "pliego",
                    "titulo": "Pliego técnico",
                    "chunks": [{"texto": texto}],
                }
            ],
            model=model,
            keywords=[],
            mode="clasificacion",
            max_tokens=max_tokens,
            # Se mide a este modelo: no puede contestar otro por él.
            fallback=False,
            stop=parada,
        ):
            if parada.is_set():
                raise TimeoutError(f"{model} no acabó en {_TOPE_SEGUNDOS:.0f} s")
            partes.append(parte)
    finally:
        reloj.cancel()
    raw = "".join(partes)
    if not raw.strip():
        raise RespuestaVaciaError
    try:
        return forma.model_validate(extract_json_object(raw))
    except ValidationError as exc:
        raise ValueError(f"Lectura del pliego inválida: {exc}") from exc
