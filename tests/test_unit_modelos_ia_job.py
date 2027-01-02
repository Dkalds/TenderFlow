"""La pasada diaria que prueba los modelos de NVIDIA y releva a los que caen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from db import registros_mantenimiento as registros
from db.repositories.modelos_llm import Evaluacion, ModeloEvaluado
from llm.budget import IAApagada, LLMBudgetExceeded
from llm.providers import LLMAuthError
from observability import alerts
from scheduler.jobs import modelos_ia
from services import bateria_modelos, modelos_llm
from services.bateria_modelos import ModeloMudoError
from services.rag import fact_sheet

_AHORA = datetime.now(UTC)
_A, _B, _C = "nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen/qwen-b", "google/gemma-c"


class _Mundo:
    """La tabla, el catálogo y lo que contesta cada modelo."""

    def __init__(self) -> None:
        self.filas: dict[tuple[str, str], ModeloEvaluado] = {}
        self.catalogo = [_A, _B, _C, "nvidia/nv-embed", "meta/llama"]
        self.retirados: set[str] = set()
        #: Lo que contesta el sondeo a los que no están retirados.
        self.sondeo = "ok"
        self.medidas: dict[str, float] = {}
        self.fallo: Callable[[str], None] = lambda _modelo: None
        self.probados: list[tuple[str, str]] = []
        self.registros: dict[tuple[str, str], SimpleNamespace] = {}
        self.correos: list[dict[str, Any]] = []
        self.correo_sale = True

    def entregar(self, **correo: Any) -> bool:
        self.correos.append(correo)
        return self.correo_sale

    def registrar(self, tipo: str, periodo: str, *, ok: bool, datos: dict[str, Any]) -> None:
        self.registros[tipo, periodo] = SimpleNamespace(ok=ok, datos=dict(datos))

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
            motivo=e.motivo,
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
    monkeypatch.setattr(modelos_ia, "_PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(registros, "leer", lambda tipo, periodo: m.registros.get((tipo, periodo)))
    monkeypatch.setattr(registros, "registrar", m.registrar)
    monkeypatch.setattr(alerts, "_entregar_email", m.entregar)
    monkeypatch.setattr(modelos_ia.settings, "ALERT_EMAIL_TO", "operador@example.com")
    monkeypatch.setattr(modelos_ia.settings, "ALERT_MIN_LEVEL", "warn")
    monkeypatch.setattr(
        modelos_ia, "sondear", lambda modelo: "unserved" if modelo in m.retirados else m.sondeo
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


def test_al_cambiar_la_forma_de_puntuar_se_repite_todo_y_nadie_sale_degradado(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las notas bajan todas: con la referencia de antes, el mismo modelo saldría peor que él."""
    ayer = _AHORA - timedelta(days=1)
    monkeypatch.setitem(modelos_llm.PUNTUA_DESDE, "fichas", _AHORA - timedelta(hours=1))
    mundo.evaluado(_A, titular_desde=ayer, evaluado_at=ayer)
    mundo.evaluado(_B, evaluado_at=ayer)
    mundo.evaluado(_A, "fichas", medida=0.98, titular_desde=ayer, referencia=0.98, evaluado_at=ayer)
    mundo.evaluado(_B, "fichas", medida=0.95, evaluado_at=ayer)
    mundo.catalogo = [_A, _B]
    mundo.medidas = {_A: 0.88, _B: 0.9}
    r = modelos_ia.run()
    assert sorted(mundo.probados) == [(_A, "fichas"), (_B, "fichas")]
    assert (mundo.titular("fichas"), r["relevos"], r["degradadas"]) == (_A, {}, [])
    assert mundo.filas[_A, "fichas"].referencia == 0.88
    mundo.probados.clear()
    mundo.evaluado(_B, "fichas", medida=0.95)
    assert modelos_ia.run()["relevos"] == {"fichas": _B}, "y desde ahí, como siempre"
    assert mundo.probados == []


@pytest.mark.parametrize("primero", [_A, _B])
@pytest.mark.parametrize(
    ("nota", "retirado", "queda"), [(0.88, False, _A), (0.4, False, _B), (0.88, True, _B)]
)
def test_un_corte_a_medio_repetir_no_mezcla_las_dos_maneras_de_puntuar(
    mundo: _Mundo,
    monkeypatch: pytest.MonkeyPatch,
    primero: str,
    nota: float,
    retirado: bool,
    queda: str,
) -> None:
    """Uno con la nota de ahora y otro con la de antes: el segundo ganaría sin ser mejor."""
    ayer = _AHORA - timedelta(days=1)
    monkeypatch.setitem(modelos_llm.PUNTUA_DESDE, "fichas", _AHORA - timedelta(hours=1))
    for m in (_A, _B):
        mundo.evaluado(m, evaluado_at=ayer, titular_desde=ayer if m == _A else None)
        mundo.evaluado(m, "fichas", medida=0.98, evaluado_at=ayer - timedelta(hours=m == primero))
    mundo.filas[_A, "fichas"] = replace(
        mundo.filas[_A, "fichas"], titular_desde=ayer, referencia=0.98
    )
    mundo.catalogo = [_A, _B]
    mundo.medidas = {_A: nota, _B: 0.86}
    mundo.retirados = {_A} if retirado else set()

    def _corta_al_segundo(_modelo: str) -> None:
        if len(mundo.probados) == 2:
            raise LLMBudgetExceeded("daily", 5.0, 5.0)

    mundo.fallo = _corta_al_segundo
    modelos_ia.run()
    mundo.fallo = lambda _modelo: None
    r = modelos_ia.run()
    assert (mundo.titular("fichas"), r["degradadas"]) == (queda, [])
    assert mundo.filas[queda, "fichas"].referencia == mundo.medidas[queda]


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


@pytest.mark.parametrize(
    "error", [ModeloMudoError("no contesta"), LLMAuthError(model="x", status_code=403)]
)
def test_el_que_no_se_deja_usar_se_descarta_y_no_estorba_manana(
    mundo: _Mundo, error: Exception
) -> None:
    """Tres así iban primeros cada día y no dejaban probar a los demás."""
    fallan = {"google/gemma-1", "google/gemma-2", "google/gemma-3"}

    def _falla(modelo: str) -> None:
        if modelo in fallan:
            raise error

    mundo.catalogo += sorted(fallan)
    mundo.fallo = _falla
    r = modelos_ia.run()
    assert mundo.titular() is not None
    assert r["corte"] is None
    assert {m for (m, _), f in mundo.filas.items() if f.estado == "descartado"} == fallan
    mundo.probados.clear()
    modelos_ia.run()
    assert mundo.probados == []


def test_con_nvidia_caida_no_se_descarta_a_nadie_y_se_avisa(mundo: _Mundo) -> None:
    def _mudos(modelo: str) -> None:
        raise ModeloMudoError(modelo)

    mundo.sondeo = "inconclusive"
    mundo.fallo = _mudos
    r = modelos_ia.run()
    assert mundo.filas == {}
    assert r["corte"] == "NVIDIA no contesta"
    assert r["avisar"], "no hay quien haga el trabajo"


def test_un_mal_minuto_no_quita_al_que_valia(mundo: _Mundo) -> None:
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(
            _B, tarea, titular_desde=_AHORA, referencia=0.9, evaluado_at=_AHORA - timedelta(days=8)
        )
        mundo.evaluado(_C, tarea, medida=0.86)
    mundo.catalogo = [_B, _C]

    def _calla_la_primera(modelo: str) -> None:
        if len(mundo.probados) == 1:
            raise ModeloMudoError(modelo)

    mundo.fallo = _calla_la_primera
    modelos_ia.run()
    assert [t for _, t in mundo.probados] == ["etiquetado", "etiquetado", "fichas"]
    assert (mundo.titular(), mundo.titular("fichas")) == (_B, _B)


def test_un_titular_que_calla_se_examina_hoy_y_se_releva(mundo: _Mundo, monkeypatch) -> None:
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_B, tarea, medida=0.95, titular_desde=_AHORA, referencia=0.95)
        mundo.evaluado(_C, tarea, medida=0.9)
    mundo.catalogo = [_B, _C]
    monkeypatch.setattr(modelos_ia, "sondear", lambda m: "inconclusive" if m == _B else "ok")

    def _mudo(modelo: str) -> None:
        if modelo == _B:
            raise ModeloMudoError(modelo)

    mundo.fallo = _mudo
    r = modelos_ia.run()
    assert {m for m, _ in mundo.probados} == {_B}
    assert (mundo.titular(), mundo.titular("fichas")) == (_C, _C)
    assert not r["avisar"]


def test_retirado_el_unico_apto_se_prueba_a_los_demas_y_se_avisa(mundo: _Mundo) -> None:
    mundo.evaluado(_B, titular_desde=_AHORA, referencia=0.9)
    mundo.evaluado(_C, estado="descartado", evaluado_at=_AHORA - timedelta(days=1))
    mundo.retirados = {_B}
    mundo.catalogo = [_C]
    mundo.medidas = {_C: 0.1}
    r = modelos_ia.run()
    assert (_C, "etiquetado") in mundo.probados, "sin nadie apto no se espera una semana"
    assert mundo.filas[_B, "etiquetado"].estado == "descartado"
    assert "etiquetado" in r["sin_titular"]
    assert r["avisar"]


def test_con_la_clave_rechazada_se_para_y_se_avisa(mundo: _Mundo) -> None:
    def _falla(modelo: str) -> None:
        raise LLMAuthError(model=modelo, status_code=401)

    mundo.sondeo = "auth"
    mundo.fallo = _falla
    r = modelos_ia.run()
    assert len(mundo.probados) == 1
    assert mundo.filas == {}
    assert "clave" in r["corte"] and r["avisar"]


def test_sin_presupuesto_se_para_y_se_sigue_otro_dia(mundo: _Mundo) -> None:
    def _falla(_modelo: str) -> None:
        raise LLMBudgetExceeded("daily", 5.0, 5.0)

    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_B, tarea, titular_desde=_AHORA)
    mundo.fallo = _falla
    r = modelos_ia.run()
    assert len(mundo.probados) == 1
    assert "presupuesto" in r["corte"] and not r["avisar"]


@pytest.mark.parametrize(
    ("corte", "avisa"), [(IAApagada(), False), (LLMBudgetExceeded("daily", 5.0, 5.0), True)]
)
def test_con_la_ia_apagada_no_se_avisa_de_que_falta_modelo(
    mundo: _Mundo, corte: LLMBudgetExceeded, avisa: bool
) -> None:
    """Sin titular y sin nada por estrenar avisa, salvo que alguien la apagara a propósito."""

    def _falla(_modelo: str) -> None:
        raise corte

    mundo.fallo = _falla
    r = modelos_ia.run()
    assert r["sin_titular"] and r["corte"] == corte.motivo
    assert r["avisar"] is avisa


def test_medio_presupuesto_del_dia_se_guarda_para_los_clientes(mundo: _Mundo, monkeypatch) -> None:
    monkeypatch.setattr(modelos_ia.settings, "LLM_BUDGET_USD_DAILY", 4.0)
    monkeypatch.setattr(
        modelos_ia, "get_budget_guard", lambda: SimpleNamespace(spent=lambda _ventana: 2.0)
    )
    r = modelos_ia.run()
    assert mundo.filas == {}
    assert "medio presupuesto" in r["corte"]


def test_sin_catalogo_se_prueban_los_conocidos(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _caido() -> set[str]:
        raise requests.ConnectionError("sin red")

    monkeypatch.setattr(modelos_ia, "leer_catalogo", _caido)
    r = modelos_ia.run()
    assert (_A, "etiquetado") in mundo.probados
    assert (_B, "etiquetado") not in mundo.probados
    assert "catálogo" in r["corte"] and not r["avisar"]

    mundo.filas.clear()
    mundo.medidas = dict.fromkeys(modelos_ia.AVAILABLE_MODELS, 0.1)
    r = modelos_ia.run()
    assert "catálogo" in r["corte"] and r["avisar"], "no queda nadie apto"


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


def _con_titular(mundo: _Mundo, *reservas: str, **reserva: Any) -> None:
    """``_A`` hace las dos tareas, ya avisado, y detrás están ``reservas``."""
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_A, tarea, titular_desde=_AHORA, referencia=0.9)
        for modelo in reservas:
            mundo.evaluado(modelo, tarea, **reserva)
    mundo.catalogo = [_A, *reservas]
    assert modelos_ia.main([]) == 0
    assert mundo.correos == []


def test_si_cambia_el_modelo_de_una_tarea_llega_un_correo_y_si_no_ninguno(mundo: _Mundo) -> None:
    _con_titular(mundo, _C, medida=0.92)
    mundo.evaluado(_C, "fichas", medida=0.98)
    modelos_ia.main([])
    modelos_ia.main([])
    (correo,) = mundo.correos
    assert correo["recipient"] == "operador@example.com"
    assert "fichas de los pliegos" in correo["subject"]
    assert "etiquetado" not in correo["subject"]
    assert f"antes, {_A} (apto, nota del 90%); ahora, {_C} (apto, nota del 98%)" in correo["texto"]


def test_un_relevo_en_la_primera_pasada_de_todas_tambien_se_avisa(mundo: _Mundo) -> None:
    mundo.evaluado(_A, titular_desde=_AHORA)
    mundo.evaluado(_C)
    mundo.retirados = {_A}
    modelos_ia.main([])
    assert mundo.correos and f"antes, {_A} (" in mundo.correos[0]["texto"]


def test_si_el_correo_no_sale_se_vuelve_a_intentar_en_la_pasada_siguiente(mundo: _Mundo) -> None:
    _con_titular(mundo, _C)
    mundo.retirados = {_A}
    mundo.correo_sale = False
    modelos_ia.main([])
    intentos = len(mundo.correos)
    assert intentos
    mundo.correo_sale = True
    modelos_ia.main([])
    modelos_ia.main([])
    assert len(mundo.correos) == intentos + 1
    assert f"antes, {_A} (NVIDIA ya no lo sirve); ahora, {_C} (" in mundo.correos[-1]["texto"]


def test_un_relevo_de_una_pasada_que_se_rompe_se_avisa_en_la_siguiente(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    _con_titular(mundo, _C)
    mundo.retirados = {_A}

    def _rota() -> None:
        raise RuntimeError("la base se cayó")

    with monkeypatch.context() as m:
        m.setattr(modelos_ia, "leer_catalogo", _rota)
        with pytest.raises(RuntimeError):
            modelos_ia.main([])
    assert mundo.correos == [] and mundo.titular() == _C
    modelos_ia.main([])
    assert len(mundo.correos) == 1


def test_sin_ningun_modelo_aprobado_el_correo_no_dice_que_haya_otro(mundo: _Mundo) -> None:
    """``_A`` es también el configurado: retirado, el trabajo pasa a otro que nadie examinó."""
    _con_titular(mundo)
    mundo.retirados = {_A}
    assert modelos_ia.main([]) == 1
    (correo,) = mundo.correos
    assert "ahora, ninguno aprueba" in correo["texto"]


@pytest.mark.parametrize("avisado", [_A, _B])
def test_quien_suspende_deja_la_tarea_a_su_reserva_y_ese_es_el_que_se_nombra(
    mundo: _Mundo, avisado: str
) -> None:
    """Lo mismo que usan los trabajos mientras no hay titular nuevo."""
    mundo.evaluado(_A, estado="descartado", titular_desde=_AHORA)
    mundo.evaluado(_B)
    assert modelos_ia._en_uso() == {"etiquetado": _B, "fichas": None}
    modelos_ia._guardar_avisado({"etiquetado": avisado, "fichas": None})
    modelos_ia._avisar_de_cambios()
    assert len(mundo.correos) == (avisado != _B)


@pytest.mark.parametrize(("acierto", "entra"), [(0.7, False), (0.9, True), (0.95, True)])
def test_una_pregunta_nueva_de_fichas_se_examina_una_vez_y_no_entra_si_acierta_menos(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch, acierto: float, entra: bool
) -> None:
    mundo.evaluado(_A, titular_desde=_AHORA)
    # La nota guardada es de otro día y de otros pliegos: no se compara con ella.
    mundo.evaluado(_A, "fichas", titular_desde=_AHORA, medida=1.0)
    for tarea in ("etiquetado", "fichas"):
        mundo.evaluado(_B, tarea)
        mundo.evaluado(_C, tarea)
    guardados: dict[str, SimpleNamespace] = {}
    leidos: list[tuple[str, str, str | None]] = []

    def _extraer(_paginas: Any, *, licitacion_id: str, model: str, pregunta: str | None) -> Any:
        leidos.append((licitacion_id, model, pregunta))
        # De los veinte pliegos, la pregunta vigente acierta dieciocho.
        bien = int(licitacion_id) < 20 * (acierto if pregunta == "Texto" else 0.9)
        return [SimpleNamespace(weight_pct=60.0 if bien else 1.0, evidence=[])]

    pliegos = [(str(i), [], [60.0]) for i in range(20)]
    monkeypatch.setattr(fact_sheet, "PREGUNTA_CANDIDATA", fact_sheet.Pregunta("v-nueva", "Texto"))
    monkeypatch.setattr(bateria_modelos, "_expedientes_fichas", lambda: pliegos)
    monkeypatch.setattr(fact_sheet, "extraer_criterios", _extraer)
    monkeypatch.setattr(registros, "leer", lambda _tipo, version: guardados.get(version))
    monkeypatch.setattr(
        registros,
        "registrar",
        lambda _tipo, version, *, ok, datos: guardados.update(
            {version: SimpleNamespace(ok=ok, datos=datos)}
        ),
    )
    modelos_ia.run()
    modelos_ia.run()
    assert sorted(leidos, key=str) == sorted(
        ((i, _A, p) for i, *_ in pliegos for p in ("Texto", None)), key=str
    ), "las dos preguntas, con el titular, los mismos pliegos y una sola vez"
    assert guardados["v-nueva"].ok is entra
    assert guardados["v-nueva"].datos["vigente"] == 0.9
    assert (fact_sheet.pregunta_vigente().version == "v-nueva") is entra


def test_sin_tiempo_sigue_otro_dia(mundo: _Mundo) -> None:
    r = modelos_ia.run(max_segundos=-1)
    assert mundo.filas == {}
    assert "tiempo" in r["corte"]


def test_sin_modelo_apto_se_calla_mientras_estrena_y_avisa_si_se_atasca(
    mundo: _Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    mundo.medidas = {_A: 0.1, _B: 0.1, _C: 0.1}

    def _una_por_pasada() -> modelos_ia.Resumen:
        quedan = iter([True, False])
        monkeypatch.setattr(modelos_ia._Pasada, "_seguir", lambda _self: next(quedan))
        return modelos_ia.run()

    for _ in range(2):
        r = _una_por_pasada()
        assert r["sin_titular"] and not r["avisar"], "mañana estrena otro"
    r = _una_por_pasada()
    assert r["corte"] is None and r["avisar"], "ya se probaron todos"
    for clave, f in mundo.filas.items():
        mundo.filas[clave] = replace(f, evaluado_at=_AHORA - timedelta(days=1))
    r = _una_por_pasada()
    assert "tiempo" in r["corte"] and r["avisar"]
