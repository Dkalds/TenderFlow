"""Las 29 referencias del examen son SQL válido sobre el esquema real y dicen lo que deben."""

from __future__ import annotations

from datetime import date

import pytest

from db.database import connect_read
from llm.herramientas import Eleccion
from scripts import evaluar_investigador as examen
from services.investigador import preguntas as servicio
from tests.semilla_ficha import HOY, contrato, duplicado, sap

pytestmark = pytest.mark.usefixtures("tmp_db")


def _referencia(n: int, hoy: date = HOY) -> examen.Referencia:
    preguntas, fragmentos = examen.cargar()
    with connect_read() as c:
        return examen.referencia(c._conn, preguntas[n - 1], fragmentos, hoy)


def test_todas_se_ejecutan() -> None:
    for n in range(1, 32):
        r = _referencia(n)
        assert (r.debe, r.admisible, r.ranking) == (set(), set(), []), n


def test_baja_confirmada_y_repetidos() -> None:
    base = {"importe_base_sin_iva": 100.0, "importe_tipo": "sin_iva"}
    sap("b40", adjudicaciones=[{"importe_adjudicado": 60.0}], **base)
    sap(
        "ute",
        adjudicaciones=[{"importe_adjudicado": 60.0}, {"importe_adjudicado": 60.0, "nombre": "B"}],
        **base,
    )
    sap(
        "varias",
        adjudicaciones=[{"importe_adjudicado": 60.0}, {"importe_adjudicado": 5.0, "nombre": "B"}],
        **base,
    )
    sap("sin-iva-declarado", importe=100.0, adjudicaciones=[{"importe_adjudicado": 60.0}])
    sap("copia", adjudicaciones=[{"importe_adjudicado": 60.0}], **base)
    duplicado("copia", "b40", "pending")
    contrato(
        "film",
        tecnologia="SAP",
        raw_keywords="sap",
        cpv="39000000",
        adjudicaciones=[{"importe_adjudicado": 60.0}],
        **base,
    )
    r = _referencia(3)
    assert r.debe == r.admisible == {"b40"}


def test_un_master_de_sap_cuenta_con_cualquier_acento() -> None:
    rectorado = {
        "tecnologia": "SAP",
        "raw_keywords": "sap",
        "cpv": "80533100",
        "organo_contratacion": "Rectorado de la Universidad de Prueba",
    }
    contrato("es", titulo="Docencia del Máster Propio «Consultor SAP en Finanzas»", **rectorado)
    contrato("ca", titulo="Docència del Màster en SAP", **rectorado)
    contrato("sin", titulo="Docencia del MASTER en SAP", **rectorado)
    contrato("otro", titulo="Campaña de publicidad de la SAP", **rectorado)
    r = _referencia(27)
    assert r.debe == r.admisible == {"es", "ca", "sin"}


def test_cifras() -> None:
    sap("a", fecha_publicacion="2025-05-01", importe_base_sin_iva=10.0, importe_tipo="sin_iva")
    sap("b", fecha_publicacion="2026-05-01", importe_base_sin_iva=20.0, importe_tipo="sin_iva")
    sap(
        "agr",
        fecha_publicacion="2026-05-01",
        importe_base_sin_iva=99.0,
        importe_tipo="sin_iva",
        estado="AGR",
    )
    assert _referencia(13).cifras == {None: 1.0}
    assert _referencia(26).cifras == {2025: 10.0, 2026: 20.0}


def test_una_pasada_entera(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Junta todas las páginas, arrastra la ficha de lo anterior y cuenta los fallos."""
    for i in range(101):
        sap(f"u{i}", organo_contratacion="Rectorado de la Universidad de Prueba")
    recibido: list[str] = []

    def ia(system: str, mensajes: list[dict[str, str]], *_: object, **__: object) -> Eleccion:
        recibido.append(mensajes[-1]["content"])
        return Eleccion("consultar", {"tecnologias": ["SAP"]})

    monkeypatch.setattr(servicio, "elegir_herramienta", ia)
    preguntas, fragmentos = examen.cargar()
    with connect_read() as c:
        elegidas = [preguntas[26], preguntas[22]]  # la 27 sigue a la 1; la 23 no se publica
        pasada = examen.pasar(c._conn, elegidas, fragmentos, HOY)
    assert (pasada.aciertos, pasada.sin_dato_fallados, len(pasada.segundos)) == (1, 1, 2)
    assert "Ficha vigente" not in recibido[0]
    assert "Ficha vigente" in recibido[1]
    salida = capsys.readouterr().out
    assert "[27]" in salida and "contestó con resultado" in salida
