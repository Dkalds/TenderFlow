"""Los avisos de operación en claro: qué falla, qué hacer y qué se avisó por correo.

``scheduler/healthcheck.py`` guarda claves (``fuente_atrasada:ted``); aquí se traducen
para quien no lee código. Un código nuevo sin entrada en :data:`DICCIONARIO` rompe
``tests/test_avisos_operador.py``, y en producción sale tal cual.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from db import registros_mantenimiento as registros
from db.healthcheck import detalles_de_ops_events
from observability.alerts import AVISO_OPERADOR
from shared.dates import instante_utc
from shared.fuentes import REGISTERED_SOURCES_BY_ID
from shared.numeric import formatear_numero

Gravedad = Literal["critica", "importante", "leve"]
Estado = Literal["healthy", "degraded", "critical"]
Correo = Literal["enviado", "fallido", "callado"]

#: ``healthcheck.yml`` corre cada seis horas y a las ocho se relanza solo; dos más dejan
#: sitio a que ese relanzamiento termine.
VIEJO_TRAS: Final = timedelta(hours=10)

VENTANA_ENVIADOS_DIAS: Final = 7

_ORDEN_GRAVEDAD: Final[dict[Gravedad, int]] = {"critica": 0, "importante": 1, "leve": 2}

_EJECUCIONES: Final = "/ops?vista=ejecuciones"
_DATOS: Final = "/ops?vista=calidad"
_ACCESOS: Final = "/ops?vista=administracion"


@dataclass(frozen=True)
class Entrada:
    """``titulo`` admite ``{cifra}`` y ``{objeto}`` (lo que sigue al código en la clave)."""

    titulo: str
    que_hacer: str
    gravedad: Gravedad = "importante"
    enlace: str | None = None


def _sin_medir(que: str) -> Entrada:
    return Entrada(
        f"No se pudo comprobar {que}",
        "Suele ser pasajero. Si sigue en el próximo chequeo, mira por qué en la última ejecución de "
        "«Revisar el sistema».",
        "leve",
        _EJECUCIONES,
    )


DICCIONARIO: Final[dict[str, Entrada]] = {
    # ── Estructura de la base ────────────────────────────────────────────────
    "schema_behind": Entrada(
        "La base de datos no tiene los últimos cambios de estructura",
        "En GitHub Actions, mira por qué no los aplicó el último run de «Entrega continua» y "
        "lanza «Apply DB migrations (alembic)» con mode=apply. Hasta entonces no se despliega nada.",
        "critica",
    ),
    "schema_ahead": Entrada(
        "La base de datos va por delante del código: la carga está parada",
        "Mira qué se desplegó por última vez y si alguien volvió a una versión anterior. Volver a "
        "migrar no lo arregla.",
        "critica",
    ),
    "schema_sin_verificar": _sin_medir("si la base tiene los últimos cambios de estructura"),
    # ── Carga de licitaciones ────────────────────────────────────────────────
    "sin_runs_registrados": Entrada(
        "No consta ninguna carga de licitaciones",
        "Lanza «Traer licitaciones» en Ejecuciones.",
        "critica",
        _EJECUCIONES,
    ),
    "last_run_failed": Entrada(
        "La última carga de licitaciones falló",
        "Mira el error en la última ejecución de «Traer licitaciones» y vuelve a lanzarla. Si falla "
        "tres veces igual, hay que corregirlo.",
        "critica",
        _EJECUCIONES,
    ),
    "last_run_stale": Entrada(
        "No se carga ninguna licitación desde hace {cifra}",
        "Lanza «Traer licitaciones» en Ejecuciones y comprueba que no esté desactivada.",
        "critica",
        _EJECUCIONES,
    ),
    "dlq_above_threshold": Entrada(
        "Expedientes que no se pudieron leer y esperan otro intento: {cifra}",
        "Mira en Ejecuciones qué error se repite. Si es que la fuente no respondía, se arregla solo "
        "al reintentar.",
        enlace=_EJECUCIONES,
    ),
    "lote_interrumpido": Entrada(
        "Una carga de meses anteriores se quedó a medias ({objeto})",
        "Vuelve a lanzar ese mes con «Scrape PLACSP bulk», en GitHub Actions.",
        "leve",
    ),
    # ── Fuentes ──────────────────────────────────────────────────────────────
    "fuente_atrasada": Entrada(
        "Lleva demasiado sin cargarse: {objeto}",
        "Mira en Datos desde cuándo. Si las demás van bien, el error está en su paso de la última "
        "ejecución de «Traer licitaciones», en Ejecuciones.",
        enlace=_DATOS,
    ),
    "fuente_sin_registro": Entrada(
        "No se ha cargado nunca: {objeto}",
        "Busca su paso en la última ejecución de «Traer licitaciones».",
        enlace=_EJECUCIONES,
    ),
    "fuente_sin_datos_nuevos": Entrada(
        "Se lee sin errores pero no trae nada nuevo: {objeto}",
        "Abre la web de esa fuente. Si allí hay anuncios recientes, ha cambiado de formato y hay que "
        "arreglar su lectura.",
        enlace=_DATOS,
    ),
    "fuentes_frescura_no_medida": _sin_medir("si las fuentes están al día"),
    # ── Lo que enseña la web ─────────────────────────────────────────────────
    "canonicas_stale": Entrada(
        "Las licitaciones que enseña la web llevan {cifra} sin actualizarse",
        "Mira en Ejecuciones si falla el paso «aggregates_precompute».",
        enlace=_EJECUCIONES,
    ),
    "canonicas_sin_registro_de_refresco": Entrada(
        "No consta cuándo se actualizaron las licitaciones que enseña la web",
        "Mira en Ejecuciones si falla el paso «aggregates_precompute».",
        enlace=_EJECUCIONES,
    ),
    "canonicas_vacias": Entrada(
        "La web pública se ha quedado sin licitaciones que enseñar",
        "Mira en Ejecuciones el paso «aggregates_precompute» y vuelve a lanzar «Traer licitaciones».",
        "critica",
        _EJECUCIONES,
    ),
    "canonicas_encogieron": Entrada(
        "La web enseña muchas menos licitaciones que antes: {cifra}",
        "Si no has borrado datos a propósito, mira qué fuente falta o si se han marcado duplicados "
        "de más.",
        enlace=_DATOS,
    ),
    "canonicas_no_medida": _sin_medir("si la web enseña las licitaciones al día"),
    # ── Errores ──────────────────────────────────────────────────────────────
    "client_errors_activos": Entrada(
        "Errores que se repiten en el navegador de los usuarios: {cifra}",
        "Mira cuáles son en la tarjeta de errores de esta página.",
    ),
    "client_errors_no_medido": _sin_medir("si hay errores en el navegador"),
    "errores_api_activos": Entrada(
        "Errores que se repiten en la API: {cifra}",
        "Mira cuáles son en la tarjeta de errores de esta página.",
    ),
    "errores_api_no_medido": _sin_medir("si hay errores en la API"),
    "errores_capturados": Entrada(
        "Un mismo fallo interno se repite: {cifra} veces en seis horas ({objeto})",
        "Busca ese nombre en la última ejecución de «Traer licitaciones» o en los logs de la API, en "
        "Render.",
        enlace=_EJECUCIONES,
    ),
    # ── Trabajos y tareas ────────────────────────────────────────────────────
    "jobs_atascados": Entrada(
        "Trabajos en cola que nadie está haciendo: {cifra}",
        "Los hace la API: reiníciala en Render.",
        enlace=_EJECUCIONES,
    ),
    "jobs_atascados_no_medido": _sin_medir("si los trabajos en cola avanzan"),
    "pliegos_sin_trocear": Entrada(
        "Pliegos de licitaciones abiertas que el buscador no ve: {cifra}",
        "Vuelve a lanzar «Leer pliegos» en Ejecuciones.",
        enlace=_EJECUCIONES,
    ),
    "pliegos_sin_trocear_no_medido": _sin_medir("si el buscador ve todos los pliegos"),
    "vigia_turnos_sin_ronda_buena": Entrada(
        "El vigilante que relanza las tareas perdidas no consigue entrar en GitHub",
        "Comprueba que su GitHub App sigue instalada en el repositorio y con permiso de Actions.",
    ),
    "vigia_turnos_parado": Entrada(
        "El vigilante que relanza las tareas perdidas lleva {cifra} sin funcionar",
        "Comprueba que la API está en marcha y que su GitHub App sigue instalada en el repositorio.",
    ),
    "ops_events_sin_eventos_24h": Entrada(
        "Las tareas llevan un día sin dejar rastro",
        "Mira en Ejecuciones si «Traer licitaciones» está corriendo. Si corre, no consigue guardar "
        "sus eventos en la base.",
        enlace=_EJECUCIONES,
    ),
    "ops_events_no_medido": _sin_medir("si se repite algún fallo en las tareas o en la base"),
    # ── Correos y alertas ────────────────────────────────────────────────────
    "reglas_sin_evaluar": Entrada(
        "Alertas de clientes que no se han revisado a su hora: {cifra}",
        "Mira en Ejecuciones si falla el paso «watchlist_notify».",
        enlace=_EJECUCIONES,
    ),
    "resumenes_sin_enviar": Entrada(
        "Correos de alertas que no han salido a su hora: {cifra}",
        "Mira en Ejecuciones si fallan los pasos «event_dispatch» o «digests».",
        enlace=_EJECUCIONES,
    ),
    "avisos_atrasados_no_medido": _sin_medir("si las alertas de los clientes salen a su hora"),
    "correo_rebotes_altos": Entrada(
        "Demasiados correos nuestros rebotan o acaban en una queja",
        "Mira en el proveedor de correo a qué direcciones: con esta tasa puede suspender la cuenta.",
    ),
    "correo_rebotes_no_medido": _sin_medir("cuántos correos rebotan"),
    # ── Registro de administración y secretos ────────────────────────────────
    "auditoria_rota": Entrada(
        "El registro de actividad de administración no cuadra",
        "Trátalo como un incidente de seguridad: no borres ninguna fila y sigue el apartado 8 de "
        "docs/runbooks/incident-playbooks.md.",
        "critica",
        _ACCESOS,
    ),
    "auditoria_mcp_rota": Entrada(
        "El registro de consultas del asistente de administración (MCP) no cuadra",
        "Trátalo como un incidente de seguridad: no borres ninguna fila y sigue el apartado 8 de "
        "docs/runbooks/incident-playbooks.md.",
        "critica",
    ),
    "auditoria_sin_verificar": Entrada(
        "Hace más de tres días que no se comprueba el registro de administración",
        "Compruébalo tú en «Actividad de administración» y mira en Ejecuciones si falla el paso "
        "«custodia».",
        enlace=_ACCESOS,
    ),
    "auditoria_purga_fallida": Entrada(
        "No se pudo borrar lo caducado del registro de administración",
        "Mira en Ejecuciones el paso «custodia». Corre a diario: mañana lo vuelve a intentar.",
        "leve",
        _EJECUCIONES,
    ),
    "auditoria_mcp_purga_fallida": Entrada(
        "No se pudo borrar lo caducado del registro del asistente de administración (MCP)",
        "Mira en Ejecuciones el paso «custodia». Corre a diario: mañana lo vuelve a intentar.",
        "leve",
        _EJECUCIONES,
    ),
    "auditoria_no_medida": _sin_medir("el registro de administración"),
    "secretos_edad_api_sin_medir": Entrada(
        "No se sabe cuántos días tienen las claves de la API",
        "Mira en Ejecuciones el paso «custodia». Si se arregla, el aviso se va mañana.",
        "leve",
        _EJECUCIONES,
    ),
    "secretos_edad_actions_sin_medir": Entrada(
        "Hace más de tres días que no se mira si hay claves por cambiar",
        "Mira en Ejecuciones si «Vigilar las claves» falla o está desactivada. Desde aquí no se "
        "lanza: en GitHub Actions se llama «Custodia de secretos».",
        enlace=_EJECUCIONES,
    ),
    "secretos_edad_actions_no_medido": _sin_medir("si se vigilan las claves por cambiar"),
    # ── Calidad del dato ─────────────────────────────────────────────────────
    "ted_esperando_placsp": Entrada(
        "Anuncios europeos que esperan su expediente de PLACSP: {cifra}",
        "Nada de momento: los reprocesos de la noche lo buscan. Si sigue dentro de una semana, el "
        "expediente no está en PLACSP.",
        "leve",
    ),
    "ted_placsp_sin_emparejar": Entrada(
        "Anuncios europeos sin unir a su expediente de PLACSP, que sí tenemos: {cifra}",
        "Mira en Datos si alguno se marcó como duplicado por error.",
        "leve",
        _DATOS,
    ),
    "ted_esperando_placsp_no_medido": _sin_medir("si los anuncios europeos tienen su expediente"),
    "licitaciones_sin_sombra_fecha": Entrada(
        "Licitaciones guardadas sin su fecha en el formato que usan los filtros: {cifra}",
        "Nada de momento: los reprocesos de la noche la rellenan una vez por semana. Si vuelve a "
        "salir, algún proceso escribe por su cuenta.",
        "leve",
    ),
    "sombra_fecha_no_medida": _sin_medir("si las licitaciones guardan bien su fecha"),
    "empresa_resolution_below_threshold": Entrada(
        "Solo el {cifra} de las adjudicaciones tiene su empresa identificada",
        "Mira en Ejecuciones si falla el paso «empresas_dudosas_resolve». Lo normal es pasar del 99 %.",
        enlace=_EJECUCIONES,
    ),
    "empresa_resolution_no_medida": _sin_medir("cuántas adjudicaciones tienen su empresa"),
    # ── Base de datos y copias ───────────────────────────────────────────────
    "write_slow_high": Entrada(
        "La base de datos tarda en guardar: {cifra} veces en seis horas",
        "Si coincide con una carga grande, espera a que acabe. Si no, mira en Supabase qué consulta "
        "la ocupa.",
    ),
    "writers_high": Entrada(
        "Demasiados procesos guardando a la vez: {cifra} veces en seis horas",
        "Mira en Ejecuciones qué tareas coinciden y espera a que acaben.",
        "leve",
        _EJECUCIONES,
    ),
    "mantenimiento_no_medido": _sin_medir(
        "si se ensayan las copias de seguridad ni si el vigilante de tareas funciona"
    ),
    "simulacro_restauracion_nunca": Entrada(
        "Nunca se ha ensayado recuperar la copia de seguridad",
        "Lanza «Mantenimiento mensual» en Ejecuciones.",
        enlace=_EJECUCIONES,
    ),
    "simulacro_restauracion_viejo": Entrada(
        "Hace {cifra} días que no se ensaya recuperar la copia de seguridad",
        "Lanza «Mantenimiento mensual» en Ejecuciones.",
        enlace=_EJECUCIONES,
    ),
    "simulacro_restauracion_fallido": Entrada(
        "Falló el último ensayo de recuperar la copia de seguridad",
        "Mira el error en la última ejecución de «Mantenimiento mensual» y vuelve a lanzarla cuando "
        "esté arreglado.",
        enlace=_EJECUCIONES,
    ),
}


@dataclass(frozen=True)
class AvisoVivo:
    codigo: str
    titulo: str
    #: ``None`` si el código no está en el diccionario.
    que_hacer: str | None
    gravedad: Gravedad
    enlace: str | None
    desde: datetime


@dataclass(frozen=True)
class Chequeo:
    comprobado_at: datetime
    estado: Estado
    viejo: bool
    #: No todo se pudo medir: que un aviso falte no quiere decir que se arreglara.
    parcial: bool
    avisos: list[AvisoVivo]


@dataclass(frozen=True)
class AvisoEnviado:
    titulo: str
    nivel: str
    primera: datetime
    ultima: datetime
    veces: int
    #: Qué pasó con el último correo; ``callado`` si en la ventana solo hubo repeticiones
    #: de uno anterior.
    correo: Correo


def _numero(texto: str) -> str:
    try:
        return formatear_numero(float(texto), decimales=len(texto.partition(".")[2]))
    except ValueError:
        return texto


def _cifra_legible(cifra: str | None) -> str:
    """``12.5h`` → «12,5 horas»; ``900->700`` → «de 900 a 700»; ``30.1%`` → «30,1 %»."""
    if cifra is None:
        return "sin dato"
    antes, flecha, despues = cifra.partition("->")
    if flecha:
        return f"de {_numero(antes)} a {_numero(despues)}"
    if cifra.endswith("h"):
        return f"{_numero(cifra[:-1])} horas"
    if cifra.endswith("%"):
        return f"{_numero(cifra[:-1])} %"
    return _numero(cifra)


def traducir(clave: str, cifra: str | None, desde: datetime, *, critico: bool) -> AvisoVivo:
    """El aviso en claro. Un código desconocido sale tal cual, sin inventar qué hacer."""
    codigo, _, objeto = clave.partition(":")
    entrada = DICCIONARIO.get(codigo)
    if entrada is None:
        return AvisoVivo(
            codigo=codigo,
            titulo=clave if cifra is None else f"{clave}:{cifra}",
            que_hacer=None,
            gravedad="critica" if critico else "importante",
            enlace=None,
            desde=desde,
        )
    fuente = REGISTERED_SOURCES_BY_ID.get(objeto)
    # PLACSP es el corpus, no una fuente más: el correo de la ingesta usa el mismo criterio.
    grave = critico or objeto == "placsp"
    return AvisoVivo(
        codigo=codigo,
        titulo=entrada.titulo.format(
            cifra=_cifra_legible(cifra), objeto=fuente.nombre if fuente else objeto
        ),
        que_hacer=entrada.que_hacer,
        gravedad="critica" if grave else entrada.gravedad,
        enlace=entrada.enlace,
        desde=desde,
    )


def ultimo_chequeo(ahora: datetime) -> Chequeo | None:
    """Lo que encontró el último healthcheck; ``None`` si aún no ha guardado ninguno."""
    registro = registros.leer(registros.CHEQUEO, registros.ULTIMA)
    if registro is None:
        return None
    avisos = [
        traducir(
            a["clave"],
            a["cifra"],
            instante_utc(a["desde"]) or registro.registrado_at,
            critico=a["critico"],
        )
        for a in registro.datos["avisos"]
    ]
    return Chequeo(
        comprobado_at=registro.registrado_at,
        estado=registro.datos["estado"],
        viejo=ahora - registro.registrado_at > VIEJO_TRAS,
        parcial=registro.datos["parcial"],
        avisos=sorted(avisos, key=lambda a: (_ORDEN_GRAVEDAD[a.gravedad], a.desde)),
    )


def agrupar_enviados(eventos: Iterable[tuple[str, str]]) -> list[AvisoEnviado]:
    """Un grupo por título, sin sus cifras; el más reciente primero.

    ``eventos`` son pares ``(ts, detail)`` de :data:`AVISO_OPERADOR` en orden de fecha.
    """
    grupos: dict[str, AvisoEnviado] = {}
    for ts, detail in eventos:
        cuando = instante_utc(ts)
        if cuando is None:
            continue
        aviso = json.loads(detail)
        clave = re.sub(r"\d+", "#", aviso["titulo"])
        previo = grupos.get(clave)
        correo: Correo = previo.correo if previo else "callado"
        if aviso["resultado"] in ("enviada", "fallida"):
            correo = "enviado" if aviso["resultado"] == "enviada" else "fallido"
        grupos[clave] = AvisoEnviado(
            titulo=aviso["titulo"],
            nivel=aviso["nivel"],
            primera=previo.primera if previo else cuando,
            ultima=cuando,
            veces=previo.veces + 1 if previo else 1,
            correo=correo,
        )
    return sorted(grupos.values(), key=lambda g: g.ultima, reverse=True)


def avisos_enviados(ahora: datetime) -> list[AvisoEnviado]:
    """Lo que se avisó por correo en los últimos :data:`VENTANA_ENVIADOS_DIAS` días."""
    desde = ahora - timedelta(days=VENTANA_ENVIADOS_DIAS)
    return agrupar_enviados(detalles_de_ops_events(AVISO_OPERADOR, desde.isoformat()))
