"""Go/no-go de una oportunidad: pesos y puntuación (C6.4, D30).

Se llama `go_no_go_puntuacion` y no `go_no_go` porque ese nombre ya lo ocupa el
contraste entre la ficha del pliego y la capacidad declarada (S2.3): son dos
cosas distintas que se leen en la misma pestaña, y compartir módulo haría que
un cambio en una arrastrase a la otra.

El criterio de cálculo vive en `shared/go_no_go_template.py` y el SQL en
`db/repositories/go_no_go.py`. Aquí, quién puede qué.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from db.connection import lecturas_agrupadas
from db.repositories.go_no_go import GoNoGoRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from services.organizations import (
    OrganizationPermissionError,
    alcance_resuelto,
)
from services.pursuits import PursuitNotFoundError
from shared import go_no_go_template as plantilla
from shared.audit_events import GO_NO_GO_WEIGHTS_UPDATED

_repo = GoNoGoRepository()
_pursuits = PursuitRepository()
_organizaciones = OrganizationRepository()

#: Los pesos son configuración de la organización, no de una oportunidad: los
#: mueve quien responde de cómo decide el equipo.
_ROLES_PESOS = frozenset({"owner", "admin"})


#: Dónde vive el corte, dentro de ``organizations.settings_json``.
_CLAVE_UMBRAL = "umbral_go_no_go"
#: Con cuántas ofertas se ensaya un cambio. shortcut: a partir de ahí el efecto
#: es parcial; paginarlo si un equipo tiene más de cien por decidir a la vez.
_MAX_OFERTAS_EFECTO = 100
_DECIDIDAS_O_CERRADAS = ("preparing", "submitted", "won", "lost", "withdrawn")


class OfertaEfecto(BaseModel):
    """Una oferta por decidir, puntuada con los pesos que se están ensayando."""

    pursuit_id: int
    titulo: str
    organo: str | None = None
    #: ``None``: nadie la ha puntuado todavía.
    total: float | None = None
    pasa: bool = False
    criterios_puntuados: int = 0


class EfectoPesos(BaseModel):
    """Qué pasaría con las ofertas por decidir si se guardaran estos pesos."""

    umbral: float
    #: Las puntuadas primero, de mayor a menor; detrás, las que nadie ha puntuado.
    ofertas: list[OfertaEfecto]
    puntuadas: int
    pasan: int
    #: Hay más ofertas por decidir de las que se ensayan.
    truncado: bool = False


def _umbral(organization_id: int) -> float:
    guardado = _organizaciones.get_settings(organization_id).get(_CLAVE_UMBRAL)
    # Es JSON libre: un valor que no sea un número dentro de la escala no manda.
    if isinstance(guardado, int | float) and (
        plantilla.PUNTUACION_MIN <= guardado <= plantilla.PUNTUACION_MAX
    ):
        return float(guardado)
    return plantilla.UMBRAL_DEFECTO


def efecto(
    user_id: int,
    pesos: dict[str, float],
    umbral: float | None = None,
    *,
    organization_id: int | None = None,
) -> EfectoPesos:
    """Aplica unos pesos **sin guardarlos** a las ofertas que siguen por decidir."""
    with (
        alcance_resuelto(user_id, organization_id) as (resolved_id, _role),
        lecturas_agrupadas(),
    ):
        filas, hay = _pursuits.list_scoped(
            resolved_id, excluir_estados=_DECIDIDAS_O_CERRADAS, limit=_MAX_OFERTAS_EFECTO
        )
        abiertas = [f for f in filas if f["decision"] == "pending"]
        puntuaciones = _repo.puntuaciones_de(resolved_id, [f["id"] for f in abiertas])
        # El mismo suelo que al guardar (``GoNoGoRepository.guardar_pesos``).
        efectivos = _repo.pesos(resolved_id) | {c: max(0.0, peso) for c, peso in pesos.items()}
        corte = _umbral(resolved_id) if umbral is None else umbral

    ofertas: list[OfertaEfecto] = []
    for fila in abiertas:
        resultado = plantilla.calcular(puntuaciones.get(fila["id"], {}), efectivos, umbral=corte)
        puntuada = resultado.criterios_puntuados > 0
        ofertas.append(
            OfertaEfecto(
                pursuit_id=fila["id"],
                titulo=fila["tender_title"],
                organo=fila["tender_organo"],
                total=round(resultado.total, 2) if puntuada else None,
                pasa=resultado.recomendacion == "go",
                criterios_puntuados=resultado.criterios_puntuados,
            )
        )
    ofertas.sort(key=lambda o: (o.total is None, -(o.total or 0.0), o.titulo))
    return EfectoPesos(
        umbral=corte,
        ofertas=ofertas,
        puntuadas=sum(o.total is not None for o in ofertas),
        pasan=sum(o.pasa for o in ofertas),
        truncado=hay > len(filas),
    )


def get_weights(user_id: int, *, organization_id: int | None = None) -> dict[str, Any]:
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _role):
        guardados = _repo.pesos(resolved_id)
        return {
            "organization_id": resolved_id,
            "umbral": _umbral(resolved_id),
            "criterios": [
                {
                    "criterio": c,
                    "etiqueta": plantilla.ETIQUETAS[c],
                    "peso": plantilla.normalizar_pesos(guardados)[c],
                    "invertido": c == plantilla.CRITERIO_INVERTIDO,
                }
                for c in plantilla.CRITERIOS
            ],
        }


def set_weights(
    user_id: int,
    pesos: dict[str, float],
    umbral: float | None = None,
    *,
    organization_id: int | None = None,
) -> dict[str, Any]:
    """Guarda los pesos y, si viene, el corte. Solo owner/admin, y queda auditado."""
    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, role):
        if role not in _ROLES_PESOS:
            raise OrganizationPermissionError(
                "Solo un owner o admin puede cambiar los pesos de la plantilla."
            )
        _repo.guardar_pesos(resolved_id, pesos)
        if umbral is not None:
            _organizaciones.update_settings(resolved_id, {_CLAVE_UMBRAL: umbral})
        _auditar(resolved_id, user_id, pesos, umbral)
        return get_weights(user_id, organization_id=resolved_id)


def get_score(
    user_id: int, pursuit_id: int, *, organization_id: int | None = None
) -> dict[str, Any]:
    """Puntuaciones de la oportunidad más el total ponderado y su recomendación."""
    with (
        alcance_resuelto(user_id, organization_id) as (resolved_id, _role),
        lecturas_agrupadas(),
    ):
        pursuit = _pursuits.get(resolved_id, pursuit_id)
        if pursuit is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")

        filas = _repo.puntuaciones(resolved_id, pursuit_id)
        puntuaciones = {str(f["criterio"]): int(f["puntuacion"]) for f in filas}
        resultado = plantilla.calcular(
            puntuaciones, _repo.pesos(resolved_id), umbral=_umbral(resolved_id)
        )
        return {
            "pursuit_id": pursuit_id,
            "organization_id": resolved_id,
            "criterios": [
                {
                    "criterio": c,
                    "etiqueta": plantilla.ETIQUETAS[c],
                    "invertido": c == plantilla.CRITERIO_INVERTIDO,
                    **next(
                        (
                            {
                                "puntuacion": int(f["puntuacion"]),
                                "motivo": f.get("motivo"),
                                "author_name": f.get("author_name"),
                            }
                            for f in filas
                            if str(f["criterio"]) == c
                        ),
                        {"puntuacion": None, "motivo": None, "author_name": None},
                    ),
                }
                for c in plantilla.CRITERIOS
            ],
            **resultado.as_dict(),
            # La decisión ya tomada, para que la UI pueda señalar la discrepancia sin
            # una segunda petición.
            "decision": pursuit.get("decision"),
            "discrepa": plantilla.discrepa(pursuit.get("decision"), resultado),
        }


def set_score(
    user_id: int,
    pursuit_id: int,
    *,
    criterio: str,
    puntuacion: int,
    motivo: str | None = None,
    organization_id: int | None = None,
) -> dict[str, Any]:
    """Puntúa un criterio. Cualquier miembro con permiso de escritura puede.

    Puntuar **no** es decidir: la plantilla informa y la decisión sigue siendo
    de quien la toma. Reservarla a owner/admin convertiría un instrumento de
    deliberación en un trámite de aprobación.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _role):
        if not _repo.puntuar(
            organization_id=resolved_id,
            pursuit_id=pursuit_id,
            criterio=criterio,
            puntuacion=puntuacion,
            motivo=motivo,
            author_user_id=user_id,
        ):
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return get_score(user_id, pursuit_id, organization_id=resolved_id)


def _auditar(
    organization_id: int, user_id: int, pesos: dict[str, float], umbral: float | None
) -> None:
    from db.audit import log_event

    detalle: dict[str, object] = {
        "pesos": {k: float(v) for k, v in pesos.items() if k in plantilla.CRITERIOS}
    }
    if umbral is not None:
        detalle["umbral"] = umbral
    log_event(
        event_type=GO_NO_GO_WEIGHTS_UPDATED,
        actor=f"user:{user_id}",
        resource=f"organization:{organization_id}",
        detail=detalle,
    )
