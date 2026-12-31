"""Correo de digest de las reglas de watchlist: texto plano y HTML.

Hasta 2026-09 el digest salía por :func:`observability.alerts.notify`, es
decir, con la plantilla de **alerta de operación**: asunto ``[TenderFlow]
[INFO] Watchlist (daily): 3 licitación(es)``, franja de color de severidad y
pie de «alerta automática». Era el único contacto diario del producto con la
persona y parecía un aviso de monitorización. Este módulo escribe el correo
como lo que es —el resumen de la mañana— y sin motor de plantillas, igual que
el correo de acceso concedido: el proyecto no tiene Jinja y añadir una
dependencia para dos correos no compensa.

Funciones puras: reciben los datos ya cargados y devuelven cadenas. Así se
prueban sin SMTP ni base de datos.

**El resumen como producto (B3 del plan 2026-10).** Por licitación el correo
dice lo que hace falta para decidir si abrirla: la fecha límite, el importe
base **sin IVA** —o «base desconocida» cuando la fila no la declara
(ADR-032: nunca se presenta un importe de base ignorada como si fuera la
base)—, hasta tres requisitos de solvencia de la ficha del pliego y, si se
puede calcular, el veredicto del checklist frente a la capacidad de la
organización, con el enlace a la ficha. Los requisitos y el checklist los
calcula ``services.digest_pliego`` (con su SQL en ``db/``) y llegan aquí ya
hechos, en la clave ``pliego`` de cada licitación. El tamaño del correo está
acotado por bloque y en total (:data:`_MAX_POR_BLOQUE`, :data:`_MAX_TOTAL`).
"""

from __future__ import annotations

import html
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal, TypedDict, cast

from observability.logging import get_logger
from services.avisos import texto_plazo
from services.email_html import (
    CERRAR_DOCUMENTO,
    ESTILO_ENLACE,
    ESTILO_PIE,
    PAPEL,
    SECUNDARIO,
    abrir_documento,
    contar,
)
from shared.dates import hoy_peninsular, plazo_presentacion
from shared.numeric import formatear_euros

log = get_logger(__name__)

_MAX_POR_BLOQUE = 10
#: Techo de licitaciones en un correo, sumando todos los bloques. Con la
#: alerta por defecto (hasta cinco reglas) más las del usuario y los avisos,
#: diez por bloque podían ser sesenta tarjetas: lo que sobra se cuenta y se
#: manda a la consola.
_MAX_TOTAL = 30
#: Requisitos de solvencia por licitación, y su largo máximo en caracteres.
MAX_REQUISITOS = 3
_MAX_LARGO_REQUISITO = 140
_ETIQUETA_FRECUENCIA = {
    "immediate": "nuevas ahora",
    "daily": "de hoy",
    "weekly": "de la semana",
}


class RequisitoDigest(TypedDict):
    """Un requisito de solvencia tal y como lo pinta el correo."""

    #: «Solvencia económica» / «Solvencia técnica».
    familia: str
    texto: str
    #: ``cumple | no_cumple | desconocido``, o ``None`` cuando no hay
    #: capacidad declarada contra la que contrastarlo.
    veredicto: str | None


class ChecklistDigest(TypedDict):
    """El checklist frente a la capacidad de la organización, resumido."""

    veredicto: str
    cumple: int
    no_cumple: int
    desconocido: int


class PliegoDigest(TypedDict):
    """Lo que el correo cuenta de la ficha del pliego de una licitación."""

    requisitos: list[RequisitoDigest]
    #: ``None`` cuando no se puede calcular (sin requisitos o sin capacidad).
    checklist: ChecklistDigest | None


@dataclass(frozen=True)
class BloqueDigest:
    """Las coincidencias de una regla (o entrada legada) de la watchlist, o
    los avisos de un mismo subtipo (F5.3) cuando ``es_aviso``."""

    etiqueta: str
    licitaciones: list[dict[str, Any]] = field(default_factory=list)
    #: El bloque agrupa avisos sobre lo que el usuario sigue («Plazo ampliado»,
    #: «Documento nuevo»), no licitaciones nuevas de una regla. Cambia la
    #: cabecera del correo: contar un plazo ampliado como «licitación nueva»
    #: sería mentir en la primera línea.
    es_aviso: bool = False
    #: Licitaciones nuevas que encajan con el perfil (``perfil.*``), no con una regla:
    #: se deciden igual, pero pausar las reglas no las apaga.
    del_perfil: bool = False
    #: Organización de la regla o del perfil: contra su capacidad se calcula el
    #: checklist (B3). ``None`` en los avisos y en las entradas legadas.
    organization_id: int | None = None
    #: El aviso es sobre un expediente que la persona sigue (favorito u
    #: oportunidad). ``False`` para :data:`TIPOS_FUERA_DE_LO_SEGUIDO`: la
    #: cabecera no puede llamarlos «novedades en los expedientes que sigues».
    sobre_lo_seguido: bool = True
    #: Apaga el correo de este aviso, y solo de este (:func:`url_de_baja_de_tipo`).
    url_baja: str | None = None
    #: Contratos que vencen del segmento de una regla
    #: (``renovacion.en_segmento``): sus expedientes. El evento solo detalla los
    #: primeros, así que pueden ser más que ``licitaciones``.
    vencimientos: frozenset[str] | None = None
    #: El listado completo en la consola, para lo que no cabe en el correo.
    url_listado: str | None = None

    @property
    def total(self) -> int:
        return len(self.licitaciones if self.vencimientos is None else self.vencimientos)

    @property
    def de_regla(self) -> bool:
        return not self.es_aviso and not self.del_perfil


#: Avisos del digest que no tratan de un expediente seguido.
#:
#: - ``organizacion.documento_caduca``: un certificado del perfil de capacidad.
#: - ``pursuit.cartera_vence``: un contrato **ya ganado** de la cartera. La
#:   oportunidad está cerrada (``won``), fuera de la agenda y de lo que el
#:   producto llama «seguir» (favoritos y oportunidades abiertas).
TIPOS_FUERA_DE_LO_SEGUIDO: frozenset[str] = frozenset(
    {"organizacion.documento_caduca", "pursuit.cartera_vence"}
)


def _payload(crudo: object) -> dict[str, Any]:
    if isinstance(crudo, dict):
        return crudo
    try:
        valor = json.loads(str(crudo or "{}"))
    except (TypeError, ValueError):
        return {}
    return valor if isinstance(valor, dict) else {}


def clave_de_aviso(evento_tipo: str | None, payload: dict[str, Any]) -> tuple[str, str]:
    """``(clave, etiqueta)`` del bloque del digest donde cae un aviso.

    Con ``subtipo`` (F5.3: los de ``licitacion.*``) se agrupa por él y se
    rotula con el nombre del catálogo de avisos. Sin él —una asignación, un
    comentario— el bloque es el tipo de evento con su título del catálogo, en
    vez del «tu regla» que salía cuando el digest sólo sabía de reglas.
    """
    from services.avisos import SUBTIPOS, etiqueta_de
    from shared.events import CATALOGO

    subtipo = str(payload.get("subtipo") or "")
    if subtipo in SUBTIPOS:
        return subtipo, etiqueta_de(subtipo)
    tipo = str(evento_tipo or "")
    spec = CATALOGO.get(tipo)
    return tipo or "evento", spec.titulo if spec else "Aviso"


def bloques_de_avisos(
    filas: list[dict[str, Any]], base_url: str | None = None
) -> list[BloqueDigest]:
    """Agrupa por subtipo las filas del digest que vienen de eventos (F5.3).

    ``filas`` son las de ``load_pending_digests`` con ``evento_tipo``. El
    orden de los bloques es el de ``SUBTIPOS`` —primero lo terminal: anulado,
    desierto, adjudicado…— y después los eventos sin subtipo, por nombre. Cada
    licitación del bloque lleva ``aviso``, el titular concreto («Plazo ampliado
    al 12/10»), que es lo que ``render_digest`` pinta bajo el título.
    """
    from services.avisos import SUBTIPOS
    from shared.events import CATALOGO

    grupos: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    fuera_de_lo_seguido: set[str] = set()
    bajas: dict[str, str | None] = {}
    segmentos: list[BloqueDigest] = []
    perfil: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
    for fila in filas:
        payload = _payload(fila.get("evento_payload"))
        if str(fila.get("evento_tipo") or "").startswith("perfil."):
            clave_perfil = (str(fila["evento_tipo"]), payload.get("organization_id"))
            perfil.setdefault(clave_perfil, []).append({**fila, "score": payload.get("score") or 0})
            continue
        if fila.get("evento_tipo") == "renovacion.en_segmento":
            segmentos.append(_bloque_de_segmento(payload, fila.get("user_id"), base_url))
            continue
        clave, etiqueta = clave_de_aviso(fila.get("evento_tipo"), payload)
        spec = CATALOGO.get(str(fila.get("evento_tipo") or ""))
        if clave not in bajas and spec and spec.clave_ajustes:
            bajas[clave] = url_de_baja_de_tipo(fila.get("user_id"), spec.clave_ajustes, base_url)
        if fila.get("evento_tipo") in TIPOS_FUERA_DE_LO_SEGUIDO:
            fuera_de_lo_seguido.add(clave)
        licitacion = {
            "id_externo": fila.get("licitacion_id"),
            "titulo": fila.get("titulo") or payload.get("titulo") or fila.get("licitacion_id"),
            "organo_contratacion": fila.get("organo_contratacion"),
            "importe": fila.get("importe"),
            "importe_tipo": fila.get("importe_tipo"),
            "importe_base_sin_iva": fila.get("importe_base_sin_iva"),
            "importe_con_iva": fila.get("importe_con_iva"),
            "fecha_limite": fila.get("fecha_limite"),
            "url": fila.get("url"),
            "aviso": payload.get("aviso_titulo"),
            "aviso_detalle": payload.get("aviso_detalle"),
        }
        grupos.setdefault(clave, (etiqueta, []))[1].append(licitacion)

    def _orden(clave: str) -> tuple[int, str]:
        return (SUBTIPOS.index(clave), "") if clave in SUBTIPOS else (len(SUBTIPOS), clave)

    # Primero lo caliente: `perfil.caliente` va antes que `perfil.nueva` por nombre.
    del_perfil = [
        BloqueDigest(
            etiqueta=CATALOGO[tipo].titulo,
            licitaciones=[
                {**f, "id_externo": f["licitacion_id"]}
                for f in sorted(suyas, key=lambda f: -f["score"])
            ],
            del_perfil=True,
            organization_id=organization_id,
            url_baja=url_de_baja_de_tipo(suyas[0].get("user_id"), tipo, base_url),
        )
        for (tipo, organization_id), suyas in sorted(perfil.items(), key=lambda kv: kv[0][0])
    ]
    return (
        del_perfil
        + [
            BloqueDigest(
                etiqueta=etiqueta,
                licitaciones=lics,
                es_aviso=True,
                sobre_lo_seguido=clave not in fuera_de_lo_seguido,
                url_baja=bajas.get(clave),
            )
            for clave, (etiqueta, lics) in sorted(grupos.items(), key=lambda kv: _orden(kv[0]))
        ]
        + segmentos
    )


def _bloque_de_segmento(
    payload: Mapping[str, object], user_id: int | None, base_url: str | None
) -> BloqueDigest:
    """Un ``renovacion.en_segmento``: un bloque por regla, una tarjeta por contrato.

    No se agrupa con los de otras reglas: cada uno tiene su listado, y mezclados
    no se sabría a qué regla responde cada contrato.
    """
    from services.avisos import ContratoQueVence, cuando_acaba, quien_lo_tiene

    # Lo escribe `avisos_renovacion_segmento` con esa forma y vuelve como JSON.
    contratos = cast(list[ContratoQueVence], payload.get("contratos") or [])
    avisados = cast(list[tuple[str, int, str]], payload.get("avisados") or [])
    return BloqueDigest(
        etiqueta=f"Vencen en «{payload.get('titulo') or 'tu regla'}»",
        licitaciones=[
            {
                "id_externo": c["licitacion_id"],
                "titulo": c["titulo"],
                "organo_contratacion": c["organo"],
                "aviso": f"{cuando_acaba(c)}. {quien_lo_tiene(c)}.",
                "adjudicado": True,
            }
            for c in contratos
        ],
        es_aviso=True,
        sobre_lo_seguido=False,
        url_baja=url_de_baja_de_tipo(user_id, "renovacion.en_segmento", base_url),
        vencimientos=frozenset(licitacion_id for licitacion_id, *_ in avisados),
        url_listado=f"{base_url}{payload['enlace']}"
        if base_url and payload.get("enlace")
        else None,
    )


def etiqueta_de_regla(
    *,
    nombre: str | None,
    keyword: str | None,
    cpv: str | None,
    min_importe: float | None,
    ccaa: str | None,
) -> str:
    """Cómo se llama la regla en el correo: su nombre, o sus criterios."""
    if nombre:
        return str(nombre)
    partes: list[str] = []
    if keyword:
        partes.append(f"«{keyword}»")
    if cpv:
        partes.append(f"CPV {cpv}")
    if min_importe:
        partes.append(f"≥ {formatear_euros(min_importe)}")
    if ccaa:
        partes.append(str(ccaa))
    return " · ".join(partes) or "tu regla"


#: Con estos días o menos hasta la fecha límite el correo lo dice, lo pone el
#: primero y no espera al resumen semanal. Cuando PLACSP se congela, lo que trae
#: al volver entra ya casi vencido (62 de 451 altas el 2026-12-12).
DIAS_CIERRE_PROXIMO = 7


def dias_para_cerrar(fecha_limite: object, hoy: date | None = None) -> int | None:
    """Días naturales hasta la fecha límite; negativo si ya venció."""
    hoy = hoy or hoy_peninsular()
    plazo = plazo_presentacion(fecha_limite, hoy=hoy)
    if plazo.fecha is None:
        return None
    dias = (plazo.fecha - hoy).days
    return -1 if dias == 0 and plazo.vencido else dias


def cierra_pronto(licitacion: Mapping[str, object], hoy: date | None = None) -> bool:
    dias = dias_para_cerrar(licitacion.get("fecha_limite"), hoy)
    return dias is not None and 0 <= dias <= DIAS_CIERRE_PROXIMO


def primero_lo_que_cierra[L: Mapping[str, object]](licitaciones: list[L]) -> list[L]:
    """Lo que cierra pronto delante, por fecha; el resto conserva su orden.

    El correo recorta por bloque: sin esto lo urgente podía quedar en el «y 12 más».
    """
    hoy = hoy_peninsular()

    def orden(lic: L) -> tuple[int, str]:
        plazo = plazo_presentacion(lic.get("fecha_limite"), hoy=hoy)
        if plazo.fecha and not plazo.vencido:
            dias = (plazo.fecha - hoy).days
            if dias <= DIAS_CIERRE_PROXIMO:
                return dias, plazo.hora or "24:00"
        return DIAS_CIERRE_PROXIMO + 1, ""

    return sorted(licitaciones, key=orden)


def _plazo(fecha_limite: object) -> str:
    """«2026-12-28 (cierra en 3 días)»; sin coletilla si aún queda tiempo."""
    hoy = hoy_peninsular()
    plazo = plazo_presentacion(fecha_limite, hoy=hoy)
    if plazo.fecha is None:
        return "—"
    fecha = texto_plazo(plazo.fecha, plazo.hora)
    if plazo.vencido:
        return f"{fecha} (ya cerrada)"
    dias = (plazo.fecha - hoy).days
    if dias > DIAS_CIERRE_PROXIMO:
        return fecha
    if dias == 0:
        return f"{fecha} (cierra hoy)"
    return f"{fecha} (cierra en {contar(dias, 'día', 'días')})"


def _positivo(valor: object) -> float | None:
    """``valor`` como número positivo, o ``None``. ``numeric`` llega como ``Decimal``."""
    if isinstance(valor, bool) or not isinstance(valor, int | float | str | Decimal):
        return None
    try:
        numero = float(valor)
    except ValueError:
        return None
    return numero if numero > 0 else None


def importe_base(licitacion: Mapping[str, object]) -> str:
    """El importe base sin IVA, o «base desconocida». Nunca mezcla bases.

    En este orden (ADR-032 y ``mcp_server/glosario.md`` §2):

    1. ``importe_base_sin_iva``: es la base sin IVA por definición.
    2. ``importe`` cuando ``importe_tipo = 'sin_iva'``: la fila declara que su
       importe es esa base.
    3. ``importe_tipo = 'con_iva'``: la base no se sabe, pero sí el total con
       IVA, y se dice como tal.
    4. Lo demás —``desconocido`` o ``NULL``, el 42 % del corpus el 2026-10-26—
       es «base desconocida», sin cifra: el ``importe`` histórico mezcla bases
       y enseñarlo pelado sería presentar como base algo que puede llevar IVA.
    """
    tipo = str(licitacion.get("importe_tipo") or "desconocido")
    base = _positivo(licitacion.get("importe_base_sin_iva"))
    if base is None and tipo == "sin_iva":
        base = _positivo(licitacion.get("importe"))
    if base is not None:
        return f"{formatear_euros(base)} sin IVA"
    if tipo == "con_iva":
        total = _positivo(licitacion.get("importe_con_iva")) or _positivo(licitacion.get("importe"))
        if total is not None:
            return f"base desconocida ({formatear_euros(total)} con IVA)"
    return "base desconocida"


def visibles_por_bloque(bloques: list[BloqueDigest]) -> list[int]:
    """Cuántas licitaciones de cada bloque caben en el correo.

    Es la única definición del recorte: la usa :func:`render_digest` para
    pintar y ``services.digest_pliego`` para no cargar fichas que no se van a
    enseñar.
    """
    restantes = _MAX_TOTAL
    cuantas: list[int] = []
    for bloque in bloques:
        n = min(len(bloque.licitaciones), _MAX_POR_BLOQUE, restantes)
        cuantas.append(n)
        restantes -= n
    return cuantas


_ETIQUETA_VEREDICTO = {
    "cumple": "cumple",
    "no_cumple": "no cumple",
    "desconocido": "sin dato suficiente",
}


def _recortar(texto: str, largo: int = _MAX_LARGO_REQUISITO) -> str:
    limpio = " ".join(texto.split())
    return limpio if len(limpio) <= largo else limpio[: largo - 1].rstrip() + "…"


def lineas_de_pliego(pliego: PliegoDigest | None) -> list[str]:
    """Las líneas del pliego de una licitación, en texto plano. Pura.

    Sin ficha ni condiciones oficiales no hay nada que contar y devuelve
    ``[]``: el correo no dice «sin requisitos» de lo que no se ha leído.
    """
    if not pliego:
        return []
    lineas: list[str] = []
    requisitos = list(pliego.get("requisitos") or [])[:MAX_REQUISITOS]
    if requisitos:
        lineas.append("Solvencia que pide el pliego:")
        for req in requisitos:
            veredicto = req.get("veredicto")
            sufijo = f" ({_ETIQUETA_VEREDICTO.get(veredicto, veredicto)})" if veredicto else ""
            lineas.append(f"- {req['familia']}: {_recortar(str(req['texto']))}{sufijo}")
    checklist = pliego.get("checklist")
    if checklist:
        veredicto = _ETIQUETA_VEREDICTO.get(checklist["veredicto"], checklist["veredicto"])
        lineas.append(
            f"Checklist frente a la capacidad de tu organización: {veredicto} "
            f"({checklist['cumple']} cumple · {checklist['no_cumple']} no cumple · "
            f"{checklist['desconocido']} sin dato)"
        )
    return lineas


def enlace_ficha(licitacion: Mapping[str, object], base_url: str | None) -> str | None:
    """A la ficha de la consola si se conoce el sitio; si no, al anuncio oficial."""
    id_externo = str(licitacion.get("id_externo") or "")
    if base_url and id_externo:
        from urllib.parse import quote

        return f"{base_url}/detalle?lic={quote(id_externo, safe='')}"
    url = licitacion.get("url")
    return str(url) if url else None


def marca_de_correo(
    tipo: Literal["resumen", "aviso"], serie: str, ahora: datetime | None = None
) -> str:
    """De qué correo viene un clic: su tipo, la hora UTC de envío y ``serie``.

    La lee y la quita de la URL ``web/src/components/correo-telemetry.tsx``. La hora
    y la serie, que separa los correos de una misma pasada, solo sirven para que el
    navegador cuente una vez cada correo: no llegan a la API ni dicen de quién es.
    """
    return f"{tipo}.{(ahora or datetime.now(UTC)):%Y%m%d%H}-{serie}"


def _marcar(url: str, marca: str | None, enlace: str) -> str:
    """``url`` de la consola con ``correo=<marca>.<enlace>``; sin marca, tal cual."""
    return f"{url}{'&' if '?' in url else '?'}correo={marca}.{enlace}" if marca else url


#: Valor de ``desde`` con el que la ficha sabe que llega del resumen y ofrece el
#: triaje; lo lee ``web/src/app/(dashboard)/detalle/_lib/triaje-resumen.ts``.
ORIGEN_RESUMEN = "resumen"


def enlaces_de_triaje(
    licitacion: Mapping[str, object], base_url: str | None
) -> tuple[str, str] | None:
    """``(abrir_oportunidad, descartar)``: la ficha de la consola con la intención puesta.

    Los enlaces **no actúan solos**: abren la ficha, que pide confirmar con un
    botón. Un enlace de correo que creara la oportunidad al pulsarse la crearía
    también cuando el antivirus del buzón (Safe Links, Mimecast) visita cada URL
    del mensaje para analizarla, y el Radar contaría como interés lo que fue un
    escáner. Pasar por la ficha además deja la acción a la sesión de quien la
    pulsa, con su organización y sus permisos, sin un token en el correo que
    autorice escribir.

    ``None`` sin sitio o sin expediente: sin consola a la que ir no hay triaje.
    """
    id_externo = str(licitacion.get("id_externo") or "")
    if not base_url or not id_externo:
        return None
    from urllib.parse import quote, urlencode

    def _url(intencion: str) -> str:
        # `quote` y no `quote_plus`: el mismo `lic` que el de :func:`enlace_ficha`.
        consulta = urlencode(
            {"lic": id_externo, "desde": ORIGEN_RESUMEN, "intencion": intencion},
            quote_via=quote,
        )
        return f"{base_url}/detalle?{consulta}"

    return _url("interesa"), _url("descartar")


def _plural_avisos(n: int) -> str:
    return "novedad" if n == 1 else "novedades"


def _frase_avisos(seguidos: int, otros: int, vencimientos: int = 0, *, donde: str) -> str:
    """«2 novedades <donde> y 1 aviso sobre tu organización», sin las partes a cero."""
    partes: list[str] = []
    if seguidos:
        partes.append(f"{seguidos} {_plural_avisos(seguidos)} {donde}")
    if otros:
        partes.append(f"{contar(otros, 'aviso', 'avisos')} sobre tu organización")
    if vencimientos:
        partes.append(
            contar(vencimientos, "contrato", "contratos")
            + (" de tu segmento que vence" if vencimientos == 1 else " de tu segmento que vencen")
        )
    return " y ".join([", ".join(partes[:-1]), partes[-1]] if len(partes) > 1 else partes)


def asunto_digest(
    frecuencia: str,
    total: int,
    *,
    avisos: int = 0,
    otros_avisos: int = 0,
    vencimientos: int = 0,
    urgentes: int = 0,
) -> str:
    """Asunto del digest. ``total`` son las licitaciones nuevas de reglas,
    ``urgentes`` cuántas de ellas cierran pronto (:data:`DIAS_CIERRE_PROXIMO`),
    ``avisos`` las novedades sobre lo seguido (F5.3) y ``otros_avisos`` los
    de :data:`TIPOS_FUERA_DE_LO_SEGUIDO`: se cuentan aparte porque un plazo
    ampliado no es una licitación nueva, y un certificado que caduca no es algo
    «que sigues». ``vencimientos`` son contratos de un segmento que se acaban."""
    cuando = _ETIQUETA_FRECUENCIA.get(frecuencia, "")
    plural = "licitación nueva" if total == 1 else "licitaciones nuevas"
    novedades = avisos + otros_avisos
    cierran = f" · {contar(urgentes, 'cierra', 'cierran')} esta semana" if urgentes else ""
    if (novedades or vencimientos) and not total:
        frase = _frase_avisos(avisos, otros_avisos, vencimientos, donde="en lo que sigues")
        return f"Outvey · {frase}"
    vencen = f" · {contar(vencimientos, 'vence', 'vencen')} en tu segmento" if vencimientos else ""
    if novedades:
        return (
            f"Outvey · {total} {plural} {cuando} y {novedades} {_plural_avisos(novedades)}"
        ).strip() + f"{cierran}{vencen}"
    return f"Outvey · {total} {plural} {cuando}".strip() + f"{cierran}{vencen}"


def contar_avisos(bloques: list[BloqueDigest]) -> tuple[int, int]:
    """``(sobre lo seguido, el resto)``: los dos recuentos de avisos del digest.

    Los contratos de un segmento van aparte: :func:`contar_vencimientos`.
    """
    avisos = [b for b in bloques if b.es_aviso and b.vencimientos is None]
    seguidos = sum(len(b.licitaciones) for b in avisos if b.sobre_lo_seguido)
    otros = sum(len(b.licitaciones) for b in avisos if not b.sobre_lo_seguido)
    return seguidos, otros


def contar_vencimientos(bloques: list[BloqueDigest]) -> int:
    """Contratos que vencen en los segmentos del digest, también los que no caben.

    Uno que casa con dos reglas sale en los dos bloques y cuenta una vez.
    """
    return len(frozenset[str]().union(*(b.vencimientos or () for b in bloques)))


def _cabecera(bloques: list[BloqueDigest], cuando: str) -> str:
    nuevas = sum(len(b.licitaciones) for b in bloques if not b.es_aviso)
    seguidos, otros = contar_avisos(bloques)
    vencimientos = contar_vencimientos(bloques)
    para = " y ".join(
        destino
        for hay, destino in (
            (any(b.del_perfil for b in bloques), "para ti"),
            (any(b.de_regla for b in bloques), "para tus reglas de seguimiento"),
        )
        if hay
    )
    frase = f"{contar(nuevas, 'licitación nueva', 'licitaciones nuevas')} {cuando} {para}."
    if not (seguidos or otros or vencimientos):
        return frase
    avisos = _frase_avisos(seguidos, otros, vencimientos, donde="en los expedientes que sigues")
    avisos += "."
    return avisos if not nuevas else f"{frase} Además, {avisos}"


def render_digest(
    *,
    bloques: list[BloqueDigest],
    frecuencia: str,
    base_url: str | None,
    baja_url: str | None,
    marca: str | None = None,
) -> tuple[str, str]:
    """Devuelve ``(texto_plano, html)`` del digest.

    ``marca`` (:func:`marca_de_correo`) va en los enlaces a la consola, no en los
    de baja: esos no abren ninguna pantalla que la cuente.
    """
    cuando = _ETIQUETA_FRECUENCIA.get(frecuencia, "")
    cabecera = _cabecera(bloques, cuando)
    cupo = visibles_por_bloque(bloques)

    texto: list[str] = [cabecera, ""]
    partes_html: list[str] = [
        abrir_documento(),
        f'<p style="font-size:15px">{html.escape(cabecera)}</p>',
    ]

    for bloque, visibles in zip(bloques, cupo, strict=True):
        texto.append(f"== {bloque.etiqueta} ({bloque.total}) ==")
        partes_html.append(
            f'<h3 style="margin:20px 0 8px;font-size:14px;color:{SECUNDARIO};'
            f'text-transform:uppercase;letter-spacing:.04em">{html.escape(bloque.etiqueta)}'
            f' <span style="font-weight:normal">· {bloque.total}</span></h3>'
        )
        for lic in bloque.licitaciones[:visibles]:
            # Los avisos hablan de lo que la persona ya sigue: no hay nada que
            # triar, ya decidió seguirlo.
            tarjeta = _datos_tarjeta(lic, base_url, triaje=not bloque.es_aviso, marca=marca)
            texto.extend(_tarjeta_texto(tarjeta))
            partes_html.append(_tarjeta_html(tarjeta))
        resto = bloque.total - visibles
        if resto > 0:
            texto.append(f"  … y {resto} más.")
            partes_html.append(f'<p style="color:{SECUNDARIO}">… y {resto} más en la consola.</p>')
        if bloque.url_listado:
            listado = _marcar(bloque.url_listado, marca, "segmento")
            texto.append(f"  Ver el segmento en Renovaciones: {listado}")
            partes_html.append(
                f'<p><a href="{html.escape(listado, quote=True)}" '
                f'style="{ESTILO_ENLACE}">Ver el segmento en Renovaciones</a></p>'
            )
        if bloque.url_baja:
            texto.append(f"  Dejar de recibir este aviso por correo: {bloque.url_baja}")
            partes_html.append(
                f'<p style="{ESTILO_PIE}">'
                f'<a href="{html.escape(bloque.url_baja, quote=True)}" style="color:{SECUNDARIO}">'
                "Dejar de recibir este aviso por correo</a></p>"
            )
        texto.append("")

    if base_url:
        for hay, filtro, rotulo in (
            (
                any(b.del_perfil for b in bloques),
                "para_ti",
                "Ver en el Radar todo lo que es para ti",
            ),
            (any(b.de_regla for b in bloques), "alertas", "Revisarlas en el Radar"),
        ):
            if hay:
                radar = _marcar(f"{base_url}/radar?{filtro}=1", marca, "radar")
                texto.append(f"{rotulo}: {radar}")
                partes_html.append(
                    f'<p><a href="{html.escape(radar, quote=True)}" '
                    f'style="{ESTILO_ENLACE}">{rotulo}</a></p>'
                )
        reglas = _marcar(f"{base_url}/mi-watchlist", marca, "reglas")
        texto.append(f"Mi Watchlist: {reglas}")
        partes_html.append(
            f'<p><a href="{html.escape(reglas, quote=True)}" '
            f'style="{ESTILO_ENLACE}">Gestionar mis reglas</a></p>'
        )
        if any(not b.de_regla for b in bloques):
            ajustes = _marcar(f"{base_url}/ajustes?vista=notificaciones", marca, "ajustes")
            texto.append(f"Elegir qué avisos recibo: {ajustes}")
            partes_html.append(
                f'<p><a href="{html.escape(ajustes, quote=True)}" '
                f'style="{ESTILO_ENLACE}">Elegir qué avisos recibo</a></p>'
            )
    # La baja del pie pausa las reglas: sin ninguna en el correo, apagaría otra
    # cosa y los avisos seguirían llegando.
    if baja_url and any(b.de_regla for b in bloques):
        texto.append(f"Dejar de recibir estos correos: {baja_url}")
        partes_html.append(
            f'<p style="{ESTILO_PIE};margin-top:24px">'
            f'<a href="{html.escape(baja_url, quote=True)}" style="color:{SECUNDARIO}">'
            "Dejar de recibir estos correos</a> (pausa tus reglas; se reactivan desde "
            "Mi Watchlist).</p>"
        )
    partes_html.append(
        f'<p style="{ESTILO_PIE};margin-top:16px">Outvey · '
        "inteligencia de licitaciones públicas de tecnología</p>" + CERRAR_DOCUMENTO
    )
    return "\n".join(texto).rstrip() + "\n", "".join(partes_html)


@dataclass(frozen=True)
class _Tarjeta:
    """Lo que pintan las dos versiones de una tarjeta, calculado una vez."""

    titulo: str
    organo: str
    importe: str
    plazo: str
    extras: str
    enlace: str | None
    aviso: str
    pliego: list[str]
    #: ``(abrir_oportunidad, descartar)`` o ``None`` (ver :func:`enlaces_de_triaje`).
    triaje: tuple[str, str] | None = None
    #: ``False`` en un aviso sin expediente (un documento que caduca): sin la
    #: línea de órgano, importe y plazo, que saldría «no publicado» y vacía.
    de_licitacion: bool = True
    #: Contrato ya adjudicado: del expediente solo va el órgano. El importe de
    #: licitación y la fecha límite son de una convocatoria que ya terminó.
    adjudicado: bool = False

    @property
    def datos(self) -> list[str]:
        """Importe, plazo y extras de una convocatoria; vacío si ya se adjudicó."""
        if self.adjudicado:
            return []
        return [self.importe, f"fecha límite {self.plazo}", *([self.extras] if self.extras else [])]


def _datos_tarjeta(
    lic: Mapping[str, object],
    base_url: str | None,
    *,
    triaje: bool = False,
    marca: str | None = None,
) -> _Tarjeta:
    pliego = lic.get("pliego")
    ficha = enlace_ficha(lic, base_url)
    if ficha and base_url and lic.get("id_externo"):  # sin ellos es el anuncio oficial
        ficha = _marcar(ficha, marca, "ficha")
    decidir = enlaces_de_triaje(lic, base_url) if triaje else None
    if decidir:
        interesa, descartar = decidir
        decidir = _marcar(interesa, marca, "interesa"), _marcar(descartar, marca, "descartar")
    return _Tarjeta(
        triaje=decidir,
        titulo=str(lic.get("titulo") or lic.get("id_externo") or "Sin título"),
        organo=str(lic.get("organo_contratacion") or "Órgano no publicado"),
        importe=importe_base(lic),
        plazo=_plazo(lic.get("fecha_limite")),
        extras=" · ".join(str(x) for x in (lic.get("ccaa"), lic.get("tecnologia")) if x),
        enlace=ficha,
        aviso=" — ".join(str(x) for x in (lic.get("aviso"), lic.get("aviso_detalle")) if x),
        pliego=lineas_de_pliego(cast(PliegoDigest, pliego) if isinstance(pliego, dict) else None),
        de_licitacion=bool(lic.get("id_externo")),
        adjudicado=bool(lic.get("adjudicado")),
    )


def _tarjeta_texto(t: _Tarjeta) -> list[str]:
    lineas = [f"* {t.titulo}"]
    if t.aviso:
        lineas.append(f"  {t.aviso}")
    if t.de_licitacion:
        lineas.append("  " + " | ".join([t.organo, *t.datos]))
    lineas.extend(f"  {linea}" for linea in t.pliego)
    if t.enlace:
        lineas.append(f"  Ficha: {t.enlace}")
    if t.triaje:
        lineas.append(f"  Abrir oportunidad: {t.triaje[0]}")
        lineas.append(f"  Descartar: {t.triaje[1]}")
    return lineas


def _tarjeta_html(t: _Tarjeta) -> str:
    titulo_html = html.escape(t.titulo)
    enlace_html = ""
    if t.enlace:
        href = html.escape(t.enlace, quote=True)
        titulo_html = (
            f'<a href="{href}" style="{ESTILO_ENLACE};text-decoration:none">{titulo_html}</a>'
        )
        enlace_html = (
            f'<div style="margin-top:6px"><a href="{href}" style="{ESTILO_ENLACE}">'
            "Abrir la ficha</a>"
        )
        if t.triaje:
            interesa, descartar = (html.escape(url, quote=True) for url in t.triaje)
            enlace_html += (
                f' · <a href="{interesa}" style="{ESTILO_ENLACE}">Abrir oportunidad</a>'
                f' · <a href="{descartar}" style="color:{SECUNDARIO}">Descartar</a>'
            )
        enlace_html += "</div>"
    pliego_html = ""
    if t.pliego:
        pliego_html = (
            f'<div style="margin-top:6px;color:{SECUNDARIO}">'
            + "<br>".join(html.escape(linea) for linea in t.pliego)
            + "</div>"
        )
    datos_html = ""
    if t.de_licitacion:
        datos_html = f'<div style="color:{SECUNDARIO}">{html.escape(t.organo)}</div>'
        if t.datos:
            importe, *resto = (html.escape(dato) for dato in t.datos)
            datos_html += "<div>" + " · ".join([f"<strong>{importe}</strong>", *resto]) + "</div>"
    return (
        f'<div style="padding:10px 12px;margin:0 0 8px;border:1px solid {PAPEL};'
        'border-radius:8px">'
        f'<div style="font-weight:600">{titulo_html}</div>'
        + (f"<div>{html.escape(t.aviso)}</div>" if t.aviso else "")
        + datos_html
        + pliego_html
        + enlace_html
        + "</div>"
    )


# ── Correo de un solo evento (S4.6) ─────────────────────────────────────────
#
# El digest agrupa coincidencias de reglas; una asignación o un comentario no
# es eso: es un hecho suelto que exige una respuesta de una persona concreta.
# Reutilizar `render_digest` para uno solo daba un correo con cabecera de
# «N licitaciones nuevas» y un bloque de uno, que se lee como spam.


def asunto_evento(titulo_evento: str, licitacion_id: str | None) -> str:
    """Asunto del correo de un evento personal."""
    if licitacion_id:
        return f"Outvey · {titulo_evento} ({licitacion_id})"
    return f"Outvey · {titulo_evento}"


def render_evento(
    *,
    titulo: str,
    cuerpo: str,
    licitacion_id: str | None,
    base_url: str | None = None,
    url_baja: str | None = None,
    ruta: str | None = None,
    marca: str | None = None,
) -> tuple[str, str]:
    """Devuelve ``(texto_plano, html)`` del correo de un evento.

    ``ruta`` es la pantalla de la consola del evento que no trata de un
    expediente (el listado de un segmento); con ``licitacion_id`` manda la ficha.

    ``url_baja`` apaga este tipo de aviso sin iniciar sesión
    (:func:`url_de_baja_de_tipo`); sin ella, el pie solo dice dónde se gestiona.
    ``marca``, como en :func:`render_digest`.

    Sin motor de plantillas, igual que el digest y el correo de acceso
    concedido: el proyecto no tiene Jinja y añadir una dependencia para un
    tercer correo no compensa.
    """
    enlace = None
    if licitacion_id and base_url:
        ficha = enlace_ficha({"id_externo": licitacion_id}, base_url)
        enlace = _marcar(ficha, marca, "ficha") if ficha else None
    elif ruta and base_url:
        enlace = _marcar(f"{base_url}{ruta}", marca, "segmento")

    texto = [titulo, "", cuerpo]
    if enlace:
        texto.extend(["", enlace])
    donde = "Ajustes, pestaña Notificaciones"
    ajustes = (
        _marcar(f"{base_url}/ajustes?vista=notificaciones", marca, "ajustes") if base_url else None
    )
    texto.extend(["", f"Elige qué avisos recibes en {donde}{f': {ajustes}' if ajustes else ''}."])
    if url_baja:
        texto.append(f"Dejar de recibir este aviso por correo: {url_baja}")

    def _enlace_pie(url: str, rotulo: str) -> str:
        return (
            f'<a href="{html.escape(url, quote=True)}" style="color:{SECUNDARIO}">'
            f"{html.escape(rotulo)}</a>"
        )

    pie = f"Elige qué avisos recibes en {_enlace_pie(ajustes, donde) if ajustes else donde}."
    if url_baja:
        pie += f" {_enlace_pie(url_baja, 'Dejar de recibir este aviso por correo')}."

    titulo_html = html.escape(titulo)
    if enlace:
        titulo_html = (
            f'<a href="{html.escape(enlace, quote=True)}" '
            f'style="{ESTILO_ENLACE};text-decoration:none">{titulo_html}</a>'
        )
    partes = [
        abrir_documento(),
        f'<p style="font-size:15px;font-weight:600">{titulo_html}</p>',
        f'<p style="color:{SECUNDARIO}">{html.escape(cuerpo).replace(chr(10), "<br>")}</p>',
        f'<p style="{ESTILO_PIE};margin-top:24px">Outvey · {pie}</p>' + CERRAR_DOCUMENTO,
    ]
    return "\n".join(texto).rstrip() + "\n", "".join(partes)


# ── Baja de los correos ─────────────────────────────────────────────────────
# El enlace del pie pausa todas las reglas de quien lo pulsa sin pedirle sesión:
# quien quiere dejar de recibir correo no quiere antes hacer login. Lo que
# autoriza la acción es una firma HMAC del ``user_key`` (``shared/signing``,
# con rotación por ``kid``), y el ``user_key`` es un hash opaco, no un dato
# personal. La firma sólo sirve para esto —el endpoint no hace otra cosa— así
# que un enlace filtrado, como mucho, pausa unas reglas que se reactivan desde
# Mi Watchlist.

_PREFIJO_BAJA = b"baja-alertas:"


def token_de_baja(user_key: str) -> str | None:
    """Firma del ``user_key`` para el enlace de baja, o ``None`` si no hay claves."""
    if not user_key:
        return None
    try:
        from shared.signing import sign

        return sign(_PREFIJO_BAJA + user_key.encode("utf-8"))
    except Exception:
        # Sin firma el correo sale sin pie de baja, que es un correo peor pero
        # entregable. Se registra porque «no hay enlace de baja» y «las claves
        # de firma están mal configuradas» son indistinguibles en el buzón.
        log.warning("email_digest_token_baja_failed", exc_info=True)
        return None


def verificar_token_de_baja(user_key: str, token: str) -> bool:
    if not user_key or not token:
        return False
    try:
        from shared.signing import verify

        return verify(_PREFIJO_BAJA + user_key.encode("utf-8"), token)
    except Exception:
        # Fail-closed: sin verificación no se pausa nada. Se registra porque un
        # fallo del verificador se ve igual que una firma falsificada, y son
        # dos incidentes muy distintos.
        log.warning("email_digest_verificacion_baja_failed", exc_info=True)
        return False


def url_de_baja_alertas(user_key: str, base_url: str | None) -> str | None:
    """URL absoluta del enlace de baja, o ``None`` si no se puede construir."""
    token = token_de_baja(user_key)
    if token is None or not base_url:
        return None
    from urllib.parse import urlencode

    return f"{base_url}/api/v1/watchlist/rules/baja?{urlencode({'k': user_key, 't': token})}"


# ── Baja de un tipo concreto de notificación (T6) ───────────────────────────
#
# La baja de arriba pausa **todas las reglas de watchlist**: es la del digest,
# y para el digest es correcta. Para cualquier otro correo no lo es, y el
# informe semanal se entregó apuntando ahí. Una persona que pulsaba «dejar de
# recibir este informe» —o cuyo Gmail lo hacía por ella, que RFC 8058 es un
# POST automático— perdía todas sus alertas de licitaciones y **seguía**
# recibiendo el informe, porque su opt-out vive en `notification_preferences`.
#
# Esto es la baja que sí corresponde: apaga el canal `email` de un tipo
# concreto y no toca nada más.

#: Prefijo propio: un token de esta baja no puede valer para la de watchlist
#: ni al revés, aunque las dos firmen con la misma clave.
_PREFIJO_BAJA_TIPO = b"baja-notificacion:"


def _mensaje_baja_tipo(user_id: int, tipo: str) -> bytes:
    return _PREFIJO_BAJA_TIPO + f"{int(user_id)}:{tipo}".encode()


def token_de_baja_de_tipo(user_id: int, tipo: str) -> str | None:
    """Firma ``(user_id, tipo)``, o ``None`` si no hay claves.

    Firma el ``user_id`` y no la identidad heredada: es lo que recibe
    ``notification_preferences.apagar_canal`` y lo que D18/T4 deja en pie.
    """
    try:
        from shared.signing import sign

        return sign(_mensaje_baja_tipo(user_id, tipo))
    except Exception:
        log.warning("baja_tipo_token_failed", tipo=tipo, exc_info=True)
        return None


def verificar_token_de_baja_de_tipo(user_id: int, tipo: str, token: str) -> bool:
    try:
        from shared.signing import verify

        return verify(_mensaje_baja_tipo(user_id, tipo), token)
    except Exception:
        log.warning("baja_tipo_verificacion_failed", tipo=tipo, exc_info=True)
        return False


def url_de_baja_de_tipo(user_id: int | None, tipo: str, base_url: str | None) -> str | None:
    """Enlace absoluto que apaga el correo de ``tipo`` para esa persona.

    ``None`` cuando no hay a quién apagárselo: un destinatario que no es cuenta
    de la aplicación —una lista de distribución, el buzón de dirección— no
    tiene preferencias, y ofrecerle un enlace de baja que no hace nada es peor
    que no ofrecerle ninguno.
    """
    if user_id is None or not base_url:
        return None
    token = token_de_baja_de_tipo(user_id, tipo)
    if token is None:
        return None
    from urllib.parse import urlencode

    consulta = urlencode({"u": int(user_id), "tipo": tipo, "t": token})
    return f"{base_url}/api/v1/notifications/baja?{consulta}"
