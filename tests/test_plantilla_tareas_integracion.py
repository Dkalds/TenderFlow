"""La plantilla de tareas contra Postgres: permisos, sustitución y una sola vez por oportunidad.

La idempotencia la da el índice único parcial de ``pursuit_events``; la lógica con dobles
está en ``test_unit_plantilla_tareas.py``.
"""

from __future__ import annotations

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from services.organizations import OrganizationPermissionError
from services.plantilla_tareas import (
    PlantillaTareas,
    TareaPlantilla,
    guardar_plantilla,
    instanciar_en_pursuit,
    leer_plantilla,
)
from services.pursuits import create_pursuit, update_pursuit
from shared.dto import PursuitCreate, PursuitUpdate
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario


@pytest.fixture
def equipo(tmp_db) -> tuple[int, dict[str, int]]:
    """La organización y el ``user_id`` de cada rol."""
    personas = {
        rol: crear_usuario(f"plantilla-{rol}@example.test") for rol in ("owner", "admin", "member")
    }
    repo = OrganizationRepository()
    org = int(repo.create_organization("Equipo con método", personas["owner"])["id"])
    for rol in ("admin", "member"):
        repo.add_membership(org, personas[rol], rol)
    return org, personas


def _plantilla(*titulos: str) -> PlantillaTareas:
    return PlantillaTareas(tareas=[TareaPlantilla(titulo=t) for t in titulos])


def test_pasar_a_preparing_crea_las_tareas_una_sola_vez(equipo) -> None:
    org, personas = equipo
    owner = personas["owner"]
    sembrar_licitacion("LIC-1", "Servicio SAP", fecha_limite="2026-12-01T12:00:00+00:00")
    metodo = _plantilla("Revisión legal", "Precio")
    metodo.tareas[0].dias_antes_limite = 10
    guardar_plantilla(owner, org, metodo)

    pursuit, _ = create_pursuit(owner, PursuitCreate(licitacion_id="LIC-1", organization_id=org))
    for cambio in (
        PursuitUpdate(status="qualifying"),
        PursuitUpdate(status="go_no_go", decision="go", decision_reason="Encaje"),
        PursuitUpdate(status="preparing"),
    ):
        update_pursuit(owner, pursuit.id, cambio, organization_id=org)
    # Un reintento —o una segunda transición concurrente— no duplica.
    repetida = instanciar_en_pursuit(
        organization_id=org, pursuit_id=pursuit.id, actor_user_id=owner, fecha_limite="2026-12-01"
    )

    assert repetida == 0
    tareas = PursuitTasksRepository().list_by_pursuit(org, pursuit.id)
    assert sorted((t["titulo"], t["vence"]) for t in tareas) == [
        ("Precio", None),
        ("Revisión legal", "2026-11-21"),
    ]


def test_owner_y_admin_la_sustituyen_y_un_member_solo_la_lee(tmp_db, equipo) -> None:
    org, personas = equipo
    for rol, titulo in (("owner", "A"), ("admin", "B")):
        guardada = guardar_plantilla(personas[rol], org, _plantilla(titulo))
        assert ([t.titulo for t in guardada.tareas], guardada.puede_editar) == ([titulo], True)
    with pytest.raises(OrganizationPermissionError):
        guardar_plantilla(personas["member"], org, _plantilla())

    leida = leer_plantilla(personas["member"], org)
    assert ([t.titulo for t in leida.tareas], leida.puede_editar) == (["B"], False)
    with tmp_db[0].connect_read() as conn:
        (filas,) = conn.execute(
            "SELECT COUNT(*) FROM plantillas_organizacion"
            " WHERE organization_id = %s AND tipo = 'tareas'",
            (org,),
        ).fetchone()
    assert filas == 1
