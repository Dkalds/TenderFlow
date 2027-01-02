"""Productores del outbox que no nacen de una mutación: F1.5 y F5.1.

Un documento nuevo en un expediente seguido lo trae la ingesta de pliegos, y un
contrato entra solo en su ventana de vencimiento. Ninguno es algo que un usuario
*haga*, así que no tienen un camino de escritura donde colgar el evento en la
misma transacción. Se derivan aquí, al principio de cada pasada del despachador
(``scheduler/jobs/event_dispatch.run``), igual que ``pursuit.task_due``.

Hasta aquí estos hechos sólo alimentaban el diff «desde tu última visita»
(``services/novedades.py``): quien no abría el Resumen no se enteraba de que
habían publicado el pliego técnico de lo que seguía.

Tres reglas comunes:

- **Cursor, no ventana.** Cada productor guarda en ``ingestion_cursors`` hasta
  dónde leyó (id de ``documentos``, ``primera_extraccion`` de
  ``licitaciones``). Una pasada caída no pierde nada y una pasada repetida no
  duplica. Hay dos excepciones, que no repiten porque miran lo que ya avisaron:
  :func:`emitir_relanzadas` y :func:`emitir_basados_nuevos`, que relee los últimos
  :data:`VENTANA_BASADOS` porque el enlace puede llegar después que la fila y solo
  pierde lo que pase de esos días.
- **La primera pasada no mira atrás.** Sin cursor, se fija en el máximo actual
  y no se emite nada: encender esto no puede convertir el histórico entero en
  avisos (la misma decisión que la antigüedad máxima del despachador). La
  excepción es ``services/avisos_renovacion_segmento.py``, que agrupa: un aviso
  por regla, también el primero.
- **Los destinatarios viajan con ``user_id``** (ADR-030). La traducción a la
  clave de la bandeja la hace el despachador en su único punto de traducción.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from db.database import get_cursor, set_cursor
from db.events import (
    Seguidor,
    append_domain_event,
    eventos_de_agregados,
    relanzamientos_avisados,
    seguidores_de_licitaciones,
)
from db.repositories.cuentas import CuentasRepository
from db.repositories.novedades import AvisosSeguidosRepository
from db.repositories.relanzamientos import relanzadas_abiertas
from observability.logging import get_logger
from services.avisos import (
    aviso_basado_nuevo,
    aviso_documento_nuevo,
    destino_por_organizacion,
    texto_plazo,
)
from services.avisos_perfil import emitir_nuevas_para_ti
from services.avisos_renovacion_segmento import emitir_vencimientos_de_segmentos
from shared.dates import hoy_peninsular, plazo_presentacion

if TYPE_CHECKING:
    from shared.dto import MotivoFallida

log = get_logger(__name__)

CURSOR_DOCUMENTOS = "outbox_documentos_nuevos"
CURSOR_CUENTAS = "outbox_cuentas_publicaciones"

#: Borde de la ventana de vencimiento de F1.5: «vence en seis meses».
DIAS_VENCIMIENTO = 183
#: Anchura de la franja que se examina bajo el borde. Siete días: un cierre
#: caído un fin de semana largo no se salta ningún contrato, y la idempotencia
#: por ``(cuenta, expediente, fecha_fin)`` impide repetir los que ya avisaron.
FRANJA_VENCIMIENTO_DIAS = 7
#: Lo más reciente que lee el aviso de publicación: ``primera_extraccion`` se
#: fija dentro de la transacción del upsert, antes de su COMMIT, así que una
#: fila puede hacerse visible después de una pasada con un valor anterior a
#: ella; si el cursor ya la hubiera rebasado, su aviso no saldría nunca. Cubre
#: con holgura una transacción de ``db/upsert.py::_upsert_chunk`` (cada
#: sentencia acotada por ``statement_timeout``); el aviso sale ese rato tarde.
MARGEN_COMMIT_CUENTAS = timedelta(minutes=10)
#: Hasta cuándo es nuevo un contrato basado. Cubre una semana de fichas de la PSCP sin leer;
#: más larga, quien empieza a seguir un marco recibiría de golpe los de antes.
VENTANA_BASADOS = timedelta(days=7)

#: Techo de filas por productor y pasada. Si se llena, el cursor avanza sólo
#: hasta la última fila leída y el resto sale en la pasada siguiente.
LOTE_DOCUMENTOS = 500
#: Los dos de cuentas son el tamaño de página, no un techo: la pasada las lee
#: todas. El cursor de publicaciones es una fecha con empates y los vencimientos
#: no tienen cursor, así que ninguno puede guardar dónde se cortó.
LOTE_PUBLICACIONES = 500
LOTE_VENCIMIENTOS = 500

_avisos = AvisosSeguidosRepository()
_cuentas = CuentasRepository()


@dataclass
class ResumenAvisos:
    """Cuántos eventos escribió cada productor en la pasada."""

    documentos: int = 0
    basados: int = 0
    publicaciones: int = 0
    vencimientos: int = 0
    segmentos: int = 0
    perfiles: int = 0
    relanzadas: int = 0

    @property
    def total(self) -> int:
        return sum(asdict(self).values())


def _cursor_entero(fuente: str) -> int | None:
    cursor = get_cursor(fuente)
    if cursor is None or cursor.get("last_entry_id") in (None, ""):
        return None
    try:
        return int(str(cursor["last_entry_id"]))
    except ValueError:
        log.warning("avisos_outbox_cursor_ilegible", fuente=fuente)
        return None


# ── F5.1: documentos nuevos ──────────────────────────────────────────────────


def emitir_documentos_nuevos() -> int:
    """Un ``licitacion.documento_nuevo`` por adjunto nuevo de un expediente seguido.

    La identidad del adjunto es su ``source_hash`` (v88), que la consulta ya
    aplica: el mismo pliego con el token de la URL rotado no vuelve a avisar.

    Un evento por **organización** que sigue el expediente, con sus
    seguidores: así el webhook de cada organización lo recibe una vez y sólo
    ve a los suyos.
    """
    hasta = _avisos.max_documento_id()
    desde = _cursor_entero(CURSOR_DOCUMENTOS)
    if desde is None:
        set_cursor(CURSOR_DOCUMENTOS, last_entry_id=str(hasta))
        log.info("avisos_outbox_cursor_inicializado", fuente=CURSOR_DOCUMENTOS, hasta=hasta)
        return 0
    if hasta <= desde:
        return 0

    filas = _avisos.documentos_nuevos_seguidos(
        desde_id=desde, hasta_id=hasta, limit=LOTE_DOCUMENTOS
    )
    por_expediente = seguidores_de_licitaciones({str(f["licitacion_id"]) for f in filas})
    emitidos = 0
    for fila in filas:
        id_externo = str(fila["licitacion_id"])
        aviso = aviso_documento_nuevo(fila.get("tipo"))
        destinos = destino_por_organizacion(por_expediente.get(id_externo, []))
        for organization_id, destino in destinos.items():
            append_domain_event(
                "licitacion.documento_nuevo",
                id_externo,
                "licitacion",
                {
                    "id_externo": id_externo,
                    "licitacion_id": id_externo,
                    "titulo": fila.get("titulo"),
                    "documento_id": int(fila["documento_id"]),
                    "tipo": fila.get("tipo"),
                    "filename": fila.get("filename"),
                    "subtipo": aviso.subtipo,
                    "aviso_titulo": aviso.titulo,
                    "aviso_detalle": aviso.detalle,
                    **destino,
                },
                organization_id=organization_id,
            )
            emitidos += 1
    # Si el lote se llenó, el cursor avanza sólo hasta la última fila leída y
    # el resto sale en la pasada siguiente; si no, hasta el tope fijado arriba.
    nuevo = int(filas[-1]["documento_id"]) if len(filas) >= LOTE_DOCUMENTOS else hasta
    set_cursor(CURSOR_DOCUMENTOS, last_entry_id=str(nuevo))
    return emitidos


# ── Contratos basados de un marco seguido ────────────────────────────────────


def emitir_basados_nuevos() -> int:
    """Un ``licitacion.cambiada`` en el marco seguido por cada contrato basado que se le enlaza.

    Solo avisan los que su fuente enlaza (TED y PSCP): de los de PLACSP no se sabe de qué
    marco son. Una ventana y no un cursor, porque en la PSCP el enlace llega con la ficha,
    horas después que la fila.
    """
    filas = _avisos.basados_nuevos(desde_iso=(datetime.now(UTC) - VENTANA_BASADOS).isoformat())
    marcos = {marco_id for fila in filas for marco_id in fila["marco_ids"]}
    avisados = {
        (e["payload"].get("basado_id"), e["payload"].get("organization_id"))
        for eventos in eventos_de_agregados("licitacion.cambiada", "licitacion", marcos).values()
        for e in eventos
    }
    seguidores = seguidores_de_licitaciones(marcos)
    # Sus dos fuentes pueden citar marcos distintos: sale en dos filas, con un aviso para todos.
    del_basado: dict[frozenset[str], list[Seguidor]] = {}
    for fila in filas:
        del_basado.setdefault(frozenset(fila["basado_ids"]), []).extend(
            s for i in fila["marco_ids"] for s in seguidores.get(i, [])
        )
    emitidos = 0
    for fila in filas:
        marco_id, basado_id = fila["marco_id"], fila["basado_id"]
        aviso = aviso_basado_nuevo(fila["basado_titulo"])
        siguen_este = [s for i in fila["marco_ids"] for s in seguidores.get(i, [])]
        destinos = destino_por_organizacion(del_basado[frozenset(fila["basado_ids"])])
        for organization_id, destino in destinos.items():
            # El que sale al equipo nombra un marco que alguien sigue a la vista, no uno privado.
            if not any(
                s["organization_id"] == organization_id
                and (not s["privado"] or destino.get("personal"))
                for s in siguen_este
            ):
                continue
            if any((i, organization_id) in avisados for i in fila["basado_ids"]):
                continue
            append_domain_event(
                "licitacion.cambiada",
                marco_id,
                "licitacion",
                {
                    "id_externo": marco_id,
                    "licitacion_id": marco_id,
                    "titulo": fila["marco_titulo"],
                    "changed_fields": ["contrato_basado"],
                    "history_id": None,
                    "basado_id": basado_id,
                    "subtipo": aviso.subtipo,
                    "aviso_titulo": aviso.titulo,
                    "aviso_detalle": aviso.detalle,
                    **destino,
                },
                organization_id=organization_id,
            )
            avisados.update((i, organization_id) for i in fila["basado_ids"])
            emitidos += 1
    return emitidos


# ── Lo que no se adjudicó y vuelve a salir ───────────────────────────────────


_COMO_ACABO: dict[MotivoFallida, str] = {
    "desierto": "El anterior quedó desierto.",
    "desistimiento": "En el anterior, el órgano desistió.",
    "renuncia": "En el anterior, el órgano renunció a contratar.",
    "sin_adjudicar": "El anterior se cerró sin adjudicar.",
    "anulada": "El anterior se anuló.",
}


def emitir_relanzadas() -> int:
    """Un ``licitacion.relanzada`` a quien seguía la convocatoria que no se adjudicó.

    Sin cursor: solo mira las que aún admiten ofertas, que son decenas, y quien ya tuvo
    el aviso de una no lo vuelve a tener. Por eso la primera pasada tampoco trae
    histórico.

    Uno por concurso y organización: la nueva puede llegar por dos fuentes que nadie ha
    emparejado, y la anterior pasar a ser la copia de otra fuente.

    shortcut: quien la da por cerrada después de que otro de su organización tuviera el
    aviso no lo recibe; deduplicar por persona si lo echan en falta.
    shortcut: quien seguía la copia de la anterior en otra fuente (TED) tampoco; sumar sus
    duplicadas a los seguidores cuando se mida cuántas hay.
    """
    filas = relanzadas_abiertas()
    seguidores = seguidores_de_licitaciones({f["anterior_id"] for f in filas}, con_fallidas=True)
    filas = [f for f in filas if f["anterior_id"] in seguidores]
    previos = relanzamientos_avisados(
        {f["licitacion_id"] for f in filas} | {f["anterior_id"] for f in filas}
    )
    nuevas = {(nueva, organizacion) for nueva, _, organizacion in previos}
    anteriores = {(anterior, organizacion) for _, anterior, organizacion in previos}
    hoy = hoy_peninsular()
    emitidos = 0
    for fila in filas:
        id_externo = fila["licitacion_id"]
        plazo = plazo_presentacion(fila["fecha_limite"], hoy=hoy)
        if plazo.fecha is None or plazo.vencido:  # cerró hoy, hace unas horas
            continue
        limite = texto_plazo(plazo.fecha, plazo.hora, corta=True)
        for organization_id, destino in destino_por_organizacion(
            seguidores[fila["anterior_id"]]
        ).items():
            concurso = (fila["anterior_id"], organization_id)
            if concurso in anteriores or (id_externo, organization_id) in nuevas:
                continue
            anteriores.add(concurso)
            append_domain_event(
                "licitacion.relanzada",
                id_externo,
                "licitacion",
                {
                    "id_externo": id_externo,
                    "licitacion_id": id_externo,
                    "titulo": fila["titulo"],
                    "anterior_id": fila["anterior_id"],
                    "motivo": fila["motivo"],
                    "aviso_titulo": "Parece que vuelve a salir un concurso que seguías",
                    "aviso_detalle": f"{_COMO_ACABO[fila['motivo']]} Ofertas hasta el {limite}.",
                    **destino,
                },
                organization_id=organization_id,
            )
            emitidos += 1
    return emitidos


# ── F1.5: cuentas objetivo ───────────────────────────────────────────────────


def _miembros(organization_id: int, cache: dict[int, list[dict[str, int]]]) -> list[dict[str, int]]:
    """Los miembros activos como seguidores. Una consulta por organización."""
    if organization_id not in cache:
        cache[organization_id] = [
            {"user_id": user_id, "organization_id": organization_id}
            for user_id in _cuentas.miembros_activos(organization_id)
        ]
    return cache[organization_id]


def emitir_avisos_de_cuentas(ahora: datetime | None = None) -> int:
    """Un ``cuenta.publicacion_nueva`` por expediente nuevo de un órgano seguido.

    Uno por (organización, expediente): dos organizaciones que siguen el mismo
    órgano reciben cada una el suyo, y los destinatarios son los miembros
    activos de cada una —seguir una cuenta es una decisión de equipo—.
    """
    marca = ((ahora or datetime.now(UTC)) - MARGEN_COMMIT_CUENTAS).isoformat()
    cursor = get_cursor(CURSOR_CUENTAS)
    desde = (cursor or {}).get("last_seen_updated")
    if not desde:
        set_cursor(CURSOR_CUENTAS, last_seen_updated=marca)
        log.info("avisos_outbox_cursor_inicializado", fuente=CURSOR_CUENTAS, hasta=marca)
        return 0
    if str(desde) >= marca:
        # El cursor nunca retrocede: el que dejó el código anterior al margen
        # (``now``) va hasta 10 min por delante de ``marca`` en el despliegue.
        return 0

    filas = pagina = _cuentas.publicaciones_nuevas(
        desde_iso=str(desde), hasta_iso=marca, limit=LOTE_PUBLICACIONES
    )
    while len(pagina) >= LOTE_PUBLICACIONES:
        ultima = pagina[-1]
        pagina = _cuentas.publicaciones_nuevas(
            desde_iso=str(desde),
            hasta_iso=marca,
            limit=LOTE_PUBLICACIONES,
            despues=(
                str(ultima["primera_extraccion"]),
                str(ultima["id_externo"]),
                int(ultima["organization_id"]),
            ),
        )
        filas = [*filas, *pagina]
    # El cursor solo avanza al final: una pasada cortada a mitad vuelve a leer
    # lo que ya emitió, y el webhook lo recibiría dos veces.
    previos = eventos_de_agregados(
        "cuenta.publicacion_nueva", "licitacion", [str(fila["id_externo"]) for fila in filas]
    )
    miembros: dict[int, list[dict[str, int]]] = {}
    emitidos = 0
    for fila in filas:
        organization_id = int(fila["organization_id"])
        id_externo = str(fila["id_externo"])
        if any(
            (previo.get("payload") or {}).get("organization_id") == organization_id
            for previo in previos.get(id_externo, [])
        ):
            continue
        organo = str(fila.get("organo_nombre") or "")
        # El titular nombra al cliente, no al órgano: en una cuenta de varios
        # órganos (v145) «Área de Gobierno de Economía… del Ayuntamiento de
        # Madrid» dice menos que «Ayuntamiento de Madrid». En una de uno solo
        # son el mismo nombre.
        cuenta = str(fila.get("cuenta_nombre") or organo)
        append_domain_event(
            "cuenta.publicacion_nueva",
            id_externo,
            "licitacion",
            {
                "id_externo": id_externo,
                "licitacion_id": id_externo,
                "titulo": fila.get("titulo"),
                "organo": organo,
                "cuenta_id": int(fila["cuenta_id"]),
                "cuenta_nombre": cuenta or None,
                "importe": fila.get("importe"),
                "fecha_limite": fila.get("fecha_limite"),
                "aviso_titulo": f"Publicación nueva de {cuenta}" if cuenta else None,
                "organization_id": organization_id,
                "seguidores": _miembros(organization_id, miembros),
            },
            organization_id=organization_id,
        )
        emitidos += 1
    set_cursor(CURSOR_CUENTAS, last_seen_updated=marca)
    return emitidos


def emitir_vencimientos_de_cuentas() -> int:
    """Un ``cuenta.vencimiento_proximo`` cuando un contrato de una cuenta entra
    en los seis meses previos a su fin.

    Idempotente por ``(cuenta, expediente, fecha_fin)``: si la fecha de fin
    cambia (una prórroga), el contrato vuelve a entrar en la ventana otro día y
    eso sí es otro aviso.
    """
    desde = DIAS_VENCIMIENTO - FRANJA_VENCIMIENTO_DIAS
    filas = pagina = _cuentas.vencimientos_entrando(
        dias_desde=desde, dias_hasta=DIAS_VENCIMIENTO, limit=LOTE_VENCIMIENTOS
    )
    # La consulta no excluye lo ya avisado: con una sola página, las mismas
    # filas la llenarían en cada pasada y las de detrás no avisarían nunca.
    while len(pagina) >= LOTE_VENCIMIENTOS:
        pagina = _cuentas.vencimientos_entrando(
            dias_desde=desde,
            dias_hasta=DIAS_VENCIMIENTO,
            limit=LOTE_VENCIMIENTOS,
            despues=(int(pagina[-1]["organization_id"]), str(pagina[-1]["id_externo"])),
        )
        filas = [*filas, *pagina]
    previos = eventos_de_agregados(
        "cuenta.vencimiento_proximo",
        "cuenta",
        [f"{int(fila['cuenta_id'])}:{fila['id_externo']}" for fila in filas],
    )
    miembros: dict[int, list[dict[str, int]]] = {}
    emitidos = 0
    for fila in filas:
        fecha_fin = str(fila.get("fecha_fin") or "")
        if not fecha_fin:
            continue
        organization_id = int(fila["organization_id"])
        cuenta_id = int(fila["cuenta_id"])
        id_externo = str(fila["id_externo"])
        agregado = f"{cuenta_id}:{id_externo}"
        if any(
            (ev.get("payload") or {}).get("fecha_fin") == fecha_fin
            for ev in previos.get(agregado, [])
        ):
            continue
        organo = str(fila.get("organo_nombre") or "")
        cuenta = str(fila.get("cuenta_nombre") or organo)
        append_domain_event(
            "cuenta.vencimiento_proximo",
            agregado,
            "cuenta",
            {
                "id_externo": id_externo,
                "licitacion_id": id_externo,
                "titulo": fila.get("titulo"),
                "organo": organo,
                "cuenta_id": cuenta_id,
                "cuenta_nombre": cuenta or None,
                "fecha_fin": fecha_fin,
                "aviso_titulo": f"Vence en seis meses un contrato de {cuenta}" if cuenta else None,
                "aviso_detalle": f"Fin previsto el {fecha_fin}.",
                "organization_id": organization_id,
                "seguidores": _miembros(organization_id, miembros),
            },
            organization_id=organization_id,
        )
        emitidos += 1
    return emitidos


# ── Pasada ───────────────────────────────────────────────────────────────────


def emitir_avisos() -> ResumenAvisos:
    """Corre los productores, cada uno aislado de los demás.

    Un fallo en uno (una columna sin migrar, una consulta que tarda demasiado) no
    puede dejar sin avisos a los demás ni, sobre todo, impedir que el
    despachador reparta la cola: por eso cada uno va en su ``try`` y el fallo
    queda en el log con su nombre.
    """
    resumen = ResumenAvisos()
    for nombre, productor in (
        ("documentos", emitir_documentos_nuevos),
        ("basados", emitir_basados_nuevos),
        ("publicaciones", emitir_avisos_de_cuentas),
        ("vencimientos", emitir_vencimientos_de_cuentas),
        ("segmentos", emitir_vencimientos_de_segmentos),
        ("perfiles", emitir_nuevas_para_ti),
        ("relanzadas", emitir_relanzadas),
    ):
        try:
            setattr(resumen, nombre, int(productor()))
        except Exception:
            log.warning("avisos_outbox_productor_failed", productor=nombre, exc_info=True)
    if resumen.total:
        log.info("avisos_outbox_emitidos", **asdict(resumen))
    return resumen
