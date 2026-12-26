"""Consenso de dos lecturas LLM: calibración, lecturas y gate, sin BD.

Lo que se fija: que un consenso sin contraste humano suficiente no cuenta, que
las lecturas no ven lo que se evalúa, y que en el gate el consenso completa el
holdout humano pero no tapa nada de lo que la parte humana suspende.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar

import pytest

import services.consenso_llm as mod
from db.repositories.etiquetas_consenso import Lectura, ParCalibracion
from services.ml.promotion import evaluar_gate
from services.ml.senal_clasificador import evaluar_version_activa
from services.ml_eval import GoldenEvalResult, evaluate_probas

_METRICAS: dict[str, Any] = {
    "f1": 0.9,
    "pr_auc": 0.9,
    "brier": 0.08,
    "n_test": 400,
    "n_positive_test": 120,
    "metrics_reliable": True,
    "split_strategy": "temporal",
}


def _pares(aciertos: int, fallos_si: int, negativos: int, falsos: int = 0) -> list[ParCalibracion]:
    """Positivos humanos acertados y fallados, y negativos con sus falsas alarmas."""
    casos: list[tuple[bool, bool | None]] = (
        [(True, True)] * aciertos
        + [(True, False)] * fallos_si
        + [(False, False)] * (negativos - falsos)
        + [(False, True)] * falsos
    )
    return [{"pregunta": "sap", "humana": h, "consenso": c} for h, c in casos]


def _medida(positivos: int, negativos: int, *, aciertos: int, falsos: int = 0) -> GoldenEvalResult:
    y = [1] * positivos + [0] * negativos
    p = (
        [0.9] * aciertos
        + [0.1] * (positivos - aciertos)
        + [0.9] * falsos
        + [0.1] * (negativos - falsos)
    )
    return evaluate_probas(y, p, keyword_match=[False] * len(y), threshold=0.5)


def _respuesta_a(*, es_ti: bool | None, sap: str | None = None) -> dict[str, object]:
    """La respuesta de la pregunta del etiquetado diario; ``sap`` es la cita."""
    tecnologias = [{"tecnologia": "SAP", "confidence": 0.9, "evidencia": sap}] if sap else []
    return {
        "es_ti": es_ti,
        "confianza_es_ti": 0.9,
        "tecnologias": tecnologias,
        "otros_fabricantes": [],
    }


class TestCalibracion:
    def test_dieciseis_plenos_por_clase_bastan(self) -> None:
        c = mod.calibrar("sap", _pares(16, 0, 16))
        assert c.apta, c.motivos
        assert c.cota_precision >= 0.80

    def test_un_pleno_con_pocos_positivos_no_basta(self) -> None:
        """9 de 9 es un 100 % y no descarta un 70 %."""
        c = mod.calibrar("sap", _pares(9, 0, 44))
        assert c.precision == 1.0 and c.exhaustividad == 1.0
        assert not c.apta
        assert c.cota_exhaustividad < 0.80

    @pytest.mark.parametrize("pares", [_pares(16, 4, 40), _pares(20, 0, 40, falsos=5)])
    def test_se_decide_con_la_cota_y_no_con_el_punto(self, pares: list[ParCalibracion]) -> None:
        """Exhaustividad y precisión de 0,80 justos: el punto pasa, la cota no."""
        c = mod.calibrar("sap", pares)
        assert min(c.precision or 0, c.exhaustividad or 0) >= 0.80
        assert not c.apta

    def test_sin_positivos_humanos_no_se_calibra(self) -> None:
        """El caso de «es TI» el 2026-12-26: 12 revisiones, todas negativas."""
        c = mod.calibrar("es_ti", [{"pregunta": "es_ti", "humana": False, "consenso": False}] * 12)
        assert not c.apta
        assert c.exhaustividad is None

    def test_una_nueva_etiqueta_humana_en_contra_lo_apaga(self) -> None:
        assert mod.calibrar("sap", _pares(17, 0, 30)).apta
        assert not mod.calibrar("sap", _pares(17, 2, 30)).apta

    def test_un_si_humano_sin_consenso_es_uno_no_recuperado(self) -> None:
        """16 aciertos fáciles y 40 discrepancias recuperan 16 de 56, no 16 de 16."""
        c = mod.calibrar(
            "sap",
            [
                *_pares(16, 0, 16),
                *[ParCalibracion(pregunta="sap", humana=True, consenso=None)] * 40,
            ],
        )
        assert (c.humanas, c.comparables, c.positivos) == (72, 32, 56)
        assert c.exhaustividad == pytest.approx(16 / 56)
        assert not c.apta
        assert any(m.startswith("exhaustividad") for m in c.motivos)

    def test_un_no_humano_sin_consenso_no_suma_ni_resta(self) -> None:
        sin_consenso = ParCalibracion(pregunta="sap", humana=False, consenso=None)
        otra_pregunta = ParCalibracion(pregunta="es_ti", humana=True, consenso=False)
        c = mod.calibrar("sap", [*_pares(16, 0, 16), sin_consenso, otra_pregunta])
        assert (c.humanas, c.comparables) == (33, 32)
        assert c.apta
        assert not mod.calibrar("sap", [*_pares(16, 0, 15), sin_consenso]).apta


class TestLecturas:
    _LIC: ClassVar[dict[str, object]] = {
        "id_externo": "X-1",
        "titulo": "Mantenimiento del ERP corporativo",
        "descripcion": "Soporte de los módulos financieros",
        "cpv": "72267000",
        "ml_proba": 0.987654,
        "tecnologia": "SENAL_DE_REGLAS",
        "raw_keywords": "KEYWORD_QUE_CASO",
    }

    def _responder(
        self, monkeypatch: pytest.MonkeyPatch, respuesta: dict[str, object]
    ) -> list[dict[str, Any]]:
        llamadas: list[dict[str, Any]] = []

        def _fake(**kwargs: Any) -> list[str]:
            llamadas.append(kwargs)
            return [json.dumps(respuesta)]

        monkeypatch.setattr(mod, "stream_llm_response", _fake)
        monkeypatch.setattr("services.llm_tech_labeling.stream_llm_response", _fake)
        return llamadas

    def test_ninguna_lectura_ve_lo_que_se_evalua(self, monkeypatch: pytest.MonkeyPatch) -> None:
        llamadas = self._responder(monkeypatch, {"es_ti": True, "sap": False})
        mod.lectura_b(self._LIC, model="m")
        llamadas_a = self._responder(monkeypatch, _respuesta_a(es_ti=True))
        mod.lectura_a(self._LIC, model="m")
        assert llamadas and llamadas_a
        for llamada in (*llamadas, *llamadas_a):
            enviado = str(llamada)
            for prohibido in ("0.987654", "SENAL_DE_REGLAS", "KEYWORD_QUE_CASO"):
                assert prohibido not in enviado
            assert llamada["fallback"] is False
        assert llamadas[0]["question"] != llamadas_a[0]["question"]

    def test_el_identificador_del_golden_no_llega_al_modelo(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Los del repo llevan la etiqueta y la keyword: «g-sap-nokw-01», «g-no-ti-04»."""
        from db.repositories.etiquetas_consenso import PREFIJO_GOLDEN, EjemploPendiente
        from services.ml_eval import load_golden_set

        golden = load_golden_set()
        filas = [
            EjemploPendiente(
                ejemplo_id=PREFIJO_GOLDEN + e.id,
                procedencia="golden",
                titulo=None,
                descripcion=None,
                cpv=None,
                importe=None,
                organo_contratacion=None,
                estado=None,
                fecha_publicacion=None,
            )
            for e in golden
        ]
        anuncios = mod._anuncios(filas)
        assert [id_ for id_, _ in anuncios] == [f["ejemplo_id"] for f in filas]
        llamadas = self._responder(monkeypatch, {"es_ti": True, "sap": False})
        for _, anuncio in anuncios:
            mod.lectura_b(anuncio, model="m")
        llamadas_a = self._responder(monkeypatch, _respuesta_a(es_ti=True))
        for _, anuncio in anuncios:
            mod.lectura_a(anuncio, model="m")
        for lote in (llamadas, llamadas_a):
            assert len(lote) == len(golden) > 0
            for ejemplo, llamada in zip(golden, lote, strict=True):
                enviado = str(llamada["docs"])
                assert ejemplo.titulo in enviado
                assert ejemplo.id not in enviado
                assert PREFIJO_GOLDEN not in enviado

    @pytest.mark.parametrize(
        ("respuesta", "esperada"),
        [
            ({"es_ti": True}, Lectura(True, False)),
            ({"es_ti": False}, Lectura(False, False)),
            ({"es_ti": None}, Lectura(None, None)),
            ({"es_ti": True, "sap": "ERP corporativo"}, Lectura(True, True)),
            # Afirmó SAP con una cita que no está en el anuncio: no se pronuncia.
            ({"es_ti": True, "sap": "migración a S/4HANA"}, Lectura(None, None)),
        ],
    )
    def test_como_se_lee_la_primera(
        self, monkeypatch: pytest.MonkeyPatch, respuesta: dict[str, Any], esperada: Lectura
    ) -> None:
        self._responder(monkeypatch, _respuesta_a(**respuesta))
        assert mod.lectura_a(self._LIC, model="m") == esperada

    def test_la_segunda_lectura_puede_no_pronunciarse(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._responder(monkeypatch, {"objeto": "x", "es_ti": None, "sap": None})
        assert mod.lectura_b(self._LIC, model="m") == Lectura(None, None)

    def test_sap_sin_ser_ti_se_contradice_y_no_cuenta(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._responder(monkeypatch, {"es_ti": False, "sap": True})
        assert mod.lectura_b(self._LIC, model="m") == Lectura(None, None)

    def test_una_respuesta_sin_los_campos_es_un_error_y_no_un_no(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._responder(monkeypatch, {"objeto": "x"})
        with pytest.raises(ValueError):
            mod.lectura_b(self._LIC, model="m")


class TestModelos:
    def _con_claves(self, monkeypatch: pytest.MonkeyPatch, *proveedores: str) -> None:
        monkeypatch.setattr("llm.client.provider_key_available", lambda p: p in proveedores)
        monkeypatch.setattr("llm.disponibilidad.modelo_servido", lambda m: m)

    def test_con_un_proveedor_usa_dos_modelos_suyos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._con_claves(monkeypatch, "nvidia")
        modelos = mod.elegir_modelos()
        assert modelos is not None
        assert modelos[0] != modelos[1]

    def test_prefiere_otro_proveedor(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from llm.client import provider_for

        self._con_claves(monkeypatch, "nvidia", "openai")
        modelos = mod.elegir_modelos()
        assert modelos is not None
        assert provider_for(modelos[0]) != provider_for(modelos[1])

    def test_sin_credencial_no_hay_modelos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._con_claves(monkeypatch)
        assert mod.elegir_modelos() is None


class TestGateConConsenso:
    """El holdout humano de producción tiene 17 ejemplos: por eso no pasaba nadie."""

    _HUMANO = _medida(8, 9, aciertos=7)
    _CONSENSO = _medida(20, 60, aciertos=17, falsos=3)

    def _motivos(self, **kwargs: Any) -> list[str]:
        base: dict[str, Any] = {"metricas_activas": None, "golden": self._HUMANO}
        return evaluar_gate(_METRICAS, **{**base, **kwargs})

    def test_sin_consenso_sigue_faltando_holdout(self) -> None:
        assert self._motivos() == ["golden_holdout_insuficiente: 17 ejemplos < 60"]

    def test_un_consenso_calibrado_completa_el_holdout(self) -> None:
        assert self._motivos(golden_consenso=self._CONSENSO) == []

    def test_no_completa_si_ni_sumando_llega(self) -> None:
        motivos = self._motivos(golden_consenso=_medida(12, 10, aciertos=12))
        assert any(
            m.startswith("golden_holdout_insuficiente: 17 ejemplos humanos") for m in motivos
        )

    def test_lo_que_suspende_la_parte_humana_sigue_bloqueando(self) -> None:
        """Recall incremental humano a cero: el consenso perfecto no lo tapa."""
        motivos = self._motivos(
            golden=_medida(8, 9, aciertos=0), golden_consenso=_medida(20, 60, aciertos=20)
        )
        assert any(m.startswith("recall_no_keyword 0.0000") for m in motivos)

    def test_una_caida_humana_frente_al_activo_bloquea(self) -> None:
        motivos = self._motivos(
            golden_consenso=self._CONSENSO, golden_activo=_medida(8, 9, aciertos=8)
        )
        assert any(m.startswith("f1_golden_humano") for m in motivos)

    def test_un_modelo_que_marca_de_mas_no_pasa_por_el_consenso(self) -> None:
        motivos = self._motivos(golden_consenso=_medida(20, 60, aciertos=20, falsos=40))
        assert any(m.startswith("precision_consenso") for m in motivos)

    def test_con_holdout_humano_suficiente_el_consenso_no_pinta_nada(self) -> None:
        humano = _medida(30, 30, aciertos=25)
        malo = _medida(2, 60, aciertos=0, falsos=50)
        assert self._motivos(golden=humano, golden_consenso=malo) == []


class TestPasoDelCierre:
    """Lanzar es lo que hace a ``_run_periodic`` soltar la ventana del día."""

    @pytest.fixture(autouse=True)
    def _sin_lock(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "scheduler.pipeline_pasos_impl._run_periodic", lambda _n, _s, fn: fn() or "ok"
        )

    @pytest.mark.parametrize(("leidos", "errores", "falla"), [(0, 4, True), (3, 1, False)])
    def test_solo_falla_si_no_pudo_leer_nada(
        self, monkeypatch: pytest.MonkeyPatch, leidos: int, errores: int, falla: bool
    ) -> None:
        from scheduler.pipeline_pasos_impl import _run_llm_consenso

        monkeypatch.setattr(
            mod, "ejecutar", lambda *, presupuesto_s: {"leidos": leidos, "errores": errores}
        )
        if falla:
            with pytest.raises(RuntimeError, match="no pudo leer nada"):
                _run_llm_consenso()
        else:
            _run_llm_consenso()

    def test_se_apagan_por_configuracion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from config import settings
        from scheduler.pipeline_pasos import STEP_SKIPPED
        from scheduler.pipeline_pasos_impl import _run_llm_consenso, _run_tecnologias_auto

        monkeypatch.setattr(settings, "LLM_CONSENSO_ENABLED", False)
        monkeypatch.setattr(settings, "TECNOLOGIAS_AUTO_ENABLED", False)
        assert _run_llm_consenso() == STEP_SKIPPED
        assert _run_tecnologias_auto() == STEP_SKIPPED


def test_si_el_consenso_deja_de_estar_calibrado_se_retira_la_senal() -> None:
    from services.ml.model_artifacts import content_addressed_path

    sha = "ab" * 32
    guardadas = {
        **_METRICAS,
        **{f"golden_holdout_{k}": v for k, v in TestGateConConsenso._HUMANO.as_dict().items()},
        **{f"golden_consenso_{k}": v for k, v in TestGateConConsenso._CONSENSO.as_dict().items()},
    }
    from pathlib import Path

    activa = {
        "version": 3,
        "sha256": sha,
        "path": str(content_addressed_path(Path("data/models/sap_classifier.pkl"), sha)),
        "metrics": guardadas,
    }
    assert evaluar_version_activa(activa, consenso_vigente=True).validada
    caducada = evaluar_version_activa(activa, consenso_vigente=False)
    assert not caducada.validada
    assert "golden_holdout_insuficiente" in caducada.detalle[0]
