"""A quién ofrecerte como subcontrata: lo grande de tu perfil que acaba de ganar otra empresa.

Es para ti con la regla de «Para ti» (:func:`services.analytics.para_ti.clasificar`) menos
el importe: lo que te queda grande para ir de principal es justo lo que interesa aquí.

No se ordena por «esta empresa no es especialista»: con las tecnologías que constan de cada
contrato, T-Systems no lo sería en SAP (23 de sus 411, medido el 2027-01-02).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from db.connection import lecturas_agrupadas
from db.repositories import subcontratas as repo
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from db.repositories.user_profiles import get_user_profile
from services.analytics._scoring_core import ScoringProfile
from services.analytics.para_ti import clasificar
from services.pursuit_awards import identidad_fiscal
from services.rag.ficha_vigente import fichas_vigentes
from shared.dto import AdjudicacionSubcontrata, BandejaSubcontratas

#: Lo que ha ganado la empresa en el expediente. Se enseña en pantalla.
IMPORTE_MINIMO = 300_000.0
#: Pasado ese tiempo, el equipo del contrato suele estar montado.
DIAS = 90

_fichas = TenderFactSheetsRepository()


def _segun_pliego(ids: list[str]) -> dict[str, str]:
    """Lo leído en el pliego de cada expediente, sin lo que contradice su propia cita."""
    return {
        lic: " · ".join(dato.description for dato in ficha.facts.subcontracting)
        for lic, ficha in fichas_vigentes(_fichas.get_many(ids)).items()
        if ficha.facts is not None and ficha.facts.subcontracting
    }


@lecturas_agrupadas()
def bandeja(organization_id: int, user_id: int, *, limit: int) -> BandejaSubcontratas:
    """Contratos de tu perfil de más de :data:`IMPORTE_MINIMO` ganados por otra empresa."""
    guardado = get_user_profile(organization_id, user_id=user_id) or {}
    perfil = ScoringProfile(
        afinidad_keywords=guardado.get("afinidad_keywords"),
        cpvs=guardado.get("cpvs"),
        ccaa=guardado.get("ccaa"),
        excluidas=guardado.get("excluidas"),
    )
    terminos = len(perfil.afinidad_keywords or ()) + len(perfil.cpvs or ())
    identidad = identidad_fiscal(organization_id)
    filas: list[repo.FilaAdjudicacionGrande] = []
    if terminos:
        hoy = datetime.now(UTC).date()
        filas = repo.adjudicaciones_grandes(
            desde=hoy - timedelta(days=DIAS),
            hasta=hoy,
            importe_minimo=IMPORTE_MINIMO,
            empresas_propias=identidad.empresa_ids,
            nifs_propios=identidad.nifs,
        )
    if filas:
        para_ti = clasificar(pd.DataFrame(filas), perfil).para_ti
        filas = [fila for fila, encaja in zip(filas, para_ti, strict=True) if encaja]
    visibles = filas[:limit]
    pliegos = _segun_pliego(sorted({fila["id_externo"] for fila in visibles}))
    return BandejaSubcontratas(
        items=[
            AdjudicacionSubcontrata(
                id_externo=fila["id_externo"],
                titulo=fila["titulo"],
                organo_contratacion=fila["organo_contratacion"],
                ccaa=fila["ccaa"],
                empresa=fila["empresa"],
                empresa_id=fila["empresa_id"],
                es_ute=fila["es_ute"],
                importe=fila["importe"],
                fecha_adjudicacion=fila["fecha_adjudicacion"],
                duracion_valor=fila["duracion_valor"],
                duracion_unidad=fila["duracion_unidad"],
                segun_anuncio=fila["subcontratacion"],
                segun_pliego=pliegos.get(fila["id_externo"]),
            )
            for fila in visibles
        ],
        total=len(filas),
        terminos_perfil=terminos,
        identidad_conocida=identidad.conocida,
        importe_minimo=IMPORTE_MINIMO,
        dias=DIAS,
    )
