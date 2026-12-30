"""Kit de presentación (F2.3), sus responsables (C6.1) y margen implícito (F2.4).

Regla común: **no se rellena lo que el pliego no dijo**. El kit vacío lo declara
en vez de proponer un DEUC genérico, y el margen no se calcula con la mitad de los
perfiles, que daría un coste bajo y un margen alto.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

import services.kit_presentacion as kit_mod
import services.pursuit_tasks as tareas_mod
import services.pursuits_ficha as ficha_mod
import services.rag.fact_sheet as fact_sheet
from services.kit_presentacion import clave_de, construir_kit, reducir_eventos
from services.ml.pricing_scenarios import coste_de_tarifas, margen_de
from shared.tender_facts import (
    EvidenceRef,
    RateCardFact,
    RequiredDocumentFact,
    TenderFactSheet,
    TenderFactSheetRecord,
)
from tests.dobles_tenencia import alcance_fijo

_CITA = EvidenceRef(documento_id=1, page_number=2, quote="deberá aportarse")


def _doc(nombre: str, sobre: str = "sobre_a", **extra: Any) -> RequiredDocumentFact:
    return RequiredDocumentFact(
        **{"description": f"Documento: {nombre}", **extra},
        confidence=0.9,
        evidence=[_CITA],
        name=nombre,
        scope=sobre,  # type: ignore[arg-type]  # literal validado por el modelo
    )


def _tarifa(role: str, rate: float | None, horas: float | None) -> RateCardFact:
    return RateCardFact(
        description=f"Tarifa de {role}",
        confidence=0.9,
        evidence=[_CITA],
        role=role,
        max_rate_eur_hour=rate,
        estimated_hours=horas,
    )


# ── Kit ─────────────────────────────────────────────────────────────────────


def test_sin_documentos_extraidos_lo_dice() -> None:
    """Nunca una lista genérica: el usuario la daría por leída del pliego."""
    kit = construir_kit("EXP-1", [])
    assert kit.sin_extraccion is True
    assert kit.items == []
    # «Sin ficha» se arregla extrayéndola; «extraída» y vacía, no.
    assert kit.estado_ficha == "extraida"
    assert construir_kit("EXP-1", [], estado_ficha="sin_ficha").estado_ficha == "sin_ficha"


def test_un_documento_sin_oportunidad_ni_condiciones() -> None:
    """La ficha del expediente puede enseñar el kit sin pursuit abierto."""
    kit = construir_kit("EXP-1", [_doc("DEUC")])
    assert kit.sin_extraccion is False
    (item,) = kit.items
    assert item.listo is False
    assert item.marcado_por is None
    assert item.subsanable is None  # «no lo dice», que no es «no lo es»


def test_lo_que_dice_el_pliego_viaja_al_kit() -> None:
    """Un documento condicional no puede leerse en el kit como obligatorio."""
    condicion = "Garantía provisional, si el órgano la exige."
    kit = construir_kit(
        "EXP-1", [_doc("Garantía provisional", subsanable=True, description=condicion)]
    )
    assert kit.items[0].subsanable is True
    assert kit.items[0].descripcion == condicion


@pytest.mark.parametrize(
    ("ficha", "estado", "documentos"),
    [
        (None, "sin_ficha", 0),
        ({"status": "pending"}, "sin_ficha", 0),
        ({"status": "failed", "error_detail": "proveedor caído"}, "fallida", 0),
        ({"status": "needs_review", "facts": {}}, "extraida", 0),
        (
            {
                "status": "extracted",
                "facts": {"required_documents": [_doc("DEUC").model_dump()]},
            },
            "extraida",
            1,
        ),
    ],
)
def test_estado_de_la_ficha(
    monkeypatch: pytest.MonkeyPatch, ficha: dict[str, Any] | None, estado: str, documentos: int
) -> None:
    record = ficha and TenderFactSheetRecord.model_validate(
        {"licitacion_id": "EXP-1", "extraction_version": "v", "updated_at": "x", **ficha}
    )
    monkeypatch.setattr(fact_sheet, "get_fact_sheet", lambda lic: record)

    obtenido, docs = ficha_mod._documentos_del_pliego("EXP-1")

    assert obtenido == estado
    assert len(docs) == documentos


def test_orden_por_sobre_y_no_alfabetico() -> None:
    """El sobre A se prepara una vez; el C se escribe cada vez."""
    kit = construir_kit(
        "EXP-1",
        [
            _doc("Memoria técnica", "sobre_c"),
            _doc("Anexo", "otro"),
            _doc("DEUC", "sobre_a"),
            _doc("Oferta económica", "sobre_b"),
        ],
    )
    assert [i.sobre for i in kit.items] == ["sobre_a", "sobre_b", "sobre_c", "otro"]


def test_la_clave_lleva_indice_y_nombre_normalizado() -> None:
    """Ninguno de los dos basta solo: el índice cambia al reordenar y el nombre se repite."""
    assert clave_de(0, _doc("Declaración responsable")) == "0:declaración-responsable"
    assert clave_de(1, _doc("  DEUC   firmado ")) == "1:deuc-firmado"
    kit = construir_kit("EXP-1", [_doc("Certificado"), _doc("Certificado")])
    assert len({i.clave for i in kit.items}) == 2


# ── Responsables: el ledger mezcla marcados y asignaciones ──────────────────


def _evento(payload: Any, actor: int = 1) -> dict[str, Any]:
    return {
        "payload_json": json.dumps(payload),
        "actor_user_id": actor,
        "created_at": "2026-09-18",
    }


def test_asignar_no_desmarca() -> None:
    estado = reducir_eventos(
        [_evento({"clave": "k", "listo": True}), _evento({"clave": "k", "tarea_id": 9})]
    )
    assert estado["k"]["listo"] is True
    assert estado["k"]["tarea_id"] == 9


def test_marcar_no_suelta_la_tarea() -> None:
    estado = reducir_eventos(
        [
            _evento({"clave": "k", "tarea_id": 9}),
            _evento({"clave": "k", "listo": True}, actor=4),
            _evento({"clave": "k", "listo": False}, actor=5),
        ]
    )
    assert estado["k"] == {
        "tarea_id": 9,
        "listo": False,
        "marcado_por": 5,
        "marcado_en": "2026-09-18",
    }


def test_la_ultima_asignacion_manda() -> None:
    estado = reducir_eventos(
        [_evento({"clave": "k", "tarea_id": 1}), _evento({"clave": "k", "tarea_id": 2})]
    )
    assert estado["k"]["tarea_id"] == 2


@pytest.mark.parametrize("basura", ["no-json", json.dumps([1, 2]), json.dumps({"listo": True})])
def test_los_eventos_ilegibles_se_ignoran(basura: str) -> None:
    assert reducir_eventos([{"payload_json": basura, "actor_user_id": 1}]) == {}


@pytest.mark.parametrize("tarea_id", [True, "3"])
def test_un_tarea_id_que_no_es_entero_positivo_se_ignora(tarea_id: Any) -> None:
    estado = reducir_eventos([_evento({"clave": "k", "tarea_id": tarea_id})])
    assert "tarea_id" not in estado["k"]


@pytest.mark.parametrize(
    ("tareas", "esperado"),
    [
        (
            {
                9: {
                    "id": 9,
                    "responsable_user_id": 42,
                    "responsable_name": "Ana",
                    "estado": "en_curso",
                    "vence": "2026-10-01",
                }
            },
            (9, 42, "Ana", "en_curso", "2026-10-01"),
        ),
        # Enseñar a quien la tenía afirmaría un reparto que el equipo deshizo.
        ({}, (None, None, None, None, None)),
    ],
    ids=["tarea-viva", "tarea-borrada"],
)
def test_el_item_lleva_el_responsable_de_su_tarea(
    monkeypatch: pytest.MonkeyPatch, tareas: dict[int, Any], esperado: tuple[Any, ...]
) -> None:
    documento = _doc("DEUC")
    eventos = [_evento({"clave": clave_de(0, documento), "tarea_id": 9})]
    monkeypatch.setattr(kit_mod._repo, "kit_events", lambda org, pid: eventos)

    (item,) = construir_kit(
        "EXP-1", [documento], organization_id=7, pursuit_id=3, tareas=tareas
    ).items

    assert (
        item.tarea_id,
        item.responsable_user_id,
        item.responsable_name,
        item.tarea_estado,
        item.tarea_vence,
    ) == esperado


def test_rectificar_el_sobre_exige_revalidar_sin_perder_la_tarea(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (original,) = construir_kit("EXP-1", [_doc("DEUC", "sobre_a")]).items
    eventos = [
        _evento({"clave": original.clave, "tarea_id": 9}),
        _evento({"clave": original.clave, "listo": True, "huella": original.huella}),
    ]
    monkeypatch.setattr(kit_mod._repo, "kit_events", lambda org, pid: eventos)

    igual, cambiado = (
        construir_kit(
            "EXP-1",
            [_doc("DEUC", sobre)],
            organization_id=7,
            pursuit_id=3,
            tareas={9: {"id": 9}},
        ).items[0]
        for sobre in ("sobre_a", "sobre_b")
    )

    assert igual.listo
    assert cambiado.revisar and not cambiado.listo
    assert (cambiado.marcado_por, cambiado.tarea_id) == (1, 9)


_GARANTIA = _doc("Garantía provisional")
_CLAVE = clave_de(0, _GARANTIA)


@pytest.fixture
def llamadas(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Las llamadas de `asignar_kit_de_pursuit` a tareas, con ledger y pliego doblados."""
    eventos: list[dict[str, Any]] = []
    tareas_vivas: dict[int, dict[str, Any]] = {}
    hechas: list[tuple[str, dict[str, Any]]] = []

    monkeypatch.setattr(ficha_mod, "alcance_resuelto", alcance_fijo(7, "member"))
    detalle = SimpleNamespace(licitacion_id="EXP-1", organization_id=7)
    monkeypatch.setattr(ficha_mod, "get_pursuit", lambda *a, **k: detalle)
    monkeypatch.setattr(ficha_mod, "_documentos_del_pliego", lambda lic: ("extraida", [_GARANTIA]))
    monkeypatch.setattr(ficha_mod, "_tareas_vivas", lambda org, pid: dict(tareas_vivas))
    monkeypatch.setattr(kit_mod._repo, "kit_events", lambda org, pid: list(eventos))
    monkeypatch.setattr(
        kit_mod._repo,
        "append_kit_event",
        lambda **k: eventos.append(_evento(k["payload"], actor=k["actor_user_id"])),
    )

    def _guardar(tipo: str, task_id: int, k: dict[str, Any]) -> dict[str, Any]:
        hechas.append((tipo, k))
        tareas_vivas[task_id] = {
            "id": task_id,
            "responsable_user_id": k["responsable_user_id"],
            "responsable_name": f"U{k['responsable_user_id']}",
            "estado": "pendiente",
            "vence": k.get("vence"),
        }
        return tareas_vivas[task_id]

    monkeypatch.setattr(
        tareas_mod, "create_task", lambda u, p, **k: _guardar("create", 50 + len(tareas_vivas), k)
    )
    monkeypatch.setattr(tareas_mod, "update_task", lambda u, p, t, **k: _guardar("update", t, k))
    return hechas


def test_asignar_crea_la_tarea_con_el_nombre_del_documento(
    llamadas: list[tuple[str, dict[str, Any]]],
) -> None:
    kit = ficha_mod.asignar_kit_de_pursuit(
        1, 3, clave=_CLAVE, responsable_user_id=42, vence="2026-10-01"
    )

    tipo, args = llamadas[0]
    assert tipo == "create"
    assert args["titulo"] == "Kit: Garantía provisional"
    assert args["responsable_user_id"] == 42
    assert kit.items[0].responsable_name == "U42"


def test_asignar_dos_veces_reasigna_en_vez_de_duplicar(
    llamadas: list[tuple[str, dict[str, Any]]],
) -> None:
    """Dos tareas para el mismo papel son dos personas creyendo que lo lleva la otra."""
    ficha_mod.asignar_kit_de_pursuit(1, 3, clave=_CLAVE, responsable_user_id=42)
    kit = ficha_mod.asignar_kit_de_pursuit(1, 3, clave=_CLAVE, responsable_user_id=43)

    assert [tipo for tipo, _ in llamadas] == ["create", "update"]
    assert (kit.items[0].tarea_id, kit.items[0].responsable_user_id) == (50, 43)


def test_una_clave_que_no_esta_en_el_kit_es_un_error(
    llamadas: list[tuple[str, dict[str, Any]]],
) -> None:
    with pytest.raises(ficha_mod.PursuitValidationError):
        ficha_mod.asignar_kit_de_pursuit(1, 3, clave="99:inventado", responsable_user_id=42)
    assert llamadas == []


# ── Margen implícito ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tarifas", "coste"),
    [
        ([_tarifa("Analista", 50, 1000), _tarifa("Arquitecto", 80, 500)], (90_000.0, 2)),
        ([], None),
        ([_tarifa("Analista", 50, 1000), _tarifa("Jefe", 90, None)], (50_000.0, 1)),
        ([_tarifa("Analista", 50, None)], None),
        ([_tarifa("Analista", None, 1000)], None),
    ],
    ids=["suma", "sin-tarifas", "perfil-sin-horas-no-cuenta", "solo-sin-horas", "solo-sin-tarifa"],
)
def test_coste_de_tarifas(tarifas: list[RateCardFact], coste: tuple[float, int] | None) -> None:
    assert coste_de_tarifas(tarifas) == coste


@pytest.mark.parametrize(
    ("precio", "margen_eur", "margen_pct"),
    [
        (100_000, 50_000.0, 0.5),
        # Ofertar bajo coste es una decisión; esconderla no ayuda a tomarla.
        (40_000, -10_000.0, -0.25),
        (0, -50_000.0, None),
    ],
    ids=["positivo", "negativo", "precio-cero-no-divide"],
)
def test_margen_implicito(precio: float, margen_eur: float, margen_pct: float | None) -> None:
    margen = margen_de(precio, [_tarifa("Analista", 50, 1000)])
    assert margen is not None
    assert margen.coste_estimado_eur == 50_000.0
    assert (margen.margen_eur, margen.margen_pct) == (margen_eur, margen_pct)
    assert margen.perfiles == 1
    # Las tarifas del pliego son máximos, no el coste real de la empresa.
    assert "techo" in margen.fuente


def test_sin_tarifas_no_hay_margen() -> None:
    assert margen_de(100_000, []) is None


def test_una_ficha_antigua_sigue_validando() -> None:
    """Aditivas: las familias nuevas nacen vacías, no rompen lo extraído."""
    ficha = TenderFactSheet()
    assert ficha.price_formula == []
    assert ficha.required_documents == []
    assert ficha.rate_cards == []
    assert ficha.budget_breakdown == []
