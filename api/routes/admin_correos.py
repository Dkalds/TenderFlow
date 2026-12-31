"""Admin — si los correos salen: los que salieron, los que fallaron y los que esperan.

Un correo que falla no lo ve quien tenía que recibirlo y tampoco lo veía nadie
más: el motivo se quedaba en el log de un proceso que ya no existe. Aquí se lee
de donde queda escrito. Solo recuentos: ni direcciones ni asuntos.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from config.settings import settings
from db.email_supresion import eventos_por_dia, fallos_por_dia
from db.events import correos_sin_repartir
from db.repositories.base import ColaDeCorreo
from db.repositories.uso_diario import totales_por_dia
from db.repositories.watchlist import WatchlistRepository
from services.correo_webhook import configurado
from shared.dates import hoy_peninsular
from shared.identity import Principal

router = APIRouter(prefix="/admin/correos", tags=["admin"])

DIAS = 7


class DiaDeCorreo(BaseModel):
    """Un día de Madrid. ``None`` es que no se sabe, nunca que fueran cero."""

    dia: date
    #: Resúmenes y avisos que salieron (``uso_diario``).
    resumenes: int | None = None
    avisos: int | None = None
    #: Todo lo que el transporte aceptó, sea del tipo que sea.
    aceptados: int | None = None
    rebotes: int | None = None
    quejas: int | None = None


class FalloDeCorreo(BaseModel):
    dia: date
    #: Qué correo era (``observability.mailer.TipoCorreo``).
    tipo: str
    #: Clase de motivo (``observability.mailer.ResultadoEnvio.motivo``).
    motivo: str
    #: Intentos, no correos: el que se reintenta suma cada vez.
    n: int = Field(ge=1)


class ColaDeCorreoOut(BaseModel):
    pendientes: int = Field(ge=0)
    #: De los pendientes, los que ya pasaron el plazo de su frecuencia.
    atrasados: int = Field(ge=0)
    desde: str | None = None
    #: Uno de los dos, según lo que la cola sabe de su destinatario.
    usuarios: int | None = None
    organizaciones: int | None = None


class CorreosResumen(BaseModel):
    #: Los últimos días, hoy el último.
    dias: list[DiaDeCorreo]
    #: Si el proveedor avisa de rebotes y quejas. Sin eso no hay cifra que dar.
    proveedor_informa: bool
    fallos: list[FalloDeCorreo]
    #: Avisos que esperan al resumen (``pending_digests``).
    resumenes_en_cola: ColaDeCorreoOut
    #: Avisos cuyo reparto por correo no se ha completado (``domain_events``).
    avisos_en_cola: ColaDeCorreoOut
    generado_at: str


def _proveedor_informa() -> bool:
    backend = settings.EMAIL_BACKEND
    if backend != "resend" and backend != "postmark":
        return False
    return configurado(backend, settings.EMAIL_WEBHOOK_SECRET.get_secret_value().strip())


def componer_dias(
    hoy: date,
    contados: tuple[date | None, dict[tuple[date, str], int]],
    eventos: tuple[date | None, dict[tuple[date, str], int]],
    *,
    proveedor_informa: bool,
) -> list[DiaDeCorreo]:
    """Cruza lo contado con lo que apunta el transporte, sin convertir en cero lo no medido."""

    def cifra(
        fuente: tuple[date | None, dict[tuple[date, str], int]], dia: date, clave: str
    ) -> int | None:
        primero, totales = fuente
        return None if primero is None or dia < primero else totales.get((dia, clave), 0)

    return [
        DiaDeCorreo(
            dia=dia,
            resumenes=cifra(contados, dia, "resumen_enviado"),
            avisos=cifra(contados, dia, "aviso_enviado"),
            aceptados=cifra(eventos, dia, "enviado"),
            rebotes=cifra(eventos, dia, "rebote") if proveedor_informa else None,
            quejas=cifra(eventos, dia, "queja") if proveedor_informa else None,
        )
        for dia in (hoy - timedelta(days=n) for n in reversed(range(DIAS)))
    ]


@router.get(
    "",
    response_model=CorreosResumen,
    summary="Correos enviados, fallidos y en espera de los últimos siete días",
)
async def resumen_correos(_admin: Principal = Depends(require_admin)) -> CorreosResumen:
    def _work() -> CorreosResumen:
        # Import local: arrastra el planificador, y la API no lo necesita para arrancar.
        from scheduler.healthcheck import limites_de_avisos

        ahora = datetime.now(UTC)
        hoy = hoy_peninsular(ahora)
        desde = hoy - timedelta(days=DIAS - 1)
        limites = limites_de_avisos(ahora)
        informa = _proveedor_informa()
        resumenes: ColaDeCorreo = WatchlistRepository().digests_sin_enviar(**limites)
        avisos = correos_sin_repartir(limites["inmediatas"])
        return CorreosResumen(
            dias=componer_dias(
                hoy,
                totales_por_dia(("resumen_enviado", "aviso_enviado"), desde),
                eventos_por_dia(desde),
                proveedor_informa=informa,
            ),
            proveedor_informa=informa,
            fallos=[
                FalloDeCorreo(dia=dia, tipo=tipo, motivo=motivo, n=n)
                for dia, tipo, motivo, n in fallos_por_dia(desde)
            ],
            resumenes_en_cola=ColaDeCorreoOut(
                pendientes=resumenes.pendientes,
                atrasados=resumenes.atrasados,
                desde=resumenes.desde,
                usuarios=resumenes.afectados,
            ),
            avisos_en_cola=ColaDeCorreoOut(
                pendientes=avisos.pendientes,
                atrasados=avisos.atrasados,
                desde=avisos.desde,
                organizaciones=avisos.afectados,
            ),
            generado_at=ahora.isoformat(),
        )

    return await run_db(_work)
