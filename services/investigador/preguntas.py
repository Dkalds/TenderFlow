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
import threading
import time
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal, get_args

from cachetools import TTLCache
from pydantic import ValidationError

from config.keywords import TECH_CATEGORIAS, es_ambigua
from db.feature_flags import FLAG_PREGUNTAS_INVESTIGADOR, is_enabled
from db.repositories import investigador_ficha as repo
from db.repositories.organo_adscripcion import ministerios
from llm.budget import LLMBudgetExceeded
from llm.herramientas import Eleccion, Herramienta, SinEleccion, elegir_herramienta
from llm.prompts import ChatMessage
from observability.logging import get_logger
from services import tecnologias_diccionario
from shared.dto import Asunto, Ficha, PreguntaIn, RespuestaInvestigador

log = get_logger(__name__)

PLAZO_IA_S = 20.0
_PLAZO_SIN_RAZONAR_S = 8.0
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
    traduccion = _consultar_ia(system, mensajes, herramientas, lista)
    if traduccion.ficha is not None:
        with _cerrojo:
            _fichas[clave] = traduccion.ficha
    return replace(traduccion, ms_ia=int((time.monotonic() - inicio) * 1000))


def _consultar_ia(
    system: str, mensajes: list[ChatMessage], herramientas: list[Herramienta], lista: list[str]
) -> Traduccion:
    """Primero sin razonar: tarda 2 s y no 8. Lo que no sea válido se repite razonando; lo
    que no contesta, igual: los cortes del proveedor suelen ser de una sola petición."""
    limite = time.monotonic() + PLAZO_IA_S
    nada = Traduccion("palabras", motivo="ia_no_disponible")
    razonar = False
    for primero in (True, False):
        plazo_s = _PLAZO_SIN_RAZONAR_S if primero else limite - time.monotonic()
        try:
            eleccion = elegir_herramienta(
                system, mensajes, herramientas, plazo_s=plazo_s, razonar=razonar
            )
        except LLMBudgetExceeded:
            return Traduccion("palabras", motivo="presupuesto")
        except SinEleccion as exc:
            log.warning("investigador.sin_eleccion", causa=exc.motivo, razonar=razonar)
            if exc.motivo == "proveedor":
                return nada
            razonar = exc.motivo != "plazo"
            continue
        traduccion = _interpretar(eleccion, lista)
        if traduccion.salida != "palabras":
            return traduccion
        razonar = True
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
        ficha = Ficha.model_validate({k: _sin_envolver(v) for k, v in argumentos.items()})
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


def _sin_envolver(valor: object) -> object:
    """Sin razonar, la IA mete a veces el JSON dentro de una cadena: ``'"listado"'``."""
    if isinstance(valor, str) and valor.startswith(('"', "[")):
        try:
            return json.loads(valor)
        except ValueError:
            pass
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
        salida=traduccion.salida, motivo=traduccion.motivo, asunto=traduccion.asunto, ficha=ficha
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
