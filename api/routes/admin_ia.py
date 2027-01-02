"""Admin — cuánto gasta la IA, quién la gasta hoy y qué modelo hace cada tarea.

Los topes cortan el asistente y los trabajos por lotes (``llm/budget.py``), y hasta
ahora no había dónde ver cuánto quedaba. Apagarla y encenderla no está aquí: es la
bandera ``ia_apagada`` y se cambia con ``PUT /feature-flags``, que ya lo audita.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api.concurrency import run_db, run_io
from api.routes.dual_auth import require_admin
from config.settings import settings
from db.feature_flags import FLAG_IA_APAGADA, is_enabled
from db.repositories import modelos_llm as repo_modelos
from db.repositories.gasto_ia import nombres_de_cuentas
from db.repositories.modelos_llm import ModeloEvaluado, Tarea
from llm.budget import get_budget_guard
from services.modelos_llm import aprobados, degradado
from shared.identity import Principal

router = APIRouter(prefix="/admin/ia", tags=["admin"])

#: Cuántas cuentas de cada tipo se enseñan: las que más han gastado hoy.
_MAX_CUENTAS = 5


class GastoDeVentana(BaseModel):
    """Lo gastado en un día o un mes (UTC), en USD."""

    #: ``None`` = sin dato: no contestan ni Redis ni la base. Nunca un cero.
    gastado_usd: float | None = None
    #: ``None`` = sin tope.
    tope_usd: float | None = None
    #: Parte del tope ya gastada; puede pasar de 100.
    pct: int | None = None


class GastoDeCuenta(BaseModel):
    id: int
    nombre: str
    gastado_usd: float


class ModeloDeTarea(BaseModel):
    """El modelo que hace una tarea por lotes y lo que sacó en su examen."""

    tarea: Tarea
    #: El que más acierta de los aprobados o, sin ninguno, el de la configuración.
    modelo: str
    #: Si ``modelo`` ha aprobado el examen.
    aprobado: bool
    #: Cuántos modelos se han examinado para la tarea; 0 = el examen no ha corrido.
    examinados: int
    #: La nota del examen, de 0 a 1: aciertos y, en las fichas, menos los pesos inventados.
    medida: float | None = None
    evaluado_at: datetime | None = None
    titular_desde: datetime | None = None
    #: Acierta claramente menos que el mejor que tuvo la tarea.
    degradado: bool = False


class EstadoIA(BaseModel):
    apagada: bool
    #: Qué pasa al llegar a un tope: ``corta`` la IA o solo ``avisa``.
    modo: Literal["corta", "avisa"]
    hoy: GastoDeVentana
    mes: GastoDeVentana
    #: Quién ha gastado más hoy. ``None`` = sin dato, que solo lo lleva Redis; vacía =
    #: ninguna. Lo de una organización personal solo sale en ``usuarios``.
    organizaciones: list[GastoDeCuenta] | None = None
    usuarios: list[GastoDeCuenta] | None = None
    #: Lo de hoy que no gastó ninguna persona, ni por tanto su organización.
    trabajos_automaticos_hoy_usd: float | None = None
    modelos: list[ModeloDeTarea]


def _ventana(gastado: float | None, tope: float) -> GastoDeVentana:
    if tope <= 0:
        return GastoDeVentana(gastado_usd=gastado)
    return GastoDeVentana(
        gastado_usd=gastado,
        tope_usd=tope,
        # Hacia abajo: un 99,6 % no es haberlo agotado.
        pct=None if gastado is None else int(100 * gastado / tope),
    )


def _quien_mas(gastado: Mapping[int, float], nombres: Mapping[int, str]) -> list[GastoDeCuenta]:
    primeras = sorted(gastado.items(), key=lambda par: -par[1])[:_MAX_CUENTAS]
    return [GastoDeCuenta(id=i, nombre=nombres[i], gastado_usd=usd) for i, usd in primeras]


def _modelo_de(tarea: Tarea, configurado: str, filas: Sequence[ModeloEvaluado]) -> ModeloDeTarea:
    de_la_tarea = [f for f in filas if f.tarea == tarea]
    mejor = next(iter(aprobados(de_la_tarea)), None)
    if mejor is None:
        return ModeloDeTarea(
            tarea=tarea, modelo=configurado, aprobado=False, examinados=len(de_la_tarea)
        )
    return ModeloDeTarea(
        tarea=tarea,
        modelo=mejor.modelo,
        aprobado=True,
        examinados=len(de_la_tarea),
        medida=mejor.medida,
        evaluado_at=mejor.evaluado_at,
        titular_desde=mejor.titular_desde,
        degradado=degradado(mejor),
    )


@router.get("", summary="Gasto de la IA, topes, quién la usa hoy y modelo de cada tarea")
async def estado_ia(_admin: Principal = Depends(require_admin)) -> EstadoIA:
    def _leer() -> tuple[bool, tuple[dict[int, str], dict[int, str]], list[ModeloEvaluado]]:
        # La bandera, de la base y no del guard: él tarda un minuto en enterarse.
        return is_enabled(FLAG_IA_APAGADA), nombres_de_cuentas(), repo_modelos.listar()

    apagada, (organizaciones, usuarios), filas = await run_db(_leer)
    guard = get_budget_guard()
    gasto = await run_io(guard.gasto_compartido, organizaciones, usuarios)
    por_organizacion = gasto.organizaciones if gasto else None
    por_usuario = gasto.usuarios if gasto else None
    return EstadoIA(
        apagada=apagada,
        modo="corta" if guard.mode == "enforce" else "avisa",
        hoy=_ventana(gasto.hoy if gasto else None, guard.daily_limit_usd),
        mes=_ventana(gasto.mes if gasto else None, guard.monthly_limit_usd),
        organizaciones=(
            None if por_organizacion is None else _quien_mas(por_organizacion, organizaciones)
        ),
        usuarios=None if por_usuario is None else _quien_mas(por_usuario, usuarios),
        # Solo se restan las personas: lo de una organización ya va en quien la usó.
        trabajos_automaticos_hoy_usd=(
            max(0.0, gasto.hoy - sum(por_usuario.values()))
            if gasto and por_usuario is not None
            else None
        ),
        modelos=[
            _modelo_de("etiquetado", settings.LLM_TECH_LABELING_MODEL, filas),
            _modelo_de("fichas", settings.PLIEGO_FACTS_MODEL, filas),
        ],
    )
