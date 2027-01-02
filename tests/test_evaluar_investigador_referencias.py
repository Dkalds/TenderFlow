"""Las 36 referencias del examen son SQL válido sobre el esquema real y dicen lo que deben."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.database import connect, connect_read
from llm.herramientas import Eleccion
from scripts import evaluar_investigador as examen
from services.investigador import preguntas as servicio
from tests.semilla_ficha import HOY, contrato, duplicado, empresa, sap

pytestmark = pytest.mark.usefixtures("tmp_db")


def _referencia(n: int, hoy: date = HOY) -> examen.Referencia:
    preguntas, fragmentos = examen.cargar()
    with connect_read() as c:
        return examen.referencia(c._conn, preguntas[n - 1], fragmentos, hoy)


def test_todas_se_ejecutan() -> None:
    for n in range(1, 39):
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


def _ciber(id_externo: str, **campos: Any) -> None:
    base = {"tecnologia": "CIBERSEGURIDAD", "raw_keywords": "ciberseguridad", "cpv": "72000000-5"}
    contrato(id_externo, **(base | campos))


def test_con_la_ficha_bien_leida_los_filtros_nuevos_aciertan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CPV, duración, medias, UTE, pymes y desiertas: la referencia y el producto, lo mismo."""
    de_2025 = {"fecha_adjudicacion": "2025-07-01"}
    grande = {"importe_base_sin_iva": 6e6, "importe_tipo": "sin_iva"}
    contrato("cpv", cpv="72000000-5", **grande)
    contrato("cpv-otro", cpv="48000000-8", **grande)
    contrato("cpv-pequeño", cpv="72000000-5", **(grande | {"importe_base_sin_iva": 4e6}))
    _ciber("cuatro", duracion_valor=4, duracion_unidad="ANN", adjudicaciones=[{}])
    _ciber("tres", duracion_valor=36, duracion_unidad="MON", adjudicaciones=[{}])
    _ciber("cuatro-2025", duracion_valor=4, duracion_unidad="ANN", adjudicaciones=[de_2025])
    sap("pyme", adjudicaciones=[{"es_pyme": 1, "n_ofertas_recibidas": 2}])
    sap("gran", adjudicaciones=[{"es_pyme": 0, "n_ofertas_recibidas": 5}])
    sap("pyme-2025", adjudicaciones=[de_2025 | {"es_pyme": 1, "n_ofertas_recibidas": 90}])
    _ciber("ute", adjudicaciones=[{"importe_adjudicado": 100.0}])
    _ciber("sola", adjudicaciones=[{"importe_adjudicado": 300.0}])
    empresa("UTE ACME BETA", "ute")
    with connect() as c:
        c.execute("UPDATE empresas SET es_ute = 1")
    _ciber("desierta", estado="RES", algun_lote_desierto=True)
    _ciber("en-parte", estado="RES", algun_lote_desierto=True, adjudicaciones=[{}])

    en_2026 = {"adjudicada_desde": "2026-01-01", "adjudicada_hasta": "2026-12-31"}
    publicada = {"publicada_desde": "2026-01-01", "publicada_hasta": "2026-12-31"}
    ciber = {"tecnologias": ["CIBERSEGURIDAD"]}
    fichas: list[dict[str, object]] = [
        {"cpv": ["72"], "presupuesto_min": 5_000_000, **publicada},
        {**ciber, "duracion_min": 37, **en_2026},
        {"tecnologias": ["SAP"], "salida": "media_ofertas", **en_2026},
        {**ciber, "salida": "media_adjudicado", **en_2026},
        {**ciber, "adjudicataria": "ute", **en_2026},
        {"tecnologias": ["SAP"], "adjudicataria": "pyme", **en_2026},
        {**ciber, "situacion": "desierta", **publicada},
    ]
    respuestas = iter(fichas)
    monkeypatch.setattr(
        servicio, "elegir_herramienta", lambda *_, **__: Eleccion("consultar", next(respuestas))
    )
    preguntas, fragmentos = examen.cargar()
    with connect_read() as c:
        assert examen.pasar(c._conn, preguntas[31:], fragmentos, HOY).aciertos == len(fichas)

    assert [_referencia(n).debe for n in (32, 33, 36, 37, 38)] == [
        {"cpv"},
        {"cuatro"},
        {"ute"},
        {"pyme"},
        {"desierta"},
    ]
    assert [_referencia(n).cifras for n in (34, 35)] == [{None: 3.5}, {None: 200.0}]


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
