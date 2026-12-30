"""Candidatos de la revisión por desacuerdo contra el schema real (F1).

``db.repositories.revision_ti.candidatos_desacuerdo`` cruza tres fuentes que
se escriben por caminos distintos: las reglas (``licitaciones.tecnologia`` y el
CPV), el LLM (el marcador de es_ti y las familias, filas de
``licitacion_tecnologia_pliego`` con ``method='llm_metadata'``) y el modelo
(``ml_proba``). Por eso las señales del LLM se siembran con
``upsert_signals``, el mismo escritor que usa el job: si el marcador cambia de
forma al escribirse, esta suite lo ve.

Son dos consultas: la fase A (los cuatro motivos del LLM) y la fase B
(``modelo_dudoso``, solo lo publicado en los últimos ``VENTANA_DUDOSO_DIAS``
días), que rellena el cupo que A deja libre. Las fechas de la fase B se
siembran relativas a hoy para que la suite no caduque.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.repositories.feedback import FUENTE_LEGADO, FUENTE_REVISION_TI
from db.repositories.revision_ti import VENTANA_DUDOSO_DIAS, candidatos_desacuerdo
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)

_VERSION = "llm-meta-v3/m"


def _hace(dias: int) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).date().isoformat()


_RECIENTE = _hace(10)
_ANTIGUA = _hace(VENTANA_DUDOSO_DIAS + 30)


@pytest.fixture()
def tech_repo(tmp_db) -> TecnologiaPliegoRepository:
    _db_mod, _ = tmp_db
    return TecnologiaPliegoRepository()


def _insert_licitacion(
    id_externo: str,
    *,
    tecnologia: str | None = None,
    cpv: str | None = None,
    ml_proba: float | None = None,
    fecha: str = "2026-09-01",
) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, cpv, tecnologia, ml_proba, fuente, fecha_publicacion, "
            "fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, 'placsp', %s, CURRENT_TIMESTAMP)",
            (id_externo, f"Contrato {id_externo}", cpv, tecnologia, ml_proba, fecha),
        )


def _insert_feedback(expediente: str, *, source: str) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
            "VALUES (%s, 1, %s, CURRENT_TIMESTAMP)",
            (expediente, source),
        )


def _marcador(es_ti: bool, confianza: float) -> dict[str, TechSignal]:
    """La fila de nivel 1 tal como la escribe ``scheduler/jobs/llm_tech_labeling.py``."""
    return {
        (ES_TI_SENTINEL if es_ti else NO_ES_TI_SENTINEL): TechSignal(
            score=0.0,
            evidence=[{"es_ti": es_ti, "confianza": confianza, "otros_fabricantes": []}],
        )
    }


def _senal_llm(
    repo: TecnologiaPliegoRepository,
    licitacion_id: str,
    scores: dict[str, TechSignal],
    *,
    sin_evidencia: bool = False,
) -> None:
    repo.upsert_signals(
        licitacion_id,
        method="llm_metadata",
        signal_version=_VERSION,
        scores=scores,
        sin_evidencia=sin_evidencia,
    )


def _por_id(filas: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(f["id_externo"]): f for f in filas}


def test_ordena_por_la_gravedad_del_desacuerdo_y_excluye_lo_revisado(
    tech_repo: TecnologiaPliegoRepository,
) -> None:
    # A: las reglas ven ERP; el LLM dice que no es TI. Además es reciente y
    # el modelo duda: vale para las dos fases y tiene que salir una sola vez.
    _insert_licitacion("EXP-A", tecnologia="ERP", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm(tech_repo, "EXP-A", _marcador(False, 0.8))
    # B: el LLM dice que es TI; ni las reglas ni el CPV (79, servicios) lo ven.
    _insert_licitacion("EXP-B", cpv="79000000-4")
    _senal_llm(tech_repo, "EXP-B", _marcador(True, 0.9))
    # C: el CPV es de informática (72); el LLM dice que no es TI.
    _insert_licitacion("EXP-C", cpv="72000000-5")
    _senal_llm(tech_repo, "EXP-C", _marcador(False, 0.6))
    # D: las reglas ven SAP; el LLM, es TI pero con otra familia.
    _insert_licitacion("EXP-D", tecnologia="SAP")
    _senal_llm(tech_repo, "EXP-D", {"ORACLE": TechSignal(score=0.9), **_marcador(True, 0.95)})
    # E: como A, pero ya revisada con `revision_ti` (y con una fila heredada).
    _insert_licitacion("EXP-E", tecnologia="ERP")
    _senal_llm(tech_repo, "EXP-E", _marcador(False, 0.8))
    _insert_feedback("EXP-E", source="human")
    _insert_feedback("EXP-E", source=FUENTE_REVISION_TI)
    # F: reglas y LLM coinciden (SAP), pero el modelo duda y es reciente: solo
    # entra por la fase B, detrás de las cuatro de la fase A.
    _insert_licitacion("EXP-F", tecnologia="SAP", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm(tech_repo, "EXP-F", {"SAP": TechSignal(score=0.9), **_marcador(True, 0.9)})
    # G: el modelo duda, pero se publicó fuera de la ventana de la fase B.
    _insert_licitacion("EXP-G", ml_proba=0.5, fecha=_ANTIGUA)
    # R: el modelo duda y es reciente, pero ya está revisada.
    _insert_licitacion("EXP-R", ml_proba=0.5, fecha=_RECIENTE)
    _insert_feedback("EXP-R", source=FUENTE_REVISION_TI)

    filas = candidatos_desacuerdo(10)

    assert [f["id_externo"] for f in filas] == ["EXP-A", "EXP-B", "EXP-C", "EXP-D", "EXP-F"]
    assert [f["motivo"] for f in filas] == [
        "llm_no_reglas_si",
        "llm_si_reglas_no",
        "llm_no_cpv_si",
        "familias_distintas",
        "modelo_dudoso",
    ]
    # Sin versión en servicio, ese 0,5 es de un modelo retirado: no pone a nadie en la cola.
    sin_modelo = candidatos_desacuerdo(10, con_modelo=False)
    assert "modelo_dudoso" not in {f["motivo"] for f in sin_modelo}
    assert len(sin_modelo) == 4
    # Con el cupo lleno por la fase A, la B no llega a correr.
    assert [f["id_externo"] for f in candidatos_desacuerdo(4)] == [
        "EXP-A",
        "EXP-B",
        "EXP-C",
        "EXP-D",
    ]
    por_id = _por_id(filas)
    # La fila de la fase B trae también la propuesta del LLM.
    assert por_id["EXP-F"]["llm_es_ti"] is True
    assert por_id["EXP-F"]["llm_confianza_es_ti"] == pytest.approx(0.9)
    assert por_id["EXP-F"]["llm_familias"] == ["SAP"]
    assert por_id["EXP-F"]["ml_proba"] == pytest.approx(0.5)
    # La propuesta del LLM llega descodificada: el marcador como bool, la
    # confianza desde su evidencia y las familias sin sentinels.
    assert por_id["EXP-A"]["llm_es_ti"] is False
    assert por_id["EXP-A"]["llm_confianza_es_ti"] == pytest.approx(0.8)
    assert por_id["EXP-A"]["llm_familias"] == []
    assert por_id["EXP-D"]["llm_es_ti"] is True
    assert por_id["EXP-D"]["llm_confianza_es_ti"] == pytest.approx(0.95)
    assert por_id["EXP-D"]["llm_familias"] == ["ORACLE"]
    assert "marcador" not in por_id["EXP-D"]
    assert "llm_evidencia" not in por_id["EXP-D"]


def test_una_fila_heredada_sola_no_saca_la_licitacion_de_la_cola(
    tech_repo: TecnologiaPliegoRepository,
) -> None:
    """Las filas ``human`` anteriores al plan significaban «es SAP», no «es TI»:
    esas licitaciones se vuelven a revisar, así que solo ``revision_ti`` las
    saca de la cola."""
    _insert_licitacion("EXP-H", tecnologia="ERP")
    _senal_llm(tech_repo, "EXP-H", _marcador(False, 0.8))
    _insert_feedback("EXP-H", source="human")

    filas = candidatos_desacuerdo(10)

    # Una sola vez, con el motivo más grave de los dos que tiene.
    assert [(f["id_externo"], f["motivo"]) for f in filas] == [("EXP-H", "llm_no_reglas_si")]


def test_una_fila_heredada_vuelve_a_la_cola_hasta_que_se_revisa(
    tech_repo: TecnologiaPliegoRepository,
) -> None:
    """Spec §3.3: las filas ``human`` antiguas «se marcan como legado y se
    vuelven a revisar en la cola». Sin señal del LLM también: entran por el
    expediente de la fila heredada, no por ``licitacion_tecnologia_pliego``."""
    _insert_licitacion("EXP-L", tecnologia="SAP", cpv="72000000-5")
    _insert_feedback("EXP-L", source=FUENTE_LEGADO)

    (fila,) = candidatos_desacuerdo(10)

    assert fila["id_externo"] == "EXP-L"
    assert fila["motivo"] == "legado"
    assert fila["llm_es_ti"] is None
    assert fila["llm_familias"] == []
    assert fila["llm_sin_evidencia"] is False

    _insert_feedback("EXP-L", source=FUENTE_REVISION_TI)

    assert candidatos_desacuerdo(10) == []


def test_el_legado_va_tras_el_llm_y_delante_de_la_zona_dudosa(
    tech_repo: TecnologiaPliegoRepository,
) -> None:
    # A: desacuerdo del LLM (reglas ERP, el LLM dice que no es TI).
    _insert_licitacion("EXP-A", tecnologia="ERP")
    _senal_llm(tech_repo, "EXP-A", _marcador(False, 0.8))
    # L: fila heredada; reglas y LLM de acuerdo, así que solo es `legado`, y
    # la propuesta del LLM viaja igual.
    _insert_licitacion("EXP-L", tecnologia="SAP", cpv="72000000-5")
    _senal_llm(tech_repo, "EXP-L", {"SAP": TechSignal(score=0.9), **_marcador(True, 0.9)})
    _insert_feedback("EXP-L", source=FUENTE_LEGADO)
    # F: el modelo duda y es reciente.
    _insert_licitacion("EXP-F", tecnologia="SAP", ml_proba=0.5, fecha=_RECIENTE)

    filas = candidatos_desacuerdo(10)

    assert [(f["id_externo"], f["motivo"]) for f in filas] == [
        ("EXP-A", "llm_no_reglas_si"),
        ("EXP-L", "legado"),
        ("EXP-F", "modelo_dudoso"),
    ]
    heredada = _por_id(filas)["EXP-L"]
    assert heredada["llm_es_ti"] is True
    assert heredada["llm_confianza_es_ti"] == pytest.approx(0.9)
    assert heredada["llm_familias"] == ["SAP"]


def test_la_propuesta_avisa_si_el_llm_no_sostuvo_sus_citas(
    tech_repo: TecnologiaPliegoRepository,
) -> None:
    """Forma v3: «es TI» con familias cuyas citas no se sostienen escribe el
    marcador y ``__sin_evidencia__`` juntos. El motivo no cambia (el LLM sí
    dijo que es TI); la propuesta lleva ``llm_sin_evidencia``. Por las dos
    fases."""
    # S: el LLM dice TI; ni reglas ni CPV lo ven (fase A).
    _insert_licitacion("EXP-S", cpv="79000000-4")
    _senal_llm(tech_repo, "EXP-S", _marcador(True, 0.9), sin_evidencia=True)
    # D: reglas y LLM de acuerdo, el modelo duda y es reciente (fase B).
    _insert_licitacion("EXP-D", tecnologia="SAP", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm(tech_repo, "EXP-D", {"SAP": TechSignal(score=0.9)}, sin_evidencia=True)

    por_id = _por_id(candidatos_desacuerdo(10))

    assert por_id["EXP-S"]["motivo"] == "llm_si_reglas_no"
    assert por_id["EXP-S"]["llm_es_ti"] is True
    assert por_id["EXP-S"]["llm_sin_evidencia"] is True
    assert por_id["EXP-D"]["motivo"] == "modelo_dudoso"
    assert por_id["EXP-D"]["llm_sin_evidencia"] is True


def test_sin_desacuerdo_no_hay_candidato(tech_repo: TecnologiaPliegoRepository) -> None:
    """Reglas y LLM de acuerdo, y sin ``ml_proba`` en la zona dudosa: nada
    que preguntar a una persona."""
    _insert_licitacion("EXP-OK", tecnologia="SAP", cpv="72000000-5")
    _senal_llm(tech_repo, "EXP-OK", {"SAP": TechSignal(score=0.9), **_marcador(True, 0.9)})

    assert candidatos_desacuerdo(10) == []
