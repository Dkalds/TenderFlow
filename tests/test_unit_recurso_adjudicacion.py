"""Qué recurso cabe contra la adjudicación y hasta qué día (CU-57)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services.recurso_adjudicacion import (
    estado_guardado,
    hito_de_recurso,
    perdida_ante_otra,
    recurso_contra_adjudicacion,
)
from shared.dto import RecursoAdjudicacion, RecursoCambio

_HOY = date(2026, 12, 2)


def _recurso(**cambios: Any) -> RecursoAdjudicacion:
    """Un servicio de 250.000 € notificado el 1/12/2026, salvo lo que se cambie."""
    datos: dict[str, Any] = {
        "tipo_contrato": "2",
        "valor_estimado": 250_000.0,
        "nuts_code": "ES300",
        "tramitacion": "1",
        "sistema_contratacion": None,
        "fondos_codigos": "NO-EU",
        "fuente": "placsp",
        "adjudicada_el": None,
        "estado": RecursoCambio(notificada_el=date(2026, 12, 1)),
        "hoy": _HOY,
        **cambios,
    }
    return recurso_contra_adjudicacion(**datos)


@pytest.mark.parametrize(
    ("cambios", "clase", "vence"),
    [
        # 15 hábiles desde el 2/12: sin fines de semana ni el 8 de diciembre.
        ({}, "especial", date(2026, 12, 23)),
        ({"tipo_contrato": "Serveis"}, "especial", date(2026, 12, 23)),
        # El umbral es «superior a»: justo en él no cabe (art. 44.1.a LCSP).
        ({"valor_estimado": 100_000.0}, "ordinario", date(2027, 1, 4)),
        ({"tipo_contrato": "3", "valor_estimado": 2_500_000.0}, "ordinario", date(2027, 1, 4)),
        ({"tipo_contrato": "3", "valor_estimado": 3_500_000.0}, "especial", date(2026, 12, 23)),
        # Emergencia: nunca especial, valga lo que valga (art. 44.4).
        ({"tramitacion": "3"}, "ordinario", date(2027, 1, 4)),
        # Lo que no consta no se supone: se cuenta el plazo más corto.
        ({"valor_estimado": None}, "sin_determinar", date(2026, 12, 23)),
        ({"tipo_contrato": None}, "sin_determinar", date(2026, 12, 23)),
        # En un contrato basado decide el valor del marco, que no consta.
        (
            {"valor_estimado": 60_000.0, "sistema_contratacion": "basado_marco"},
            "sin_determinar",
            date(2026, 12, 23),
        ),
        ({"sistema_contratacion": "basado_sda"}, "especial", date(2026, 12, 23)),
        # Con fondos europeos, 10 naturales (art. 58 del RDL 36/2020). El 11/12 es viernes.
        ({"fondos_codigos": "EU,PRTR"}, "especial", date(2026, 12, 11)),
        ({"fondos_codigos": "EU,FEDER"}, "especial", date(2026, 12, 11)),
        ({"fondos_codigos": "EU"}, "especial", date(2026, 12, 11)),
        (
            {"fondos_codigos": "EU,PRTR", "valor_estimado": None},
            "sin_determinar",
            date(2026, 12, 11),
        ),
        # El ordinario no cambia, lleve los fondos que lleve.
        ({"fondos_codigos": "EU,PRTR", "valor_estimado": 9e4}, "ordinario", date(2027, 1, 4)),
        # Navarra tiene su ley: se dice y no se calcula.
        ({"nuts_code": "ES220"}, "foral", None),
        ({"nuts_code": "ES220", "fondos_codigos": "EU,PRTR"}, "foral", None),
    ],
)
def test_que_recurso_cabe_y_hasta_cuando(
    cambios: dict[str, Any], clase: str, vence: date | None
) -> None:
    recurso = _recurso(**cambios)
    assert (recurso.clase, recurso.vence) == (clase, vence)


def test_los_diez_dias_naturales_no_se_alargan_aunque_acaben_en_domingo() -> None:
    """Contarlo hasta el lunes sería arriesgar un día (art. 30.5 de la Ley 39/2015)."""
    recurso = _recurso(
        fondos_codigos="EU,PRTR", estado=RecursoCambio(notificada_el=date(2026, 12, 3))
    )
    assert (recurso.plazo, recurso.vence) == ("10 días naturales", date(2026, 12, 13))
    assert "58 del RDL 36/2020" in recurso.base_legal


@pytest.mark.parametrize(
    ("codigos", "dice"),
    [
        ("EU,PRTR", "el plazo baja de 15 días hábiles a 10 naturales"),
        ("EU,OFE", "no consta que sean de los que acortan el plazo"),
        ("EU", "no consta que sean de los que acortan el plazo"),
        (None, "No consta si lo pagan fondos europeos"),
        ("NO-EU", None),
    ],
)
def test_dice_que_se_sabe_de_los_fondos_y_que_cambia(codigos: str | None, dice: str | None) -> None:
    recurso = _recurso(fondos_codigos=codigos)
    hito = hito_de_recurso(recurso)
    assert hito is not None
    if dice:
        assert dice in recurso.explicacion
    else:
        assert "fondos europeos" not in recurso.explicacion
    # La agenda solo avisa de lo que puede adelantar la fecha que enseña.
    assert ("fondos europeos" in (hito.explicacion or "")) is (codigos is None)


@pytest.mark.parametrize(
    ("cambios", "desde"),
    [
        ({}, "432.000"),
        ({"tipo_contrato": "3", "valor_estimado": 4e6}, "5.404.000"),
        # Por encima, la reclamación de los sectores especiales cabe igual y en el mismo plazo.
        ({"valor_estimado": 500_000.0}, None),
    ],
)
def test_avisa_de_que_en_los_sectores_especiales_el_umbral_es_otro(
    cambios: dict[str, Any], desde: str | None
) -> None:
    explicacion = _recurso(**cambios).explicacion
    assert ("RDL 3/2020" in explicacion) is (desde is not None)
    if desde:
        assert desde in explicacion


def test_de_ted_no_se_estima_porque_su_fecha_es_la_del_anuncio() -> None:
    sin_fecha = _recurso(estado=RecursoCambio(), adjudicada_el=date(2026, 12, 1), fuente="ted")
    assert (sin_fecha.desde, sin_fecha.vence, sin_fecha.estimado) == (None, None, False)
    assert sin_fecha.plazo == "15 días hábiles"
    assert "Diario Oficial de la UE" in sin_fecha.explicacion
    assert hito_de_recurso(sin_fecha) is None

    # Con la fecha de la notificación sí hay plazo, y nada que explicar.
    cierto = _recurso(adjudicada_el=date(2026, 12, 1), fuente="ted")
    assert cierto.vence == date(2026, 12, 23)
    assert "Diario Oficial de la UE" not in cierto.explicacion


@pytest.mark.parametrize(
    ("notificada", "vence"),
    [
        (date(2026, 11, 30), date(2026, 12, 30)),
        # Sin día 31 en febrero: el último del mes, que cae en domingo (art. 30.4 y 30.5).
        (date(2027, 1, 31), date(2027, 3, 1)),
        # 15 de agosto, sábado y festivo.
        (date(2026, 7, 15), date(2026, 8, 17)),
    ],
)
def test_el_plazo_de_un_mes_acaba_en_dia_habil(notificada: date, vence: date) -> None:
    recurso = _recurso(valor_estimado=50_000.0, estado=RecursoCambio(notificada_el=notificada))
    assert (recurso.plazo, recurso.vence) == ("un mes", vence)


def test_sin_la_notificacion_se_estima_desde_la_adjudicacion_y_se_dice() -> None:
    estimado = _recurso(estado=RecursoCambio(), adjudicada_el=date(2026, 12, 1))
    assert (estimado.estimado, estimado.desde) == (True, date(2026, 12, 1))
    hito = hito_de_recurso(estimado)
    assert hito is not None
    assert (hito.fecha, hito.origen_fecha) == (date(2026, 12, 23), "calculada")
    assert "Es una estimación" in (hito.explicacion or "")

    # La fecha de la empresa manda sobre la publicada.
    cierto = _recurso(adjudicada_el=date(2026, 11, 2))
    assert (cierto.estimado, cierto.vence) == (False, date(2026, 12, 23))
    assert "estimación" not in (getattr(hito_de_recurso(cierto), "explicacion", None) or "")


def test_sin_ninguna_fecha_dice_el_recurso_pero_no_inventa_el_dia() -> None:
    recurso = _recurso(estado=RecursoCambio())
    assert (recurso.clase, recurso.plazo, recurso.vence) == ("especial", "15 días hábiles", None)
    assert not recurso.estimado
    assert hito_de_recurso(recurso) is None


@pytest.mark.parametrize(
    "cambios",
    [
        {"hoy": date(2026, 12, 24)},
        {"estado": RecursoCambio(notificada_el=date(2026, 12, 1), descartado=True)},
        {"nuts_code": "ES220"},
    ],
    ids=["vencido", "descartado", "sin-plazo-calculado"],
)
def test_no_recuerda_lo_que_ya_no_toca(cambios: dict[str, Any]) -> None:
    assert hito_de_recurso(_recurso(**cambios)) is None


def test_el_ultimo_dia_todavia_cuenta() -> None:
    ultimo = _recurso(hoy=date(2026, 12, 23))
    assert not ultimo.vencido
    assert hito_de_recurso(ultimo) is not None


@pytest.mark.parametrize(
    ("status", "motivo", "sugerido", "esperado"),
    [
        ("lost", "precio", None, True),
        ("lost", None, None, True),
        ("lost", "no_presentada", "lost", False),
        ("lost", "desierto_o_anulado", None, False),
        ("submitted", None, "lost", True),
        ("submitted", None, "won", False),
        ("submitted", None, None, False),
        ("won", None, "lost", False),
        ("preparing", None, "lost", False),
    ],
)
def test_solo_se_plantea_recurrir_si_gano_otra(
    status: str, motivo: str | None, sugerido: Any, esperado: bool
) -> None:
    assert perdida_ante_otra(status, motivo, sugerido) is esperado


@pytest.mark.parametrize("guardado", [None, "", "no es json", "[]", {"otra": 1}])
def test_un_estado_ilegible_es_no_haber_dicho_nada(guardado: object) -> None:
    assert estado_guardado(guardado) == RecursoCambio()
