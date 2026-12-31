"""El checklist Go/No-Go contrasta la solvencia publicada oficialmente cuando existe.

- **Por familia, la fuente oficial manda**: se contrastan sus requisitos y no los
  de la ficha LLM, que contarían dos veces lo mismo. La familia sin dato oficial
  sigue con la ficha.
- **Un ``cumple`` necesita una fuente comprobable**: una cita del pliego o la
  publicación oficial. Cada ítem dice cuál (``fuente``).
- **Solo el ámbito de la oportunidad**: con lote, el expediente y ese lote; sin
  lote, todos, con el lote delante del requisito.
- La clasificación empresarial no es un requisito más del checklist: declarada y
  vigente, acredita la solvencia (art. 77.1.b LCSP, en ``test_s2_go_no_go.py``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services.go_no_go import evaluate
from shared.dto import (
    CondicionesAmbito,
    CondicionesOficiales,
    OrganizationCapabilities,
    RequisitoSolvenciaOficial,
)
from tests.go_no_go_comun import familia, ficha, hecho

_CAPACIDAD = OrganizationCapabilities.model_validate(
    {
        "facturacion": [
            {"ejercicio": 2024, "importe_eur": 900_000},
            {"ejercicio": 2025, "importe_eur": 1_200_000},
        ],
        "referencias": [
            {"organo": "SEPE", "anio": 2025, "importe_eur": 350_000, "tecnologia": "SAP"},
        ],
    }
)
_HECHO_ECONOMICO = hecho("Volumen de 600.000 euros", amount_eur=600_000)
_FICHA_ECONOMICA = ficha({"economic_solvency": [_HECHO_ECONOMICO]})


def _requisitos(*campos: dict[str, Any]) -> list[RequisitoSolvenciaOficial]:
    """Requisitos oficiales en orden; la clase, económica si no se dice otra."""
    return [
        RequisitoSolvenciaOficial.model_validate({"orden": orden, "clase": "economica", **c})
        for orden, c in enumerate(campos, 1)
    ]


def _oficiales(*ambitos: CondicionesAmbito, fuente: str = "placsp") -> CondicionesOficiales:
    return CondicionesOficiales(
        licitacion_id="EXP-1",
        url_publicacion="https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=1",
        actualizado="2026-10-12T10:00:00Z",
        ambitos=list(ambitos),
    ).model_copy(update={"fuente": fuente})


def _del_expediente(*campos: dict[str, Any], fuente: str = "placsp") -> CondicionesOficiales:
    return _oficiales(CondicionesAmbito(solvencia=_requisitos(*campos)), fuente=fuente)


def _evaluar(oficiales: CondicionesOficiales | None, **kwargs: Any) -> Any:
    argumentos: dict[str, Any] = {"record": None, "lote_numero": None, **kwargs}
    return evaluate(
        licitacion_id="EXP-1",
        organization_id=3,
        capabilities=_CAPACIDAD,
        hoy=date(2026, 10, 12),
        oficiales=oficiales,
        **argumentos,
    )


def _economica(oficiales: CondicionesOficiales, **kwargs: Any) -> Any:
    return familia(_evaluar(oficiales, **kwargs), "economic_solvency")


_SIN_CIFRA = {"tipo_codigo": "5", "descripcion": "Consultar PCAP"}
_VOLUMEN = {"tipo_codigo": "5", "umbral_importe": 1_000_000}


def test_la_solvencia_cifrada_de_la_pscp_se_contrasta_como_oficial() -> None:
    volumen = {**_VOLUMEN, "descripcion": "Volum anual de negocis"}
    checklist = _evaluar(_del_expediente(volumen, fuente="pscp"), record=_FICHA_ECONOMICA)

    economica = familia(checklist, "economic_solvency")
    assert (economica.veredicto, economica.fuente) == ("cumple", "pscp")
    assert [i.fuente for i in economica.items] == ["pscp"]
    assert checklist.usa_condiciones_oficiales is True


def test_la_solvencia_sin_cifra_de_la_pscp_no_desplaza_a_la_ficha_del_pliego() -> None:
    # «Consultar PCAP»: el pliego trae el umbral y su cita.
    oficiales = _del_expediente(
        _SIN_CIFRA, {"clase": "tecnica", "descripcion": "Consultar PCAP"}, fuente="pscp"
    )
    del_pliego = ficha(
        {
            "economic_solvency": [_HECHO_ECONOMICO],
            "technical_solvency": [hecho("Servicios SAP")],
        }
    )
    assert _evaluar(oficiales, record=del_pliego) == _evaluar(None, record=del_pliego)

    # Sin ficha, lo que publica la PSCP es lo único que hay.
    sin_ficha = _evaluar(oficiales)
    assert {f.fuente for f in sin_ficha.familias if f.familia.endswith("_solvency")} == {"pscp"}


_SEGURO = {"tipo_codigo": "3", "umbral_importe": 300_000}
_POR_LOTES = _oficiales(
    CondicionesAmbito(lote_numero="1", solvencia=_requisitos(_VOLUMEN)),
    CondicionesAmbito(lote_numero="2", solvencia=_requisitos(_SIN_CIFRA)),
    fuente="pscp",
)


@pytest.mark.parametrize(
    "oficiales",
    [
        _del_expediente(_SIN_CIFRA, _SEGURO, fuente="pscp"),
        _del_expediente(_SEGURO, fuente="pscp"),
        _POR_LOTES,
    ],
    ids=["volumen_sin_cifra_y_seguro", "solo_seguro", "un_lote_sin_volumen"],
)
def test_un_seguro_cifrado_o_un_lote_sin_volumen_no_desplazan_a_la_ficha(
    oficiales: CondicionesOficiales,
) -> None:
    economica = _economica(oficiales, record=_FICHA_ECONOMICA)
    assert (economica.fuente, economica.veredicto) == ("pliego", "cumple")


def test_el_lote_con_volumen_cifrado_si_desplaza_a_la_ficha() -> None:
    assert _economica(_POR_LOTES, record=_FICHA_ECONOMICA, lote_numero="1").fuente == "pscp"


def test_la_solvencia_de_ted_no_desplaza_a_la_ficha_del_pliego() -> None:
    # TED da el tipo de requisito sin umbral: en lugar de la ficha, que sí lo
    # cita, la familia pasaría de contrastada a «sin dato».
    de_ted = _del_expediente({"descripcion": "Cifra anual"}, fuente="ted")

    con_ted = _evaluar(de_ted, record=_FICHA_ECONOMICA)

    assert con_ted == _evaluar(None, record=_FICHA_ECONOMICA)
    assert familia(con_ted, "economic_solvency").veredicto == "cumple"
    assert con_ted.usa_condiciones_oficiales is False


def test_solvencia_economica_oficial_con_umbral_cumple_sin_ficha_ni_cita() -> None:
    checklist = _evaluar(
        _del_expediente(
            {
                "descripcion": "Volumen anual de negocios",
                "umbral_importe": 1_000_000,
                "moneda": "EUR",
            }
        )
    )

    economica = familia(checklist, "economic_solvency")
    (item,) = economica.items
    assert (economica.fuente, economica.veredicto) == ("placsp", "cumple")
    assert (item.veredicto, item.fuente, item.evidencia) == ("cumple", "placsp", [])
    assert item.requisito == "Volumen anual de negocios"
    assert "1.000.000 €" in item.motivo and "publicación oficial" in item.motivo
    assert checklist.usa_condiciones_oficiales is True
    assert checklist.condiciones_actualizadas == "2026-10-12T10:00:00Z"
    assert (checklist.ficha_estado, checklist.requisitos_extraidos) == (None, 1)
    assert familia(checklist, "certifications").sin_hechos is True


def test_umbral_oficial_por_encima_de_la_facturacion_no_cumple() -> None:
    (item,) = _economica(_del_expediente({"umbral_importe": 2_000_000})).items

    assert item.veredicto == "no_cumple"
    # Sin descripción, el requisito se nombra por su clase, sin inventar texto.
    assert item.requisito == "Solvencia económica (publicación oficial)"


def test_requisito_economico_que_no_es_volumen_de_negocios_es_desconocido() -> None:
    # Un seguro de RC no se mide contra la cifra de negocio: con 1,2 M de
    # facturación saldría «cumple» sin que nadie lo sepa.
    seguro, volumen = _economica(
        _del_expediente(
            {
                "tipo_codigo": "3",
                "descripcion": "Seguro de responsabilidad civil",
                "umbral_importe": 600_000,
            },
            {"tipo_codigo": "5", "umbral_importe": 2_000_000},
        )
    ).items

    assert seguro.veredicto == "desconocido"
    assert "volumen anual de negocios" in seguro.motivo
    assert volumen.veredicto == "no_cumple"


def test_solvencia_tecnica_oficial_con_importe_en_el_texto() -> None:
    texto = "Servicios similares por importe igual o superior a 300.000 euros"
    checklist = _evaluar(_del_expediente({"clase": "tecnica", "descripcion": texto}))

    (item,) = familia(checklist, "technical_solvency").items
    assert (item.veredicto, item.fuente) == ("cumple", "placsp")


def test_sin_umbral_oficial_es_desconocido_y_lo_atribuye_a_la_publicacion() -> None:
    (item,) = _economica(_del_expediente({"descripcion": "Seguro de RC"})).items

    assert item.veredicto == "desconocido"
    assert item.motivo.startswith("La publicación oficial no cifra")


def test_la_familia_con_dato_oficial_ignora_la_ficha_y_la_otra_sigue_con_la_ficha() -> None:
    del_pliego = ficha(
        {
            "economic_solvency": [hecho("Volumen de negocios", amount_eur=500_000)],
            "technical_solvency": [hecho("Referencias SAP en los últimos tres años")],
        }
    )

    checklist = _evaluar(_del_expediente({"umbral_importe": 1_000_000}), record=del_pliego)

    assert [i.fuente for i in familia(checklist, "economic_solvency").items] == ["placsp"]
    tecnica = familia(checklist, "technical_solvency")
    (item,) = tecnica.items
    assert (tecnica.fuente, item.fuente, item.veredicto) == ("pliego", "pliego", "cumple")
    assert item.evidencia


@pytest.mark.parametrize(
    ("lote", "requisitos"),
    [
        ("2", ["Común", "Del lote 2"]),
        (None, ["Común", "Lote 1 · Del lote 1", "Lote 2 · Del lote 2"]),
    ],
)
def test_con_lote_solo_el_expediente_y_ese_lote(lote: str | None, requisitos: list[str]) -> None:
    oficiales = _oficiales(
        CondicionesAmbito(solvencia=_requisitos({"descripcion": "Común"})),
        CondicionesAmbito(lote_numero="1", solvencia=_requisitos({"descripcion": "Del lote 1"})),
        CondicionesAmbito(lote_numero="2", solvencia=_requisitos({"descripcion": "Del lote 2"})),
    )
    assert [i.requisito for i in _economica(oficiales, lote_numero=lote).items] == requisitos


def test_la_clasificacion_no_entra_en_el_checklist() -> None:
    checklist = _evaluar(_del_expediente({"clase": "clasificacion", "tipo_codigo": "V2"}))

    assert checklist.requisitos_extraidos == 0
    assert checklist.usa_condiciones_oficiales is False


def test_sin_dato_oficial_nada_cambia() -> None:
    checklist = _evaluar(_oficiales())

    assert checklist.usa_condiciones_oficiales is False
    assert checklist.condiciones_actualizadas is None
    assert {f.fuente for f in checklist.familias} == {"pliego"}
