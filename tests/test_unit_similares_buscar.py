"""Predecesor y expedientes similares (C1.3): ``services/similares.py`` con el repo doblado.

Son dos preguntas asimétricas: proponer un incumbente equivocado hace preparar la
oferta contra un competidor que no existe; una fila de más en «similares» solo ocupa
sitio. Las consultas se prueban contra Postgres en ``tests/test_repo_similares.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.similares as mod
from db.repositories.similares import candidatos_a_predecesor
from services.similares import (
    UMBRAL_PREDECESOR,
    UMBRAL_SOLAPE_FTS,
    _baja,
    _cpv4,
    _solape,
    _terminos,
)

_TITULO = "Servicio de mantenimiento de sistemas informáticos municipales"
_OBJETIVO = {
    "id_externo": "EXP-2026-100",
    "titulo": _TITULO,
    "descripcion": "Mantenimiento evolutivo y correctivo",
    "cpv": "72500000",
    "organo_id": 5,
    "organo_contratacion": "Ayuntamiento de León",
    "fecha_publicacion": "2026-01-15",
}


@pytest.mark.parametrize(
    ("texto", "terminos"),
    [
        # Sin quitar las palabras administrativas, todo se parecería a todo.
        ("Servicio de limpieza", {"limpieza"}),
        ("Mantenimiento de ascensores", {"ascensores"}),
        ("de la el en", set()),
        (None, set()),
        ("", set()),
    ],
)
def test_terminos(texto: str | None, terminos: set[str]) -> None:
    assert _terminos(texto) == terminos


def test_solape_separa_dos_redacciones_de_dos_objetos() -> None:
    sap = "Servicio de mantenimiento de la plataforma SAP S/4HANA"
    assert _solape(sap, "Mantenimiento evolutivo de plataforma SAP S/4HANA") >= UMBRAL_SOLAPE_FTS
    assert _solape(sap, "Suministro de reactivos de laboratorio") < UMBRAL_SOLAPE_FTS
    assert _solape(None, "algo") == _solape("algo", None) == 0.0


@pytest.mark.parametrize(
    ("cpv", "esperado"),
    [
        ("72267100-0", "7226"),
        (None, None),
        ("", None),
        ("72", None),
        ("AB12", None),
        ("72-6", None),
    ],
)
def test_cpv4(cpv: str | None, esperado: str | None) -> None:
    assert _cpv4(cpv) == esperado


@pytest.mark.parametrize(
    ("importe", "adjudicado", "baja"),
    [
        (100_000, 80_000, 20.0),
        # Sin datos no se inventa.
        (None, 80_000, None),
        (100_000, None, None),
        (0, 80_000, None),
        (-10, 80_000, None),
    ],
)
def test_baja(importe: float | None, adjudicado: float | None, baja: float | None) -> None:
    assert _baja(importe, adjudicado) == baja


def test_el_predecesor_exige_mas_evidencia_que_un_similar() -> None:
    assert UMBRAL_PREDECESOR > UMBRAL_SOLAPE_FTS


class _RepoDoble:
    def __init__(self) -> None:
        self.expediente: dict[str, Any] | None = _OBJETIVO
        self.previos: list[dict[str, Any]] = []
        self.otros: list[dict[str, Any]] = []
        self.pedidos: dict[str, dict[str, Any]] = {}

    def objetivo(self, id_externo: str) -> dict[str, Any] | None:
        return self.expediente

    def candidatos_a_predecesor(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.pedidos["predecesor"] = kwargs
        return self.previos

    def candidatos_a_similar(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.pedidos["similar"] = kwargs
        return self.otros


def _fila(id_externo: str = "EXP-2025-001", titulo: str = _TITULO, **extra: Any) -> dict[str, Any]:
    return {"id_externo": id_externo, "titulo": titulo, **extra}


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> _RepoDoble:
    """Con los embeddings apagados: el camino por defecto en CI."""
    doble = _RepoDoble()
    monkeypatch.setattr(mod, "repo", doble)
    monkeypatch.setattr(mod, "embeddings_masivos_disponibles", lambda: False)
    return doble


def test_un_expediente_que_no_existe_devuelve_nada(repo: _RepoDoble) -> None:
    repo.expediente = None
    assert mod.buscar("NO-EXISTE") is None


def test_sin_candidatos_el_metodo_se_declara_igualmente(repo: _RepoDoble) -> None:
    """Una lista ordenada por un criterio desconocido no se puede interpretar."""
    resultado = mod.buscar("EXP-2026-100")
    assert resultado.predecesor is None
    assert resultado.similares == []
    assert resultado.metodo == "fts"
    assert resultado.n == 0


@pytest.mark.parametrize("falla", [False, True], ids=["modelo-sano", "modelo-caido"])
def test_con_embeddings_ordena_el_modelo_y_si_falla_los_terminos(
    repo: _RepoDoble, monkeypatch: pytest.MonkeyPatch, falla: bool
) -> None:
    """Sin el fallback, un fallo del modelo dejaría la ficha sin similares."""

    def _semantic_match(texto: str, corpus: list[str], threshold: float = 0.0) -> Any:
        if falla:
            raise RuntimeError("modelo no cargado")
        return [(0, 0.9)]

    monkeypatch.setattr(mod, "embeddings_masivos_disponibles", lambda: True)
    monkeypatch.setattr(mod, "semantic_match", _semantic_match)
    repo.otros = [_fila()]

    resultado = mod.buscar("EXP-2026-100")
    assert resultado.metodo == ("fts" if falla else "embedding")
    assert [c.id_externo for c in resultado.similares] == ["EXP-2025-001"]


def test_un_parecido_suficiente_se_propone_con_su_baja(repo: _RepoDoble) -> None:
    repo.previos = [
        _fila(
            importe_base_sin_iva=100_000.0,
            importe_adjudicado=80_000.0,
            adjudicatario="Integradora S.A.",
            fecha_adjudicacion="2022-06-01",
        )
    ]

    predecesor = mod.buscar("EXP-2026-100").predecesor
    assert predecesor is not None
    assert predecesor.adjudicatario == "Integradora S.A."
    assert predecesor.baja_pct == 20.0


def test_por_debajo_del_umbral_no_se_afirma_un_incumbente(repo: _RepoDoble) -> None:
    repo.previos = [_fila(titulo="Obras de pavimentación del casco antiguo")]
    assert mod.buscar("EXP-2026-100").predecesor is None


def test_solo_el_predecesor_se_pide_acotado_al_organo(repo: _RepoDoble) -> None:
    mod.buscar("EXP-2026-100")

    predecesor = repo.pedidos["predecesor"]
    assert predecesor["organo_id"] == 5
    assert predecesor["cpv4"] == "7250"
    assert predecesor["antes_de"] == "2026-01-15"
    assert "organo_id" not in repo.pedidos["similar"], "lo parecido es de cualquier órgano"


def test_con_el_organo_resuelto_la_consulta_acota_por_su_id() -> None:
    with (
        patch("db.repositories.similares.connect_read") as conexion,
        patch("db.repositories.similares.rows_to_dicts", return_value=[]),
    ):
        candidatos_a_predecesor(
            id_externo="X", organo_id=5, organo_contratacion="Otro", cpv4="7250", antes_de=None
        )

    sql, params = conexion.return_value.__enter__.return_value.execute.call_args.args
    assert "l.organo_id = %s" in sql
    assert params == ["X", "7250%", 5, 50]


def test_el_tope_de_similares_se_respeta_y_n_cuenta_todo_lo_mirado(repo: _RepoDoble) -> None:
    repo.otros = [_fila(f"EXP-2025-{i:03d}") for i in range(5)]
    repo.previos = repo.otros[:2]

    resultado = mod.buscar("EXP-2026-100", max_similares=2)
    assert len(resultado.similares) == 2
    assert resultado.n == 7


def test_el_similar_no_lleva_datos_de_adjudicacion(repo: _RepoDoble) -> None:
    """Solo el predecesor afirma quién ganó; un similar no."""
    repo.otros = [
        _fila(
            importe_base_sin_iva=50_000.0,
            importe_adjudicado=40_000.0,
            adjudicatario="Otra S.L.",
            fecha_adjudicacion="2025-02-02",
        )
    ]

    similar = mod.buscar("EXP-2026-100").similares[0]
    assert similar.adjudicatario is None
    assert similar.importe_adjudicado is None
    assert similar.baja_pct is None
    assert similar.importe == 50_000.0


def test_sin_base_declarada_cae_al_importe_historico(repo: _RepoDoble) -> None:
    repo.otros = [_fila(importe=30_000.0)]
    assert mod.buscar("EXP-2026-100").similares[0].importe == 30_000.0


def test_la_ruta_existe_y_esta_tipada_con_su_metodo_y_su_n() -> None:
    from api.app import app

    esquema = app.openapi()
    operacion = esquema["paths"]["/api/v1/licitaciones/{id_externo}/similares"]["get"]
    ref = operacion["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert {"metodo", "n"} <= set(
        esquema["components"]["schemas"][ref.split("/")[-1]]["properties"]
    )
