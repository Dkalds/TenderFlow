"""El contrato que PLACSP publica en el perfil de varios órganos se cuenta una vez.

Los importes, expedientes y órganos son los de la renovación de licencias de Defensa de
2026 y los de los casinos de Tenerife, que adjudican a la vez tres contratos iguales.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from services.dedupe import (
    ReferenciaCruzada,
    detect_contratos_en_varios_perfiles,
    detect_duplicados_por_referencia,
)
from tests.dedupe_comun import marcas, sembrar

_TRAMITA = "placsp:10000140020261:2026/SP03032003/00000862E"
_SUSTITUYE = "placsp:11778670221627:2026/SP03032003/00000862E"
_CENTRAL = "placsp:10000380072701:CEA2564/2026"
_CASINOS = ("placsp:40008100001611:CPA2026DIGI", "placsp:40008110001613:CSC2026DIGI")


def _adjudicada(id_externo: str, **campos: Any) -> None:
    adjudicacion = {
        "nif": "A78053147",
        "importe": 73639073.03,
        "fecha": "2026-06-29",
        **{k: campos.pop(k) for k in ("nif", "importe", "fecha") if k in campos},
    }
    sembrar(
        {
            "id_externo": id_externo,
            "titulo": "Renovación y soporte de licencias software para el Puesto de Trabajo",
            "fuente": "bulk_202606",
            "estado": "RES",
            "cpv": "48000000",
            "importe": 77948990.63,
            "analysis_universe": "technology_observed",
            **campos,
        }
    )
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
            "fecha_adjudicacion, fecha_extraccion) VALUES (%s, 'X', %s, %s, %s, '2026-07-01')",
            (id_externo, *adjudicacion.values()),
        )


def test_integration_el_contrato_de_tres_perfiles_queda_en_el_que_lo_tramito(db: Any) -> None:
    # La central publica antes y aun así no es la canónica: quien compra es el otro.
    _adjudicada(_CENTRAL, fecha_publicacion="2026-06-01")
    _adjudicada(_TRAMITA, fecha_publicacion="2026-06-10")
    assert detect_contratos_en_varios_perfiles().confirmados == 1

    # El perfil que lo sustituyó llega meses después, en otro ZIP.
    _adjudicada(_SUSTITUYE, fecha_publicacion="2026-11-10", fuente="bulk_202611")
    assert detect_contratos_en_varios_perfiles().confirmados == 1

    clave = f"misma_adjudicacion:{_TRAMITA}"
    assert marcas() == {
        _CENTRAL: (_TRAMITA, "confirmed", clave),
        _SUSTITUYE: (_TRAMITA, "confirmed", clave),
    }
    assert detect_contratos_en_varios_perfiles().evaluadas == 0


def test_integration_el_aviso_ted_del_otro_perfil_no_vuelve_a_contar_el_contrato(db: Any) -> None:
    """TED llega después y enlaza el expediente que ya está escondido."""
    _adjudicada(_TRAMITA, fecha_publicacion="2026-06-10")
    _adjudicada(
        _SUSTITUYE,
        fecha_publicacion="2026-11-10",
        url="https://contrataciondelestado.es/wps/poc?idEvl=SUST",
    )
    assert detect_contratos_en_varios_perfiles().confirmados == 1
    ted = "ted:900000-2026"
    sembrar({"id_externo": ted, "fuente": "ted", "estado": "RES"})

    detect_duplicados_por_referencia(
        fuente="ted", referencias={ted: ReferenciaCruzada(id_evl="SUST")}
    )

    assert marcas()[ted] == (_TRAMITA, "confirmed", "idEvl:SUST")


@pytest.mark.parametrize(
    "distinto",
    [
        {"nif": "B88018098"},
        {"importe": 73639073.04},
        {"fecha": "2026-06-30"},
        {"importe_base": 77948990.64},
        {"cpv": "30200000"},
    ],
    ids=["adjudicatario", "importe", "fecha", "base", "cpv"],
)
def test_integration_si_algo_de_la_adjudicacion_cambia_son_dos_contratos(
    db: Any, distinto: dict[str, Any]
) -> None:
    _adjudicada(_TRAMITA)
    base = distinto.pop("importe_base", None)
    _adjudicada(_CENTRAL, **distinto)
    if base is not None:
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET importe = %s WHERE id_externo = %s", (base, _CENTRAL)
            )
    assert detect_contratos_en_varios_perfiles().confirmados == 0


def test_integration_dos_organos_que_compran_lo_mismo_el_mismo_dia_son_dos_contratos(
    db: Any,
) -> None:
    for id_externo in _CASINOS:
        _adjudicada(id_externo)
    assert detect_contratos_en_varios_perfiles().confirmados == 0
    # Con la central por medio no se sabe a cuál de los dos corresponde.
    _adjudicada(_CENTRAL)
    assert detect_contratos_en_varios_perfiles().confirmados == 0


@pytest.mark.parametrize("a_la_vez", [True, False], ids=["a la vez", "en dos pasadas"])
def test_integration_la_segunda_compra_igual_de_la_central_es_otro_contrato(
    db: Any, a_la_vez: bool
) -> None:
    _adjudicada(_TRAMITA)
    _adjudicada(_CENTRAL)
    if not a_la_vez:
        assert detect_contratos_en_varios_perfiles().confirmados == 1
    _adjudicada(_CENTRAL.replace("2564", "2565"))
    assert detect_contratos_en_varios_perfiles().confirmados == 0


def test_integration_sin_el_importe_de_un_adjudicatario_no_se_sabe_si_es_igual(db: Any) -> None:
    for id_externo in (_TRAMITA, _CENTRAL):
        _adjudicada(id_externo)
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, fecha_adjudicacion, "
            "fecha_extraccion) VALUES (%s, 'Y', 'B88018098', '2026-06-29', '2026-07-01')",
            (_TRAMITA,),
        )
    assert detect_contratos_en_varios_perfiles().confirmados == 0


def test_integration_no_se_esconde_detras_de_una_fila_que_no_se_publica(db: Any) -> None:
    _adjudicada(_TRAMITA, analysis_universe="cpv_otro_sector")
    _adjudicada(_CENTRAL)
    assert marcas() == {}
    detect_contratos_en_varios_perfiles()
    assert marcas() == {_TRAMITA: (_CENTRAL, "confirmed", f"misma_adjudicacion:{_CENTRAL}")}
