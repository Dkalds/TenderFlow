"""DTOs y materialización de resultados del opportunity scoring."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from services.analytics._scoring_core import _Puntuaciones, _ScoringContext
from services.analytics.scoring_signals import ORIGEN_DESCONOCIDO, SIGNAL_ERROR
from shared.identidad_placsp import expediente_natural


class ScoringFilters(BaseModel):
    """Query filters for scoring."""

    min_score: int = 0
    limit: int = 50
    band: str | None = None
    # El filtro se aplica en SQL, sobre el universo puntuable, y no en el
    # cliente sobre el top-N ya cortado (ADR-014, invariante 1).
    tecnologia: str | None = None
    # Page-aligned mode: cuando viene, se puntúan EXACTAMENTE esas licitaciones
    # (las filas visibles del listado) y se ignoran min_score/band/limit. El
    # listado paginado/ordenado/filtrado decide qué ids; el scoring solo se alinea.
    ids: list[str] | None = None
    # Saca del ranking lo que el usuario ya descartó, ANTES de ordenar y cortar,
    # para que el top-N se rellene con las siguientes. Opt-in: solo el Radar lo pide.
    exclude_dismissed: bool = False
    # Excluye las señales marcadas como ``no_elegible`` para la organización
    # activa (basados en marco sin admisión o solvencia oficial inalcanzable).
    solo_elegibles: bool = False
    # Solo lo que casa con las reglas activas de quien mira y aún no tiene
    # oportunidad: el carril «Por triar» de la Agenda, puntuado. Necesita
    # usuario y organización; se ignora en modo ids.
    de_mis_alertas: bool = False


class ScoredOpportunity(BaseModel):
    """Single scored opportunity."""

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    tecnologia: str | None = None
    fecha_publicacion: str | None = None
    cpv: str | None = None
    ccaa: str | None = None
    ml_tech_principal: str | None = None
    url: str | None = None
    fuente: str | None = None
    estado: str | None = None
    # Campos ADITIVOS (F1.7): código CODICE crudo; la etiqueta legible sale de
    # `GET /meta/filters` para que el Radar no guarde su propia copia.
    procedimiento: str | None = None
    tramitacion: str | None = None
    score: int
    band: str
    risk_flags: list[str] = Field(default_factory=list)
    desglose: dict[str, float] = Field(default_factory=dict)
    # Campo ADITIVO: puntos máximos de cada dimensión con el perfil de quien
    # mira. Sin él, «Importe 24» no dice si es el tope o la mitad.
    pesos: dict[str, int] = Field(default_factory=dict)
    # Campo ADITIVO (F1.3): el mismo cálculo en castellano, tres o cuatro
    # frases. Se genera en backend con plantillas —sin LLM— para que la
    # consola no tenga que interpretar el desglose por su cuenta y para que
    # las frases sean idénticas en la tarjeta, el inspector y el PDF.
    explicacion: list[str] = Field(default_factory=list)
    #: Señal de elegibilidad frente a los NIFs y capacidad de la organización
    #: (acuerdo marco/SDA y solvencia económica oficial). Nunca afirma
    #: ``no_elegible`` sin evidencia comprobable (ADR-014).
    elegibilidad: Literal["sin_impedimentos", "revisar", "no_elegible", "desconocido"] | None = None
    motivos_inelegibilidad: list[str] = Field(default_factory=list)
    expediente: str | None = None

    @model_validator(mode="after")
    def _expediente_desde_id(self) -> ScoredOpportunity:
        if self.expediente is None:
            self.expediente = expediente_natural(self.id_externo)
        return self


class ScoringSignalsHealth(BaseModel):
    """De qué estaba hecho el score de esta respuesta.

    Una señal caída y una señal sin datos producen el mismo resultado —todas
    las filas neutrales en esa dimensión— y hasta ahora eso no se distinguía
    de un score sano desde fuera: la señal de margen estuvo muerta semanas
    porque su query fallaba y el ``except`` devolvía stats vacías. Que el
    estado viaje con los datos es lo que convierte esa avería en algo visible
    en la UI en vez de en un ranking silenciosamente peor.
    """

    competencia: str = Field(description="ok | vacia | error")
    margen: str = Field(description="ok | vacia | error")
    margen_origen: str = Field(
        default="desconocido",
        description="modelo | baseline | mixto | sin_predicciones | desconocido",
    )
    percentiles_fuente: str = Field(description="universo_vivo | global | lote_local | sin_datos")
    afinidad_metodo: str = Field(
        description="semantic_embeddings | keyword_cpv_fallback | unavailable"
    )
    afinidad_origen: str = Field(
        default="ninguno",
        description="perfil | organizacion | ninguno",
    )
    senal_tecnica: str = Field(default="ok", description="ok | error")
    perfil: str = Field(default="ok", description="ok | error")
    anulacion_organo: str = Field(default="ok", description="ok | apagada | error")


class ScoringResult(BaseModel):
    """Combined scoring response."""

    opportunities: list[ScoredOpportunity] = Field(default_factory=list)
    total_scored: int = Field(
        default=0,
        description=(
            "Oportunidades que pasaron los filtros, antes del truncado a `limit`. "
            "Puede ser mayor que len(opportunities)."
        ),
    )
    signals: ScoringSignalsHealth | None = None
    reglas_activas: int | None = Field(
        default=None,
        description=(
            "Con `de_mis_alertas`, cuantas reglas activas se han evaluado: 0 dice que no hay "
            "alertas, no que este todo revisado. null sin ese filtro."
        ),
    )


class ScoringPreviewItem(BaseModel):
    """Una oportunidad en la vista previa de un perfil que aún no se ha guardado.

    Lleva las dos puntuaciones a la vez —la del perfil de prueba y la del
    guardado— porque lo que el usuario necesita ver es el salto, y calcularlo
    en el cliente con dos peticiones compararía dos universos distintos si
    entre una y otra entrara una ingesta.
    """

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    score: int = Field(description="Score con el perfil de prueba.")
    band: str = Field(description="Banda con el perfil de prueba.")
    posicion: int = Field(ge=1, description="Puesto con el perfil de prueba; 1 es la primera.")
    score_actual: int = Field(description="Score con el perfil guardado (o los pesos globales).")
    posicion_actual: int = Field(ge=1, description="Puesto con el perfil guardado.")


class ScoringPreview(BaseModel):
    """Cómo quedaría el Radar con un perfil de prueba, frente a cómo está hoy."""

    opportunities: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description="Las primeras con el perfil de prueba, en ese orden.",
    )
    salen: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description=(
            "Las que hoy están entre las primeras y con el perfil de prueba dejan de "
            "estarlo, en su orden actual."
        ),
    )
    total_scored: int = Field(default=0, description="Tamaño del universo puntuado.")
    afinidad_origen: str = Field(
        default="ninguno",
        description="Con qué se comparó la afinidad de la prueba: perfil | organizacion | ninguno",
    )


ElegibilidadEstado = Literal["sin_impedimentos", "revisar", "no_elegible", "desconocido"]


def _oportunidades(
    df: pd.DataFrame,
    puntuaciones: _Puntuaciones,
    seleccion: npt.NDArray[np.intp],
    *,
    elegibilidad_por_id: dict[str, tuple[ElegibilidadEstado, list[str]]] | None = None,
) -> list[ScoredOpportunity]:
    """Los ``ScoredOpportunity`` de las filas ``seleccion`` (posiciones), en ese orden.

    La máscara de presencia es ``Series.notna``, que aplica a cada celda la
    misma comprobación que ``pd.notna``. Es obligatoria: los NULL de Postgres
    llegan como NaN de pandas, que Pydantic rechazaría contra ``str | None``.
    """
    posiciones: list[int] = seleccion.tolist()
    filas = df.iloc[posiciones]

    # Any: celdas crudas de pandas; el tipo lo valida Pydantic al construir el modelo.
    def columna(nombre: str) -> tuple[list[Any], list[bool]]:
        if nombre not in filas.columns:
            return [None] * len(posiciones), [False] * len(posiciones)
        serie = filas[nombre]
        return serie.tolist(), serie.notna().tolist()

    def texto(nombre: str) -> list[str | None]:
        valores, presentes = columna(nombre)
        return [
            str(valor) if presente else None
            for valor, presente in zip(valores, presentes, strict=True)
        ]

    titulos, hay_titulo = columna("titulo")
    organos, hay_organo = columna("organo_contratacion")
    importes, hay_importe = columna("importe")
    fecha_limite = texto("fecha_limite")
    tecnologia = texto("tecnologia")
    fecha_publicacion = texto("fecha_publicacion")
    cpv = texto("cpv")
    ccaa = texto("ccaa")
    ml_tech_principal = texto("ml_tech_principal")
    url = texto("url")
    fuente = texto("fuente")
    estado = texto("estado")
    procedimiento = texto("procedimiento")
    tramitacion = texto("tramitacion")

    oportunidades: list[ScoredOpportunity] = []
    mapa_eleg = elegibilidad_por_id or {}
    for k, i in enumerate(posiciones):
        fila = puntuaciones.fila(i)
        id_ext = puntuaciones.ids[i]
        estado_eleg, motivos_eleg = mapa_eleg.get(id_ext, ("desconocido", []))
        banda = fila.band
        flags = list(fila.flags)
        explicacion = list(fila.explicacion)
        if estado_eleg == "no_elegible":
            if "no_elegible" not in flags:
                flags.append("no_elegible")
            # Nunca presentar como «Caliente» un expediente en el que la
            # organización no puede concurrir por marco o solvencia oficial.
            if banda == "Caliente":
                banda = "Atractiva" if fila.score >= 50 else "Tibia"
            explicacion = [*motivos_eleg, *explicacion]
        oportunidades.append(
            ScoredOpportunity(
                id_externo=id_ext,
                titulo=titulos[k] if hay_titulo[k] else None,
                organo_contratacion=organos[k] if hay_organo[k] else None,
                # Un 0 lleva `sin_importe`: enseñarlo como «0 €» lo contradiría.
                importe=float(importes[k]) if hay_importe[k] and float(importes[k]) > 0 else None,
                fecha_limite=fecha_limite[k],
                tecnologia=tecnologia[k],
                fecha_publicacion=fecha_publicacion[k],
                cpv=cpv[k],
                ccaa=ccaa[k],
                ml_tech_principal=ml_tech_principal[k],
                url=url[k],
                fuente=fuente[k],
                estado=estado[k],
                procedimiento=procedimiento[k],
                tramitacion=tramitacion[k],
                score=fila.score,
                band=banda,
                risk_flags=flags,
                desglose=fila.desglose,
                pesos=puntuaciones.pesos,
                explicacion=explicacion,
                elegibilidad=estado_eleg,
                motivos_inelegibilidad=motivos_eleg,
            )
        )
    return oportunidades


def _build_signals_health(ctx: _ScoringContext, profile_status: str) -> ScoringSignalsHealth:
    """Resumen de salud de las señales que alimentaron una pasada de scoring."""
    return ScoringSignalsHealth(
        competencia=ctx.competencia_stats.status,
        margen=ctx.margen_stats.status,
        margen_origen=(
            ctx.margen_stats.origen
            if ctx.margen_stats.status != SIGNAL_ERROR
            else ORIGEN_DESCONOCIDO
        ),
        percentiles_fuente=ctx.percentiles_fuente,
        afinidad_metodo=ctx.affinity_method,
        afinidad_origen=ctx.affinity_origen,
        senal_tecnica="error" if ctx.tech_signal is None else "ok",
        perfil=profile_status,
        anulacion_organo=(
            "apagada"
            if ctx.penalizacion_anulacion <= 0
            else "error"
            if ctx.tasas_anulacion is None
            else "ok"
        ),
    )
