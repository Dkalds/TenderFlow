"""Cierre asistido: avisar cuando un expediente con oportunidad abierta ya se adjudicó.

Hasta 2026-09 ganada, perdida e importe adjudicado se tecleaban a mano aunque
la ingesta ya traía adjudicatario, importe y número de ofertas del mismo
expediente: el win rate dependía de que alguien se acordase de volver a la
ficha. Este job cierra ese hueco por la vía honesta —avisa, no decide—: escribe
un ``adjudicacion.detectada`` en el outbox para la persona responsable (o toda
la organización si no la hay), el despachador lo reparte a la campana y a los
webhooks, y la ficha de la oportunidad propone el cierre con los datos
publicados.
Quién ganó lo confirma una persona: el sistema no conoce el NIF de la
organización y adivinarlo sería fabricar el dato que las métricas de producto
existen para medir.

Idempotente: un evento por oportunidad (``open_with_award_rows`` descarta las que
ya lo tienen en ``domain_events``), y la campana deduplica además por
``(user_id, licitacion_id, type)`` (v162), así que lo avisado antes de pasar al
outbox no se vuelve a avisar.

**Desde S2.1 el sistema sí conoce el NIF de la organización** (tabla
``organization_nifs``), así que la ficha ya no llega en blanco: propone
``won``/``lost`` preseleccionado (:func:`sugerir_resultado`) y quien confirma
sigue siendo una persona. La misma identidad fiscal, resuelta contra el maestro
de empresas, es la que permite que «contra quién» no cuente a la propia
organización entre sus competidores (:meth:`IdentidadFiscal.reconoce`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from db.events import append_domain_event
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import OpenWithAwardRow, PursuitRepository
from observability.logging import get_logger
from services.normalization import normalize_nif
from shared.dto import PursuitAdjudicatario
from shared.numeric import formatear_euros

log = get_logger(__name__)

# Tipo y agregado van también, literales, en el SQL de `open_with_award_rows`.
EVENTO = "adjudicacion.detectada"
_AGREGADO = "pursuit"
_AVISO_TITULO = "Adjudicación publicada"
_MAX_TITULO = 80

_nif_repo = OrganizationNifRepository()


@dataclass(frozen=True)
class IdentidadFiscal:
    """Quién es una organización a efectos de contratación pública.

    Dos claves y no una: el NIF es lo que publica la fuente en cada
    adjudicación, y el ``empresa_id`` es cómo agrupa la analítica competitiva
    —que resuelve grupos, UTEs y variantes de nombre—. Comparar solo por NIF
    dejaría a la propia organización dentro de su lista de competidores en
    cuanto la fuente publicara una variante; comparar solo por ``empresa_id``
    fallaría con la organización que aún no ha ganado nada y por tanto no está
    en el maestro.
    """

    nifs: frozenset[str] = frozenset()
    empresa_ids: frozenset[int] = frozenset()

    @property
    def conocida(self) -> bool:
        """``False`` si la organización no ha declarado ningún NIF."""
        return bool(self.nifs)

    def reconoce(
        self,
        *,
        nifs: Iterable[str | None] = (),
        empresa_ids: Iterable[int | None] = (),
    ) -> bool:
        """¿Alguna de esas identidades es la de esta organización?"""
        for nif in nifs:
            normalizado = normalize_nif(nif)
            if normalizado is not None and normalizado in self.nifs:
                return True
        return any(
            empresa_id is not None and int(empresa_id) in self.empresa_ids
            for empresa_id in empresa_ids
        )


def identidad_fiscal(organization_id: int) -> IdentidadFiscal:
    """Lee la identidad fiscal declarada por la organización."""
    nifs = {
        normalizado
        for nif in _nif_repo.nifs(organization_id)
        if (normalizado := normalize_nif(nif)) is not None
    }
    return IdentidadFiscal(
        nifs=frozenset(nifs),
        empresa_ids=frozenset(_nif_repo.empresa_ids(organization_id)),
    )


def identidad_fiscal_o_vacia(organization_id: int | None, *, evento: str) -> IdentidadFiscal:
    """:func:`identidad_fiscal`, o una vacía sin organización o si falla la lectura.

    Nunca lanza: acompaña a una ficha que sigue siendo útil sin saber quiénes
    somos. Con la vacía no se propone resultado ni se excluye a la propia
    organización de sus rivales, así que el fallo deja traza como ``evento``.
    """
    if organization_id is None:
        return IdentidadFiscal()
    try:
        return identidad_fiscal(organization_id)
    except Exception as exc:
        log.warning(evento, error=str(exc)[:200])
        return IdentidadFiscal()


def sugerir_resultado(
    adjudicatarios: Sequence[PursuitAdjudicatario],
    identidad: IdentidadFiscal,
) -> Literal["won", "lost"] | None:
    """Qué resultado proponer para una adjudicación ya publicada.

    ``None`` significa «no lo sé», nunca «no ganó». Sale así en los dos casos
    en los que afirmar cualquier cosa sería inventar: la organización no ha
    declarado ningún NIF, o la fuente no publicó el del adjudicatario. Solo
    con NIF a los dos lados se puede decir ``lost`` con fundamento.
    """
    if not identidad.conocida:
        return None
    publicados = [
        normalizado
        for adjudicatario in adjudicatarios
        if (normalizado := normalize_nif(adjudicatario.nif)) is not None
    ]
    if not publicados:
        return None
    if any(nif in identidad.nifs for nif in publicados):
        return "won"
    return "lost"


def _adjudicado_por_lote(
    adjudicatarios: Sequence[PursuitAdjudicatario],
) -> list[tuple[int | None, float | None]]:
    """Los importes distintos de cada lote.

    Distintos porque una UTE publica una fila por miembro con el importe
    íntegro: la misma regla que ``db.repositories.modificaciones.adjudicado_por_lote``.
    """
    return list(dict.fromkeys((a.lote_id, a.importe_adjudicado) for a in adjudicatarios))


def total_adjudicado(adjudicatarios: Sequence[PursuitAdjudicatario]) -> float | None:
    """Lo adjudicado en total, sin repetir una UTE por miembro."""
    importes = [importe for _lote, importe in _adjudicado_por_lote(adjudicatarios) if importe]
    return sum(importes) if importes else None


def sugerir_importe(
    adjudicatarios: Sequence[PursuitAdjudicatario],
    identidad: IdentidadFiscal,
) -> float | None:
    """El importe que registrar si la oportunidad se cierra como ganada.

    Lo adjudicado a la organización. Si no se la reconoce, el de la adjudicación
    solo cuando hay una: con varias no se sabe cuál es la suya y sumar las
    ajenas inventaría el importe del contrato.
    """
    propias = [a for a in adjudicatarios if identidad.reconoce(nifs=[a.nif])]
    if not propias and len(_adjudicado_por_lote(adjudicatarios)) > 1:
        return None
    return total_adjudicado(propias or adjudicatarios)


def _destinatarios(row: OpenWithAwardRow) -> list[int]:
    """``user_id`` de quien debe enterarse: el responsable, o el equipo activo.

    La alerta se teclea por ``user_id`` (v162), así que el correo ya no hace
    falta para escribirla; sigue decidiendo *a quién*: una cuenta sin correo
    es una cuenta anonimizada por GDPR, y avisarla sería escribir a nadie.
    Un responsable que salió del equipo o tiene la cuenta de baja cuenta como si
    no lo hubiera.
    """
    repo = OrganizationRepository()
    organization_id = int(row["organization_id"])
    dentro = {uid for org, uid in repo.membresias_con_cuenta_activa() if org == organization_id}
    miembros = repo.list_members(organization_id)
    equipo = [int(m["user_id"]) for m in miembros if m["user_id"] in dentro and m.get("email")]
    responsable = row.get("responsible_user_id")
    return [responsable] if responsable in equipo else equipo


def build_notification(row: OpenWithAwardRow) -> tuple[str, str]:
    """Título y cuerpo de la alerta a partir de una fila de ``open_with_award_rows``."""
    titulo = str(row.get("titulo") or row.get("licitacion_id") or "")[:_MAX_TITULO]
    adjudicatarios = str(row.get("adjudicatarios") or "").strip() or "adjudicatario no publicado"
    importe = row.get("importe_total")
    detalle = f"Adjudicado a {adjudicatarios}"
    if importe is not None:
        detalle += f" por {formatear_euros(importe)}"
    return (
        f"{_AVISO_TITULO}: {titulo}",
        f"{detalle}. Cierra la oportunidad con el resultado real desde su ficha.",
    )


def notify_detected_awards(*, limit: int = 500) -> int:
    """Emite los ``adjudicacion.detectada`` pendientes. Devuelve cuántos escribió."""
    rows = PursuitRepository().open_with_award_rows(limit=limit)
    emitidos = 0
    for row in rows:
        pursuit_id = int(row["pursuit_id"])
        organization_id = int(row["organization_id"])
        try:
            _titulo, cuerpo = build_notification(row)
            append_domain_event(
                EVENTO,
                pursuit_id,
                _AGREGADO,
                {
                    "id_externo": str(row["licitacion_id"]),
                    "licitacion_id": str(row["licitacion_id"]),
                    "pursuit_id": pursuit_id,
                    "organization_id": organization_id,
                    "titulo": str(row.get("titulo") or row.get("licitacion_id") or "")[
                        :_MAX_TITULO
                    ],
                    "aviso_titulo": _AVISO_TITULO,
                    "detalle": cuerpo,
                    "adjudicatarios": row.get("adjudicatarios"),
                    "importe_total": row.get("importe_total"),
                    "seguidores": [
                        {"user_id": user_id, "organization_id": organization_id}
                        for user_id in _destinatarios(row)
                    ],
                },
                organization_id=organization_id,
            )
        except Exception as exc:
            log.warning(
                "pursuit_award_event_failed",
                pursuit_id=pursuit_id,
                error=str(exc)[:200],
            )
            continue
        emitidos += 1
    if emitidos:
        log.info("pursuit_awards_emitted", pursuits=len(rows), eventos=emitidos)
    return emitidos
