"""``GET /api/v1/pursuits/{pursuit_id}/checklist``: quién lo lee, qué contrasta y qué sella.

El checklist dice qué requisitos de un pliego cumple o no una organización
concreta y deja constancia en el ledger de la oportunidad. Cuelga de
``GET /pursuits/{id}``, así que cada caso de acceso compara las dos rutas: si
contestara otra cosa, el código de estado diría a un extraño lo que el detalle
le calla.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import db.connection as conn_mod
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from db.upsert import (
    CondicionesCodice,
    Licitacion,
    Lote,
    RequisitoSolvencia,
    replace_lotes,
    upsert_licitaciones_with_history,
)
from services.go_no_go import build_checklist, checklist_de_licitacion
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_LICITACION = "LIC-CHECKLIST-ACCESO"
_OFICIAL = "LIC-OFICIAL-1"

_FACTS: dict[str, Any] = {
    "certifications": [
        {
            "name": "ISO/IEC 27001",
            "scope": "company",
            "description": "Seguridad de la información.",
            "confidence": 0.9,
            "evidence": [
                {"documento_id": 1, "page_number": 4, "quote": "Certificación ISO/IEC 27001."}
            ],
        }
    ]
}


@pytest.fixture()
def sesion(api_db: Path) -> Iterator[SimpleNamespace]:
    """Cada test decide quién pide cambiando ``sesion.user_id``."""
    quien = SimpleNamespace(user_id=None)
    with autenticado_como(lambda: principal_de_sesion(quien.user_id)):
        yield quien


def _oportunidad(
    owner: int, organization_id: int, licitacion_id: str = _LICITACION, lote_id: int | None = None
) -> int:
    from services.pursuits import create_pursuit

    creado, _ = create_pursuit(
        owner,
        PursuitCreate(
            licitacion_id=licitacion_id, organization_id=organization_id, lote_id=lote_id
        ),
    )
    return int(creado.id)


def _ficha(facts: dict[str, Any]) -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=_LICITACION,
        status="extracted",
        extraction_version="v3",
        model="modelo-test",
        facts=facts,
        field_count=1,
        evidence_count=1,
    )


@dataclass(frozen=True)
class _Escenario:
    owner: int
    organizacion: int
    oportunidad: int
    extrano: int
    organizacion_del_extrano: int


@pytest.fixture()
def escenario(sesion: SimpleNamespace) -> _Escenario:
    """Una oportunidad con ficha extraída en una organización que acredita ISO.

    Pide el owner. El extraño es owner de su propia organización: el ámbito tiene
    que salir de la organización resuelta y no solo de estar autenticado.
    """
    owner = crear_usuario("owner-checklist-acceso@example.test")
    extrano = crear_usuario("extrano-checklist-acceso@example.test")
    repo = OrganizationRepository()
    organizacion = int(repo.create_organization("Equipo checklist", owner)["id"])
    organizacion_del_extrano = int(repo.create_organization("Otro cliente", extrano)["id"])

    sembrar_licitacion(_LICITACION, "Servicio de seguridad")
    _ficha(_FACTS)
    OrganizationCapabilitiesRepository().replace(
        organizacion,
        certificaciones=[{"nombre": "ISO/IEC 27001", "ambito": "company", "vigente_hasta": None}],
        facturacion=[],
        referencias=[],
        perfiles_equipo=[],
    )
    sesion.user_id = owner
    oportunidad = _oportunidad(owner, organizacion)
    return _Escenario(owner, organizacion, oportunidad, extrano, organizacion_del_extrano)


def _codigos(client: TestClient, pursuit_id: int, organization_id: int | None) -> tuple[int, int]:
    """``(checklist, detalle)`` para la misma oportunidad y el mismo ámbito."""
    params = {} if organization_id is None else {"organization_id": organization_id}
    checklist = client.get(f"/api/v1/pursuits/{pursuit_id}/checklist", params=params)
    detalle = client.get(f"/api/v1/pursuits/{pursuit_id}", params=params)
    return checklist.status_code, detalle.status_code


def _checklist(client: TestClient, pursuit_id: int, organization_id: int) -> dict[str, Any]:
    respuesta = client.get(
        f"/api/v1/pursuits/{pursuit_id}/checklist", params={"organization_id": organization_id}
    )
    assert respuesta.status_code == 200, respuesta.text
    cuerpo: dict[str, Any] = respuesta.json()
    return cuerpo


def _certificaciones(cuerpo: dict[str, Any]) -> dict[str, Any]:
    return next(f for f in cuerpo["familias"] if f["familia"] == "certifications")


def _sellados(organization_id: int, pursuit_id: int) -> list[dict[str, Any]]:
    return [
        evento
        for evento in PursuitRepository().list_events(organization_id, pursuit_id)
        if evento["event_type"] == "checklist_evaluated"
    ]


@pytest.mark.parametrize("rol", ["admin", "member", "viewer"])
def test_cualquier_miembro_activo_lee_el_checklist(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario, rol: str
) -> None:
    sesion.user_id = crear_usuario(f"{rol}-checklist-acceso@example.test")
    OrganizationRepository().add_membership(escenario.organizacion, sesion.user_id, rol)

    assert _codigos(client, escenario.oportunidad, escenario.organizacion) == (200, 200)


@pytest.mark.parametrize(
    ("ambito", "codigo"),
    [
        pytest.param("organizacion", 403, id="nombra-la-organizacion-ajena"),
        # Sin parámetro se resuelve la organización personal, y ahí no existe.
        pytest.param(None, 404, id="sin-organization-id"),
        pytest.param("organizacion_del_extrano", 404, id="desde-la-suya"),
    ],
)
def test_un_extrano_recibe_lo_mismo_que_en_el_detalle_y_no_sella(
    client: TestClient,
    sesion: SimpleNamespace,
    escenario: _Escenario,
    ambito: str | None,
    codigo: int,
) -> None:
    sesion.user_id = escenario.extrano
    organization_id = None if ambito is None else getattr(escenario, ambito)

    assert _codigos(client, escenario.oportunidad, organization_id) == (codigo, codigo)
    assert _sellados(escenario.organizacion, escenario.oportunidad) == []


def test_el_servicio_vuelve_a_validar_la_membresia_sin_la_ruta(escenario: _Escenario) -> None:
    """Segunda barrera: con la ruta delante, que faltara no cambiaría ningún código.

    El ledger se mira porque un servicio que validara después de sellar también
    lanzaría la excepción, con la lectura ya sellada en la oportunidad ajena.
    """
    from services.organizations import OrganizationAccessError

    with pytest.raises(OrganizationAccessError):
        build_checklist(
            escenario.extrano, escenario.oportunidad, organization_id=escenario.organizacion
        )

    assert _sellados(escenario.organizacion, escenario.oportunidad) == []


def test_la_organizacion_nombrada_acota_aunque_se_pertenezca_a_las_dos(
    client: TestClient, escenario: _Escenario
) -> None:
    ajena = escenario.organizacion_del_extrano
    OrganizationRepository().add_membership(ajena, escenario.owner, "member")

    assert _codigos(client, escenario.oportunidad, ajena) == (404, 404)
    assert _codigos(client, escenario.oportunidad, escenario.organizacion) == (200, 200)


def test_la_ficha_y_la_oportunidad_dan_el_mismo_veredicto_a_un_certificado_que_caduca_antes(
    client: TestClient, escenario: _Escenario
) -> None:
    """Las dos salen en la misma oportunidad, cada una en su pestaña."""
    OrganizationCapabilitiesRepository().replace(
        escenario.organizacion,
        certificaciones=[
            {"nombre": "ISO/IEC 27001", "ambito": "company", "vigente_hasta": "2098-12-31"}
        ],
        facturacion=[],
        referencias=[],
        perfiles_equipo=[],
    )

    oportunidad = _checklist(client, escenario.oportunidad, escenario.organizacion)
    ficha = client.get(
        f"/api/v1/licitaciones/{_LICITACION}/checklist",
        params={"organization_id": escenario.organizacion},
    ).json()

    assert _certificaciones(ficha)["veredicto"] == "no_cumple"
    assert _certificaciones(ficha) == _certificaciones(oportunidad)


def test_la_ficha_lee_el_checklist_con_una_sola_conexion(
    escenario: _Escenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cada lectura suelta con ámbito cuesta tres viajes a la base: van agrupadas."""
    pedidas: list[bool] = []
    get_conn = conn_mod._get_conn

    def _contar(*args: Any, **kwargs: Any) -> Any:
        pedidas.append(bool(kwargs.get("read_only")))
        return get_conn(*args, **kwargs)

    monkeypatch.setattr(conn_mod, "_get_conn", _contar)
    checklist = checklist_de_licitacion(
        escenario.owner, _LICITACION, organization_id=escenario.organizacion
    )

    assert checklist is not None
    # La membresía, que va antes de abrir el ámbito, y el grupo.
    assert pedidas == [True, True]


def test_una_oportunidad_inexistente_es_404(client: TestClient, escenario: _Escenario) -> None:
    assert _codigos(client, 424242, escenario.organizacion) == (404, 404)


def test_una_membresia_revocada_pierde_el_checklist(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario
) -> None:
    sesion.user_id = crear_usuario("revocado-checklist-acceso@example.test")
    repo = OrganizationRepository()
    repo.add_membership(escenario.organizacion, sesion.user_id, "member")
    repo.add_membership(escenario.organizacion, sesion.user_id, "member", status="revoked")

    assert _codigos(client, escenario.oportunidad, escenario.organizacion) == (403, 403)


def test_se_contrasta_con_el_perfil_de_la_organizacion_de_la_oportunidad(
    client: TestClient, escenario: _Escenario
) -> None:
    """La misma licitación en dos organizaciones del mismo usuario no comparte
    veredicto: la segunda no declaró certificaciones y no hereda el ISO."""
    ajena = escenario.organizacion_del_extrano
    OrganizationRepository().add_membership(ajena, escenario.owner, "admin")

    con_iso = _checklist(client, escenario.oportunidad, escenario.organizacion)
    sin_iso = _checklist(client, _oportunidad(escenario.owner, ajena), ajena)

    assert (con_iso["organization_id"], con_iso["licitacion_id"]) == (
        escenario.organizacion,
        _LICITACION,
    )
    assert _certificaciones(con_iso)["veredicto"] == "cumple"
    assert sin_iso["organization_id"] == ajena
    certificaciones = _certificaciones(sin_iso)
    assert certificaciones["veredicto"] == "desconocido"
    assert "no ha declarado ninguna certificación" in certificaciones["items"][0]["motivo"]


def test_el_sellado_registra_quien_leyo_y_el_mismo_recuento_que_la_respuesta(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario
) -> None:
    """Lee un ``viewer`` a propósito: el actor es quien abrió la pestaña, no el owner."""
    sesion.user_id = crear_usuario("viewer-sellado-acceso@example.test")
    OrganizationRepository().add_membership(escenario.organizacion, sesion.user_id, "viewer")

    cuerpo = _checklist(client, escenario.oportunidad, escenario.organizacion)

    (evento,) = _sellados(escenario.organizacion, escenario.oportunidad)
    assert evento["actor_user_id"] == sesion.user_id
    payload = evento["payload"]
    assert payload["licitacion_id"] == _LICITACION
    assert payload["extraction_version"] == cuerpo["extraction_version"] == "v3"
    recuento = ("cumple", "no_cumple", "desconocido")
    assert [payload[c] for c in recuento] == [cuerpo[c] for c in recuento]
    assert payload["familias"] == {f["familia"]: f["veredicto"] for f in cuerpo["familias"]}


def test_un_fallo_al_sellar_no_tumba_la_lectura(
    client: TestClient, escenario: _Escenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El ledger es constancia, no requisito: sin él el checklist se sigue viendo."""

    def _ledger_caido(**_: object) -> bool:
        raise RuntimeError("ledger no disponible")

    monkeypatch.setattr("services.go_no_go.seal_checklist_evaluated", _ledger_caido)

    cuerpo = _checklist(client, escenario.oportunidad, escenario.organizacion)

    assert _certificaciones(cuerpo)["veredicto"] == "cumple"


def test_se_sella_una_vez_por_ficha_y_no_por_visita(
    escenario: _Escenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otra ficha, u otras reglas, son otro veredicto, aunque el extractor no cambie."""

    def _evaluar() -> None:
        build_checklist(
            escenario.owner, escenario.oportunidad, organization_id=escenario.organizacion
        )

    antes = PursuitRepository().list_events(escenario.organizacion, escenario.oportunidad)
    assert antes, "crear la oportunidad ya deja su evento"
    _evaluar()
    _evaluar()
    _evaluar()
    assert len(_sellados(escenario.organizacion, escenario.oportunidad)) == 1

    _ficha({**_FACTS, "team_requirements": []})
    _evaluar()
    assert len(_sellados(escenario.organizacion, escenario.oportunidad)) == 2

    monkeypatch.setattr("services.go_no_go._VERSION_REGLAS", "otras")
    _evaluar()
    assert len(_sellados(escenario.organizacion, escenario.oportunidad)) == 3
    # El sellado se añade: no pisa lo que el ledger ya tenía.
    despues = PursuitRepository().list_events(escenario.organizacion, escenario.oportunidad)
    assert {e["event_type"] for e in antes} < {e["event_type"] for e in despues}


def test_sin_ficha_ni_condiciones_no_se_sella_nada(escenario: _Escenario) -> None:
    """Sellar «se evaluó» de algo que no se pudo evaluar sería mentir al ledger."""
    sembrar_licitacion("LIC-SIN-FICHA", "Servicio de seguridad")
    owner, organizacion = escenario.owner, escenario.organizacion
    oportunidad = _oportunidad(owner, organizacion, "LIC-SIN-FICHA")

    checklist = build_checklist(owner, oportunidad, organization_id=organizacion)

    assert checklist.ficha_estado is None
    assert {familia.veredicto for familia in checklist.familias} == {"desconocido"}
    assert _sellados(organizacion, oportunidad) == []


def _solvencia(descripcion: str, lote: str | None = None) -> RequisitoSolvencia:
    return RequisitoSolvencia(
        orden=1,
        lote_numero=lote,
        clase="economica",
        descripcion=descripcion,
        umbral_importe=None if lote else 500_000.0,
    )


@pytest.mark.parametrize(
    ("lote", "requisitos"),
    [
        pytest.param(
            None,
            [
                "Volumen anual de negocios",
                "Lote 1 · Seguro de RC del lote 1",
                "Lote 2 · Seguro de RC del lote 2",
            ],
            id="expediente",
        ),
        pytest.param("2", ["Volumen anual de negocios", "Seguro de RC del lote 2"], id="un-lote"),
    ],
)
def test_sin_ficha_contrasta_la_solvencia_oficial_de_su_ambito_y_sella_una_vez(
    escenario: _Escenario, lote: str | None, requisitos: list[str]
) -> None:
    """Con la solvencia de PLACSP hay algo que evaluar aunque no haya ficha del pliego.

    La regla de cada familia la fija ``test_go_no_go_condiciones_oficiales.py``.
    """
    solvencia = [
        _solvencia("Volumen anual de negocios"),
        _solvencia("Seguro de RC del lote 1", "1"),
        _solvencia("Seguro de RC del lote 2", "2"),
    ]
    upsert_licitaciones_with_history(
        [
            Licitacion(
                id_externo=_OFICIAL,
                titulo="Soporte SAP",
                condiciones=CondicionesCodice(solvencia=solvencia),
            )
        ],
        source="placsp",
    )
    ids = replace_lotes(
        _OFICIAL,
        [Lote(licitacion_id=_OFICIAL, numero=n, titulo=f"Lote {n}") for n in ("1", "2")],
    )
    owner, organizacion = escenario.owner, escenario.organizacion
    oportunidad = _oportunidad(owner, organizacion, _OFICIAL, ids[lote] if lote else None)

    checklist = build_checklist(owner, oportunidad, organization_id=organizacion)
    build_checklist(owner, oportunidad, organization_id=organizacion)

    assert checklist.ficha_estado is None
    assert checklist.usa_condiciones_oficiales is True
    economica = next(f for f in checklist.familias if f.familia == "economic_solvency")
    assert economica.fuente == "placsp"
    assert [i.requisito for i in economica.items] == requisitos
    assert len(_sellados(organizacion, oportunidad)) == 1
