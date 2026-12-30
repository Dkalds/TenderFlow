"""Enlaces de solo lectura revocables para compartir la vista de comité (CU-40).

Reglas no negociables:
- El token en claro se devuelve una sola vez al crearse; en BD solo vive su
  hash SHA-256 (``pursuit_share_links.token_hash``).
- El dossier compartido **nunca** expone costes de ejecución, márgenes,
  comentarios internos ni adjuntos privados (invariante de CU-44).
- Un enlace caducado, revocado o inexistente devuelve ``None`` (la ruta
  responde 404 sin filtrar si el enlace existió).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from db.connection import lecturas_agrupadas
from db.repositories.pursuit_share_links import PursuitShareLinksRepository, ShareLinkRow
from db.repositories.pursuits import PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.go_no_go import evaluate
from services.organizations import alcance_resuelto
from services.pursuits_reglas import PursuitNotFoundError
from shared.dates import fecha_de_plazo, hoy_peninsular
from shared.dto import OrganizationCapabilities
from shared.tenant_context import tenant_scope
from shared.tender_facts import TenderFactSheetRecord

_repo = PursuitShareLinksRepository()
_pursuit_repo = PursuitRepository()
_sheets_repo = TenderFactSheetsRepository()

MAX_DIAS_VALIDEZ = 30
DEFAULT_DIAS_VALIDEZ = 7


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class EnlaceCompartidoOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    pursuit_id: int
    etiqueta: str | None = None
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    activo: bool


class EnlaceCompartidoCreado(EnlaceCompartidoOut):
    #: Solo se devuelve en la respuesta de creación; nunca se vuelve a leer.
    token: str
    path: str


class ResumenFamiliaCompartida(BaseModel):
    model_config = ConfigDict(extra="forbid")

    etiqueta: str
    veredicto: str
    cumple: int
    no_cumple: int
    desconocido: int


class DossierCompartido(BaseModel):
    """Proyección estricta de solo lectura para comité / socios de UTE.

    Excluye deliberadamente ``pursuit_cost_lines``, márgenes, costes de
    preventa, comentarios internos y adjuntos (CU-44).
    """

    model_config = ConfigDict(extra="forbid")

    etiqueta: str | None = None
    expires_at: datetime
    licitacion_id: str
    titulo: str | None = None
    organo: str | None = None
    lote_numero: str | None = None
    importe_eur: float | None = None
    presupuesto_sin_iva_eur: float | None = None
    fecha_limite: str | None = None
    estado_oportunidad: str
    decision: str | None = None
    decision_reason: str | None = None
    offer_price_eur: float | None = None
    checklist_cumple: int = 0
    checklist_no_cumple: int = 0
    checklist_desconocido: int = 0
    familias: list[ResumenFamiliaCompartida] = Field(default_factory=list)
    criterios: list[str] = Field(default_factory=list)
    subrogacion: list[str] = Field(default_factory=list)


def _a_dto(fila: ShareLinkRow, *, ahora: datetime | None = None) -> EnlaceCompartidoOut:
    ref = ahora or datetime.now(UTC)
    expira = fila["expires_at"]
    expira_utc = expira if expira.tzinfo is not None else expira.replace(tzinfo=UTC)
    activo = fila["revoked_at"] is None and expira_utc > ref
    return EnlaceCompartidoOut(
        id=int(fila["id"]),
        pursuit_id=int(fila["pursuit_id"]),
        etiqueta=fila["etiqueta"],
        created_at=fila["created_at"],
        expires_at=expira,
        revoked_at=fila["revoked_at"],
        activo=activo,
    )


def crear_enlace(
    user_id: int,
    pursuit_id: int,
    *,
    organization_id: int | None = None,
    etiqueta: str | None = None,
    dias_validez: int = DEFAULT_DIAS_VALIDEZ,
) -> EnlaceCompartidoCreado:
    dias = max(1, min(MAX_DIAS_VALIDEZ, int(dias_validez)))
    with alcance_resuelto(user_id, organization_id, write=True) as (org_id, _):
        fila = _pursuit_repo.get(org_id, pursuit_id)
        if fila is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        token = secrets.token_urlsafe(32)
        expira = datetime.now(UTC) + timedelta(days=dias)
        guardado = _repo.crear(
            pursuit_id=pursuit_id,
            organization_id=org_id,
            token_hash=_hash_token(token),
            etiqueta=(etiqueta or "").strip() or None,
            created_by=user_id,
            expires_at=expira,
        )
    base = _a_dto(guardado)
    return EnlaceCompartidoCreado(
        **base.model_dump(),
        token=token,
        path=f"/compartido/{token}",
    )


def listar_enlaces(
    user_id: int,
    pursuit_id: int,
    *,
    organization_id: int | None = None,
) -> list[EnlaceCompartidoOut]:
    with alcance_resuelto(user_id, organization_id, write=False) as (org_id, _):
        if _pursuit_repo.get(org_id, pursuit_id) is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        filas = _repo.listar_por_pursuit(pursuit_id, org_id)
    ahora = datetime.now(UTC)
    return [_a_dto(f, ahora=ahora) for f in filas]


def revocar_enlace(
    user_id: int,
    pursuit_id: int,
    link_id: int,
    *,
    organization_id: int | None = None,
) -> bool:
    with alcance_resuelto(user_id, organization_id, write=True) as (org_id, _):
        if _pursuit_repo.get(org_id, pursuit_id) is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return _repo.revocar(link_id, pursuit_id, org_id)


def leer_dossier_compartido(token: str) -> DossierCompartido | None:
    """Devuelve la vista sanitizada de comité si el token está activo; si no, ``None``."""
    limpio = token.strip()
    if len(limpio) < 16 or len(limpio) > 200:
        return None
    from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
    from services.condiciones_oficiales import condiciones_oficiales

    with lecturas_agrupadas():
        enlace = _repo.resolver_activo(_hash_token(limpio))
        if enlace is None:
            return None
        org_id = int(enlace["organization_id"])
        pursuit_id = int(enlace["pursuit_id"])
        with tenant_scope(org_id):
            fila = _pursuit_repo.get(org_id, pursuit_id)
            if fila is None:
                return None
            lic_id = str(fila["licitacion_id"])
            raw_sheet = _sheets_repo.get(lic_id)
            cap_raw = OrganizationCapabilitiesRepository().get(org_id)
            oficiales = condiciones_oficiales(lic_id)

    record = TenderFactSheetRecord.model_validate(raw_sheet) if raw_sheet else None
    capabilities = OrganizationCapabilities.model_validate(cap_raw)
    lote = fila.get("lote_numero")
    checklist = evaluate(
        licitacion_id=lic_id,
        organization_id=org_id,
        record=record,
        capabilities=capabilities,
        hoy=hoy_peninsular(),
        oficiales=oficiales,
        lote_numero=str(lote) if lote is not None else None,
        fecha_presentacion=fecha_de_plazo(fila.get("tender_deadline")),
    )
    familias = [
        ResumenFamiliaCompartida(
            etiqueta=fam.etiqueta,
            veredicto=fam.veredicto,
            cumple=sum(1 for i in fam.items if i.veredicto == "cumple"),
            no_cumple=sum(1 for i in fam.items if i.veredicto == "no_cumple"),
            desconocido=sum(1 for i in fam.items if i.veredicto == "desconocido"),
        )
        for fam in checklist.familias
    ]
    criterios: list[str] = []
    subrogacion: list[str] = []
    if record and record.facts:
        for c in record.facts.award_criteria[:12]:
            peso = f" ({c.weight_pct:g}%)" if c.weight_pct is not None else ""
            criterios.append(f"{c.name}{peso}: {c.description}")
        for s in record.facts.subrogation[:6]:
            subrogacion.append(s.description)

    tender_importe = fila.get("tender_importe")
    presupuesto_sin_iva = fila.get("presupuesto_sin_iva")
    offer_price = fila.get("offer_price_eur")
    return DossierCompartido(
        etiqueta=enlace["etiqueta"],
        expires_at=enlace["expires_at"],
        licitacion_id=lic_id,
        titulo=fila.get("tender_title"),
        organo=fila.get("tender_organo"),
        lote_numero=str(lote) if lote is not None else None,
        importe_eur=float(tender_importe) if tender_importe is not None else None,
        presupuesto_sin_iva_eur=(
            float(presupuesto_sin_iva) if presupuesto_sin_iva is not None else None
        ),
        fecha_limite=str(fila["tender_deadline"]) if fila.get("tender_deadline") else None,
        estado_oportunidad=str(fila["status"]),
        decision=fila.get("decision"),
        decision_reason=fila.get("decision_reason"),
        offer_price_eur=float(offer_price) if offer_price is not None else None,
        checklist_cumple=checklist.cumple,
        checklist_no_cumple=checklist.no_cumple,
        checklist_desconocido=checklist.desconocido,
        familias=familias,
        criterios=criterios,
        subrogacion=subrogacion,
    )
