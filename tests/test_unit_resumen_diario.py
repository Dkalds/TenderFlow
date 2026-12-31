"""El resumen diario como producto (B3 del plan 2026-10), sin base de datos.

El formato es puro (``services/email_digest.py``) y el cálculo del pliego reusa
``services.go_no_go.evaluate``, también puro; la carga se sustituye por dobles.

El golden ``tests/fixtures/golden_resumen_diario.txt`` es el texto plano entero
de un correo con una licitación con ficha y base conocida, otra sin ficha y
con base desconocida, y una con solo el total con IVA.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from observability.mailer import texto_desde_html
from services import digest_pliego
from services.email_digest import (
    BloqueDigest,
    PliegoDigest,
    importe_base,
    lineas_de_pliego,
    render_digest,
    visibles_por_bloque,
)
from services.go_no_go import evaluate
from shared.dto import OrganizationCapabilities
from tests.go_no_go_comun import ficha, hecho

_GOLDEN = Path(__file__).parent / "fixtures" / "golden_resumen_diario.txt"
_HOY = date(2026, 10, 26)

_FACTS: dict[str, Any] = {
    "economic_solvency": [
        hecho(
            "Volumen anual de negocios en el mejor de los tres últimos ejercicios.",
            cita="Volumen anual de negocios igual o superior a 300.000 euros",
            amount_eur=300_000,
        )
    ],
    "technical_solvency": [
        hecho("Contratos similares por importe igual o superior a 200.000 EUR."),
        hecho("Certificado de buena ejecución de al menos dos servicios SAP."),
        hecho("Cuarto requisito que ya no cabe en el correo."),
    ],
}

_CAPACIDAD = OrganizationCapabilities.model_validate(
    {"facturacion": [{"ejercicio": 2025, "importe_eur": 5_000_000}]}
)


def _pliego(
    facts: dict[str, Any] | None = _FACTS, capacidad: OrganizationCapabilities = _CAPACIDAD
) -> PliegoDigest | None:
    checklist = evaluate(
        licitacion_id="EXP-1",
        organization_id=7,
        record=None if facts is None else ficha(facts),
        capabilities=capacidad,
        hoy=_HOY,
    )
    return digest_pliego.resumen_de_checklist(
        checklist, con_capacidad=digest_pliego.capacidad_declarada(capacidad)
    )


# Importe: nunca mezclar bases


@pytest.mark.parametrize(
    ("lic", "esperado"),
    [
        ({"importe_base_sin_iva": 250_000, "importe_tipo": "sin_iva"}, "250.000 € sin IVA"),
        # La columna de base manda aunque el tipo del importe histórico sea otro.
        ({"importe_base_sin_iva": 250_000, "importe_tipo": "con_iva"}, "250.000 € sin IVA"),
        ({"importe": 120_000, "importe_tipo": "sin_iva"}, "120.000 € sin IVA"),
        (
            {"importe": 302_500, "importe_tipo": "con_iva"},
            "base desconocida (302.500 € con IVA)",
        ),
        (
            {"importe": 1, "importe_con_iva": 363_000, "importe_tipo": "con_iva"},
            "base desconocida (363.000 € con IVA)",
        ),
        ({"importe": 250_000, "importe_tipo": "desconocido"}, "base desconocida"),
        ({"importe": 250_000, "importe_tipo": None}, "base desconocida"),
        ({"importe": 250_000}, "base desconocida"),
        ({"importe": 0, "importe_tipo": "sin_iva"}, "base desconocida"),
        ({}, "base desconocida"),
    ],
)
def test_importe_base_sin_iva_o_base_desconocida(lic: dict[str, Any], esperado: str) -> None:
    assert importe_base(lic) == esperado


# Pliego: requisitos y checklist


def test_con_ficha_y_capacidad_tres_requisitos_y_veredicto() -> None:
    pliego = _pliego()
    assert pliego is not None
    economica, *tecnicas = pliego["requisitos"]
    assert (economica["familia"], economica["veredicto"]) == ("Solvencia económica", "cumple")
    assert [r["familia"] for r in tecnicas] == ["Solvencia técnica"] * 2
    checklist = pliego["checklist"]
    assert checklist is not None
    # Cuatro requisitos extraídos: la facturación cumple, la técnica no se puede
    # afirmar sin referencias declaradas.
    assert checklist["cumple"] + checklist["no_cumple"] + checklist["desconocido"] == 4
    assert (checklist["cumple"], checklist["veredicto"]) == (1, "desconocido")


def test_sin_capacidad_los_requisitos_sin_veredicto() -> None:
    capacidad = OrganizationCapabilities()
    assert not digest_pliego.capacidad_declarada(capacidad)
    assert digest_pliego.capacidad_declarada(_CAPACIDAD)

    pliego = _pliego(capacidad=capacidad)

    assert pliego is not None
    assert [r["veredicto"] for r in pliego["requisitos"]] == [None] * 3
    assert pliego["checklist"] is None


def test_sin_ficha_nada() -> None:
    assert _pliego(facts=None) is None


def test_ficha_sin_solvencia_solo_el_checklist() -> None:
    jefe = hecho(
        "Jefe de proyecto con cinco años.", role="Jefe de proyecto", minimum_years=5, quantity=1
    )
    pliego = _pliego({"team_requirements": [jefe]})
    assert pliego is not None
    assert pliego["requisitos"] == []
    assert pliego["checklist"] is not None


def test_lineas_de_pliego_recorta_y_nombra_el_veredicto() -> None:
    pliego = PliegoDigest(
        requisitos=[
            {"familia": "Solvencia técnica", "texto": "x" * 300, "veredicto": "no_cumple"},
        ],
        checklist={"veredicto": "no_cumple", "cumple": 1, "no_cumple": 1, "desconocido": 0},
    )
    lineas = lineas_de_pliego(pliego)
    assert lineas[0] == "Solvencia que pide el pliego:"
    assert lineas[1].endswith("… (no cumple)")
    assert len(lineas[1]) < 200
    assert "no cumple (1 cumple · 1 no cumple · 0 sin dato)" in lineas[2]
    assert lineas_de_pliego(None) == []


def test_el_correo_tiene_techo_por_bloque_y_en_total() -> None:
    bloques = [
        BloqueDigest(etiqueta=f"R{i}", licitaciones=[{"id_externo": f"{i}-{j}"} for j in range(12)])
        for i in range(5)
    ]
    assert visibles_por_bloque(bloques) == [10, 10, 10, 0, 0]
    texto, html = render_digest(bloques=bloques, frecuencia="daily", base_url=None, baja_url=None)
    assert texto.count("\n* ") == 30
    assert "… y 12 más." in texto
    assert html.count("<h3") == 30


# Plantilla: con ficha y sin ficha, base conocida y desconocida


@pytest.fixture()
def correo(monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """``(texto, html)`` del correo del golden."""
    # El plazo se cuenta desde hoy: con el reloj suelto el fichero caducaría.
    monkeypatch.setattr("services.email_digest.hoy_peninsular", lambda: _HOY)
    con_ficha = {
        "id_externo": "EXP-1",
        "titulo": "Soporte SAP S/4HANA",
        "organo_contratacion": "Consejería de Hacienda",
        "importe": 250_000.0,
        "importe_tipo": "sin_iva",
        "importe_base_sin_iva": 250_000.0,
        "fecha_limite": "2026-11-20T14:00:00+00:00",
        "ccaa": "Madrid",
        "tecnologia": "SAP",
        "pliego": _pliego(),
    }
    sin_ficha = {
        "id_externo": "EXP-2",
        "titulo": "Mantenimiento SAP BW",
        "organo_contratacion": "Ayuntamiento de Prueba",
        "importe": 90_000.0,
        "importe_tipo": "desconocido",
        "fecha_limite": "2026-11-05",
        "tecnologia": "SAP",
    }
    solo_con_iva = {
        "id_externo": "EXP-3",
        "titulo": "Licencias SAP",
        "organo_contratacion": "Diputación de Prueba",
        "importe": 60_500.0,
        "importe_tipo": "con_iva",
        "importe_con_iva": 60_500.0,
        "fecha_limite": None,
    }
    bloque = BloqueDigest(
        etiqueta="Alerta por defecto · SAP",
        organization_id=7,
        licitaciones=[con_ficha, sin_ficha, solo_con_iva],
    )
    return render_digest(
        bloques=[bloque],
        frecuencia="daily",
        base_url="https://app.example",
        baja_url="https://app.example/api/v1/watchlist/rules/baja?k=abc&t=kid.sig",
    )


def test_golden_del_texto_plano(correo: tuple[str, str]) -> None:
    assert correo[0] == _GOLDEN.read_text(encoding="utf-8")


def test_plantilla_html_con_y_sin_ficha(correo: tuple[str, str]) -> None:
    _, html = correo
    # Lo que se lee: la cifra y su base van en etiquetas distintas.
    visible = texto_desde_html(html)
    assert "250.000 € sin IVA Cierra el 20 de noviembre a las 15:00" in visible
    assert "Importe: base desconocida Cierra el 5 de noviembre" in visible
    assert "Importe: base desconocida (60.500 € con IVA) Fecha límite no publicada" in visible
    assert "Cumple Solvencia económica: Volumen anual" in visible
    assert visible.count("Sin dato Solvencia técnica: ") == 2
    assert "Cuarto requisito" not in visible
    checklist = "Frente a la capacidad de tu organización: sin dato suficiente (1 cumple · "
    assert visible.count(checklist) == 1
    assert "Consejería de Hacienda · Madrid · SAP" in visible
    assert html.count(">Ver ficha</a>") == 3
    assert 'href="https://app.example/detalle?lic=EXP-1"' in html
    assert html.count(">Abrir oportunidad</a>") == 3
    assert html.count(">Descartar</a>") == 3
    assert 'href="https://app.example/radar?alertas=1"' in html
    assert "lic=EXP-1&amp;desde=resumen&amp;intencion=interesa" in html
    # El importe sin base nunca sale como cifra pelada.
    assert "90.000 €" not in html


# Carga en lote: solo lo visible, y los avisos intactos


@pytest.fixture()
def repositorios() -> Iterator[Callable[..., tuple[MagicMock, MagicMock]]]:
    """Fija lo que devuelven las fichas y la solvencia oficial; da ``(fichas, capacidad)``."""
    with (
        patch.object(digest_pliego.TenderFactSheetsRepository, "get_many") as fichas,
        patch.object(digest_pliego.CondicionesOficialesRepository, "solvencia_de") as solvencia,
        patch.object(
            digest_pliego.OrganizationCapabilitiesRepository,
            "get",
            return_value=_CAPACIDAD.model_dump(mode="json"),
        ) as capacidad,
    ):

        def _fijar(
            *, ficheros: dict[str, Any] | None = None, oficiales: dict[str, Any] | None = None
        ) -> tuple[MagicMock, MagicMock]:
            fichas.return_value = ficheros or {}
            solvencia.return_value = oficiales or {}
            return fichas, capacidad

        yield _fijar


def test_con_pliegos_carga_solo_lo_visible_y_no_toca_avisos(repositorios) -> None:
    reglas = BloqueDigest(
        etiqueta="SAP",
        organization_id=7,
        licitaciones=[{"id_externo": f"L-{i}"} for i in range(12)],
    )
    aviso = BloqueDigest(
        etiqueta="Plazo ampliado", es_aviso=True, licitaciones=[{"id_externo": "A"}]
    )
    guardada = {**ficha(_FACTS).model_dump(mode="json"), "licitacion_id": "L-0"}
    fichas, capacidad = repositorios(ficheros={"L-0": guardada})

    salida = digest_pliego.con_pliegos([reglas, aviso], hoy=_HOY)

    (ids,) = fichas.call_args.args
    assert ids == sorted(f"L-{i}" for i in range(10))
    capacidad.assert_called_once_with(7)
    assert salida[1] is aviso
    con_ficha, sin_ficha, *_ = salida[0].licitaciones
    assert con_ficha["pliego"]["checklist"] is not None
    assert "pliego" not in sin_ficha
    assert len(salida[0].licitaciones) == 12


def test_con_pliegos_cuenta_el_plazo_en_dia_peninsular(repositorios) -> None:
    """Las 22:00 UTC de julio son ya el día siguiente en Madrid, como dice la ficha."""
    repositorios(
        ficheros={"L-0": {**ficha(_FACTS).model_dump(mode="json"), "licitacion_id": "L-0"}}
    )
    lic = {"id_externo": "L-0", "fecha_limite": "2026-07-14T22:00:00+00:00"}
    bloque = BloqueDigest(etiqueta="SAP", organization_id=7, licitaciones=[lic])

    with patch.object(digest_pliego, "evaluate", wraps=evaluate) as evaluar:
        digest_pliego.con_pliegos([bloque], hoy=date(2026, 7, 1))

    assert evaluar.call_args.kwargs["fecha_presentacion"] == date(2026, 7, 15)


def test_con_pliegos_con_oficiales_de_placsp(repositorios) -> None:
    """La solvencia publicada en CODICE llega sin ficha LLM y también se cuenta."""
    oficial = {
        "lote_numero": None,
        "orden": 1,
        "clase": "economica",
        "tipo_codigo": "5",
        "descripcion": "Volumen anual de negocios",
        "umbral_importe": 480_000.0,
        "moneda": "EUR",
        "fecha_extraccion": "2026-10-20",
    }
    repositorios(oficiales={"L-0": [oficial]})
    bloque = BloqueDigest(etiqueta="SAP", organization_id=7, licitaciones=[{"id_externo": "L-0"}])

    (salida,) = digest_pliego.con_pliegos([bloque], hoy=_HOY)

    (requisito,) = salida.licitaciones[0]["pliego"]["requisitos"]
    assert (requisito["texto"], requisito["veredicto"]) == ("Volumen anual de negocios", "cumple")
