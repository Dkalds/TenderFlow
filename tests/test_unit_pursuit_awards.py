"""Cierre asistido (``services/pursuit_awards``): qué se propone, qué se avisa y a quién.

Sin base de datos, salvo no repetir un aviso: lo decide el SQL de
``open_with_award_rows`` y se comprueba contra Postgres.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import call, patch

import pytest

import services.pursuit_awards as mod
from db.events import get_events_by_type
from services.pursuit_awards import IdentidadFiscal, build_notification, sugerir_resultado
from shared.dto import PursuitAdjudicatario
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_adjudicacion
from tests.usuarios import crear_usuario_con_organizacion

_NIF_AJENO = "A87654321"  # pragma: allowlist secret
_NIF_PROPIO = "B12345678"  # pragma: allowlist secret
_PROPIA = IdentidadFiscal(nifs=frozenset({_NIF_PROPIO}), empresa_ids=frozenset({41}))


@pytest.mark.parametrize(
    ("nifs", "identidad", "esperado"),
    [
        pytest.param([_NIF_PROPIO], _PROPIA, "won", id="propio"),
        pytest.param([_NIF_AJENO], _PROPIA, "lost", id="ajeno"),
        # ``None`` es «no lo sé», nunca «no ganó».
        pytest.param([_NIF_AJENO], IdentidadFiscal(), None, id="sin_nifs_declarados"),
        pytest.param([None], _PROPIA, None, id="nif_sin_publicar"),
        # En una UTE basta con estar.
        pytest.param([_NIF_AJENO, _NIF_PROPIO], _PROPIA, "won", id="ute"),
        # La fuente lo escribe con guiones y puntos; la tabla lo guarda plano.
        pytest.param(["b-12345678"], _PROPIA, "won", id="guion"),
        pytest.param(["B 12345678"], _PROPIA, "won", id="espacio"),
        pytest.param(["B.12345678"], _PROPIA, "won", id="punto"),
    ],
)
def test_sugerir_resultado(
    nifs: list[str | None], identidad: IdentidadFiscal, esperado: str | None
) -> None:
    adjudicatarios = [PursuitAdjudicatario(nombre="Adjudicataria SL", nif=nif) for nif in nifs]
    assert sugerir_resultado(adjudicatarios, identidad) == esperado


def test_identidad_reconoce_por_nif_o_por_empresa_id_canonico() -> None:
    """La analítica competitiva agrupa por ``empresa_id``: la casa se excluye por esa clave."""
    assert _PROPIA.reconoce(empresa_ids=[41]) is True
    assert _PROPIA.reconoce(empresa_ids=[99]) is False
    assert _PROPIA.reconoce(nifs=["B-12345678"]) is True
    assert _PROPIA.reconoce(nifs=[None], empresa_ids=[None]) is False

    vacia = IdentidadFiscal()
    assert vacia.conocida is False
    assert vacia.reconoce(nifs=[_NIF_PROPIO], empresa_ids=[41]) is False


def test_el_aviso_nombra_adjudicatario_e_importe() -> None:
    title, body = build_notification(
        {
            "licitacion_id": "LIC-1",
            "titulo": "Migración a S/4HANA del área económica",
            "adjudicatarios": "Consultora Uno, Consultora Dos",
            "importe_total": 1234567.0,
        }
    )
    assert title == "Adjudicación publicada: Migración a S/4HANA del área económica"
    assert "Consultora Uno, Consultora Dos" in body
    assert "por 1.234.567 €" in body
    assert "Cierra la oportunidad" in body


def test_el_aviso_no_inventa_adjudicatario_ni_importe() -> None:
    title, body = build_notification({"licitacion_id": "LIC-2", "titulo": None})
    assert title == "Adjudicación publicada: LIC-2"
    assert "adjudicatario no publicado" in body
    assert "€" not in body
    assert " por " not in body


def _equipo_de_7(miembros: list[dict[str, Any]]) -> Any:
    """Los miembros de la organización 7; con la cuenta y la membresía en regla, los ``active``."""
    return patch.multiple(
        mod.OrganizationRepository,
        list_members=lambda _self, _org: miembros,
        membresias_con_cuenta_activa=lambda _self: [
            (7, m["user_id"]) for m in miembros if m["status"] == "active"
        ],
    )


def test_sin_responsable_avisa_a_todo_el_equipo_activo() -> None:
    miembros = [
        {"user_id": 1, "email": "a@example.com", "status": "active"},
        {"user_id": 2, "email": "b@example.com", "status": "invited"},
        {"user_id": 3, "email": None, "status": "active"},
    ]
    oportunidad = {"organization_id": 7, "responsible_user_id": None, "responsible_email": None}
    with _equipo_de_7(miembros):
        assert mod._destinatarios(oportunidad) == [1]


@pytest.mark.parametrize(
    ("escrituras", "emitidos"),
    [([1, 1], 2), ([RuntimeError("sin conexión"), 1], 1)],
    ids=["todas", "falla_la_primera"],
)
def test_emite_un_evento_por_oportunidad_con_el_responsable_de_seguidor(
    escrituras: list[Any], emitidos: int
) -> None:
    fila = {
        "pursuit_id": 11,
        "organization_id": 7,
        "licitacion_id": "LIC-1",
        "responsible_user_id": 3,
        "responsible_email": "ana@example.com",
        "titulo": "Servicio TI",
        "estado": "ADJ",
        "adjudicatarios": "Consultora Uno",
        "importe_total": 120000.0,
    }
    filas = [fila, {**fila, "pursuit_id": 12, "licitacion_id": "LIC-2"}]
    equipo = [{"user_id": uid, "status": "active", "email": f"{uid}@example.com"} for uid in (3, 4)]
    with (
        patch.object(mod.PursuitRepository, "open_with_award_rows", return_value=filas),
        _equipo_de_7(equipo),
        patch.object(mod, "append_domain_event", side_effect=escrituras) as append,
    ):
        assert mod.notify_detected_awards() == emitidos

    payloads = [llamada.args[3] for llamada in append.call_args_list]
    assert append.call_args_list == [
        call(mod.EVENTO, pursuit_id, "pursuit", payload, organization_id=7)
        for pursuit_id, payload in zip((11, 12), payloads, strict=True)
    ]
    assert [p["id_externo"] for p in payloads] == ["LIC-1", "LIC-2"]
    assert payloads[0]["seguidores"] == [{"user_id": 3, "organization_id": 7}]
    assert "Consultora Uno" in payloads[0]["detalle"]


@pytest.mark.usefixtures("tmp_db")
def test_una_oportunidad_ya_avisada_no_se_vuelve_a_emitir() -> None:
    """Ni ocupa el tope de la pasada: con ``limit=1`` la siguiente sí se avisa."""
    responsable, organizacion = crear_usuario_con_organizacion("cierre-asistido@example.test")
    for licitacion_id in ("LIC-A", "LIC-B"):
        sembrar_licitacion(licitacion_id, f"Expediente {licitacion_id}")
        sembrar_adjudicacion(licitacion_id, "Consultora Uno")
        insertar(
            "pursuits",
            organization_id=organizacion,
            licitacion_id=licitacion_id,
            responsible_user_id=responsable,
            status="identified",
            created_at="2026-09-01",
            updated_at="2026-09-01",
        )

    assert [mod.notify_detected_awards(limit=1) for _ in range(3)] == [1, 1, 0]
    avisadas = [e["payload"]["licitacion_id"] for e in get_events_by_type(mod.EVENTO)]
    assert avisadas == ["LIC-A", "LIC-B"]
