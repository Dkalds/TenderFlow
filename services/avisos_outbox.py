"""Productores del outbox que no nacen de una mutación: F1.5, F5.1 y F5.2.

Un documento nuevo en un expediente seguido lo trae la ingesta de pliegos, una
resolución de recurso la trae el scraper del TACRC, y un contrato entra solo en
su ventana de vencimiento. Ninguno es algo que un usuario *haga*, así que no
tienen un camino de escritura donde colgar el evento en la misma transacción.
Se derivan aquí, al principio de cada pasada del despachador
(``scheduler/jobs/event_dispatch.run``), igual que ``pursuit.task_due``.

Hasta aquí estos hechos sólo alimentaban el diff «desde tu última visita»
(``services/novedades.py``): quien no abría el Resumen no se enteraba de que
habían publicado el pliego técnico de lo que seguía.

Tres reglas comunes:

- **Cursor, no ventana.** Cada productor guarda en ``ingestion_cursors`` hasta
  dónde leyó (id de ``documentos``, id de ``resoluciones_recurso``,
  ``primera_extraccion`` de ``licitaciones``). Una pasada caída no pierde nada
  y una pasada repetida no duplica.
- **La primera pasada no mira atrás.** Sin cursor, se fija en el máximo actual
  y no se emite nada: encender esto no puede convertir el histórico entero en
  avisos (la misma decisión que la antigüedad máxima del despachador). La
  excepción es ``services/avisos_renovacion_segmento.py``, que agrupa: un aviso
  por regla, también el primero.
- **Los destinatarios viajan con ``user_id``** (ADR-030). La traducción a la
  clave de la bandeja la hace el despachador en su único punto de traducción.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from db.database import get_cursor, set_cursor
from db.events import (
    append_domain_event,
    eventos_de_agregados,
    get_events,
    seguidores_de_licitaciones,
)
from db.repositories.cuentas import CuentasRepository
from db.repositories.novedades import AvisosSeguidosRepository, ResolucionSeguida
from observability.logging import get_logger
from services.avisos import aviso_documento_nuevo, aviso_recurso
from services.avisos_renovacion_segmento import emitir_vencimientos_de_segmentos

log = get_logger(__name__)

__all__ = [
    "CURSOR_CUENTAS",
    "CURSOR_DOCUMENTOS",
    "CURSOR_RECURSOS",
    "CURSOR_RECURSOS_VINCULADOS",
    "ResumenAvisos",
    "emitir_avisos",
    "emitir_avisos_de_cuentas",
    "emitir_documentos_nuevos",
    "emitir_recursos",
    "emitir_recursos_vinculados_tarde",
    "emitir_vencimientos_de_cuentas",
]

CURSOR_DOCUMENTOS = "outbox_documentos_nuevos"
CURSOR_RECURSOS = "outbox_recursos"
CURSOR_RECURSOS_VINCULADOS = "outbox_recursos_vinculados"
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

#: Techo de filas por productor y pasada. Si se llena, el cursor avanza sólo
#: hasta la última fila leída y el resto sale en la pasada siguiente.
LOTE_DOCUMENTOS = 500
LOTE_RECURSOS = 200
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
    recursos: int = 0
    recursos_tarde: int = 0
    publicaciones: int = 0
    vencimientos: int = 0
    segmentos: int = 0

    @property
    def total(self) -> int:
        return (
            self.documentos
            + self.recursos
            + self.recursos_tarde
            + self.publicaciones
            + self.vencimientos
            + self.segmentos
        )


# ── Seguidores ───────────────────────────────────────────────────────────────


def _seguidores_por_expediente(
    ids_externos: Collection[str],
) -> dict[str, list[dict[str, int]]]:
    """Quién sigue cada expediente del lote, listo para el payload.

    Pasa las filas de ``seguidores_de_licitaciones`` tal cual (organización e id
    de usuario, del favorito o del responsable de la oportunidad): el
    despachador resuelve el resto. Se descartan las que no tienen organización,
    que no tendrían bandeja donde caer, y las que no tienen id (un favorito
    legado cuya clave no es de nadie), igual que en ``licitacion.cambiada``
    (``services/contract_events.py``): sin nadie a quien avisar, esa
    organización no recibe el evento ni su webhook.
    """
    # Sin deduplicar: el ``UNION`` de la consulta ya da una fila por persona y
    # organización.
    return {
        id_externo: [
            {"organization_id": fila["organization_id"], "user_id": fila["user_id"]}
            for fila in filas
            if fila["organization_id"] and fila["user_id"] is not None
        ]
        for id_externo, filas in seguidores_de_licitaciones(ids_externos).items()
    }


def _organizaciones(seguidores: list[dict[str, int]]) -> list[int]:
    return sorted({f["organization_id"] for f in seguidores})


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
    por_expediente = _seguidores_por_expediente({str(f["licitacion_id"]) for f in filas})
    emitidos = 0
    for fila in filas:
        id_externo = str(fila["licitacion_id"])
        aviso = aviso_documento_nuevo(fila.get("tipo"))
        seguidores = por_expediente.get(id_externo, [])
        for organization_id in _organizaciones(seguidores):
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
                    "organization_id": organization_id,
                    "seguidores": [
                        f for f in seguidores if f["organization_id"] == organization_id
                    ],
                },
                organization_id=organization_id,
            )
            emitidos += 1
    # Si el lote se llenó, el cursor avanza sólo hasta la última fila leída y
    # el resto sale en la pasada siguiente; si no, hasta el tope fijado arriba.
    nuevo = int(filas[-1]["documento_id"]) if len(filas) >= LOTE_DOCUMENTOS else hasta
    set_cursor(CURSOR_DOCUMENTOS, last_entry_id=str(nuevo))
    return emitidos


# ── F5.2: recursos ───────────────────────────────────────────────────────────


def emitir_recursos() -> int:
    """Un ``licitacion.recurso`` por resolución nueva sobre un expediente seguido.

    El ``sentido`` (estimado, desestimado, inadmitido) va en el titular porque
    decide la reacción: un recurso estimado puede reabrir el plazo.
    """
    hasta = _avisos.max_resolucion_id()
    desde = _cursor_entero(CURSOR_RECURSOS)
    if desde is None:
        set_cursor(CURSOR_RECURSOS, last_entry_id=str(hasta))
        log.info("avisos_outbox_cursor_inicializado", fuente=CURSOR_RECURSOS, hasta=hasta)
        return 0
    if hasta <= desde:
        return 0

    filas = _avisos.recursos_seguidos(desde_id=desde, hasta_id=hasta, limit=LOTE_RECURSOS)
    emitidos = _emitir_recursos(filas)
    nuevo = int(filas[-1]["resolucion_id"]) if len(filas) >= LOTE_RECURSOS else hasta
    set_cursor(CURSOR_RECURSOS, last_entry_id=str(nuevo))
    return emitidos


def emitir_recursos_vinculados_tarde(ahora: datetime | None = None) -> int:
    """El aviso de F5.2 para la resolución que se enlaza días después de entrar.

    ``vincular_pendientes`` enlaza una resolución con su expediente cuando
    este llega más tarde que ella; para entonces el cursor por id ya la había
    dejado atrás sin avisar, porque no tenía expediente. Se lee por
    ``vinculada_en`` (v186) con su propio cursor, y una resolución que ya avisó
    —enlazada antes de que la viera el cursor por id— no repite.
    """
    marca = ((ahora or datetime.now(UTC)) - MARGEN_COMMIT_CUENTAS).isoformat()
    cursor = get_cursor(CURSOR_RECURSOS_VINCULADOS) or {}
    desde = cursor.get("last_seen_updated")
    if not desde:
        set_cursor(CURSOR_RECURSOS_VINCULADOS, last_seen_updated=marca, last_entry_id="0")
        log.info(
            "avisos_outbox_cursor_inicializado", fuente=CURSOR_RECURSOS_VINCULADOS, hasta=marca
        )
        return 0
    desde_id = int(str(cursor.get("last_entry_id") or 0))

    filas = _avisos.recursos_vinculados_tarde(
        desde=str(desde), desde_id=desde_id, hasta=marca, limit=LOTE_RECURSOS
    )
    # Lo que el cursor por id aún no leyó lo avisará él, ya enlazado: si saliera
    # también por aquí, se repetiría, porque esa vía no mira los eventos previos.
    cursor_por_id = _cursor_entero(CURSOR_RECURSOS)
    por_avisar: list[ResolucionSeguida] = []
    for fila in filas:
        resolucion_id = int(fila["resolucion_id"])
        if cursor_por_id is not None and resolucion_id > cursor_por_id:
            continue
        previos = get_events(
            "licitacion", str(fila["licitacion_id"]), event_type="licitacion.recurso"
        )
        if any((ev.get("payload") or {}).get("resolucion_id") == resolucion_id for ev in previos):
            continue
        por_avisar.append(fila)
    emitidos = _emitir_recursos(por_avisar)
    if len(filas) >= LOTE_RECURSOS:
        ultima = filas[-1]
        set_cursor(
            CURSOR_RECURSOS_VINCULADOS,
            # En UTC, como `marca`: el cursor se compara como texto.
            last_seen_updated=ultima["vinculada_en"].astimezone(UTC).isoformat(),
            last_entry_id=str(ultima["resolucion_id"]),
        )
    elif str(desde) < marca:
        # El cursor nunca retrocede (mismo criterio que el de cuentas).
        set_cursor(CURSOR_RECURSOS_VINCULADOS, last_seen_updated=marca, last_entry_id="0")
    return emitidos


def _emitir_recursos(filas: Sequence[ResolucionSeguida]) -> int:
    """Los ``licitacion.recurso`` de un lote, con sus seguidores en una consulta."""
    por_expediente = _seguidores_por_expediente({str(f["licitacion_id"]) for f in filas})
    return sum(
        _emitir_recurso(fila, por_expediente.get(str(fila["licitacion_id"]), [])) for fila in filas
    )


def _emitir_recurso(fila: ResolucionSeguida, seguidores: list[dict[str, int]]) -> int:
    """Un ``licitacion.recurso`` por organización que sigue el expediente."""
    id_externo = str(fila["licitacion_id"])
    sentido = fila.get("sentido")
    aviso = aviso_recurso(sentido)
    emitidos = 0
    for organization_id in _organizaciones(seguidores):
        append_domain_event(
            "licitacion.recurso",
            id_externo,
            "licitacion",
            {
                "id_externo": id_externo,
                "licitacion_id": id_externo,
                "titulo": fila.get("titulo"),
                "resolucion_id": int(fila["resolucion_id"]),
                "sentido": sentido,
                "tribunal": fila.get("tribunal"),
                "numero_resolucion": fila.get("numero_resolucion"),
                "fecha": fila.get("fecha"),
                "subtipo": aviso.subtipo,
                "aviso_titulo": aviso.titulo,
                "aviso_detalle": aviso.detalle,
                "organization_id": organization_id,
                "seguidores": [f for f in seguidores if f["organization_id"] == organization_id],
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

    Un fallo en uno (la tabla de recursos sin migrar, una consulta que tarda
    demasiado) no puede dejar sin avisos de documentos ni, sobre todo, impedir
    que el despachador reparta la cola: por eso cada uno va en su ``try`` y el
    fallo queda en el log con su nombre.
    """
    resumen = ResumenAvisos()
    for nombre, productor in (
        ("documentos", emitir_documentos_nuevos),
        ("recursos", emitir_recursos),
        ("recursos_tarde", emitir_recursos_vinculados_tarde),
        ("publicaciones", emitir_avisos_de_cuentas),
        ("vencimientos", emitir_vencimientos_de_cuentas),
        ("segmentos", emitir_vencimientos_de_segmentos),
    ):
        try:
            setattr(resumen, nombre, int(productor()))
        except Exception:
            log.warning("avisos_outbox_productor_failed", productor=nombre, exc_info=True)
    if resumen.total:
        log.info(
            "avisos_outbox_emitidos",
            documentos=resumen.documentos,
            recursos=resumen.recursos,
            recursos_tarde=resumen.recursos_tarde,
            publicaciones=resumen.publicaciones,
            vencimientos=resumen.vencimientos,
            segmentos=resumen.segmentos,
        )
    return resumen
