"""Por qué una licitación concreta es para ti o no, y qué cambio haría que lo fuera."""

from __future__ import annotations

from collections.abc import Sequence

from services.analytics._scoring_models import ScoredOpportunity
from services.analytics.para_ti import Encaje, Matriz, clasificar, con_terminos
from services.analytics.scoring import ScoringProfile, fuera_de_la_bandeja, puntuar_una
from services.perfil.modelos import ArregloDelPerfil, EncajeLicitacion
from services.perfil.vocabulario import VOCABULARIO, paso_por_debajo, paso_por_encima


def encaje_de(
    licitacion_id: str, perfil: ScoringProfile, *, user_id: int, organization_id: int
) -> EncajeLicitacion | None:
    """Cómo queda ``licitacion_id`` con ``perfil``; ``None`` si no existe."""
    puntuada = puntuar_una(licitacion_id, perfil, organization_id=organization_id)
    if puntuada is None:
        return None
    df, oportunidad = puntuada
    encaje = clasificar(df, perfil)
    return EncajeLicitacion(
        **oportunidad.model_dump(
            include=set(EncajeLicitacion.model_fields) & set(type(oportunidad).model_fields)
        ),
        encaje=encaje.estados[0],
        palabras=_las_que_tocan(encaje.palabras, encaje.con_palabra),
        cpvs=_las_que_tocan(encaje.cpvs, encaje.con_cpv),
        excluida=next(iter(_las_que_tocan(encaje.excluidas, encaje.con_excluida)), None),
        arreglo=_arreglo(encaje, oportunidad),
        fuera=fuera_de_la_bandeja(licitacion_id, user_id=user_id, organization_id=organization_id),
    )


def _las_que_tocan(terminos: Sequence[str], matriz: Matriz) -> list[str]:
    return [t for t, toca in zip(terminos, matriz[0].tolist(), strict=True) if toca]


def _arreglo(encaje: Encaje, o: ScoredOpportunity) -> ArregloDelPerfil | None:
    estado = encaje.estados[0]
    if estado == "excluida":
        quita = _las_que_tocan(encaje.excluidas, encaje.con_excluida)[0]
        return ArregloDelPerfil(campo="excluida", valor=quita)
    if estado == "zona":
        return ArregloDelPerfil(campo="ccaa", valor=o.ccaa)
    if estado == "importe_max" and o.importe is not None:
        return ArregloDelPerfil(campo="importe_max", valor=paso_por_encima(o.importe))
    if estado == "importe_min" and o.importe is not None:
        return ArregloDelPerfil(campo="importe_min", valor=paso_por_debajo(o.importe))
    if estado == "sin_coincidencia":
        lleva = _las_que_tocan(VOCABULARIO, con_terminos([o.titulo or ""], VOCABULARIO))
        if lleva:
            return ArregloDelPerfil(campo="palabra", valor=lleva[0])
        codigo = (o.cpv or "")[:8]
        if len(codigo) == 8 and codigo.isdigit():
            return ArregloDelPerfil(campo="cpv", valor=codigo)
    return None
