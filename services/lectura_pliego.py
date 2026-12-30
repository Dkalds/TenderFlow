"""¿Es de informática lo que compra un pliego? Leído del pliego, con su CPV borrado.

El CPV decide los casos de prueba (``db/repositories/modelos_llm.py``), así que el
modelo no puede verlo: si lo leyera, la batería mediría si sabe leer un código.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Sequence
from typing import Final

from pydantic import BaseModel, ValidationError

from db.repositories.documentos import PaginaConCita
from llm.client import stream_llm_response
from llm.json_utils import extract_json_object
from services.llm_tech_labeling import RespuestaVaciaError, cita_verificable, normalizar_cita

_MAX_CHARS: Final = 6_000
_MAX_TOKENS: Final = 300
#: Tope de la respuesta entera, no de cada espera.
_TOPE_SEGUNDOS: Final = 90.0

#: El apartado del objeto, no su línea del índice («Objeto ........ 3»).
_OBJETO: Final = re.compile(
    r"^[ \t]*(?:cl[aá]usula[ \t]+\S+[ \t]*)?(?:\d[\d.]*[.)ºª-]*[ \t]*)?objeto\b(?![^\n]*(?:\.[ .]*){4})",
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


class _Respuesta(BaseModel):
    es_ti: bool | None
    cita: str | None = None


def texto_del_pliego(paginas: Sequence[PaginaConCita]) -> str:
    """Desde el apartado del objeto, o desde el principio si no se encuentra."""
    texto = "\n".join(p["texto"] for p in paginas)
    objeto = _OBJETO.search(texto)
    desde = objeto.start() if objeto else 0
    return _CODIGO_CPV.sub("", texto[desde : desde + _MAX_CHARS]).strip()


def leer(texto: str, *, model: str) -> bool | None:
    """La respuesta del modelo, o ``None`` si no decide o su cita no está en el texto.

    Lanza ``RespuestaVaciaError`` sin respuesta, ``TimeoutError`` si no acaba a
    tiempo y ``ValueError`` si lo que llega no se entiende.
    """
    parada = threading.Event()
    reloj = threading.Timer(_TOPE_SEGUNDOS, parada.set)
    reloj.daemon = True
    reloj.start()
    partes: list[str] = []
    try:
        for parte in stream_llm_response(
            question=_PREGUNTA,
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
            max_tokens=_MAX_TOKENS,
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
        r = _Respuesta.model_validate(extract_json_object(raw))
    except ValidationError as exc:
        raise ValueError(f"Lectura del pliego inválida: {exc}") from exc
    return r.es_ti if cita_verificable(r.cita or "", normalizar_cita(texto)) else None
