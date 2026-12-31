"""La plantilla de tareas contra Postgres: permisos, sustitución y una sola vez por oportunidad.

La idempotencia la da el índice único parcial de ``pursuit_events``; la lógica con dobles
está en ``test_unit_plantilla_tareas.py``. Y, ya creadas, que editarlas por la API solo toca
lo que se manda.
"""

from __future__ import annotations

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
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
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir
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
        PursuitUpdate(status="qualifying", next_action="Llamar al órgano"),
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
        # Lo que el equipo había apuntado a mano no lo borra el método.
        ("Llamar al órgano", None),
        ("Precio", None),
        ("Revisión legal", "2026-11-21"),
    ]
    ficha = PursuitRepository().get(org, pursuit.id)
    assert ficha is not None
    assert (ficha["next_action"], ficha["next_action_due"]) == ("Revisión legal", "2026-11-21")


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


def test_editar_una_tarea_toca_solo_lo_que_se_manda(client, kdf_barato) -> None:
    """Un campo ausente no se toca; vaciarlo pide su propia bandera.

    Confundirlos borraría el plazo de una tarea al cambiarle el título.
    """
    sesion = abrir_sesion("tareas@example.com", client)
    sembrar_licitacion("LIC-TAREAS", "Servicio SAP")
    nueva = {"licitacion_id": "LIC-TAREAS", "organization_id": sesion.organization_id}
    ruta = f"/pursuits/{exigir(sesion.post('/pursuits', json=nueva), 201)['id']}/tasks"
    tarea_id = sesion.post(ruta, json={"titulo": "Memoria"}).json()["id"]

    def editar(**cambios: object) -> tuple[object, ...]:
        exigir(sesion.patch(f"{ruta}/{tarea_id}", json=cambios))
        # Se relee: lo que cuenta es lo que quedó en la base.
        (t,) = exigir(sesion.get(ruta))
        return t["titulo"], t["responsable_user_id"], t["vence"], t["horas_estimadas"]

    yo = sesion.user_id
    llena = editar(responsable_user_id=yo, vence="2026-12-20", horas_estimadas=2.5)
    assert llena == ("Memoria", yo, "2026-12-20", 2.5)
    assert editar(titulo="Memoria técnica") == ("Memoria técnica", yo, "2026-12-20", 2.5)
    assert editar(limpiar_responsable=True) == ("Memoria técnica", None, "2026-12-20", 2.5)
    vacia = editar(limpiar_vence=True, limpiar_horas=True)
    assert vacia == ("Memoria técnica", None, None, None)
