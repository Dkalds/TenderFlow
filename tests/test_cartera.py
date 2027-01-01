"""F4.3 — cartera de contratos en ejecución: fechas, resumen y eventos, sin BD.

La fecha de fin declara su origen: una publicada y una derivada de «doce meses
desde el inicio» no valen lo mismo para decidir cuándo preparar una renovación. Y
sin fecha de ninguna clase no se inventa una: el contrato entra sin ventana de aviso.

El camino de lectura contra Postgres lo fija ``tests/test_cartera_ruta_organizacion.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest

from services.cartera import (
    CarteraNoEncontradaError,
    ContratoCartera,
    _describir_evento,
    eventos_de_contrato,
    fin_efectivo,
    resumen_cartera,
    resumen_de_usuario,
    ventana_relicitacion,
)
from tests.dobles_tenencia import alcance_fijo


@pytest.mark.parametrize(
    ("publicada", "inicio", "valor", "unidad", "prorrogas", "esperado"),
    [
        pytest.param("2027-03-31", None, None, None, 0, ("2027-03-31", "publicada"), id="publica"),
        # Es un dato; la otra es una cuenta.
        pytest.param(
            "2027-03-31",
            "2026-01-01",
            12,
            "meses",
            0,
            ("2027-03-31", "publicada"),
            id="publicada-gana-a-la-duracion",
        ),
        # DD/MM/YYYY es la que publican varios conectores.
        pytest.param("31/03/2027", None, None, None, 0, ("2027-03-31", "publicada"), id="espanola"),
        # `duracion_unidad` guarda el `@unitCode` de CODICE, no una palabra.
        pytest.param(None, "2026-01-15", 12, "MON", 0, ("2027-01-15", "duracion"), id="MON"),
        pytest.param(None, "2026-01-15", 2, "ANN", 0, ("2028-01-15", "duracion"), id="ANN"),
        # 400 días son trece meses largos; se truncan a 13.
        pytest.param(None, "2026-01-15", 400, "DAY", 0, ("2027-02-15", "duracion"), id="DAY"),
        pytest.param(None, "2026-01-15", 12, "meses", 0, ("2027-01-15", "duracion"), id="meses"),
        pytest.param(None, "2026-01-15", 2, "años", 0, ("2028-01-15", "duracion"), id="anos"),
        pytest.param(None, "2026-01-15", 15, "dias", 0, (None, None), id="menos-de-un-mes"),
        pytest.param(None, "2026-01-15", 4, "trimestres", 0, (None, None), id="unidad-rara"),
        pytest.param(None, "2026-01-15", 0, "meses", 0, (None, None), id="duracion-cero"),
        # Un año por defecto sería una fecha que nadie recuerda que se inventó.
        pytest.param(None, None, None, None, 0, (None, None), id="sin-nada"),
        pytest.param(None, None, 12, "meses", 0, (None, None), id="duracion-sin-inicio"),
        pytest.param("n/d", None, None, None, 0, (None, None), id="malformada"),
        pytest.param("2027-13-45", None, None, None, 0, (None, None), id="imposible"),
        # Una duración que no lo es cuenta como ausente.
        pytest.param(None, "2026-01-01", 9_000, "ANN", 0, (None, None), id="milenios"),
        pytest.param(None, "2026-01-01", 10**400, "MON", 0, (None, None), id="descomunal"),
        pytest.param(None, "2026-01-01", float("inf"), "MON", 0, (None, None), id="infinita"),
        pytest.param(None, "2026-01-01", float("nan"), "MON", 0, (None, None), id="nan"),
        # Y una suma que se sale del calendario, también.
        pytest.param(None, "9999-01-01", 48, "MON", 0, (None, None), id="fin-tras-el-9999"),
        pytest.param("9999-12-31", None, None, None, 12, (None, None), id="prorroga-tras-el-9999"),
        pytest.param(
            "9999-12-31", None, None, None, 0, ("9999-12-31", "publicada"), id="ultimo-dia"
        ),
        # Lo que el usuario tiene delante ya no es lo que publicó la fuente.
        pytest.param("2027-03-31", None, None, None, 12, ("2028-03-31", "prorroga"), id="prorroga"),
        pytest.param(
            None,
            "2026-01-01",
            12,
            "meses",
            6,
            ("2027-07-01", "prorroga"),
            id="prorroga-sobre-la-derivada",
        ),
        # «Un mes después del 31 de enero» es fin de mes, no un desbordamiento.
        pytest.param(None, "2026-01-31", 1, "meses", 0, ("2026-02-28", "duracion"), id="mes-corto"),
        pytest.param(None, "2028-01-31", 1, "meses", 0, ("2028-02-29", "duracion"), id="bisiesto"),
        pytest.param(None, "2026-11-15", 3, "meses", 0, ("2027-02-15", "duracion"), id="otro-ano"),
    ],
)
def test_fin_efectivo(
    publicada: str | None,
    inicio: str | None,
    valor: int | None,
    unidad: str | None,
    prorrogas: int,
    esperado: tuple[str | None, str | None],
) -> None:
    assert (
        fin_efectivo(
            fecha_fin_publicada=publicada,
            fecha_inicio=inicio,
            duracion_valor=valor,
            duracion_unidad=unidad,
            prorrogas_meses=prorrogas,
        )
        == esperado
    )


@pytest.mark.parametrize(
    ("fin", "esperada"),
    [
        ("2027-06-30", ("2026-12-30", "2027-03-30")),
        # Se resta por meses, no por días, y se recorta al último día del mes destino.
        ("2027-03-31", ("2026-09-30", "2026-12-31")),
        ("2027-05-31", ("2026-11-30", "2027-02-28")),
        (None, (None, None)),
        ("", (None, None)),
        # Antes del año 1 no hay ventana que enseñar.
        ("0001-01-01", (None, None)),
        ("9999-12-31", ("9999-06-30", "9999-09-30")),
    ],
)
def test_la_ventana_de_relicitacion_es_un_intervalo(
    fin: str | None, esperada: tuple[str | None, str | None]
) -> None:
    assert ventana_relicitacion(fin) == esperada


_HOY = date(2026, 9, 21)


def _contrato(fin: str | None = None, **campos: Any) -> ContratoCartera:
    return ContratoCartera(
        **{
            "id": 1,
            "organization_id": 7,
            "pursuit_id": 11,
            "licitacion_id": "LIC",
            "importe_adjudicado": 100_000.0,
            "fecha_fin_efectiva": fin,
            "renovacion_pursuit_id": None,
            **campos,
        }
    )


@pytest.mark.parametrize(
    ("contratos", "vivos", "en_ejecucion", "vencen", "vencen_importe", "sin_renovacion"),
    [
        pytest.param([], 0, 0.0, 0, 0.0, 0, id="vacia"),
        # No saber cuándo acaba no es saber que acabó, ni un vencimiento que anticipar.
        pytest.param([_contrato()], 1, 100_000.0, 0, 0.0, 0, id="sin-fecha-de-fin"),
        pytest.param([_contrato("2026-09-21")], 1, 100_000.0, 1, 100_000.0, 1, id="acaba-hoy"),
        pytest.param(
            [_contrato("2026-09-20", importe_adjudicado=900_000.0), _contrato("2027-05-31")],
            1,
            100_000.0,
            0,
            0.0,
            0,
            id="el-de-ayer-no-suma",
        ),
        # El corte es la ventana de aviso más larga: seis meses justos entran.
        pytest.param(
            [_contrato("2027-03-21"), _contrato("2027-03-22")],
            2,
            200_000.0,
            1,
            100_000.0,
            1,
            id="corte-de-seis-meses",
        ),
        pytest.param(
            [
                _contrato("2026-11-30", importe_adjudicado=80_000.0),
                _contrato("2026-12-31", importe_adjudicado=20_000.5, renovacion_pursuit_id=42),
                _contrato("2029-01-01", importe_adjudicado=999_000.0),
            ],
            3,
            1_099_000.5,
            2,
            100_000.5,
            1,
            id="suma-y-una-con-renovacion-preparada",
        ),
        pytest.param(
            [_contrato("2026-11-30", importe_adjudicado=None)], 1, 0.0, 1, 0.0, 1, id="sin-importe"
        ),
    ],
)
def test_resumen_de_la_cartera(
    contratos: list[ContratoCartera],
    vivos: int,
    en_ejecucion: float,
    vencen: int,
    vencen_importe: float,
    sin_renovacion: int,
) -> None:
    resumen = resumen_cartera(contratos, organization_id=3, hoy=_HOY)
    assert resumen.organization_id == 3
    assert (resumen.contratos_vivos, resumen.importe_en_ejecucion_eur) == (vivos, en_ejecucion)
    assert (resumen.vencen_6_meses, resumen.vencen_6_meses_importe_eur) == (vencen, vencen_importe)
    assert resumen.sin_renovacion_preparada == sin_renovacion


def test_resumen_de_usuario_agrega_sobre_la_organizacion_resuelta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un ``organization_id`` a mano devolvería, si no, totales de una cartera ajena."""
    listar = MagicMock(return_value=[_contrato("2099-01-01")])
    monkeypatch.setattr("services.organizations.alcance_resuelto", alcance_fijo(99))
    monkeypatch.setattr("services.cartera.listar_cartera", listar)

    resumen = resumen_de_usuario(1, organization_id=7)

    listar.assert_called_once_with(99)
    assert (resumen.organization_id, resumen.contratos_vivos) == (99, 1)


@pytest.mark.parametrize(
    ("fila", "texto"),
    [
        ({"tipo": "prorroga", "detalle": "Prórroga de 12 meses"}, "Prórroga de 12 meses"),
        # Las filas antiguas solo traen campo y los dos valores.
        (
            {
                "tipo": "modificacion",
                "detalle": "   ",
                "campo": "importe",
                "valor_antes": "100000",
                "valor_despues": "120000",
            },
            "modificacion · importe: 100000 → 120000",
        ),
        (
            {"tipo": "modificacion", "campo": "fecha_fin", "valor_despues": "2028-01-01"},
            "modificacion · fecha_fin: — → 2028-01-01",
        ),
        ({"tipo": "formalizacion"}, "formalizacion"),
        ({}, "evento"),
    ],
    ids=["detalle", "sin-detalle", "valor-ausente", "solo-tipo", "vacia"],
)
def test_describir_evento(fila: dict[str, Any], texto: str) -> None:
    assert _describir_evento(fila) == texto


@pytest.fixture()
def deps(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Ámbito en la organización 7, con ``repo.get`` y ``leer`` (los eventos) doblados."""
    doble = MagicMock()
    doble.repo.get.return_value = {"id": 3, "organization_id": 7, "licitacion_id": "LIC-9"}
    monkeypatch.setattr("services.organizations.alcance_resuelto", alcance_fijo(7))
    monkeypatch.setattr("services.cartera._repo", doble.repo)
    monkeypatch.setattr("services.cartera.eventos_de_licitacion", doble.leer)
    return doble


def test_eventos_de_contrato_normaliza_la_fecha_y_el_importe(deps: MagicMock) -> None:
    deps.leer.return_value = [
        {"fecha": "2025-06-01T00:00:00+00:00", "tipo": "formalizacion", "importe_delta": None},
        {"fecha": "15/09/2026", "tipo": "modificacion", "importe_delta": "25000"},
        # Antes que inventar un día, se enseña lo que la fila dice.
        {"fecha": "n/d", "tipo": "prorroga"},
    ]

    eventos = eventos_de_contrato(1, 3, organization_id=7)

    deps.repo.get.assert_called_once_with(7, 3)
    # Por la licitación del contrato y no por su ``cartera_id``.
    deps.leer.assert_called_once_with("LIC-9")
    assert [(e.fecha, e.tipo, e.importe_delta_eur) for e in eventos] == [
        ("2025-06-01", "formalizacion", None),
        ("2026-09-15", "modificacion", 25_000.0),
        ("n/d", "prorroga", None),
    ]


def test_un_contrato_de_otra_organizacion_no_existe(deps: MagicMock) -> None:
    """404, no lista vacía: una entrada ajena ni se lee ni se confirma."""
    deps.repo.get.return_value = None

    with pytest.raises(CarteraNoEncontradaError):
        eventos_de_contrato(1, 3, organization_id=7)
    deps.leer.assert_not_called()
