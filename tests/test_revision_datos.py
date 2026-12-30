"""Colas de revisión humana del dato: duplicados (ADR-026) y órganos (ADR-032 §C).

Las dos se llenaban solas y ninguna tenía quién las vaciara. Aquí se fija el
repositorio y la regla de negocio que usa ``api/routes/admin_revision.py``.
"""

from __future__ import annotations

import pytest

from db.repositories import dedupe
from db.repositories import organos as repo
from services.analytics.quality import get_quality
from services.organos import decidir_revision
from tests.dedupe_comun import marcar
from tests.empresas_comun import filas
from tests.escenarios import sembrar_licitacion

_GRAFIA = "Ayto. Villanueva del Pardillo"
_NORMALIZADA = "ayuntamiento villanueva del pardillo"


@pytest.fixture()
def par(tmp_db) -> str:
    """Un expediente de PLACSP y su gemelo de la PSCP, pendiente de revisión."""
    sembrar_licitacion("EXP-1", "Contrato EXP-1")
    sembrar_licitacion("pscp:EXP-1", "Contrato en catalán", fuente="pscp")
    marcar("pscp:EXP-1", "EXP-1", "pending")
    return "pscp:EXP-1"


def test_pendientes_de_revision_trae_las_dos_filas_del_par(par) -> None:
    (fila,) = dedupe.pendientes_de_revision()

    assert (fila["licitacion_id"], fila["canonical_id"]) == (par, "EXP-1")
    assert (fila["fuente"], fila["fuente_canonica"]) == ("pscp", "placsp")
    assert fila["titulo_canonica"] == "Contrato EXP-1"
    assert fila["confianza"] == pytest.approx(1.0)
    assert dedupe.pendientes_count() == 1


def test_resolver_pendiente_solo_toca_lo_pendiente(par) -> None:
    assert dedupe.resolver_pendiente(par, accept=False, resolved_by="revisora")
    # Ya resuelto: una segunda decisión no lo reabre ni lo cambia.
    assert not dedupe.resolver_pendiente(par, accept=True, resolved_by="otro")
    assert not dedupe.resolver_pendiente("no-existe", accept=True)

    ((estado, quien, cuando),) = filas(
        "SELECT status, resolved_by, resolved_at FROM licitaciones_duplicados"
    )
    assert (estado, quien) == ("rejected", "revisora")
    # TEXT ISO con `T` (v151): el formato que escriben el resto de caminos.
    assert "T" in str(cuando)
    assert dedupe.pendientes_de_revision() == []
    assert dedupe.pendientes_count() == 0


@pytest.fixture()
def revision(tmp_db) -> tuple[int, int]:
    """``(organo_id, revision_id)``: un órgano en el maestro y una grafía parecida
    en la cola, como deja `resolver`."""
    organo_id = repo.crear(
        nombre_canonico="Ayuntamiento de Villanueva del Pardillo",
        nombre_normalizado="ayuntamiento de villanueva del pardillo",
    )
    repo.encolar_revision(
        nombre_original=f"  {_GRAFIA} ",
        alias_normalizado=_NORMALIZADA,
        candidato_organo_id=organo_id,
        score=0.9,
    )
    ((revision_id,),) = filas("SELECT id FROM organo_review_queue WHERE status = 'pending'")
    return organo_id, revision_id


def test_listar_pendientes_trae_el_nombre_del_candidato(revision) -> None:
    organo_id, revision_id = revision

    (fila,) = repo.listar_pendientes(limit=10)

    assert (fila["id"], fila["candidato_organo_id"]) == (revision_id, organo_id)
    assert fila["candidato_nombre"] == "Ayuntamiento de Villanueva del Pardillo"


def test_resolver_revision_reclama_la_fila_una_sola_vez(revision) -> None:
    _, revision_id = revision

    fila = repo.resolver_revision(revision_id, status="accepted", resolved_by="admin")

    assert fila is not None
    # `lower(btrim(...))`: el mismo predicado con el que `asignar_a_licitaciones`
    # busca la grafía cruda en `licitaciones`.
    assert fila["nombre_plano"] == "ayto. villanueva del pardillo"
    assert repo.resolver_revision(revision_id, status="rejected", resolved_by="otro") is None
    assert repo.revision_pendiente_count() == 0
    with pytest.raises(ValueError):
        repo.resolver_revision(revision_id, status="pending", resolved_by="x")


def test_aceptar_registra_el_alias_y_asigna_las_licitaciones(revision) -> None:
    organo_id, revision_id = revision
    sembrar_licitacion("ORG-1", "Contrato", organo_contratacion=_GRAFIA)
    sembrar_licitacion("ORG-2", "Contrato", organo_contratacion=" AYTO. Villanueva del Pardillo")
    sembrar_licitacion("ORG-3", "Contrato", organo_contratacion="Otro órgano")

    decision = decidir_revision(revision_id, aceptar=True, resolved_by="admin", batch=1)

    assert decision is not None
    assert (decision.organo_id, decision.organo_nuevo) == (organo_id, False)
    assert decision.filas_asignadas == 2
    # La próxima vez la grafía resuelve sola, sin volver a la cola.
    assert repo.get_by_nombre_normalizado(_NORMALIZADA) is not None
    asignadas = dict(filas("SELECT id_externo, organo_id FROM licitaciones"))
    assert asignadas == {"ORG-1": organo_id, "ORG-2": organo_id, "ORG-3": None}
    assert filas("SELECT status, resolved_by FROM organo_review_queue") == [("accepted", "admin")]
    # Ya no está pendiente: decidir otra vez no hace nada.
    assert decidir_revision(revision_id, aceptar=False, resolved_by="admin") is None


def test_rechazar_crea_un_organo_propio_y_lo_asigna(revision) -> None:
    organo_id, revision_id = revision
    sembrar_licitacion("ORG-4", "Contrato", organo_contratacion=_GRAFIA)

    decision = decidir_revision(revision_id, aceptar=False, resolved_by="admin")

    assert decision is not None
    assert decision.organo_nuevo is True
    assert decision.organo_id != organo_id
    assert decision.filas_asignadas == 1
    assert filas(
        "SELECT nombre_canonico, nombre_normalizado FROM organos WHERE organo_id = %s",
        decision.organo_id,
    ) == [(_GRAFIA, _NORMALIZADA)]
    assert filas("SELECT status FROM organo_review_queue") == [("rejected",)]
    assert filas("SELECT organo_id FROM licitaciones") == [(decision.organo_id,)]


def test_quality_publica_los_duplicados_pendientes(par) -> None:
    assert get_quality().duplicados_pendientes == 1

    dedupe.resolver_pendiente(par, accept=False)

    assert get_quality().duplicados_pendientes == 0
