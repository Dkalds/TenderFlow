"""Lo que un contrato acaba costando y cuánto amplía un órgano sus contratos (CU-38).

Reglas de ``services/modificaciones.py`` sin BD: el repositorio se sustituye por
filas como las que devuelve su ``SELECT``.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.modificaciones import FilaModificacion
from services import modificaciones as servicio

_LIC = "placsp:O:E1"


def _fila(
    final: float | None = None,
    *,
    licitacion_id: str = _LIC,
    lote: str | None = None,
    contrato: str | None = "C1",
    numero: str | None = "1",
    base: str = "sin_iva",
    fuente: str = "placsp",
) -> dict[str, Any]:
    return {
        **dict.fromkeys(FilaModificacion.__annotations__),
        "clave": f"{licitacion_id}#{contrato}#{numero}",
        "fuente": fuente,
        "numero": numero,
        "contrato_ref": contrato,
        "lote_numero": lote,
        "importe_final": final,
        "importe_final_base": base if final is not None else None,
        "moneda": "EUR",
        "licitacion_id": licitacion_id,
    }


def _adj(
    importe: float | None, *, lote: str | None = None, licitacion_id: str = _LIC
) -> dict[str, Any]:
    return {"licitacion_id": licitacion_id, "lote_numero": lote, "importe_adjudicado": importe}


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dict[str, Any]]]:
    datos: dict[str, list[dict[str, Any]]] = {"propias": [], "organo": [], "adjudicado": []}
    monkeypatch.setattr(servicio.repo, "de_licitacion", lambda _id: datos["propias"])
    monkeypatch.setattr(servicio.repo, "del_organo_de", lambda _id: datos["organo"])
    monkeypatch.setattr(servicio.repo, "adjudicado_por_lote", lambda _ids: datos["adjudicado"])
    return datos


def test_el_coste_final_es_el_de_la_ultima_modificacion_del_contrato(repo) -> None:
    # Caso real del fixture 25: dos prórrogas del lote 1, 188.800,89 € cada una.
    repo["propias"] = [
        _fila(377601.79, lote="1", numero="1"),
        _fila(566402.68, lote="1", numero="2"),
    ]
    repo["adjudicado"] = [_adj(188800.89, lote="1")]

    resultado = servicio.modificaciones_de_licitacion(_LIC)

    assert len(resultado.items) == 2
    [coste] = resultado.costes
    assert (coste.lote_numero, coste.adjudicado, coste.final) == ("1", 188800.89, 566402.68)
    assert coste.variacion_pct == 200.0
    assert coste.base == "sin_iva"


@pytest.mark.parametrize(
    ("propias", "adjudicado"),
    [
        pytest.param([_fila(1000.0)], [_adj(None)], id="sin adjudicado publicado"),
        pytest.param(
            [_fila(1210.0, base="desconocido")], [_adj(1000.0)], id="el final no es sin IVA"
        ),
        pytest.param(
            [_fila(900.0, lote="2")],
            [_adj(500.0, lote="2"), _adj(400.0, lote="2")],
            id="marco con varios adjudicatarios",
        ),
        pytest.param(
            [_fila(1100.0, lote="1"), _fila(1200.0, lote="1", contrato="C2")],
            [_adj(1000.0, lote="1")],
            id="el lote tiene varios contratos",
        ),
        pytest.param(
            # Dos lotes que comparten `ContractID` y no dicen cuál es cuál (S-06722-2023).
            [_fila(1100.0), _fila(900.0)],
            [_adj(1000.0)],
            id="número repetido en el mismo lote",
        ),
    ],
)
def test_un_coste_ambiguo_no_se_publica(repo, propias, adjudicado) -> None:
    repo["propias"], repo["adjudicado"] = propias, adjudicado
    assert servicio.modificaciones_de_licitacion(_LIC).costes == []


def test_un_aviso_de_ted_en_el_mismo_expediente_no_borra_el_coste(repo) -> None:
    # El aviso de TED no trae lote ni contrato: no hace ambiguo el de PLACSP.
    aviso = _fila(contrato=None, numero=None, fuente="ted")
    repo["propias"] = [_fila(1100.0, numero="1"), _fila(1200.0, numero="2"), aviso]
    repo["adjudicado"] = [_adj(1000.0)]

    [coste] = servicio.modificaciones_de_licitacion(_LIC).costes
    assert (coste.final, coste.variacion_pct) == (1200.0, 20.0)


@pytest.mark.parametrize(
    ("n", "mediana"),
    [
        (servicio.MUESTRA_MINIMA_ORGANO - 1, None),
        (servicio.MUESTRA_MINIMA_ORGANO, 45.0),  # variaciones 0 %, 10 %, …, 90 %
    ],
)
def test_el_organo_da_la_mediana_de_sus_contratos_con_muestra(repo, n, mediana) -> None:
    ids = [f"placsp:O:E{i}" for i in range(n)]
    repo["organo"] = [
        _fila(1000.0 * (1 + i / 10), licitacion_id=lic_id) for i, lic_id in enumerate(ids)
    ]
    repo["adjudicado"] = [_adj(1000.0, licitacion_id=lic_id) for lic_id in ids]

    organo = servicio.modificaciones_de_licitacion("placsp:O:E0").organo

    assert (organo.n, organo.mediana_pct) == (n, mediana)
    assert organo.muestra_minima == servicio.MUESTRA_MINIMA_ORGANO


def _sin_enlazar(clave: str, **campos: Any) -> dict[str, Any]:
    referencias = dict.fromkeys(("aviso_original", "expediente_ref", "procedimiento_ref", "id_evl"))
    return {"clave": clave, "organo": "Ayto", **referencias, **campos}


def test_enlazar_por_aviso_original_cadena_y_referencia(monkeypatch: pytest.MonkeyPatch) -> None:
    uuid = "be80e249-3d04-4f02-91f7-761b9ad0ed4f"
    filas = [
        # BT-1501 que es una adjudicación en `licitaciones`.
        _sin_enlazar("ted:1-2026", aviso_original="9-2025"),
        # Sin original: por referencia (BT-22 en el órgano, BT-04 o idEvl).
        _sin_enlazar("ted:2-2026", expediente_ref="EXP/1"),
        # Original que no está: queda sin enlazar, no se cuelga de nada.
        _sin_enlazar("ted:3-2026", aviso_original="8-2025"),
        # Segunda de una cadena: cita a otra modificación ya enlazada.
        _sin_enlazar("ted:4-2026", aviso_original="1-2026"),
        # BT-1501 que la API no resolvió: el UUID (con versión) de una modificación enlazada.
        _sin_enlazar("ted:5-2026", aviso_original=f"{uuid}-01"),
    ]
    escritos: list[tuple[str, str, str]] = []
    dobles = {
        "sin_enlazar": lambda **_k: filas,
        "expedientes_de_modificaciones": lambda claves: (
            {"ted:1-2026": "placsp:O:EXP/9"} if "ted:1-2026" in claves else {}
        ),
        "expedientes_de_avisos": lambda _ids: {"ted:9-2025": "placsp:O:EXP/9"},
        "expedientes_de_avisos_previos": lambda ids: {uuid: "placsp:O:EXP/4"} if ids else {},
        "enlazar": lambda enlaces: escritos.extend(enlaces) or len(enlaces),
    }
    for nombre, doble in dobles.items():
        monkeypatch.setattr(servicio.repo, nombre, doble)
    monkeypatch.setattr(
        servicio,
        "expedientes_por_referencia",
        lambda avisos: {"ted:2-2026": "placsp:O:EXP/1"} if "ted:2-2026" in avisos else {},
    )

    assert servicio.enlazar_pendientes(fuente="ted") == 4
    assert escritos == [
        ("ted:1-2026", "placsp:O:EXP/9", "aviso_original"),
        ("ted:4-2026", "placsp:O:EXP/9", "aviso_original"),
        ("ted:5-2026", "placsp:O:EXP/4", "aviso_original"),
        ("ted:2-2026", "placsp:O:EXP/1", "referencia"),
    ]
