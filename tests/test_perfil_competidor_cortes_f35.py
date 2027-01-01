"""El perfil de competidor publica los cortes por procedimiento y tramo.

Se calculan sobre la **misma actividad filtrada** que ``totales``, y el contrato
los declara con su ``n`` y su mínimo.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.mercado import FilasPerfil
from services.competitive import mercado as svc
from services.competitive.batallas import corte_por_procedimiento, corte_por_tramo
from shared.dto import CompetitiveCompanyProfileDTO


def _adjudicacion(
    i: int,
    adjudicado: float,
    *,
    procedimiento: str = "1",
    presupuesto: float = 100_000,
    lote: float | None = None,
) -> Any:
    return {
        "licitacion_id": f"LIC-{i}",
        "titulo": f"Expediente {i}",
        "fecha_adjudicacion": "2026-03-01",
        "importe_adjudicado": adjudicado,
        "n_ofertas_recibidas": 3,
        "presupuesto_licitacion": presupuesto,
        # `BASE_COMPARABLE_SQL`: el lote si lo hay, si no el expediente.
        "presupuesto_comparable": presupuesto if lote is None else lote,
        "organo_contratacion": "Órgano",
        "ccaa": "Madrid",
        "cpv": "72000000",
        "tecnologia": "SAP",
        "procedimiento": procedimiento,
    }


#: Cinco abiertos de 100k adjudicados a 80k: baja 0,20.
_ABIERTOS = [_adjudicacion(i, 80_000) for i in range(5)]
_NEGOCIADOS = [
    _adjudicacion(10 + i, 9_000, procedimiento="3", presupuesto=10_000) for i in range(2)
]
#: Los dos pares que no son una baja: 87.095 € sobre un lote de 100 € de un expediente
#: de 123.504 € (contra el expediente parecería una del 29,5 %) y un adjudicado de 0.
_IMPOSIBLES = [_adjudicacion(20, 87_095, presupuesto=123_504, lote=100), _adjudicacion(21, 0)]


def _perfil(monkeypatch: pytest.MonkeyPatch, actividad: list[Any]) -> dict[str, Any]:
    filas = FilasPerfil(
        identidades=[{"empresa_id": 1, "nombre_canonico": "Rival SA", "nif_canonico": None}],
        historia=[{"contratos": 7, "importe_total": 418_000}],
        actividad=actividad,
        base=actividad,
        posicion=[],
        utes=[],
        actividad_utes=[],
        miembros_utes=[],
    )
    monkeypatch.setattr(svc.mercado_repo, "filas_perfil_empresa", lambda *a, **k: filas)
    # Las actas son otra consulta (``tests/test_puntuaciones_acta_repo.py``).
    monkeypatch.setattr(svc, "perfil_por_criterio", lambda *a, **k: None)
    return svc.perfil_empresa(1)


def test_los_cortes_del_dossier_respetan_el_minimo(monkeypatch: pytest.MonkeyPatch) -> None:
    perfil = _perfil(monkeypatch, _ABIERTOS + _NEGOCIADOS)
    perfil.pop("_exists", None)
    dto = CompetitiveCompanyProfileDTO.model_validate(perfil)
    assert dto.corte_min_n == 5

    pequena, grande = sorted(dto.por_procedimiento, key=lambda c: c.n)
    # La etiqueta del procedimiento, no el código crudo.
    assert grande.clave != "1"
    assert grande.n == 5
    assert grande.baja_media == pytest.approx(0.2)
    assert grande.importe_total == pytest.approx(400_000)
    # Por debajo del mínimo: la celda sale con su `n`, sin media.
    assert (pequena.n, pequena.baja_media, pequena.importe_total) == (2, None, None)

    tramos = {c.clave: (c.n, c.baja_media) for c in dto.por_tramo_importe}
    assert tramos == {"60k-140k": (5, pytest.approx(0.2)), "< 15k": (2, None)}


def test_un_par_imposible_cuenta_como_contrato_pero_no_ensena_baja(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    perfil = _perfil(monkeypatch, _ABIERTOS + _IMPOSIBLES)
    assert perfil["totales"]["baja_media_pct"] == pytest.approx(20.0)
    assert perfil["totales"]["contratos"] == 7

    bajas = {c["licitacion_id"]: c["baja_pct"] for c in perfil["contratos_recientes"]}
    assert (bajas["LIC-20"], bajas["LIC-21"]) == (None, None)
    assert bajas["LIC-0"] == pytest.approx(20.0)


def test_la_baja_de_un_contrato_reciente_se_mide_contra_el_lote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    perfil = _perfil(monkeypatch, [_adjudicacion(30, 15_000, lote=20_000)])
    (contrato,) = perfil["contratos_recientes"]
    assert contrato["baja_pct"] == pytest.approx(25.0)


def test_el_corte_cuenta_los_pares_imposibles_pero_no_los_promedia() -> None:
    filas = [{**f, "importe": f["presupuesto_licitacion"]} for f in _ABIERTOS + _IMPOSIBLES]
    (celda,) = corte_por_procedimiento(filas)
    assert celda.n == 7
    assert celda.baja_media == pytest.approx(0.2)
    # La baja se mide contra el lote, pero el régimen LCSP lo fija el expediente:
    # el lote de 100 € de un expediente de 123.504 € no es un contrato menor.
    assert {c.clave: c.n for c in corte_por_tramo(filas)} == {"60k-140k": 7}


def test_el_dossier_dice_con_que_gana_y_cuanto_pesan_sus_mayores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un contrato con dos tecnologías cuenta en las dos; con una en el alcance, solo en esa.

    El peso de cada una es sobre todo lo ganado, así que no suman 100.
    """
    actividad = [
        _adjudicacion(1, 60_000) | {"tecnologia": "SAP, MICROSOFT"},
        _adjudicacion(2, 30_000),
        _adjudicacion(3, 10_000) | {"tecnologia": None},
    ]
    dto = CompetitiveCompanyProfileDTO.model_validate(
        {k: v for k, v in _perfil(monkeypatch, actividad).items() if k != "_exists"}
    )
    assert [(t.label, t.contratos, t.importe, t.cuota_empresa_pct) for t in dto.por_tecnologia] == [
        ("SAP", 2, 90_000, 90),
        ("MICROSOFT", 1, 60_000, 60),
    ]
    assert dto.totales.pct_mayor_contrato == 60
    assert dto.totales.pct_dos_mayores_contratos == 90
    assert dto.totales.comparables == 3

    solo_sap = svc.perfil_empresa(1, tecnologias=["SAP"])["por_tecnologia"]
    assert [t["label"] for t in solo_sap] == ["SAP"]
