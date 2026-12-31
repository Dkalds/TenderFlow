"""Dos semanas de avisos a la vista: lo que habría llegado y los plazos que vienen.

Se calcula con el perfil y los ajustes guardados, con la misma prueba y las mismas
preferencias que el despachador (``services/avisos_perfil.py``), así que cambiar un
ajuste y volver a pedirlo enseña su efecto. Lo que ya cerró no cuenta: el Radar no lo
puntúa.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from db.repositories import notification_preferences as prefs
from db.repositories import notification_settings
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.notification_settings import Entrega
from db.repositories.novedades import AvisosSeguidosRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from db.users import get_user_by_id
from observability.alerts import enviar_email_transaccional
from services.analytics.scoring import ScoringFilters, get_scoring
from services.app_urls import frontend_base_url
from services.avisos_perfil import CALIENTE, NUEVA
from services.email_digest import bloques_de_avisos, render_digest
from shared.dates import ahora_peninsular, plazo_presentacion

#: Cuánto se mira a cada lado de hoy.
DIAS_DEL_REPASO = 14
#: Licitaciones del correo de prueba: las justas para ver cómo es.
_EN_LA_PRUEBA = 5
#: La primera pasada que entrega el resumen de quien no eligió hora.
_HORA_DE_SIEMPRE = 6

Salida = Literal["al_momento", "resumen", "app"]


class AvisoRepasado(BaseModel):
    """Una licitación nueva que era para ti y por dónde te habría llegado."""

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    score: int
    dia: date
    salida: Salida


class PlazoProximo(BaseModel):
    """El fin del plazo de presentación de algo que sigues o llevas."""

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    dia: date


class RepasoAvisos(BaseModel):
    """Lo que los ajustes de hoy habrían mandado y los plazos de las dos semanas que vienen."""

    desde: date
    hoy: date
    hasta: date
    total: int = Field(default=0, description="Nuevas que eran para ti, salieran o no")
    calientes: int = 0
    al_momento: int = 0
    en_resumen: int = 0
    solo_en_la_app: int = 0
    correos: int = Field(default=0, description="Resúmenes en los que habrían ido")
    avisos: list[AvisoRepasado] = Field(default_factory=list)
    plazos: list[PlazoProximo] = Field(default_factory=list)


def _salida(user_id: int, organization_id: int, tipo: str, hay_resumen: bool) -> Salida | None:
    """Por dónde sale ese tipo con los ajustes de la persona; ``None`` si por ninguno."""
    correo = prefs.resolver(user_id, tipo=tipo, canal="email", organization_id=organization_id)
    if correo == "immediate":
        return "al_momento"
    if correo == "daily" and hay_resumen:
        return "resumen"
    campana = prefs.resolver(user_id, tipo=tipo, canal="in_app", organization_id=organization_id)
    return None if campana == "off" else "app"


def _dia_del_resumen(visto: datetime, dias: tuple[int, ...], hora: int) -> date:
    """El día del resumen que recoge algo visto en ese instante."""
    dia = visto.date() if visto.hour < hora else visto.date() + timedelta(days=1)
    while dia.isoweekday() not in dias:
        dia += timedelta(days=1)
    return dia


def _plazos(user_id: int, organization_id: int, hoy: date, hasta: date) -> list[PlazoProximo]:
    """Presentaciones próximas de sus favoritas y de las oportunidades que lleva."""
    repo = WatchlistRepository()
    fechas: dict[str, object] = {
        str(fila["licitacion_id"]): fila["fecha_limite"]
        for fila in PursuitRepository().deadline_rows(
            organization_id=organization_id, desde=hoy.isoformat(), hasta=hasta.isoformat()
        )
        if fila["responsible_user_id"] == user_id
    }
    favoritas = [
        id_externo
        for _, id_externo, organizacion in repo.favoritos_con_organizacion([user_id])
        if organizacion == organization_id
    ]
    plazos: list[PlazoProximo] = []
    for lic in repo.plazos_de_licitaciones(sorted({*fechas, *favoritas})):
        # El de la oportunidad manda: puede ser el de su lote, o ninguno si ya se presentó.
        plazo = plazo_presentacion(fechas.get(lic["id_externo"], lic["fecha_limite"]), hoy=hoy)
        if plazo.fecha is not None and not plazo.vencido and plazo.fecha <= hasta:
            plazos.append(
                PlazoProximo(
                    id_externo=lic["id_externo"],
                    titulo=lic["titulo"],
                    organo_contratacion=lic["organo_contratacion"],
                    dia=plazo.fecha,
                )
            )
    return sorted(plazos, key=lambda p: (p.dia, p.id_externo))


def repasar(user_id: int, organization_id: int, ahora: datetime | None = None) -> RepasoAvisos:
    """Lo que habría llegado en dos semanas, con los ajustes de hoy, y los plazos por venir."""
    local = ahora_peninsular(ahora)
    hoy = local.date()
    margen = timedelta(days=DIAS_DEL_REPASO)
    repaso = RepasoAvisos(desde=hoy - margen, hoy=hoy, hasta=hoy + margen)
    repaso.plazos = _plazos(user_id, organization_id, hoy, repaso.hasta)

    vistas = AvisosSeguidosRepository().abiertas_vistas_entre(
        desde_iso=(local - margen).isoformat(), hasta_iso=local.isoformat()
    )
    if not vistas:
        return repaso
    # Lo descartado y lo que ya es oportunidad cuenta: el aviso salió antes de decidirlo.
    para_ti = get_scoring(
        ScoringFilters(entre=list(vistas), para_ti=True, limit=len(vistas)),
        organization_id=organization_id,
        user_id=user_id,
    ).opportunities
    entrega = notification_settings.leer(user_id) or Entrega(user_id, resumen_hora=_HORA_DE_SIEMPRE)
    salidas = {
        tipo: _salida(user_id, organization_id, tipo, bool(entrega.resumen_dias))
        for tipo in (CALIENTE, NUEVA)
    }
    resumenes: set[date] = set()
    repaso.total = len(para_ti)
    for lic in para_ti:
        caliente = lic.band == "Caliente"
        repaso.calientes += caliente
        salida = salidas[CALIENTE if caliente else NUEVA]
        if salida is None:
            continue
        visto = ahora_peninsular(vistas[lic.id_externo])
        if salida == "resumen":
            resumenes.add(_dia_del_resumen(visto, entrega.resumen_dias, entrega.resumen_hora))
        repaso.avisos.append(
            AvisoRepasado(
                id_externo=lic.id_externo,
                titulo=lic.titulo,
                organo_contratacion=lic.organo_contratacion,
                score=lic.score,
                dia=visto.date(),
                salida=salida,
            )
        )
    repaso.avisos.sort(key=lambda a: (a.dia, a.score), reverse=True)
    por_salida = [a.salida for a in repaso.avisos]
    repaso.al_momento = por_salida.count("al_momento")
    repaso.en_resumen = por_salida.count("resumen")
    repaso.solo_en_la_app = por_salida.count("app")
    repaso.correos = len(resumenes)
    return repaso


def enviar_prueba(user_id: int, organization_id: int) -> bool | None:
    """Manda un resumen con lo último que era para ella. ``None`` si no hay nada que enseñar."""
    ultimas = repasar(user_id, organization_id).avisos[:_EN_LA_PRUEBA]
    persona = get_user_by_id(user_id)
    if not ultimas or persona is None or not persona.get("email"):
        return None
    puntos = {a.id_externo: a.score for a in ultimas}
    filas: list[dict[str, Any]] = [  # motivo: la forma de las filas de `pending_digests`
        {
            **lic,
            "licitacion_id": lic["id_externo"],
            "user_id": user_id,
            "evento_tipo": NUEVA,
            "evento_payload": {
                "organization_id": organization_id,
                "score": puntos[lic["id_externo"]],
            },
        }
        for lic in LicitacionRepository().get_by_ids(list(puntos))
    ]
    base_url = frontend_base_url()
    texto, html = render_digest(
        bloques=bloques_de_avisos(filas, base_url),
        frecuencia="daily",
        base_url=base_url,
        baja_url=None,
    )
    return enviar_email_transaccional(
        to_addr=str(persona["email"]),
        subject="Outvey · Prueba de tu resumen",
        texto=texto,
        html=html,
        supresion="rebote",
        tags=["prueba-resumen"],
        tipo="resumen",
    )
