"""Consenso LLM contra el schema real (v211): cola, columnas generadas y calibración.

Solo se dobla la llamada al proveedor. Los anuncios son sintéticos.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg
import pytest

import services.consenso_llm as mod
from db.database import connect
from db.repositories import etiquetas_consenso as repo
from db.repositories.etiquetas_consenso import Lectura
from db.repositories.feedback import FUENTE_LEGADO, FUENTE_REVISION_TI
from observability.ops_events import flush_events


@pytest.fixture(autouse=True)
def _bd(tmp_db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    # El golden del repo cambia por su cuenta: aquí no pinta nada.
    monkeypatch.setattr("services.ml_eval.load_golden_set", list)


def _licitacion(
    id_externo: str, titulo: str = "Servicio informático", cpv: str = "72000000"
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, cpv, fuente, fecha_publicacion, "
            "fecha_extraccion, ml_proba) "
            "VALUES (%s, %s, %s, 'placsp', '2026-09-01', CURRENT_TIMESTAMP, 0.5)",
            (id_externo, titulo, cpv),
        )


def _humana(id_externo: str, relevante: bool, source: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
            "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
            (id_externo, int(relevante), source),
        )


def _guardar(id_externo: str, a: Lectura, b: Lectura) -> None:
    repo.guardar(id_externo, a, b, modelo_a="a", modelo_b="b", version=mod.VERSION)


def _fila(id_externo: str) -> tuple[Any, ...]:
    with connect() as c:
        fila = c.execute(
            "SELECT procedencia, origen, es_ti, sap, intentos FROM etiquetas_consenso "
            "WHERE ejemplo_id = %s",
            (id_externo,),
        ).fetchone()
    assert fila is not None
    return tuple(fila)


@pytest.mark.parametrize(
    ("a", "b", "es_ti", "sap"),
    [
        (Lectura(True, True), Lectura(True, True), True, True),
        (Lectura(True, False), Lectura(True, True), True, None),
        (Lectura(True, False), Lectura(False, False), None, False),
        (Lectura(None, None), Lectura(True, False), None, None),
    ],
)
def test_solo_hay_etiqueta_donde_las_dos_coinciden(
    a: Lectura, b: Lectura, es_ti: bool | None, sap: bool | None
) -> None:
    _licitacion("L1")
    repo.encolar_muestra(["L1"])
    _guardar("L1", a, b)
    assert _fila("L1") == ("muestra", "llm_consenso", es_ti, sap, 0)


def test_una_fila_de_consenso_no_puede_hacerse_pasar_por_humana() -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute(
            "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia, origen) "
            "VALUES ('X', 'muestra', 'human')"
        )


def test_lo_que_etiqueta_una_persona_calibra_y_deja_de_completar() -> None:
    for id_ in ("L1", "L2"):
        _licitacion(id_)
    repo.encolar_muestra(["L1", "L2"])
    for id_ in ("L1", "L2"):
        _guardar(id_, Lectura(True, False), Lectura(True, False))
    assert [e["id_externo"] for e in repo.ejemplos("es_ti")] == ["L1", "L2"]
    assert repo.pares_calibracion() == []

    _humana("L1", False, FUENTE_REVISION_TI)
    # Antes incluso de que la pasada siguiente la reencole como humana.
    assert [e["id_externo"] for e in repo.ejemplos("es_ti")] == ["L2"]
    assert repo.encolar_humanas() == 1
    assert repo.encolar_humanas() == 0
    assert _fila("L1")[0] == "humana"
    assert repo.pares_calibracion() == [{"pregunta": "es_ti", "humana": False, "consenso": True}]


def test_cada_etiqueta_humana_calibra_solo_la_pregunta_que_contesto() -> None:
    """``human`` significaba «es SAP» y ``revision_ti`` significa «es TI»."""
    _licitacion("L1")
    _humana("L1", False, FUENTE_LEGADO)
    _humana("L1", True, FUENTE_REVISION_TI)
    repo.encolar_humanas()
    repo.encolar_golden({"g1": True})
    _guardar("L1", Lectura(True, False), Lectura(True, False))
    _guardar(repo.PREFIJO_GOLDEN + "g1", Lectura(True, True), Lectura(True, False))
    pares = sorted(repo.pares_calibracion(), key=str)
    assert pares == [
        {"pregunta": "es_ti", "humana": True, "consenso": True},
        {"pregunta": "sap", "humana": False, "consenso": False},
        {"pregunta": "sap", "humana": True, "consenso": None},
    ]


def test_el_refuerzo_sap_no_cuenta_para_es_ti() -> None:
    from db.repositories.tecnologia_pliego import TechSignal, TecnologiaPliegoRepository

    _licitacion("L1")
    _licitacion("L2")
    TecnologiaPliegoRepository().upsert_signals(
        "L1", method="llm_metadata", signal_version="v/m", scores={"SAP": TechSignal(score=0.9)}
    )
    assert repo.encolar_refuerzo_sap(limite=60, semilla="s") == 1
    _guardar("L1", Lectura(True, True), Lectura(True, True))
    assert repo.ejemplos("es_ti") == []
    assert [e["etiqueta"] for e in repo.ejemplos("sap")] == [True]


class TestPasada:
    @pytest.fixture(autouse=True)
    def _modelos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mod, "lectores", lambda: ("a", "b"))

    @staticmethod
    def _llm(monkeypatch: pytest.MonkeyPatch, *, segunda_es_ti: bool = True) -> list[str]:
        llamadas: list[str] = []

        def _fake(**kwargs: Any) -> list[str]:
            llamadas.append(kwargs["model"])
            if kwargs["model"] == "a":
                return ['{"es_ti": true, "confianza_es_ti": 0.9, "tecnologias": []}']
            return [json.dumps({"es_ti": segunda_es_ti, "sap": False})]

        monkeypatch.setattr(mod, "stream_llm_response", _fake)
        monkeypatch.setattr("services.llm_tech_labeling.stream_llm_response", _fake)
        return llamadas

    def test_elige_la_muestra_una_vez_lee_y_no_repite(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for i in range(5):
            _licitacion(f"L{i}")
        llamadas = self._llm(monkeypatch)
        counts = mod.ejecutar(presupuesto_s=60)
        assert counts["leidos"] == 5 and counts["errores"] == 0
        assert len(llamadas) == 10
        assert len(repo.ejemplos("es_ti")) == 5

        _licitacion("NUEVA")
        assert mod.ejecutar(presupuesto_s=60)["leidos"] == 0
        assert len(llamadas) == 10

    def test_deja_medida_la_calibracion_y_no_escribe_feedback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _licitacion("L1")
        _humana("L1", True, FUENTE_REVISION_TI)
        self._llm(monkeypatch)
        mod.ejecutar(presupuesto_s=60)
        flush_events()  # en producción lo hace el atexit del cierre
        with connect() as c:
            evento = c.execute(
                "SELECT value, detail FROM ops_events WHERE event_type = 'consenso_llm'"
            ).fetchone()
            humanas = c.execute("SELECT count(*) FROM ml_feedback").fetchone()
        assert evento is not None and evento[0] == 0
        (sap, es_ti) = json.loads(evento[1])["calibracion"]
        assert (sap["pregunta"], es_ti["pregunta"]) == ("sap", "es_ti")
        assert es_ti["positivos"] == 1 and es_ti["apta"] is False
        assert humanas is not None and humanas[0] == 1

    def test_el_presupuesto_corta_sin_gastar_intentos(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from llm.budget import LLMBudgetExceeded

        class _Agotado:
            def check(self) -> None:
                raise LLMBudgetExceeded("day", 1.0, 1.0)

        _licitacion("L1")
        llamadas = self._llm(monkeypatch)
        monkeypatch.setattr("llm.budget.get_budget_guard", _Agotado)
        counts = mod.ejecutar(presupuesto_s=60)
        assert counts["leidos"] == 0 and "presupuesto" in counts["corte"]
        assert llamadas == []
        assert _fila("L1")[4] == 0

    def test_un_anuncio_ilegible_se_abandona_a_la_tercera(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _licitacion("L1")
        monkeypatch.setattr(
            "services.llm_tech_labeling.stream_llm_response", lambda **_: ["esto no es JSON"]
        )
        for _ in range(3):
            assert mod.ejecutar(presupuesto_s=60)["errores"] == 1
        assert mod.ejecutar(presupuesto_s=60)["errores"] == 0

    def test_una_pregunta_nueva_devuelve_los_intentos(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _licitacion("L1")
        repo.encolar_muestra(["L1"])
        for _ in range(3):
            repo.anotar_fallo("L1", version=mod.VERSION)
        assert repo.pendientes(version=mod.VERSION, limite=5, max_intentos=3) == []
        assert len(repo.pendientes(version="NUEVA", limite=5, max_intentos=3)) == 1
        repo.anotar_fallo("L1", version="NUEVA")
        assert _fila("L1")[4] == 1
        assert len(repo.pendientes(version="NUEVA", limite=5, max_intentos=3)) == 1

    @staticmethod
    def _proveedor(monkeypatch: pytest.MonkeyPatch, vacio: Any) -> list[str]:
        """El modelo B no emite nada cuando ``vacio(modelo, título)``."""
        llamadas: list[str] = []

        def _fake(**kwargs: Any) -> list[str]:
            modelo, titulo = kwargs["model"], kwargs["docs"][0]["titulo"]
            llamadas.append(modelo)
            if vacio(modelo, titulo):
                return []
            if modelo == "a":
                return ['{"es_ti": true, "confianza_es_ti": 0.9, "tecnologias": []}']
            return ['{"es_ti": true, "sap": false}']

        monkeypatch.setattr(mod, "stream_llm_response", _fake)
        monkeypatch.setattr("services.llm_tech_labeling.stream_llm_response", _fake)
        monkeypatch.setattr("llm.disponibilidad._vacias_seguidas", {})
        monkeypatch.setattr("llm.disponibilidad._sondeos", {})
        monkeypatch.setattr(
            "llm.disponibilidad.sondear",
            lambda modelo: "inconclusive" if vacio(modelo, "sondeo") else "ok",
        )
        return llamadas

    def test_una_caida_del_proveedor_no_gasta_intentos_y_corta(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for i in range(6):
            _licitacion(f"L{i}")
        llamadas = self._proveedor(monkeypatch, lambda *_: True)
        for _ in range(4):
            counts = mod.ejecutar(presupuesto_s=60)
            assert counts["leidos"] == 0 and counts["errores"] == 3
            assert "vacías seguidas" in counts["corte"]
        assert len(llamadas) == 12
        assert [_fila(f"L{i}")[4] for i in range(6)] == [0] * 6

    @pytest.mark.parametrize("mudos", [1, 4])
    def test_lo_que_nunca_contesta_con_el_proveedor_vivo_se_abandona(
        self, monkeypatch: pytest.MonkeyPatch, mudos: int
    ) -> None:
        """Solos en la cola, o delante de todo, tampoco la bloquean."""
        for i in range(mudos):
            _licitacion(f"MUDO-{i}", "Anuncio mudo")
        for i in range(4):
            _licitacion(f"L{i}")
        self._proveedor(monkeypatch, lambda _m, titulo: titulo == "Anuncio mudo")
        assert mod.ejecutar(presupuesto_s=60)["leidos"] == 4
        for _ in range(2):
            assert mod.ejecutar(presupuesto_s=60)["errores"] == mudos
        assert [_fila(f"MUDO-{i}")[4] for i in range(mudos)] == [3] * mudos
        assert mod.ejecutar(presupuesto_s=60)["errores"] == 0

    def test_un_modelo_saturado_se_releva_en_la_misma_pasada(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for i in range(6):
            _licitacion(f"L{i}")
        self._proveedor(monkeypatch, lambda modelo, _t: modelo == "b")
        pares = iter([("a", "b"), ("a", "c")])
        monkeypatch.setattr(mod, "lectores", lambda: next(pares))
        counts = mod.ejecutar(presupuesto_s=60)
        assert (counts["leidos"], counts["errores"]) == (3, 3)
        assert counts["modelos"] == ["a", "c"]
        assert sum(_fila(f"L{i}")[4] for i in range(6)) == 0

    def test_sin_dos_familias_no_hay_etiquetas_nuevas_y_se_dice(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _licitacion("L1")
        llamadas = self._llm(monkeypatch)
        monkeypatch.setattr(mod, "lectores", lambda: None)
        counts = mod.ejecutar(presupuesto_s=60)
        assert (counts["leidos"], llamadas) == (0, [])
        assert "familias distintas" in counts["corte"]
        assert "calibracion" in counts, "lo ya leído se sigue midiendo"

    def test_un_desacuerdo_entra_en_la_cola_y_no_cuenta(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from db.repositories.revision_ti import candidatos_desacuerdo

        # Con las revisiones que calibran ya hechas: antes manda la muestra.
        monkeypatch.setattr("db.repositories.revision_ti.REVISIONES_PARA_EVALUAR", 0)
        _licitacion("L1")
        self._llm(monkeypatch, segunda_es_ti=False)
        assert mod.ejecutar(presupuesto_s=60)["desacuerdos"] == 1
        assert repo.ejemplos("es_ti") == []
        cola = {f["id_externo"]: f["motivo"] for f in candidatos_desacuerdo(10)}
        assert cola == {"L1": "lecturas_en_desacuerdo"}
        _humana("L1", True, FUENTE_REVISION_TI)
        assert candidatos_desacuerdo(10) == []


def test_lo_primero_de_la_cola_calibra_es_ti(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo que el runbook pide etiquetar: con 30 desacuerdos delante no calibraba nada."""
    from db.repositories.revision_ti import candidatos_desacuerdo

    # Los desacuerdos son lo más reciente; el refuerzo SAP no es muestra al azar.
    for i in range(30):
        _licitacion(f"DUDA-{i}")
        with connect() as c:
            c.execute(
                "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia) VALUES (%s, 'sap')",
                (f"DUDA-{i}",),
            )
        _guardar(f"DUDA-{i}", Lectura(True, True), Lectura(False, False))
    muestra = [f"M-{i}" for i in range(40)]
    for i, id_ in enumerate(muestra):
        _licitacion(id_)
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_publicacion = '2024-01-01' WHERE id_externo = %s",
                (id_,),
            )
        repo.encolar_muestra([id_])
        _guardar(id_, Lectura(i < 20, False), Lectura(i < 20, False))

    cola = candidatos_desacuerdo(60)
    assert [f["motivo"] for f in cola] == ["muestra_evaluacion"] * 40 + [
        "lecturas_en_desacuerdo"
    ] * 20
    for f in cola[:40]:
        _humana(str(f["id_externo"]), int(str(f["id_externo"])[2:]) < 20, FUENTE_REVISION_TI)
    repo.encolar_humanas()
    calibracion = mod.calibracion_vigente("es_ti")
    assert (calibracion.positivos, calibracion.negativos) == (20, 20)
    assert calibracion.apta, calibracion.motivos

    # Con revisiones de sobra, la muestra que quede deja de ir delante.
    monkeypatch.setattr("db.repositories.revision_ti.REVISIONES_PARA_EVALUAR", 40)
    _licitacion("M-99")
    repo.encolar_muestra(["M-99"])
    assert {f["motivo"] for f in candidatos_desacuerdo(30)} == {"lecturas_en_desacuerdo"}


def test_el_holdout_solo_se_abre_calibrado_y_su_muestra_no_entrena() -> None:
    from db.repositories.ml_dataset import filas_entrenamiento_sap

    _licitacion("M1", "Licencias del ERP SAP")
    repo.encolar_muestra(["M1"])
    _guardar("M1", Lectura(True, True), Lectura(True, True))
    for i in range(32):
        _licitacion(f"H{i}")
        _humana(f"H{i}", i < 16, FUENTE_LEGADO)
    repo.encolar_humanas()
    assert mod.holdout_sap()[0] == []

    for i in range(32):
        _guardar(f"H{i}", Lectura(True, i < 16), Lectura(True, i < 16))
    ejemplos, calibracion = mod.holdout_sap()
    assert calibracion.apta
    assert [(e.id, e.label, e.source, e.keyword_match) for e in ejemplos] == [
        ("M1", 1, "llm_consenso", True)
    ]
    assert mod.holdout_es_ti()[0] == []

    entrenan = {str(f["id_externo"]) for f in filas_entrenamiento_sap()}
    assert "H0" in entrenan
    assert "M1" not in entrenan
