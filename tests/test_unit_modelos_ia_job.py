"""La pasada diaria que prueba los modelos de NVIDIA y releva a los que caen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.repositories.modelos_llm import Evaluacion, ModeloEvaluado
from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError
from scheduler.jobs import modelos_ia
from services import modelos_llm
from services.bateria_modelos import ModeloMudoError

_AHORA = datetime.now(UTC)
_A, _B, _C = "nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen/qwen-b", "google/gemma-c"


class _Mundo:
    """La tabla, el catálogo y lo que contesta cada modelo."""

    def __init__(self) -> None:
        self.filas: dict[tuple[str, str], ModeloEvaluado] = {}
        self.catalogo = [_A, _B, _C, "nvidia/nv-embed", "meta/llama"]
        self.retirados: set[str] = set()
        self.medidas: dict[str, float] = {}
        self.fallo: Callable[[str], None] = lambda _modelo: None
        self.probados: list[tuple[str, str]] = []

    def evaluado(self, modelo: str, tarea: str = "etiquetado", **campos: Any) -> None:
        base: dict[str, Any] = {
            "estado": "apto",
            "medida": 0.9,
            "casos": 40,
            "latencia_s": 2.0,
            "motivo": None,
            "evaluado_at": _AHORA,
        }
        self.filas[modelo, tarea] = ModeloEvaluado(
            modelo=modelo,
            tarea=tarea,  # type: ignore[arg-type]  # tarea del test
            **{**base, **campos},
        )

    def titular(self, tarea: str = "etiquetado") -> str | None:
        return next((m for (m, t), f in self.filas.items() if t == tarea and f.titular_desde), None)

    # Lo que sustituye al repositorio y a la batería.
    def listar(self) -> list[ModeloEvaluado]:
        return list(self.filas.values())

    def guardar(self, e: Evaluacion) -> None:
        previa = self.filas.get((e.modelo, e.tarea))
        self.evaluado(
            e.modelo,
            e.tarea,
            estado=e.estado,
            medida=e.medida,
            titular_desde=previa.titular_desde if previa else None,
            referencia=previa.referencia if previa else None,
        )

    def poner_titular(self, tarea: str, modelo: str, *, referencia: float) -> None:
        for clave, f in self.filas.items():
            if clave[1] == tarea:
                es = clave[0] == modelo
                self.filas[clave] = replace(
                    f, titular_desde=_AHORA if es else None, referencia=referencia if es else None
                )

    def evaluar(self, modelo: str, tarea: Any, _casos: object, *, seguir: Any) -> Evaluacion | None:
        self.probados.append((modelo, tarea))
        self.fallo(modelo)
        if not seguir():
            return None
        medida = self.medidas.get(modelo, 0.9)
        return Evaluacion(
            modelo, tarea, "apto" if medida >= 0.85 else "descartado", medida, 40, 2.0, None
        )


@pytest.fixture
def mundo(monkeypatch: pytest.MonkeyPatch) -> _Mundo:
    m = _Mundo()
    monkeypatch.setattr(modelos_llm, "repo", m)
    monkeypatch.setattr(modelos_ia, "repo", m)
    monkeypatch.setattr(modelos_ia, "evaluar", m.evaluar)
    monkeypatch.setattr(modelos_ia, "casos_de", lambda _tarea: ["caso"])
    monkeypatch.setattr(modelos_ia, "leer_catalogo", lambda: set(m.catalogo))
    monkeypatch.setattr(modelos_ia, "provider_key_available", lambda _p: True)
    monkeypatch.setattr(
        modelos_ia, "sondear", lambda modelo: "unserved" if modelo in m.retirados else "ok"
    )
    return m


def test_la_primera_pasada_prueba_lo_admitido_y_deja_titulares(mundo: _Mundo) -> None:
    mundo.medidas = {_A: 0.9, _B: 0.95, _C: 0.4}
    r = modelos_ia.run()
    assert [p for p in mundo.probados if p[1] == "etiquetado"] == [
        (_A, "etiquetado"),
        (_C, "etiquetado"),
        (_B, "etiquetado"),
    ], "el que está en uso va primero"
    assert (_C, "fichas") not in mundo.probados, "suspendió el etiquetado"
    assert (mundo.titular(), mundo.titular("fichas")) == (_B, _B)
    assert r["corte"] is None and r["sin_titular"] == []


def test_lo_probado_esta_semana_no_se_repite(mundo: _Mundo) -> None:
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_A, tarea, titular_desde=_AHORA)
        mundo.evaluado(_B, tarea)
    mundo.evaluado(_C, evaluado_at=_AHORA - timedelta(days=8))
    modelos_ia.run()
    assert mundo.probados[0] == (_C, "etiquetado")
    assert {m for m, _ in mundo.probados} == {_C}


def test_un_titular_retirado_se_releva_sin_esperar_a_probar(mundo: _Mundo) -> None:
    """El relevo sale de lo ya medido: sirve aunque hoy no quede presupuesto."""
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_A, tarea, medida=0.95, titular_desde=_AHORA, referencia=0.95)
        mundo.evaluado(_B, tarea, medida=0.88)
    mundo.catalogo = [_B]
    mundo.retirados = {_A}
    r = modelos_ia.run()
    assert (mundo.titular(), mundo.titular("fichas")) == (_B, _B)
    assert r["degradadas"] == ["etiquetado", "fichas"]


def test_sin_nadie_apto_se_vuelve_a_probar_al_dia_siguiente(mundo: _Mundo) -> None:
    mundo.catalogo = [_B]
    mundo.evaluado(_B, estado="descartado", evaluado_at=_AHORA - timedelta(days=1))
    r = modelos_ia.run()
    assert (_B, "etiquetado") in mundo.probados
    assert r["sin_titular"] == []


def test_un_modelo_mudo_no_se_apunta(mundo: _Mundo) -> None:
    def _mudo(modelo: str) -> None:
        if modelo == _A:
            raise ModeloMudoError(modelo)

    mundo.fallo = _mudo
    modelos_ia.run()
    assert (_A, "etiquetado") not in mundo.filas
    assert mundo.titular() is not None


def test_con_nvidia_caida_se_para_y_no_se_descarta_a_nadie(mundo: _Mundo) -> None:
    def _mudos(modelo: str) -> None:
        raise ModeloMudoError(modelo)

    mundo.catalogo.append("z-ai/glm-d")
    mundo.fallo = _mudos
    r = modelos_ia.run()
    assert len(mundo.probados) == 3
    assert mundo.filas == {}
    assert "no contesta" in r["corte"]


@pytest.mark.parametrize(
    ("error", "corte"),
    [
        (LLMBudgetExceeded("daily", 5.0, 5.0), "presupuesto"),
        (LLMAuthError(model=_A, status_code=401), "clave"),
    ],
)
def test_sin_presupuesto_o_sin_clave_valida_se_para(
    mundo: _Mundo, error: Exception, corte: str
) -> None:
    def _falla(_modelo: str) -> None:
        raise error

    mundo.fallo = _falla
    r = modelos_ia.run()
    assert len(mundo.probados) == 1
    assert corte in r["corte"]


def test_sin_credencial_se_avisa_y_no_se_toca_nada(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modelos_ia, "provider_key_available", lambda _p: False)
    r = modelos_ia.run()
    assert "NVIDIA_API_KEY" in r["corte"]
    assert mundo.probados == []
    assert modelos_ia.main([]) == 1


def test_el_paso_sale_mal_solo_si_una_tarea_se_queda_sin_modelo(mundo: _Mundo) -> None:
    assert modelos_ia.main([]) == 0
    mundo.filas.clear()
    mundo.medidas = {_A: 0.1, _B: 0.1, _C: 0.1}
    assert modelos_ia.main([]) == 1


def test_sin_tiempo_sigue_otro_dia(mundo: _Mundo) -> None:
    r = modelos_ia.run(max_segundos=-1)
    assert mundo.filas == {}
    assert "tiempo" in r["corte"]
    assert modelos_ia.main(["--max-minutos", "-1"]) == 0, "mañana continúa"
