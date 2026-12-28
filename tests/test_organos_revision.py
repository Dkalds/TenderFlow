"""La cola de grafías de órgano dudosas se resuelve sola (ADR-032 §C)."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect, connect_read
from db.repositories import organos as repo
from services.organos import decidir_revision, normalizar
from services.organos_revision import decidir, nombre_plegado, resolver_cola
from tests.escenarios import sembrar_licitacion

ID_1 = "10000000000001"
ID_2 = "10000000000002"


@pytest.mark.parametrize(
    ("nombre", "plegado"),
    [
        ("Instituto Regional de Prueba (IRP)", "instituto regional de prueba"),
        ("Consejo de Prueba - Consejo de Prueba", "consejo de prueba"),
        # Un topónimo no son siglas: distingue a un órgano de otro.
        ("Ayuntamiento de Prueba (Teruel)", "ayuntamiento de prueba teruel"),
        ("Ayuntamiento de Prueba", "ayuntamiento de prueba"),
        ("", None),
    ],
)
def test_nombre_plegado(nombre: str, plegado: str | None) -> None:
    assert nombre_plegado(nombre) == plegado


@pytest.mark.parametrize(
    ("kw", "esperado"),
    [
        ({"dir3": "L01", "candidato_dir3": "L01"}, (True, "dir3")),
        ({"dir3": "L01", "candidato_dir3": "L02"}, (False, "dir3_distinto")),
        (
            {"ids_plataforma": {ID_1}, "candidato_ids_plataforma": {ID_1, ID_2}},
            (True, "id_plataforma"),
        ),
        (
            {"ids_plataforma": {ID_1}, "candidato_ids_plataforma": {ID_2}},
            (False, "id_plataforma_distinto"),
        ),
        ({}, (False, "sin_evidencia")),
    ],
)
def test_unir_exige_un_identificador_o_el_mismo_nombre(kw: Any, esperado: Any) -> None:
    assert decidir("Servicio de Prueba del Norte", "Servicio de Prueba del Sur", **kw) == esperado


def test_un_identificador_distinto_pesa_mas_que_el_nombre() -> None:
    nombre = "Servicio de Prueba"
    assert decidir(nombre, f"{nombre} - {nombre}") == (True, "mismo_nombre")
    assert decidir(nombre, nombre, ids_plataforma={ID_1}, candidato_ids_plataforma={ID_2}) == (
        False,
        "id_plataforma_distinto",
    )


# ── La cola, contra Postgres ─────────────────────────────────────────────────

CANONICO = "Instituto Regional de Prueba"
GRAFIA = "Instituto Regional de Prueba (IRP)"


@pytest.fixture()
def cola(tmp_db) -> int:
    """Un órgano con una licitación y una grafía parecida con dos, en la cola."""
    organo_id = repo.crear(nombre_canonico=CANONICO, nombre_normalizado=str(normalizar(CANONICO)))
    sembrar_licitacion("L-0", "x", organo_contratacion=CANONICO, organo_id=organo_id)
    sembrar_licitacion("L-1", "x", organo_contratacion=GRAFIA)
    sembrar_licitacion("L-2", "x", organo_contratacion=GRAFIA.upper())
    repo.encolar_revision(
        nombre_original=GRAFIA,
        alias_normalizado=str(normalizar(GRAFIA)),
        candidato_organo_id=organo_id,
        score=0.9,
    )
    return organo_id


def _organos_de_las_filas() -> dict[str, int | None]:
    with connect_read() as c:
        return dict(c.execute("SELECT id_externo, organo_id FROM licitaciones").fetchall())


def _revision() -> tuple[int, str, str]:
    with connect_read() as c:
        return tuple(
            c.execute("SELECT id, status, resolved_by FROM organo_review_queue").fetchone()
        )


def _organo_de_la_grafia() -> int | None:
    """Al que resolverá la próxima vez que llegue."""
    vigente = repo.get_by_nombre_normalizado(str(normalizar(GRAFIA)))
    return vigente and vigente["organo_id"]


def test_la_pasada_une_y_asigna_y_no_vuelve_a_mirarlo(cola: int) -> None:
    resumen = resolver_cola(presupuesto_s=30)

    assert (resumen.evaluados, resumen.filas_asignadas) == (1, 2)
    assert _organos_de_las_filas() == {"L-0": cola, "L-1": cola, "L-2": cola}
    assert _revision()[1:] == ("accepted", "auto:mismo_nombre")
    assert resolver_cola(presupuesto_s=30).evaluados == 0


def test_una_persona_separa_lo_que_unio_la_regla(cola: int) -> None:
    resolver_cola(presupuesto_s=30)
    revision_id = _revision()[0]
    decision = decidir_revision(revision_id, aceptar=False, resolved_by="7")

    assert decision is not None and decision.organo_nuevo
    propio = decision.organo_id
    assert propio != cola
    assert _organos_de_las_filas() == {"L-0": cola, "L-1": propio, "L-2": propio}
    assert _organo_de_la_grafia() == propio
    # Y lo humano ya no se reabre.
    assert _revision()[1:] == ("rejected", "7")
    assert decidir_revision(revision_id, aceptar=True, resolved_by="8") is None


def test_una_persona_une_lo_que_separo_la_regla(cola: int) -> None:
    revision_id = _revision()[0]
    separada = decidir_revision(revision_id, aceptar=False, resolved_by="auto:sin_evidencia")
    assert separada is not None and separada.organo_id != cola

    unida = decidir_revision(revision_id, aceptar=True, resolved_by="7")

    assert unida is not None and (unida.organo_id, unida.filas_asignadas) == (cola, 2)
    assert _organos_de_las_filas() == {"L-0": cola, "L-1": cola, "L-2": cola}
    assert _organo_de_la_grafia() == cola
    with connect_read() as c:
        assert c.execute("SELECT count(*) FROM organos").fetchone()[0] == 1


def test_los_identificadores_se_leen_de_las_licitaciones(cola: int) -> None:
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET organo_ref_fuente = CASE id_externo "
            "WHEN 'L-0' THEN %s ELSE %s END",
            (ID_1, ID_2),
        )

    resolver_cola(presupuesto_s=30)

    assert _revision()[1:] == ("rejected", "auto:id_plataforma_distinto")
