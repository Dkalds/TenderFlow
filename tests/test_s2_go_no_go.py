"""S2.3 — contraste ficha × capacidad: golden y reglas que lo sostienen.

El golden (``tests/fixtures/golden_go_no_go.jsonl``) está escrito a mano: fija
el veredicto que un humano espera por familia en diez fichas sintéticas. Si un
cambio de reglas mueve un veredicto, este test lo enseña con el nombre del caso
y la familia, no con un diff de mil líneas.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from services.go_no_go import evaluate
from shared.dto import (
    CondicionesAmbito,
    CondicionesOficiales,
    OrganizationCapabilities,
    RequisitoSolvenciaOficial,
)
from shared.tender_facts import TenderFactSheet, TenderFactSheetRecord

_GOLDEN = Path(__file__).parent / "fixtures" / "golden_go_no_go.jsonl"


def _casos() -> list[dict[str, Any]]:
    with _GOLDEN.open(encoding="utf-8") as handle:
        return [json.loads(linea) for linea in handle if linea.strip()]


def _record(facts: dict[str, Any]) -> TenderFactSheetRecord:
    return TenderFactSheetRecord(
        licitacion_id="EXP-GOLDEN",
        status="extracted",
        extraction_version="v3",
        facts=TenderFactSheet.model_validate(facts),
        updated_at="2026-09-01T00:00:00+00:00",
    )


def test_golden_tiene_diez_casos_con_las_cuatro_familias() -> None:
    casos = _casos()
    assert len(casos) == 10
    for caso in casos:
        assert set(caso["esperado"]) == {
            "certifications",
            "economic_solvency",
            "technical_solvency",
            "team_requirements",
        }, caso["caso"]


@pytest.mark.parametrize("caso", _casos(), ids=lambda c: str(c["caso"]))
def test_golden_veredicto_por_familia(caso: dict[str, Any]) -> None:
    checklist = evaluate(
        licitacion_id="EXP-GOLDEN",
        organization_id=7,
        record=_record(caso["facts"]),
        capabilities=OrganizationCapabilities.model_validate(caso["capabilities"]),
        hoy=date.fromisoformat(caso["hoy"]),
    )
    obtenido = {familia.familia: familia.veredicto for familia in checklist.familias}
    assert obtenido == caso["esperado"], caso.get("nota", "")


@pytest.mark.parametrize("caso", _casos(), ids=lambda c: str(c["caso"]))
def test_ningun_cumple_sin_evidencia(caso: dict[str, Any]) -> None:
    """La regla 1 del módulo, comprobada sobre los diez casos del golden."""
    checklist = evaluate(
        licitacion_id="EXP-GOLDEN",
        organization_id=7,
        record=_record(caso["facts"]),
        capabilities=OrganizationCapabilities.model_validate(caso["capabilities"]),
        hoy=date.fromisoformat(caso["hoy"]),
    )
    for familia in checklist.familias:
        for item in familia.items:
            if item.veredicto == "cumple":
                assert item.evidencia, f"{caso['caso']}/{item.requisito}"


def test_sin_ficha_las_cuatro_familias_son_desconocido() -> None:
    """Sin ficha no hay hecho que contrastar; la capacidad declarada no basta."""
    checklist = evaluate(
        licitacion_id="EXP-1",
        organization_id=3,
        record=None,
        capabilities=OrganizationCapabilities.model_validate(
            {"facturacion": [{"ejercicio": 2025, "importe_eur": 5_000_000}]}
        ),
        hoy=date(2026, 9, 7),
    )
    assert {f.veredicto for f in checklist.familias} == {"desconocido"}
    assert checklist.ficha_estado is None
    assert checklist.extraction_version is None


def test_el_checklist_declara_version_y_fecha_de_la_ficha() -> None:
    """Un veredicto sin decir sobre qué ficha se calculó no se puede auditar."""
    checklist = evaluate(
        licitacion_id="EXP-2",
        organization_id=3,
        record=_record({}),
        capabilities=OrganizationCapabilities(),
        hoy=date(2026, 9, 7),
    )
    assert checklist.extraction_version == "v3"
    assert checklist.ficha_actualizada == "2026-09-01T00:00:00+00:00"
    assert checklist.ficha_estado == "extracted"


def test_familia_se_queda_con_el_peor_veredicto() -> None:
    """Un requisito incumplido no se diluye con otro que sí se cumple."""
    facts = {
        "team_requirements": [
            {
                "description": "Jefe de proyecto",
                "role": "Jefe de proyecto",
                "minimum_years": 3,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Jefe de proyecto"}],
            },
            {
                "description": "Arquitecto",
                "role": "Arquitecto",
                "minimum_years": 10,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Arquitecto"}],
            },
        ]
    }
    checklist = evaluate(
        licitacion_id="EXP-3",
        organization_id=3,
        record=_record(facts),
        capabilities=OrganizationCapabilities.model_validate(
            {
                "perfiles_equipo": [
                    {"rol": "Jefe de proyecto", "anios": 9, "cantidad": 1},
                    {"rol": "Arquitecto", "anios": 2, "cantidad": 1},
                ]
            }
        ),
        hoy=date(2026, 9, 7),
    )
    equipo = next(f for f in checklist.familias if f.familia == "team_requirements")
    assert equipo.veredicto == "no_cumple"
    assert {item.veredicto for item in equipo.items} == {"cumple", "no_cumple"}


def test_los_totales_cuadran_con_los_items() -> None:
    checklist = evaluate(
        licitacion_id="EXP-4",
        organization_id=3,
        record=_record({}),
        capabilities=OrganizationCapabilities(),
        hoy=date(2026, 9, 7),
    )
    total = checklist.cumple + checklist.no_cumple + checklist.desconocido
    assert total == checklist.total_requisitos
    assert checklist.total_requisitos == sum(len(f.items) for f in checklist.familias)


def test_una_familia_sin_hechos_no_cuenta_como_requisito_extraido() -> None:
    """El aviso de familia vacía es un ítem, pero no un requisito del pliego."""
    checklist = evaluate(
        licitacion_id="EXP-5",
        organization_id=3,
        record=_record({}),
        capabilities=OrganizationCapabilities(),
        hoy=date(2026, 9, 7),
    )
    assert all(familia.sin_hechos for familia in checklist.familias)
    assert checklist.requisitos_extraidos == 0
    assert checklist.desconocido_extraidos == 0
    # Los conteos de siempre conservan su significado: un aviso por familia.
    assert checklist.total_requisitos == len(checklist.familias)
    assert checklist.desconocido == len(checklist.familias)


def test_los_extraidos_cuentan_solo_las_familias_con_hechos() -> None:
    facts = {
        "team_requirements": [
            {
                "description": "Jefe de proyecto",
                "role": "Jefe de proyecto",
                "minimum_years": 3,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Jefe de proyecto"}],
            },
            {
                "description": "Arquitecto",
                "role": "Arquitecto",
                "minimum_years": 10,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Arquitecto"}],
            },
        ]
    }
    checklist = evaluate(
        licitacion_id="EXP-6",
        organization_id=3,
        record=_record(facts),
        capabilities=OrganizationCapabilities(),
        hoy=date(2026, 9, 7),
    )
    equipo = next(f for f in checklist.familias if f.familia == "team_requirements")
    assert not equipo.sin_hechos
    assert [f.familia for f in checklist.familias if f.sin_hechos] == [
        "certifications",
        "economic_solvency",
        "technical_solvency",
    ]
    assert checklist.requisitos_extraidos == len(equipo.items) == 2
    assert checklist.desconocido_extraidos == sum(
        1 for item in equipo.items if item.veredicto == "desconocido"
    )


# ── Documentación administrativa (v147) ─────────────────────────────────────


def _requisito_cert(nombre: str) -> dict[str, Any]:
    return {
        "certifications": [
            {
                "name": nombre,
                "scope": "company",
                "description": nombre,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 3, "quote": nombre}],
            }
        ]
    }


def _certificaciones(*documentos: dict[str, Any]) -> OrganizationCapabilities:
    return OrganizationCapabilities.model_validate({"certificaciones": list(documentos)})


def test_solo_papeleo_administrativo_no_es_haber_declarado_certificaciones() -> None:
    """Quien solo declaró la AEAT no ha dicho nada de su ISO: «desconocido», no
    «no cumple». El checklist no puede castigar a quien rellenó otra familia."""
    checklist = evaluate(
        licitacion_id="EXP-ADM",
        organization_id=3,
        record=_record(_requisito_cert("ISO/IEC 27001")),
        capabilities=_certificaciones(
            {"nombre": "Certificado AEAT", "tipo": "corriente_aeat", "vigente_hasta": "2027-01-31"}
        ),
        hoy=date(2026, 10, 12),
    )
    (item,) = next(f for f in checklist.familias if f.familia == "certifications").items
    assert item.veredicto == "desconocido"


def test_un_documento_administrativo_que_el_pliego_pide_si_cuenta() -> None:
    """Si el pliego pide la clasificación y está declarada, encaja como cualquier otra."""
    checklist = evaluate(
        licitacion_id="EXP-CLAS",
        organization_id=3,
        record=_record(_requisito_cert("Clasificación empresarial grupo V")),
        capabilities=_certificaciones(
            {
                "nombre": "Clasificación empresarial grupo V",
                "tipo": "clasificacion_empresarial",
                "vigente_hasta": "2027-06-30",
            }
        ),
        hoy=date(2026, 10, 12),
    )
    (item,) = next(f for f in checklist.familias if f.familia == "certifications").items
    assert item.veredicto == "cumple"
    assert item.evidencia


# ── Caducidad frente al plazo de presentación ───────────────────────────────


def _iso_que_caduca(vigente_hasta: str) -> OrganizationCapabilities:
    return _certificaciones(
        {
            "nombre": "ISO/IEC 27001",
            "tipo": "certificacion_tecnica",
            "vigente_hasta": vigente_hasta,
        }
    )


def test_una_certificacion_que_caduca_antes_del_plazo_no_cumple() -> None:
    """CU-06 — Vigente hoy, caducada el día que se presenta la oferta: la solvencia se
    acredita a la fecha límite (art. 140.4 LCSP), así que no cubre la oferta, y
    el motivo dice las dos fechas para que se pueda renovar a tiempo."""
    checklist = evaluate(
        licitacion_id="EXP-CAD",
        organization_id=3,
        record=_record(_requisito_cert("ISO/IEC 27001")),
        capabilities=_iso_que_caduca("2026-11-10"),
        hoy=date(2026, 11, 2),
        fecha_presentacion=date(2026, 11, 20),
    )
    certificaciones = next(f for f in checklist.familias if f.familia == "certifications")
    (item,) = certificaciones.items
    assert item.veredicto == "no_cumple"
    assert certificaciones.veredicto == "no_cumple"
    assert "2026-11-10" in item.motivo and "2026-11-20" in item.motivo
    assert item.evidencia


def test_una_certificacion_que_cubre_el_plazo_sigue_cumpliendo() -> None:
    """Vale hasta el día del plazo incluido: ese día todavía está vigente."""
    checklist = evaluate(
        licitacion_id="EXP-CAD",
        organization_id=3,
        record=_record(_requisito_cert("ISO/IEC 27001")),
        capabilities=_iso_que_caduca("2026-11-20"),
        hoy=date(2026, 11, 2),
        fecha_presentacion=date(2026, 11, 20),
    )
    (item,) = next(f for f in checklist.familias if f.familia == "certifications").items
    assert item.veredicto == "cumple"


def test_sin_plazo_conocido_solo_cuenta_la_caducidad_de_hoy() -> None:
    """Sin fecha límite no se inventa una: se juzga como hasta ahora, contra hoy."""
    checklist = evaluate(
        licitacion_id="EXP-CAD",
        organization_id=3,
        record=_record(_requisito_cert("ISO/IEC 27001")),
        capabilities=_iso_que_caduca("2026-11-10"),
        hoy=date(2026, 11, 2),
    )
    (item,) = next(f for f in checklist.familias if f.familia == "certifications").items
    assert item.veredicto == "cumple"


# ── Varias declaradas para el mismo requisito ───────────────────────────────


def _item(facts: dict[str, Any], capacidad: OrganizationCapabilities, familia: str) -> Any:
    checklist = evaluate(
        licitacion_id="EXP-VARIAS",
        organization_id=3,
        record=_record(facts),
        capabilities=capacidad,
        hoy=date(2026, 11, 2),
        fecha_presentacion=date(2026, 11, 20),
    )
    (item,) = next(f for f in checklist.familias if f.familia == familia).items
    return item


_ISO_CADUCADA = {"nombre": "ISO 27001", "vigente_hasta": "2025-01-31"}
_ISO_RENOVADA = {"nombre": "ISO 27001:2022", "vigente_hasta": "2028-01-31"}
_ISO_SIN_FECHA = {"nombre": "ISO 27001 (AENOR)", "vigente_hasta": None}


@pytest.mark.parametrize(
    ("declaradas", "gana"),
    [
        ((_ISO_CADUCADA, _ISO_RENOVADA), "ISO 27001:2022"),
        ((_ISO_RENOVADA, _ISO_CADUCADA), "ISO 27001:2022"),
        # Sin fecha se lee como vigente, así que cuenta como la más lejana.
        ((_ISO_CADUCADA, _ISO_SIN_FECHA), "ISO 27001 (AENOR)"),
    ],
)
def test_una_certificacion_caducada_no_tapa_la_que_la_renovo(
    declaradas: tuple[dict[str, Any], ...], gana: str
) -> None:
    """Decía «no cumple» por la primera de la lista, con la renovada declarada."""
    item = _item(_requisito_cert("ISO 27001"), _certificaciones(*declaradas), "certifications")
    assert item.veredicto == "cumple"
    assert item.dato_organizacion == gana


def test_otra_norma_vigente_no_sustituye_a_la_caducada() -> None:
    """El pliego pide las dos: la 27017 vigente no acredita la 27001 caducada."""
    otra = {"nombre": "ISO 27017", "vigente_hasta": "2030-01-31"}
    item = _item(
        _requisito_cert("ISO 27001 e ISO 27017"),
        _certificaciones(_ISO_CADUCADA, otra),
        "certifications",
    )
    assert item.veredicto == "no_cumple"
    assert item.dato_organizacion == "ISO 27001"

    item = _item(
        _requisito_cert("ISO 27001"), _certificaciones(_ISO_CADUCADA, otra), "certifications"
    )
    assert item.veredicto == "no_cumple"


@pytest.mark.parametrize(
    ("exige", "gana"),
    [
        ({"minimum_years": 8}, "Consultor SAP sénior"),
        # El sénior es uno solo: la cantidad la cubre el perfil genérico.
        ({"minimum_years": 2, "quantity": 3}, "Consultor SAP"),
    ],
)
def test_un_perfil_no_tapa_al_que_si_cubre_el_requisito(exige: dict[str, int], gana: str) -> None:
    """El perfil genérico, declarado antes, escondía al sénior."""
    facts = {
        "team_requirements": [
            {
                "description": "Consultor SAP",
                "role": "Consultor SAP",
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Consultor SAP"}],
                **exige,
            }
        ]
    }
    capacidad = OrganizationCapabilities.model_validate(
        {
            "perfiles_equipo": [
                {"rol": "Consultor SAP", "anios": 3, "cantidad": 5},
                {"rol": "Consultor SAP sénior", "anios": 12, "cantidad": 1},
            ]
        }
    )
    item = _item(facts, capacidad, "team_requirements")
    assert item.veredicto == "cumple"
    assert item.dato_organizacion.startswith(f"{gana}:")


@pytest.mark.parametrize(
    ("declaradas", "veredicto"),
    [
        pytest.param(2, "no_cumple", id="falta-una-persona"),
        pytest.param(3, "cumple", id="las-justas"),
    ],
)
def test_el_equipo_tiene_que_llegar_al_numero_de_personas(declaradas: int, veredicto: str) -> None:
    """Con la experiencia de sobra, faltar gente también deja fuera."""
    facts = {
        "team_requirements": [
            {
                "description": "Consultor SAP",
                "role": "Consultor SAP",
                "quantity": 3,
                "minimum_years": 2,
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 1, "quote": "Consultor SAP"}],
            }
        ]
    }
    capacidad = OrganizationCapabilities.model_validate(
        {"perfiles_equipo": [{"rol": "Consultor SAP", "anios": 5, "cantidad": declaradas}]}
    )
    item = _item(facts, capacidad, "team_requirements")
    assert item.veredicto == veredicto
    if veredicto == "no_cumple":
        assert item.motivo == "El pliego exige 3 persona(s) y la plantilla declara 2."


@pytest.mark.parametrize(
    ("valor", "esperada"),
    [
        ("2026-11-15", date(2026, 11, 15)),
        ("2026-11-15T14:00:00", date(2026, 11, 15)),
        ("2026-11-15T23:15:00Z", date(2026, 11, 16)),
        (None, None),
        ("", None),
        ("sin fecha", None),
    ],
)
def test_fecha_de_plazo_lee_el_dia_o_nada(valor: object, esperada: date | None) -> None:
    from services.go_no_go import fecha_de_plazo

    assert fecha_de_plazo(valor) == esperada


# ── Solvencia técnica acumulada anual (art. 90.1.a LCSP) ────────────────────


def test_solvencia_tecnica_suma_referencias_del_mismo_anio_en_tres_ultimos_anios() -> None:
    """Art. 90.1.a LCSP: tres contratos de 200k en 2025 cubren un umbral de 500k."""
    facts = {
        "technical_solvency": [
            {
                "description": "Servicios similares por importe igual o superior a 500.000 EUR.",
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 7, "quote": "500.000 EUR"}],
            }
        ]
    }
    capacidad = OrganizationCapabilities.model_validate(
        {
            "referencias": [
                {"organo": "Ayuntamiento A", "anio": 2025, "importe_eur": 200_000},
                {"organo": "Diputación B", "anio": 2025, "importe_eur": 200_000},
                {"organo": "Consejería C", "anio": 2025, "importe_eur": 200_000},
                {"organo": "Ministerio D", "anio": 2024, "importe_eur": 300_000},
            ]
        }
    )
    item = _item(facts, capacidad, "technical_solvency")
    assert item.veredicto == "cumple"
    assert "2025" in item.motivo and "600.000 €" in item.motivo
    assert item.dato_organizacion and "3 contratos en 2025" in item.dato_organizacion


def test_solvencia_tecnica_excluye_referencias_anteriores_a_tres_anios() -> None:
    """Un contrato de hace seis años no acredita el acumulado de los últimos tres."""
    facts = {
        "technical_solvency": [
            {
                "description": "Servicios similares por importe igual o superior a 300.000 EUR.",
                "confidence": 0.9,
                "evidence": [{"documento_id": 1, "page_number": 7, "quote": "300.000 EUR"}],
            }
        ]
    }
    capacidad = OrganizationCapabilities.model_validate(
        {"referencias": [{"organo": "SEPE", "anio": 2020, "importe_eur": 900_000}]}
    )
    item = _item(facts, capacidad, "technical_solvency")
    assert item.veredicto == "no_cumple"
    assert "últimos tres años" in item.motivo


# ── Clasificación empresarial estructurada (art. 77.1.b LCSP) ───────────────


def test_clasificacion_superior_cubre_categoria_inferior() -> None:
    """Grupo V, Subgrupo 2, Categoría 5 cubre Categoría 3; Categoría 2 no."""
    req = _requisito_cert("Clasificación empresarial Grupo V, Subgrupo 2, Categoría 3")
    cumple = _item(
        req,
        _certificaciones(
            {
                "nombre": "V-2-5",
                "tipo": "clasificacion_empresarial",
                "vigente_hasta": "2028-01-01",
            }
        ),
        "certifications",
    )
    assert cumple.veredicto == "cumple"

    no_cumple = _item(
        req,
        _certificaciones(
            {
                "nombre": "Grupo V, Subgrupo 2, Categoría 2",
                "tipo": "clasificacion_empresarial",
                "vigente_hasta": "2028-01-01",
            }
        ),
        "certifications",
    )
    assert no_cumple.veredicto == "no_cumple"
    assert "Categoría 2" in no_cumple.motivo and "Categoría 3" in no_cumple.motivo


def _oficiales_con_clasificacion() -> CondicionesOficiales:
    """Solvencia publicada: importes y, en su lugar, clasificación V-2-4."""
    return CondicionesOficiales(
        licitacion_id="EXP-CLAS-OF",
        url_publicacion="https://contrataciondelestado.es/exp",
        actualizado="2026-10-12T10:00:00Z",
        ambitos=[
            CondicionesAmbito(
                solvencia=[
                    RequisitoSolvenciaOficial(
                        orden=1, clase="economica", tipo_codigo="5", umbral_importe=2_000_000
                    ),
                    RequisitoSolvenciaOficial(
                        orden=2, clase="tecnica", descripcion="Contratos similares por 1.000.000 €"
                    ),
                    RequisitoSolvenciaOficial(
                        orden=3,
                        clase="clasificacion",
                        tipo_codigo="V2",
                        descripcion="Grupo V, Subgrupo 2, Categoría 4",
                    ),
                ]
            )
        ],
    )


def test_clasificacion_vigente_acredita_solvencia_oficial_art_77() -> None:
    """Una clasificación oficial declarada y vigente acredita solvencia económica y técnica."""
    capacidad = OrganizationCapabilities.model_validate(
        {
            "certificaciones": [
                {
                    "nombre": "Grupo V, Subgrupo 2, Categoría 5",
                    "tipo": "clasificacion_empresarial",
                    "vigente_hasta": "2028-12-31",
                }
            ]
        }
    )
    checklist = evaluate(
        licitacion_id="EXP-CLAS-OF",
        organization_id=3,
        record=None,
        capabilities=capacidad,
        hoy=date(2026, 11, 2),
        oficiales=_oficiales_con_clasificacion(),
    )
    econ = next(f for f in checklist.familias if f.familia == "economic_solvency")
    tec = next(f for f in checklist.familias if f.familia == "technical_solvency")
    assert econ.veredicto == "cumple" and "art. 77.1.b" in econ.items[0].motivo
    assert tec.veredicto == "cumple" and "art. 77.1.b" in tec.items[0].motivo


_PLAZO = date(2026, 11, 20)


@pytest.mark.parametrize(
    ("nombre", "vigente_hasta", "presentacion", "veredicto"),
    [
        pytest.param("V-2-5", "2028-01-01", _PLAZO, "cumple", id="cubre-y-vigente"),
        pytest.param("P-2-5", "2028-01-01", _PLAZO, "desconocido", id="otro-grupo"),
        pytest.param("V-3-5", "2028-01-01", _PLAZO, "desconocido", id="otro-subgrupo"),
        pytest.param("V-2-5", "2026-11-10", _PLAZO, "desconocido", id="caduca-antes-de-presentar"),
        pytest.param("V-2-5", "2026-10-31", _PLAZO, "desconocido", id="caducada"),
        # Sin plazo publicado, la caducidad se mira contra hoy.
        pytest.param("V-2-5", "2026-10-31", None, "desconocido", id="caducada-sin-plazo"),
    ],
)
def test_solo_la_clasificacion_exigida_y_vigente_acredita_solvencia_art_77(
    nombre: str, vigente_hasta: str, presentacion: date | None, veredicto: str
) -> None:
    """Decir «cumple» con otra clasificación manda a presentarse a quien quedará excluido."""
    checklist = evaluate(
        licitacion_id="EXP-CLAS-OF",
        organization_id=3,
        record=None,
        capabilities=_certificaciones(
            {
                "nombre": nombre,
                "tipo": "clasificacion_empresarial",
                "vigente_hasta": vigente_hasta,
            }
        ),
        hoy=date(2026, 11, 2),
        fecha_presentacion=presentacion,
        oficiales=_oficiales_con_clasificacion(),
    )
    obtenido = {f.familia: f.veredicto for f in checklist.familias}
    assert obtenido["economic_solvency"] == veredicto
    assert obtenido["technical_solvency"] == veredicto
