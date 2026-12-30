"""Candidatos de la revisión por desacuerdo contra el schema real (F1).

Las señales del LLM se siembran con ``upsert_signals``, el mismo escritor que usa el
job: si el marcador cambia de forma al escribirse, esta suite lo ve. Las fechas de la
fase B (``modelo_dudoso``) son relativas a hoy para que la suite no caduque.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.revision_ti import VENTANA_DUDOSO_DIAS, candidatos_desacuerdo
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)

pytestmark = pytest.mark.usefixtures("tmp_db")

#: La fuente de las filas anteriores al plan, tal como están guardadas.
_LEGADO = "human"


def _hace(dias: int) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).date().isoformat()


_RECIENTE = _hace(10)
_ANTIGUA = _hace(VENTANA_DUDOSO_DIAS + 30)


def _licitacion(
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


def _feedback(expediente: str, source: str) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
            "VALUES (%s, 1, %s, CURRENT_TIMESTAMP)",
            (expediente, source),
        )


def _senal_llm(
    licitacion_id: str,
    es_ti: bool,
    confianza: float,
    *familias: str,
    sin_evidencia: bool = False,
) -> None:
    """El marcador tal como lo escribe ``scheduler/jobs/llm_tech_labeling.py``, y las familias."""
    marcador = TechSignal(
        score=0.0,
        evidence=[{"es_ti": es_ti, "confianza": confianza, "otros_fabricantes": []}],
    )
    TecnologiaPliegoRepository().upsert_signals(
        licitacion_id,
        method="llm_metadata",
        signal_version="llm-meta-v3/m",
        scores={
            **{familia: TechSignal(score=0.9) for familia in familias},
            (ES_TI_SENTINEL if es_ti else NO_ES_TI_SENTINEL): marcador,
        },
        sin_evidencia=sin_evidencia,
    )


def _motivos(filas: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(f["id_externo"], f["motivo"]) for f in filas]


def _propuesta(fila: dict[str, Any]) -> tuple[Any, ...]:
    return (
        fila["llm_es_ti"],
        fila["llm_confianza_es_ti"],
        fila["llm_familias"],
        fila["llm_sin_evidencia"],
    )


def test_ordena_por_la_gravedad_del_desacuerdo_y_excluye_lo_revisado() -> None:
    # A: las reglas ven ERP; el LLM dice que no es TI. Vale además como heredada y
    # para la fase B (reciente, el modelo duda), y tiene que salir una sola vez, con
    # el motivo más grave.
    _licitacion("EXP-A", tecnologia="ERP", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm("EXP-A", False, 0.8)
    _feedback("EXP-A", _LEGADO)
    # B: el LLM dice que es TI; ni las reglas ni el CPV (79, servicios) lo ven. No
    # sostuvo sus citas: el motivo no cambia, la propuesta lo avisa.
    _licitacion("EXP-B", cpv="79000000-4")
    _senal_llm("EXP-B", True, 0.9, sin_evidencia=True)
    # C: el CPV es de informática (72); el LLM dice que no es TI.
    _licitacion("EXP-C", cpv="72000000-5")
    _senal_llm("EXP-C", False, 0.6)
    # D: las reglas ven SAP; el LLM, es TI pero con otra familia.
    _licitacion("EXP-D", tecnologia="SAP")
    _senal_llm("EXP-D", True, 0.95, "ORACLE")
    # E: como A, pero ya revisada.
    _licitacion("EXP-E", tecnologia="ERP")
    _senal_llm("EXP-E", False, 0.8)
    _feedback("EXP-E", _LEGADO)
    _feedback("EXP-E", FUENTE_REVISION_TI)
    # F: reglas y LLM coinciden (SAP), pero el modelo duda y es reciente: fase B.
    _licitacion("EXP-F", tecnologia="SAP", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm("EXP-F", True, 0.9, "SAP", sin_evidencia=True)
    # G: el modelo duda, pero se publicó fuera de la ventana de la fase B.
    _licitacion("EXP-G", ml_proba=0.5, fecha=_ANTIGUA)
    # OK: reglas y LLM de acuerdo y el modelo no duda: nada que preguntar.
    _licitacion("EXP-OK", tecnologia="SAP", cpv="72000000-5")
    _senal_llm("EXP-OK", True, 0.9, "SAP")
    # R: el modelo duda y es reciente, pero ya está revisada.
    _licitacion("EXP-R", ml_proba=0.5, fecha=_RECIENTE)
    _feedback("EXP-R", FUENTE_REVISION_TI)

    filas = candidatos_desacuerdo(10)

    assert _motivos(filas) == [
        ("EXP-A", "llm_no_reglas_si"),
        ("EXP-B", "llm_si_reglas_no"),
        ("EXP-C", "llm_no_cpv_si"),
        ("EXP-D", "familias_distintas"),
        ("EXP-F", "modelo_dudoso"),
    ]
    # La propuesta llega descodificada y sin sentinels, también en la fase B.
    a, b, _, d, f = filas
    assert _propuesta(a) == (False, 0.8, [], False)
    assert _propuesta(b) == (True, 0.9, [], True)
    assert _propuesta(d) == (True, 0.95, ["ORACLE"], False)
    assert _propuesta(f) == (True, 0.9, ["SAP"], True)
    assert f["ml_proba"] == pytest.approx(0.5)
    assert not {"marcador", "llm_evidencia"} & set(d)
    # Sin versión en servicio, ese 0,5 es de un modelo retirado: no pone a nadie en la cola.
    assert _motivos(candidatos_desacuerdo(10, con_modelo=False)) == _motivos(filas[:4])
    # Con el cupo lleno por la fase A, la B no aporta nada.
    assert _motivos(candidatos_desacuerdo(4)) == _motivos(filas[:4])


def test_lo_heredado_va_tras_el_llm_y_vuelve_hasta_que_se_revisa() -> None:
    """Spec §3.3: las filas antiguas (su ``relevante`` era «es SAP») se revisan otra vez."""
    _licitacion("EXP-A", tecnologia="ERP")
    _senal_llm("EXP-A", False, 0.8)
    # L: reglas y LLM de acuerdo. También es dudosa y reciente: no se repite.
    _licitacion("EXP-L", tecnologia="SAP", cpv="72000000-5", ml_proba=0.5, fecha=_RECIENTE)
    _senal_llm("EXP-L", True, 0.9, "SAP")
    _feedback("EXP-L", _LEGADO)
    # M: sin señal del LLM entra igual, por el expediente de la fila heredada.
    _licitacion("EXP-M", tecnologia="SAP", cpv="72000000-5", fecha=_ANTIGUA)
    _feedback("EXP-M", _LEGADO)
    _licitacion("EXP-F", tecnologia="SAP", ml_proba=0.5, fecha=_RECIENTE)

    filas = candidatos_desacuerdo(10)

    assert _motivos(filas) == [
        ("EXP-A", "llm_no_reglas_si"),
        ("EXP-L", "legado"),
        ("EXP-M", "legado"),
        ("EXP-F", "modelo_dudoso"),
    ]
    assert _propuesta(filas[1]) == (True, 0.9, ["SAP"], False)
    assert _propuesta(filas[2]) == (None, None, [], False)

    _feedback("EXP-M", FUENTE_REVISION_TI)
    assert "EXP-M" not in dict(_motivos(candidatos_desacuerdo(10)))
