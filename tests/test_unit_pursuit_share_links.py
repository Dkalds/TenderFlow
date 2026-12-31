"""Tests unitarios de enlaces compartibles de comité (CU-40 / CU-44)."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime
from typing import Any

import pytest

import services.pursuit_share_links as svc
from tests.dobles_tenencia import alcance_fijo


def test_v231_encadena_con_v230() -> None:
    modulo = importlib.import_module("db.alembic.versions.v231_pursuit_share_links")
    assert modulo.revision == "v231_pursuit_share_links"
    assert modulo.down_revision == "v230_watchlist_multivalor_y_webhook"


def test_dossier_compartido_nunca_declara_campos_de_coste_ni_margen() -> None:
    """Invariante de CU-44: el contrato compartido no puede contener costes ni margen."""
    campos = set(svc.DossierCompartido.model_fields)
    prohibidos = {
        "coste_eur",
        "coste_real_eur",
        "coste_ejecucion_eur",
        "margen_eur",
        "margen_pct",
        "lineas_coste",
        "comments",
        "attachments",
    }
    assert not (campos & prohibidos)


def test_crear_enlace_guarda_hash_y_devuelve_token_una_vez(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guardado: dict[str, Any] = {}

    class _PursuitFake:
        def get(self, org_id: int, pursuit_id: int) -> dict[str, Any]:
            return {"id": pursuit_id, "organization_id": org_id}

    class _ShareFake:
        def crear(self, **kwargs: Any) -> dict[str, Any]:
            guardado.update(kwargs)
            return {
                "id": 99,
                "pursuit_id": kwargs["pursuit_id"],
                "organization_id": kwargs["organization_id"],
                "etiqueta": kwargs["etiqueta"],
                "created_by": kwargs["created_by"],
                "created_at": datetime.now(UTC),
                "expires_at": kwargs["expires_at"],
                "revoked_at": None,
                "autor_en_equipo": True,
            }

    monkeypatch.setattr(svc, "alcance_resuelto", alcance_fijo())
    monkeypatch.setattr(svc, "_pursuit_repo", _PursuitFake())
    monkeypatch.setattr(svc, "_repo", _ShareFake())

    creado = svc.crear_enlace(1, 42, organization_id=7, etiqueta="Comité lunes", dias_validez=10)

    assert creado.id == 99
    assert creado.activo is True
    assert creado.path == f"/compartido/{creado.token}"
    # En BD solo entra el hash, nunca el token en claro.
    assert guardado["token_hash"] == svc._hash_token(creado.token)
    assert guardado["token_hash"] != creado.token


def test_leer_dossier_compartido_rechaza_tokens_cortos_sin_tocar_bd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamado = False

    def _boom(_hash: str) -> None:
        nonlocal llamado
        llamado = True

    monkeypatch.setattr(svc._repo, "resolver_activo", _boom)
    assert svc.leer_dossier_compartido("corto") is None
    assert llamado is False


def test_leer_dossier_compartido_devuelve_vista_sanitizada_sin_costes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CU-40 / CU-44: un token activo abre tenant_scope, calcula el checklist y
    nunca devuelve campos de coste interno ni margen."""
    from contextlib import nullcontext
    from datetime import timedelta

    import services.condiciones_oficiales as cond_mod
    from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
    from shared.tenant_context import current_organization

    token = "tok_" + "a" * 32
    expira = datetime.now(UTC) + timedelta(days=5)
    orgs_vistas: list[int | None] = []

    class _ShareFake:
        def resolver_activo(self, token_hash: str) -> dict[str, Any] | None:
            if token_hash == svc._hash_token(token):
                return {
                    "id": 7,
                    "pursuit_id": 42,
                    "organization_id": 9,
                    "etiqueta": "Comité UTE",
                    "created_by": 1,
                    "created_at": datetime.now(UTC),
                    "expires_at": expira,
                    "revoked_at": None,
                }
            return None

    class _PursuitFake:
        def get(self, org_id: int, pursuit_id: int) -> dict[str, Any]:
            orgs_vistas.append(current_organization())
            return {
                "id": pursuit_id,
                "organization_id": org_id,
                "licitacion_id": "EXP-COMITE-1",
                "tender_title": "Servicio SAP",
                "tender_organo": "Ministerio de Ejemplo",
                "tender_importe": 500_000.0,
                "presupuesto_sin_iva": 413_223.14,
                "tender_deadline": "2027-02-01",
                "status": "go_no_go",
                "decision": "go",
                "decision_reason": "Encaje alto",
                "offer_price_eur": 380_000.0,
                "lote_numero": None,
                # Campos sensibles que nunca deben salir al dossier compartido:
                "coste_eur": 250_000.0,
                "margen_eur": 130_000.0,
            }

    class _SheetsFake:
        def get(self, _lic_id: str) -> dict[str, Any]:
            return {
                "licitacion_id": "EXP-COMITE-1",
                "status": "extracted",
                "extraction_version": "tender-facts-v10",
                "updated_at": "2026-12-29T10:00:00+00:00",
                "facts": {
                    "award_criteria": [
                        {
                            "name": "Memoria técnica",
                            "description": "Calidad de la solución",
                            "weight_pct": 50,
                            "criterion_type": "judgement",
                            "confidence": 0.9,
                            "evidence": [{"documento_id": 1, "page_number": 3, "quote": "Memoria"}],
                        }
                    ],
                    "subrogation": [
                        {
                            "description": "Subrogación de 4 técnicos CAU",
                            "obligatoria": True,
                            "num_personas": 4,
                            "confidence": 0.9,
                            "evidence": [
                                {"documento_id": 1, "page_number": 8, "quote": "Subrogación"}
                            ],
                        }
                    ],
                },
            }

    monkeypatch.setattr(svc, "lecturas_agrupadas", lambda: nullcontext())
    monkeypatch.setattr(svc, "_repo", _ShareFake())
    monkeypatch.setattr(svc, "_pursuit_repo", _PursuitFake())
    monkeypatch.setattr(svc, "_sheets_repo", _SheetsFake())
    monkeypatch.setattr(
        OrganizationCapabilitiesRepository,
        "get",
        lambda _self, _org: {
            "certificaciones": [],
            "facturacion": [],
            "referencias": [],
            "perfiles_equipo": [],
        },
    )
    monkeypatch.setattr(cond_mod, "condiciones_oficiales", lambda _lic: None)

    dossier = svc.leer_dossier_compartido(token)
    assert dossier is not None
    assert orgs_vistas == [9]  # tenant_scope(9) activo al leer pursuit/capacidad
    dumped = dossier.model_dump(mode="json")
    assert dumped["titulo"] == "Servicio SAP"
    assert dumped["etiqueta"] == "Comité UTE"
    assert dumped["offer_price_eur"] == 380_000.0
    assert any("Memoria técnica" in c for c in dumped["criterios"])
    assert dumped["subrogacion"] == ["Subrogación de 4 técnicos CAU"]
    assert "coste_eur" not in dumped and "margen_eur" not in dumped


def test_listar_y_revocar_enlaces_reflejan_estado_activo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import timedelta

    ahora = datetime.now(UTC)

    class _PursuitFake:
        def get(self, org_id: int, pursuit_id: int) -> dict[str, Any]:
            return {"id": pursuit_id, "organization_id": org_id}

    class _ShareFake:
        def listar_por_pursuit(self, pursuit_id: int, org_id: int) -> list[dict[str, Any]]:
            return [{"autor_en_equipo": True, **fila} for fila in self._filas(pursuit_id, org_id)]

        def _filas(self, pursuit_id: int, org_id: int) -> list[dict[str, Any]]:
            return [
                {
                    "id": 1,
                    "pursuit_id": pursuit_id,
                    "organization_id": org_id,
                    "etiqueta": "Activo",
                    "created_by": 1,
                    "created_at": ahora,
                    "expires_at": ahora + timedelta(days=3),
                    "revoked_at": None,
                },
                {
                    "id": 2,
                    "pursuit_id": pursuit_id,
                    "organization_id": org_id,
                    "etiqueta": "Caducado",
                    "created_by": 1,
                    "created_at": ahora - timedelta(days=10),
                    "expires_at": ahora - timedelta(days=1),
                    "revoked_at": None,
                },
                {
                    "id": 3,
                    "pursuit_id": pursuit_id,
                    "organization_id": org_id,
                    "etiqueta": "Revocado",
                    "created_by": 1,
                    "created_at": ahora,
                    "expires_at": ahora + timedelta(days=3),
                    "revoked_at": ahora,
                },
            ]

        def revocar(self, link_id: int, _pid: int, _oid: int) -> bool:
            return link_id == 1

    monkeypatch.setattr(svc, "alcance_resuelto", alcance_fijo())
    monkeypatch.setattr(svc, "_pursuit_repo", _PursuitFake())
    monkeypatch.setattr(svc, "_repo", _ShareFake())

    enlaces = svc.listar_enlaces(1, 42, organization_id=7)
    assert [(e.id, e.activo) for e in enlaces] == [(1, True), (2, False), (3, False)]
    assert svc.revocar_enlace(1, 42, 1, organization_id=7) is True
    assert svc.revocar_enlace(1, 42, 999, organization_id=7) is False
