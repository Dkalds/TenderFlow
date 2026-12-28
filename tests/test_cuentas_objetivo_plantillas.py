"""Plantillas de organización (F6.4): ``services.cuentas.aplicar_plantillas``.

No tiene ruta HTTP ni llamador en producción: se prueba contra el servicio y
Postgres para que lo que F6.4 promete ya esté fijado cuando se conecte.

No fija que la idempotencia salga de la clave única de ``plantillas_aplicadas``
y no de un ``SELECT`` previo: sólo se distinguen con dos activaciones
simultáneas, que estos tests no lanzan.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest

from db.database import connect
from db.repositories.cartera import PlantillasRepository
from db.repositories.organizations import OrganizationRepository
from db.saved_filters import delete_saved_filter, list_saved_filters
from services.cuentas import aplicar_plantillas
from services.watchlist_rules import delete_rule, list_rules
from tests.usuarios import crear_usuario

pytestmark = pytest.mark.usefixtures("tmp_db")


@dataclass(frozen=True)
class Equipo:
    owner: int
    miembro: int
    org: int


def _miembro(org: int, email: str) -> int:
    user_id = crear_usuario(email)
    OrganizationRepository().add_membership(org, user_id, "member")
    return user_id


def _equipo(sufijo: str) -> Equipo:
    owner = crear_usuario(f"owner-{sufijo}@example.test")
    org = int(OrganizationRepository().create_organization(f"Equipo {sufijo}", owner)["id"])
    return Equipo(owner, _miembro(org, f"miembro-{sufijo}@example.test"), org)


def _plantilla(equipo: Equipo, tipo: str, **contenido: Any) -> None:
    PlantillasRepository().create(
        organization_id=equipo.org,
        tipo=tipo,
        nombre=contenido["nombre"],
        contenido=contenido,
        user_id=equipo.owner,
    )


def _reglas(user_id: int, org: int) -> list[str | None]:
    return [r.nombre for r in list_rules(user_id, org)]


def _vistas(user_id: int, org: int) -> list[str]:
    return [v["name"] for v in list_saved_filters(org, user_id=user_id)]


def _copias_registradas(e: Equipo) -> list[int]:
    with connect() as conn:
        filas = conn.execute(
            "SELECT copias FROM plantillas_aplicadas WHERE organization_id = %s AND user_id = %s",
            (e.org, e.miembro),
        ).fetchall()
    return [int(f[0]) for f in filas]


def test_copia_reglas_y_vistas_como_objetos_privados_del_miembro() -> None:
    """La plantilla dice «del equipo»; la copia tiene que ser del miembro.

    Con la ``visibility: organization`` de la plantilla, todo el equipo vería la
    regla del recién llegado y editarla se la cambiaría a los demás.
    """
    e = _equipo("copia")
    _plantilla(
        e,
        "regla",
        nombre="SAP en Madrid",
        keyword="sap",
        ccaa="Madrid",
        visibility="organization",
    )
    _plantilla(e, "vista", nombre="Radar SAP", criterio={"q": "sap", "ccaa": "Madrid"})
    _plantilla(e, "etiqueta", nombre="Q4")

    # La etiqueta cuenta aunque no se duplica: ya es de la organización.
    assert aplicar_plantillas(e.org, e.miembro) == 3
    assert _copias_registradas(e) == [3]
    [r] = list_rules(e.miembro, e.org)
    assert (r.nombre, r.keyword, r.ccaa) == ("SAP en Madrid", "sap", "Madrid")
    assert (r.visibility, r.organization_id) == ("private", e.org)
    [v] = list_saved_filters(e.org, user_id=e.miembro)
    assert (v["name"], v["visibility"]) == ("Radar SAP", "private")
    assert json.loads(v["filters_json"]) == {"q": "sap", "ccaa": "Madrid"}
    # Privadas de verdad: el owner, que creó las plantillas, no ve las copias.
    assert _reglas(e.owner, e.org) == _vistas(e.owner, e.org) == []

    # Contenidos, no referencias: borrar las plantillas no toca las copias.
    plantillas = PlantillasRepository()
    for plantilla in plantillas.list_for_organization(e.org):
        assert plantillas.delete(e.org, int(plantilla["id"]))
    assert plantillas.list_for_organization(e.org) == []
    assert _reglas(e.miembro, e.org) == ["SAP en Madrid"]
    assert _vistas(e.miembro, e.org) == ["Radar SAP"]


def test_el_miembro_borra_sus_copias_y_la_plantilla_sigue_intacta() -> None:
    """La otra mitad de «copias, no referencias»: el siguiente la recibe igual."""
    e = _equipo("borra")
    _plantilla(e, "regla", nombre="ERP en Galicia", keyword="erp", ccaa="Galicia")
    _plantilla(e, "vista", nombre="Radar ERP", criterio={"q": "erp"})
    antes = PlantillasRepository().list_for_organization(e.org)
    assert aplicar_plantillas(e.org, e.miembro) == 2

    [regla] = list_rules(e.miembro, e.org)
    [vista] = list_saved_filters(e.org, user_id=e.miembro)
    assert regla.id is not None
    assert delete_rule(e.miembro, regla.id, e.org)
    assert delete_saved_filter(int(vista["id"]), organization_id=e.org, user_id=e.miembro)
    assert _reglas(e.miembro, e.org) == _vistas(e.miembro, e.org) == []

    assert PlantillasRepository().list_for_organization(e.org) == antes
    recien_llegado = _miembro(e.org, "nuevo-borra@example.test")
    assert aplicar_plantillas(e.org, recien_llegado) == 2
    assert _reglas(recien_llegado, e.org) == ["ERP en Galicia"]
    assert _vistas(recien_llegado, e.org) == ["Radar ERP"]


def test_aplicar_dos_veces_al_mismo_miembro_no_duplica() -> None:
    e = _equipo("idem")
    _plantilla(e, "regla", nombre="ERP", keyword="erp")

    assert aplicar_plantillas(e.org, e.miembro) == 1
    assert aplicar_plantillas(e.org, e.miembro) == 0

    assert _reglas(e.miembro, e.org) == ["ERP"]
    # El segundo intento no pisa el recuento del primero con su cero.
    assert _copias_registradas(e) == [1]


def test_una_plantilla_rota_no_deja_al_miembro_sin_las_demas() -> None:
    e = _equipo("rota")
    _plantilla(e, "regla", nombre="Rota", frequency="cada-hora")
    _plantilla(e, "regla", nombre="Buena", keyword="hana")
    # Un tipo que este build no conoce se ignora sin romper ni contar.
    _plantilla(e, "informe", nombre="Futuro")

    assert aplicar_plantillas(e.org, e.miembro) == 1
    assert _copias_registradas(e) == [1]
    assert _reglas(e.miembro, e.org) == ["Buena"]


def test_sin_plantillas_se_registra_la_aplicacion_con_cero_copias() -> None:
    """Sólo las recibe el recién activado: registrar el cero impide reaplicar después."""
    e = _equipo("vacio")

    assert aplicar_plantillas(e.org, e.miembro) == 0
    assert _copias_registradas(e) == [0]

    _plantilla(e, "regla", nombre="Tardía")
    assert aplicar_plantillas(e.org, e.miembro) == 0
    assert _reglas(e.miembro, e.org) == []


def test_las_plantillas_y_la_idempotencia_son_por_organizacion() -> None:
    """Ni se cuelan las de otro equipo ni haber recibido unas bloquea las otras."""
    e, otro = _equipo("primero"), _equipo("segundo")
    OrganizationRepository().add_membership(otro.org, e.miembro, "member")
    _plantilla(e, "regla", nombre="Del primero", keyword="sap")
    _plantilla(otro, "regla", nombre="Del segundo", keyword="oracle")
    _plantilla(otro, "vista", nombre="Del segundo", criterio={})

    assert aplicar_plantillas(e.org, e.miembro) == 1
    assert _reglas(e.miembro, e.org) == ["Del primero"]
    assert _vistas(e.miembro, e.org) == _reglas(e.miembro, otro.org) == []

    assert aplicar_plantillas(otro.org, e.miembro) == 2
    assert _reglas(e.miembro, otro.org) == ["Del segundo"]
