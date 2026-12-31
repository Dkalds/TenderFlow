"""Productor del outbox: lo recién publicado que es para ti (ADR-027).

Las reglas avisan de lo que alguien escribió como regla; esto avisa de lo que encaja con
el perfil de cada persona, con la misma prueba que «Para ti» en el Radar. Sigue las tres
reglas de ``services/avisos_outbox.py``: cursor, la primera pasada no mira atrás y los
destinatarios viajan con ``user_id``.

Un evento por organización, expediente y tipo: dos compañeros con perfiles distintos
pueden tener la misma licitación como caliente uno y como nueva el otro.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from db.connection import lecturas_agrupadas
from db.database import get_cursor, set_cursor
from db.events import append_domain_event, eventos_de_agregados
from db.repositories.novedades import AvisosSeguidosRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.user_profiles import get_user_profile
from observability.logging import get_logger
from services.analytics._scoring_models import ScoredOpportunity
from services.analytics.scoring import ScoringFilters, get_scoring
from services.avisos import texto_plazo
from shared.dates import hoy_peninsular, plazo_presentacion
from shared.numeric import formatear_euros

log = get_logger(__name__)

CURSOR_PERFIL = "outbox_perfil_nuevas"
CALIENTE = "perfil.caliente"
NUEVA = "perfil.nueva"

#: Lo más reciente que se lee, por lo mismo que ``avisos_outbox.MARGEN_COMMIT_CUENTAS``:
#: una fila puede hacerse visible después de una pasada con una marca anterior a ella.
_MARGEN_COMMIT = timedelta(minutes=10)
#: Cuánto puede mirar atrás una pasada. El cursor no avanza si alguna cuenta falló, y sin
#: techo una que fallara siempre haría crecer la ventana sin fin.
_VENTANA_MAXIMA = timedelta(days=7)


def _detalle(licitacion: ScoredOpportunity) -> str:
    cierre = plazo_presentacion(licitacion.fecha_limite, hoy=hoy_peninsular()).fecha
    partes = [
        licitacion.organo_contratacion or "",
        formatear_euros(licitacion.importe) if licitacion.importe else "",
        f"cierra el {texto_plazo(cierre, None, corta=True)}" if cierre else "",
    ]
    return " · ".join(parte for parte in partes if parte)


def _tiene_perfil(organization_id: int, user_id: int) -> bool:
    perfil = get_user_profile(organization_id, user_id=user_id) or {}
    return bool(perfil.get("afinidad_keywords") or perfil.get("cpvs"))


def _ya_avisados(ids: list[str]) -> set[tuple[object, str, object]]:
    """``(organización, expediente, usuario)`` con su evento ya escrito, de un tipo u otro."""
    return {
        (previo["payload"].get("organization_id"), id_externo, seguidor.get("user_id"))
        for tipo in (CALIENTE, NUEVA)
        for id_externo, previos in eventos_de_agregados(tipo, "licitacion", ids).items()
        for previo in previos
        for seguidor in previo["payload"].get("seguidores") or []
    }


def emitir_nuevas_para_ti(ahora: datetime | None = None) -> int:
    """Escribe un evento por cada licitación nueva que es para alguien. Dice cuántos."""
    hasta = (ahora or datetime.now(UTC)) - _MARGEN_COMMIT
    marca = hasta.isoformat()
    cursor = (get_cursor(CURSOR_PERFIL) or {}).get("last_seen_updated")
    if not cursor:
        set_cursor(CURSOR_PERFIL, last_seen_updated=marca)
        log.info("avisos_perfil_cursor_inicializado", hasta=marca)
        return 0
    if str(cursor) >= marca:
        return 0
    desde = max(str(cursor), (hasta - _VENTANA_MAXIMA).isoformat())
    ids = list(AvisosSeguidosRepository().abiertas_vistas_entre(desde_iso=desde, hasta_iso=marca))
    if not ids:
        set_cursor(CURSOR_PERFIL, last_seen_updated=marca)
        return 0

    previos = _ya_avisados(ids)
    filtros = ScoringFilters(
        entre=ids,
        para_ti=True,
        limit=len(ids),
        exclude_dismissed=True,
        exclude_con_oportunidad=True,
    )
    seguidores: dict[tuple[int, str, str], list[dict[str, int]]] = defaultdict(list)
    licitaciones: dict[tuple[int, str, str], ScoredOpportunity] = {}
    fallidas = 0
    # shortcut: una puntuación por cuenta, en serie; pasarla a la cola cuando no quepa en
    # la pasada. Solo entran las que tienen palabras o CPV, y solo sobre lo recién llegado.
    for organization_id, user_id in OrganizationRepository().membresias_con_cuenta_activa():
        try:
            with lecturas_agrupadas():
                if not _tiene_perfil(organization_id, user_id):
                    continue
                puntuadas = get_scoring(filtros, organization_id=organization_id, user_id=user_id)
                if puntuadas.terminos_perfil is None:
                    raise RuntimeError("no se pudo leer el perfil")
                encontradas = puntuadas.opportunities
        except Exception:
            log.warning("avisos_perfil_cuenta_fallida", user_id=user_id, exc_info=True)
            fallidas += 1
            continue
        for lic in encontradas:
            if (organization_id, lic.id_externo, user_id) in previos:
                continue
            clave = (organization_id, lic.id_externo, CALIENTE if lic.band == "Caliente" else NUEVA)
            seguidores[clave].append({"user_id": user_id, "organization_id": organization_id})
            licitaciones[clave] = lic

    for clave, destinatarios in seguidores.items():
        organization_id, id_externo, tipo = clave
        lic = licitaciones[clave]
        append_domain_event(
            tipo,
            id_externo,
            "licitacion",
            {
                "id_externo": id_externo,
                "licitacion_id": id_externo,
                "titulo": lic.titulo,
                "detalle": _detalle(lic),
                "score": lic.score,
                "organization_id": organization_id,
                "seguidores": destinatarios,
            },
            organization_id=organization_id,
        )
    if not fallidas:
        set_cursor(CURSOR_PERFIL, last_seen_updated=marca)
    return len(seguidores)
