"""De la frase a la respuesta del Investigador (spec 2026-12-30, §4).

:func:`traducir` pide a la IA que rellene una :class:`~shared.dto.Ficha` y
:func:`responder` la ejecuta. Van por separado porque una espera a la red y la otra a la
base. La IA no ve resultados ni escribe SQL; si no está, tarda o se equivoca, la salida es
``palabras`` y la pantalla busca como siempre. Ni la frase ni lo que la IA escribe a
partir de ella van a los logs.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed, wait
from contextlib import suppress
from contextvars import copy_context
from dataclasses import dataclass, replace
from datetime import date
from functools import cache
from typing import Literal, get_args

from cachetools import TTLCache
from pydantic import ValidationError

from config.keywords import (
    TECH_CATEGORIAS,
    TECHNOLOGY_KEYWORDS,
    es_ambigua,
    patron_de_keywords,
)
from db.feature_flags import FLAG_PREGUNTAS_INVESTIGADOR, is_enabled
from db.repositories import investigador_ficha as repo
from db.repositories.organo_adscripcion import ministerios
from llm.budget import LLMBudgetExceeded
from llm.herramientas import Eleccion, Herramienta, SinEleccion, elegir_herramienta
from llm.prompts import ChatMessage
from observability.logging import get_logger
from services import tecnologias_diccionario
from shared.dto import Asunto, Ficha, PreguntaIn, RespuestaInvestigador
from shared.texto import sin_tildes

log = get_logger(__name__)

PLAZO_IA_S = 20.0
#: Sin razonar contesta en 1 s. A los 4 s se corta: 5 de 62 tardaron más, y alguna no contesta.
_TOPE_SIN_RAZONAR_S = 4.0
#: A ratos NVIDIA rechaza dos de cada tres peticiones a un modelo y atiende las de otro. Este
#: aprueba el examen, pero razonando, que son unos 9 s: por eso no va primero.
#: shortcut: puesto a mano; que salga de ``llm_modelos`` cuando el Investigador tenga ahí su
#: examen (ADR-044). Mientras, ``llm_models_canary`` avisa si NVIDIA lo retira.
RESERVA = "poolside/laguna-xs-2.1"
_ESPERA_RESERVA_S = 3.0
#: Rescates a la vez. Sobreviven a la pregunta que los pidió, así que ``LLM_TOKENS`` no los acota.
_rescates = threading.BoundedSemaphore(8)
_MAX_MOTIVO = 300

_INSTRUCCIONES = """\
Traduces la pregunta de una persona sobre licitaciones públicas españolas a UNA herramienta.
Hoy es {hoy}.
- Rellena solo los filtros que pida; los demás, ni los pongas.
- Si nombra un ministerio o un sector como comprador, usa ministerio o sector; si nombra un \
organismo, organos. «Universidades» es organos: universidad, universitat, politécnica.
- Quien compra, licita o gasta es un organismo, aunque sea una empresa pública (ADIF, Correos). \
empresas es solo quien gana; añade sus nombres anteriores y sus marcas.
- Un año o un periodo sin decir de qué: adjudicada_desde y adjudicada_hasta si pregunta por \
ganar, adjudicar, gastar o la baja («baja media este año»); publicada_desde y publicada_hasta en \
lo demás, anuladas incluidas. Si compara años, van del primero al último.
- Si hay una ficha vigente, es lo que la persona tiene en pantalla: parte de ella y cambia solo \
lo que pide. Lo que falte en ella lo quitó a propósito: no lo repongas aunque salga en frases \
anteriores.
- No se publican las ofertas perdedoras ni lo que una empresa paga a sus empleados: sin_datos.
- No sustituyas lo que no puedas filtrar por otra cosa: usa no_cubierto.
Tecnologías: {tecnologias}."""


@dataclass(frozen=True)
class Traduccion:
    """Con ``salida="resultado"`` hay ficha que ejecutar; si no, ``motivo`` dice por qué."""

    salida: Literal["resultado", "sin_datos", "no_cubierto", "palabras"]
    ficha: Ficha | None = None
    motivo: str | None = None
    asunto: Asunto | None = None
    ms_ia: int = 0
    de_cache: bool = False
    #: Había una ficha en pantalla y la frase no parte de ella.
    otra_pregunta: bool = False


#: Cómo se enseña lo que cumple los filtros, no qué contratos son.
_FORMA = {"salida", "medida", "por_anio", "orden"}
_COMPRADOR = ("organos", "ministerio", "sector")

#: Sobre la frase plegada. Lo que retoca lo que hay en pantalla aunque nombre contratos.
_RETOQUE = re.compile(
    r"^(?:y|e|o|pero|ahora|sin|mejor|quit\w+|exclu\w+|elimin\w+|cambi\w+|filtr\w+)\b|"
    r"\b(?:es[ao]s|est[ao]s|ell[ao]s|mism[ao]s?)\b"
)
#: Se suma a lo que ya se pide; no lo sustituye.
_ESTRECHA = re.compile(r"\b(?:solo|solamente|tambien|ademas|anad\w+|agreg\w+|inclu[iy]\w*)\b")
_OBJETO = re.compile(
    r"\b(?:licitacion|contrato|proyecto|concurso|adjudicacion|pliego|expediente|anuncio)(?:e?s)?\b"
)
#: Media frase: «con más de un 20 % de baja», «las de Salesforce».
_FRAGMENTO = re.compile(r"(?:con|de|del|en|desde|hasta|por|para|l[ao]s (?:de|del|que|mas|menos))\b")
#: Pide las que aún admiten ofertas. Sin «abierto», que es un procedimiento, ni «hasta ahora».
_EN_PLAZO = re.compile(
    r"\b(?:admit\w+|abiertas?|(?:contratos|proyectos|siguen|estan) abiertos|"
    r"plazo(?! de ejecucion)|a tiempo|present(?:ar\w*|o|amos)|ofertar|licitar|concurr\w+|optar|"
    r"vender|cierr\w+|cerr\w+|no (?:\w+ )?(?:venc|caduc)\w+|vigentes?|activas?|viv[ao]s|"
    r"disponibles?|(?<!hasta )ahora|actuales|actualmente|todavia|aun|siguen|pendientes?)\b"
)
_TRABAJO = re.compile(r"\b(?:servicio|suministro|obra|mantenimiento|oportunidad)(?:e?s)?\b")


@cache
def _tecnologia() -> re.Pattern[str]:
    return patron_de_keywords(k for kws in TECHNOLOGY_KEYWORDS.values() for k in kws)


# shortcut: la caché es por proceso, llevarla a Redis cuando la API corra en más de uno.
_fichas: TTLCache[str, Ficha] = TTLCache(maxsize=512, ttl=24 * 3600)
_cerrojo = threading.Lock()


def preguntas_activas(user_email: str | None) -> bool:
    """Si quien pregunta tiene encendida ``investigador_preguntas``. Ante un fallo, no."""
    try:
        return is_enabled(FLAG_PREGUNTAS_INVESTIGADOR, user_email=user_email)
    except Exception:
        log.warning("investigador.flag_preguntas_ilegible", exc_info=True)
        return False


def traducir(pregunta: PreguntaIn, *, hoy: date) -> Traduccion:
    if pregunta.frase is None:
        return Traduccion("resultado", ficha=pregunta.ficha)
    if _es_atajo(pregunta.frase, sigue=pregunta.ficha is not None or bool(pregunta.anteriores)):
        return Traduccion("palabras", motivo="atajo")
    vigente = pregunta.ficha
    if vigente is None:
        return _traducir_frase(pregunta, hoy)
    if not _es_otra_pregunta(pregunta.frase):
        traduccion = _traducir_frase(pregunta, hoy)
        if traduccion.ficha is None or _ESTRECHA.search(_plegar(pregunta.frase)):
            return traduccion
        return replace(traduccion, ficha=_sin_comprador_viejo(traduccion.ficha, vigente))
    # Sin la ficha delante: si la ve, copia sus filtros aunque se le diga que no.
    traduccion = _traducir_frase(PreguntaIn(frase=pregunta.frase), hoy)
    if traduccion.ficha is None:
        return traduccion
    if traduccion.ficha.model_dump(exclude_defaults=True).keys() - _FORMA:
        return replace(traduccion, otra_pregunta=True)
    # «¿Cuántos contratos son?»: no dice cuáles, así que son los que hay en pantalla.
    dicho = {k: getattr(traduccion.ficha, k) for k in _FORMA}
    return replace(traduccion, ficha=vigente.model_copy(update=dicho))


def _es_otra_pregunta(frase: str) -> bool:
    """Si la frase dice por sí sola qué contratos busca, y no retoca los de la pantalla.

    La decide el código y no la IA: sin razonar contesta siempre lo mismo, y razonando tarda
    más que el plazo.
    """
    # shortcut: por cómo empieza y qué nombra, así que «¿qué ha comprado el INTA?» afina;
    # pasar a la IA cuando una rápida acierte.
    plegada = _plegar(frase)
    if " " not in plegada or _RETOQUE.search(plegada) or _ESTRECHA.search(plegada):
        return False
    if _OBJETO.search(plegada):
        return True
    if _FRAGMENTO.match(plegada):
        return False
    return bool(_TRABAJO.search(plegada) or _tecnologia().search(frase))


def _plegar(frase: str) -> str:
    return sin_tildes(frase).lower().strip("¿?¡! «»\"'")


def _sin_comprador_viejo(ficha: Ficha, vigente: Ficha) -> Ficha:
    """Al preguntar «¿y en universidades?» sobre «defensa», la IA deja puestas las dos."""
    puestos = {c: v for c in _COMPRADOR if (v := getattr(ficha, c))}
    viejos = {c for c, v in puestos.items() if v == getattr(vigente, c)}
    if viejos == puestos.keys():
        return ficha
    return ficha.model_copy(update={c: Ficha.model_fields[c].default for c in viejos})


def _traducir_frase(pregunta: PreguntaIn, hoy: date) -> Traduccion:
    lista = ministerios()
    system = _INSTRUCCIONES.format(
        hoy=hoy.isoformat(),
        tecnologias="; ".join(f"{codigo} = {nombre}" for codigo, nombre in TECH_CATEGORIAS.items()),
    )
    mensajes = _mensajes(pregunta)
    herramientas = _herramientas(lista)
    # Todo lo que la IA recibe, fecha incluida: si cambia algo, cambia la clave.
    clave = hashlib.sha256(repr((system, mensajes, herramientas)).encode()).hexdigest()
    with _cerrojo:
        recordada = _fichas.get(clave)
    if recordada is not None:
        return Traduccion("resultado", ficha=recordada, de_cache=True)

    inicio = time.monotonic()
    traduccion = _consultar_ia(
        system, mensajes, herramientas, lista, hay_ficha=pregunta.ficha is not None
    )
    if traduccion.ficha is not None:
        ficha = _sin_plazo_inventado(traduccion.ficha, pregunta)
        traduccion = replace(traduccion, ficha=ficha)
        with _cerrojo:
            _fichas[clave] = ficha
    return replace(traduccion, ms_ia=int((time.monotonic() - inicio) * 1000))


def _consultar_ia(
    system: str,
    mensajes: list[ChatMessage],
    herramientas: list[Herramienta],
    lista: list[str],
    *,
    hay_ficha: bool,
) -> Traduccion:
    """El modelo de siempre y, si tarda o falla, también :data:`RESERVA`. Gana el primero que
    responda algo que se entienda."""
    limite = time.monotonic() + PLAZO_IA_S

    def pide(mensajes: list[ChatMessage], modelo: str | None = None) -> Future[Traduccion]:
        # Con su contexto: ahí va a quién se le cobra.
        return hilos.submit(
            copy_context().run, _preguntar, system, mensajes, herramientas, lista, limite, modelo
        )

    hilos = ThreadPoolExecutor(2, thread_name_prefix="investigador-ia")
    try:
        titular = pide(mensajes)
        wait([titular], timeout=_ESPERA_RESERVA_S)
        if titular.done():
            primera = titular.result()
            if primera.salida != "palabras" or primera.motivo == "presupuesto":
                return primera
        en_curso = [titular]
        if _rescates.acquire(blocking=False):
            # Copia el relleno de las frases anteriores. Con ficha sobran: la lleva la última.
            reserva = pide(mensajes[-1:] if hay_ficha else mensajes, RESERVA)
            reserva.add_done_callback(lambda _: _rescates.release())
            en_curso.append(reserva)
        with suppress(TimeoutError):
            for hecha in as_completed(en_curso, timeout=max(0, limite - time.monotonic())):
                if hecha.result().salida != "palabras":
                    return hecha.result()
        return Traduccion("palabras", motivo="ia_no_disponible")
    finally:
        # shortcut: la que pierde sigue hasta su plazo; cortarla si se acercan al límite de NVIDIA.
        hilos.shutdown(wait=False)


def _preguntar(
    system: str,
    mensajes: list[ChatMessage],
    herramientas: list[Herramienta],
    lista: list[str],
    limite: float,
    modelo: str | None,
) -> Traduccion:
    """Primero sin razonar: tarda 1 s y no 8. Lo que no sea válido se repite razonando. La
    reserva razona siempre: sin hacerlo falla 9 de las 31 preguntas del examen."""
    nada = Traduccion("palabras", motivo="ia_no_disponible")
    for razonar in (True,) if modelo else (False, True):
        try:
            eleccion = elegir_herramienta(
                system,
                mensajes,
                herramientas,
                plazo_s=limite - time.monotonic(),
                razonar=razonar,
                tope_peticion_s=None if razonar else _TOPE_SIN_RAZONAR_S,
                modelo=modelo,
            )
        except LLMBudgetExceeded:
            return Traduccion("palabras", motivo="presupuesto")
        except SinEleccion as exc:
            log.warning(
                "investigador.sin_eleccion", causa=exc.motivo, razonar=razonar, modelo=modelo
            )
            if exc.motivo in ("proveedor", "plazo"):
                return nada
            continue
        traduccion = _interpretar(eleccion, lista)
        if traduccion.salida != "palabras":
            return traduccion
    return nada


def _es_atajo(frase: str, *, sigue: bool) -> bool:
    """Una palabra o un expediente no son una pregunta. Si ``sigue`` a otra, una palabra
    suelta («¿Madrid?») sí lo es."""
    if any(c.isspace() for c in frase):
        return False
    return not sigue or any(c.isdigit() for c in frase)


def _mensajes(pregunta: PreguntaIn) -> list[ChatMessage]:
    mensajes: list[ChatMessage] = []
    for anterior in pregunta.anteriores:
        mensajes += [
            {"role": "user", "content": anterior},
            {"role": "assistant", "content": "(resultado en pantalla)"},
        ]
    ultimo = pregunta.frase or ""
    if pregunta.ficha is not None:
        vigente = pregunta.ficha.model_dump(mode="json", exclude_defaults=True)
        ultimo += f"\n\nFicha vigente: {json.dumps(vigente, ensure_ascii=False)}"
    return [*mensajes, {"role": "user", "content": ultimo}]


def _herramientas(lista_ministerios: list[str]) -> list[Herramienta]:
    motivo = {"type": "string", "description": "Una frase corta para la persona."}
    return [
        Herramienta(
            "buscar",
            "Busca, ordena o cuenta contratos públicos con los filtros que se pidan.",
            _esquema_de_la_ficha(lista_ministerios),
        ),
        Herramienta(
            "sin_datos",
            "Lo que se pide no se publica, así que no está en la base: ofertas que no ganaron, "
            "sueldos de una empresa.",
            {"type": "object", "properties": {"motivo": motivo}, "required": ["motivo"]},
        ),
        Herramienta(
            "no_cubierto",
            "El dato puede existir, pero ningún filtro de buscar sirve para pedirlo.",
            {
                "type": "object",
                "properties": {
                    "asunto": {"type": "string", "enum": list(get_args(Asunto))},
                    "que": motivo,
                },
                "required": ["asunto", "que"],
            },
        ),
    ]


def _esquema_de_la_ficha(lista_ministerios: list[str]) -> dict[str, object]:
    """El de :class:`Ficha` sin lo que a la IA no le dice nada: títulos, valores por defecto
    y ``null``, que en un campo optativo equivale a no ponerlo."""
    campos: dict[str, dict[str, object]] = {}
    for nombre, campo in Ficha.model_json_schema()["properties"].items():
        opciones = [o for o in campo.get("anyOf", ()) if o.get("type") != "null"]
        campos[nombre] = {
            **(opciones[0] if opciones else {}),
            **{k: v for k, v in campo.items() if k not in ("anyOf", "default", "title")},
        }
    if lista_ministerios:
        campos["ministerio"]["enum"] = lista_ministerios
    else:
        del campos["ministerio"]
    return {"type": "object", "properties": campos, "additionalProperties": False}


def _interpretar(eleccion: Eleccion, lista_ministerios: list[str]) -> Traduccion:
    argumentos = eleccion.argumentos
    if eleccion.nombre == "sin_datos":
        return Traduccion("sin_datos", motivo=_texto(argumentos.get("motivo")))
    if eleccion.nombre == "no_cubierto":
        dicho = argumentos.get("asunto")
        asunto: Asunto = next((a for a in get_args(Asunto) if a == dicho), "otro")
        return Traduccion("no_cubierto", motivo=_texto(argumentos.get("que")), asunto=asunto)
    ficha = None
    try:
        ficha = Ficha.model_validate({k: _sin_envolver(k, v) for k, v in argumentos.items()})
    except ValidationError as exc:
        # Ni el mensaje, que repite el valor, ni un campo inventado: los escribe la IA.
        campos = sorted({str(x) for e in exc.errors() for x in e["loc"]} & set(Ficha.model_fields))
        tipos = sorted({e["type"] for e in exc.errors()})
    if ficha is None:
        # Fuera del ``except``: si el log falla, ``logging`` vuelca la excepción en curso.
        log.warning("investigador.ficha_invalida", campos=campos, tipos=tipos)
        return Traduccion("palabras", motivo="ia_no_disponible")
    if ficha.ministerio is not None and ficha.ministerio not in lista_ministerios:
        log.warning("investigador.ficha_invalida", campos=["ministerio"], tipos=["enum"])
        return Traduccion("palabras", motivo="ia_no_disponible")
    return Traduccion("resultado", ficha=ficha)


def _sin_plazo_inventado(ficha: Ficha, pregunta: PreguntaIn) -> Ficha:
    """«¿Cuántas se han publicado en 2026?»: a ratos la IA cuenta solo las que siguen abiertas."""
    plegada = _plegar(pregunta.frase or "")
    vigente = pregunta.ficha or Ficha()
    fechas = (ficha.publicada_desde, ficha.publicada_hasta)
    por_publicacion = "publicad" in plegada or (
        any(fechas) and fechas != (vigente.publicada_desde, vigente.publicada_hasta)
    )
    if (
        ficha.situacion != "admite_ofertas"
        or vigente.situacion == "admite_ofertas"
        or not por_publicacion
        or ficha.cierra_desde
        or ficha.cierra_hasta
        or _EN_PLAZO.search(plegada)
    ):
        return ficha
    return ficha.model_copy(update={"situacion": None})


def _sin_envolver(nombre: str, valor: object) -> object:
    """Sin razonar, la IA mete a veces el JSON dentro de una cadena (``'"listado"'``), un valor
    suelto donde va una lista o una lista de uno donde va un valor."""
    if isinstance(valor, str) and valor.startswith(('"', "[")):
        try:
            valor = json.loads(valor)
        except ValueError:
            return valor
    campo = Ficha.model_fields.get(nombre)
    es_lista = campo is not None and campo.default == ()
    if es_lista and isinstance(valor, str):
        valor = [valor]
    if not es_lista and isinstance(valor, list) and len(valor) == 1:
        return valor[0]
    if nombre == "tecnologias" and isinstance(valor, list):
        # El código, y no el nombre que se lee: «Salesforce».
        return [v.upper() if isinstance(v, str) else v for v in valor]
    return valor


def _texto(valor: object) -> str | None:
    return valor.strip()[:_MAX_MOTIVO] or None if isinstance(valor, str) else None


def responder(pregunta: PreguntaIn, traduccion: Traduccion, *, hoy: date) -> RespuestaInvestigador:
    inicio = time.monotonic()
    ficha = traduccion.ficha
    if ficha is not None:
        # La pantalla enseña la ficha que vuelve: solo lo que filtra de verdad.
        ficha = ficha.model_copy(update={"ccaa": repo.comunidades_que_filtran(ficha)})
    respuesta = RespuestaInvestigador(
        salida=traduccion.salida,
        motivo=traduccion.motivo,
        asunto=traduccion.asunto,
        ficha=ficha,
        otra_pregunta=traduccion.otra_pregunta,
    )
    if ficha is not None:
        _ejecutar(respuesta, ficha, pregunta, hoy)
    log.info(
        "investigador.pregunta",
        salida=respuesta.salida,
        # En las demás salidas el motivo lo escribe la IA a partir de la frase.
        motivo=respuesta.motivo if respuesta.salida == "palabras" else None,
        asunto=respuesta.asunto,
        campos=sorted(ficha.model_dump(exclude_defaults=True)) if ficha else [],
        ms_ia=traduccion.ms_ia,
        ms_bd=int((time.monotonic() - inicio) * 1000),
        total=respuesta.total,
        de_cache=traduccion.de_cache,
    )
    return respuesta


def _ejecutar(
    respuesta: RespuestaInvestigador, ficha: Ficha, pregunta: PreguntaIn, hoy: date
) -> None:
    firmes = _firmes(ficha)
    respuesta.sin_resolver = repo.nombres_sin_resolver(ficha)
    respuesta.organismos = repo.organismos_incluidos(ficha)
    if ficha.salida == "listado":
        encontrado = repo.listado(
            ficha, firmes, hoy=hoy, limite=pregunta.limite, desde=pregunta.desde
        )
        respuesta.contratos, respuesta.total = encontrado.contratos, encontrado.total
        respuesta.dudosos, respuesta.total_dudosos = encontrado.dudosos, encontrado.total_dudosos
        respuesta.avisos = encontrado.avisos
        if not encontrado.total:
            respuesta.cercanos = repo.cercanos(ficha, firmes, hoy=hoy)
    elif ficha.salida in ("ranking_empresas", "ranking_organos"):
        respuesta.ranking, respuesta.avisos = repo.ranking(ficha, firmes, hoy=hoy)
    else:
        respuesta.cifras, respuesta.avisos = repo.cifras(ficha, firmes, hoy=hoy)


def _firmes(ficha: Ficha) -> dict[str, list[str]]:
    """Por tecnología, las palabras del diccionario que no pueden ser otra cosa."""
    if not ficha.tecnologias:
        return {}
    diccionario, _ = tecnologias_diccionario.vigente()
    return {
        t: [kw.lower() for kw in diccionario.get(t, ()) if not es_ambigua(kw)]
        for t in ficha.tecnologias
    }
