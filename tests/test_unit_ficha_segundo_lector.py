"""La ficha enseña solo lo cierto: segundo lector y contraste con el anuncio (ADR-046)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.repositories.documentos import PaginaConCita
from db.repositories.modelos_llm import ModeloEvaluado
from db.repositories.tender_fact_sheets import _del_proveedor
from services import modelos_llm
from services.rag import fact_sheet as fs
from services.rag import ficha_vigente
from services.rag.contraste_oficial import contrastable, contrastar
from services.rag.segundo_lector import coinciden, confirmados, lo_que_falta, paginas_a_releer
from shared.dto import CondicionesOficiales
from shared.tender_facts import TenderFactSheet, TenderFactSheetRecord

_A, _B = "nvidia/nemotron-a", "qwen/qwen-b"
_PRECIO = "El precio se valora con 60 puntos"
_CALIDAD = "la calidad técnica con 40 puntos"
_INVENTADA = "Una frase que el pliego no dice en ninguna parte"
_TEXTOS = {
    1: "Portada del pliego.",
    2: "Página de antes.",
    3: f"Criterios de adjudicación. {_PRECIO}, {_CALIDAD}.",
    4: "Página de después.",
    9: "Régimen de penalidades.",
}


def _paginas() -> list[PaginaConCita]:
    return [
        {
            "documento_id": 1,
            "page_number": n,
            "texto": texto,
            "start_offset": 0,
            "tipo": "technical",
            "filename": "ppt.pdf",
        }  # type: ignore[typeddict-item]  # solo lo que lee la extracción
        for n, texto in _TEXTOS.items()
    ]


def _criterio(peso: float | None, cita: str, *, nombre: str = "Precio", pagina: int = 3) -> dict:
    return {
        "name": nombre,
        "description": nombre,
        "weight_pct": peso,
        "criterion_type": "price" if nombre == "Precio" else "judgement",
        "confidence": 0.9,
        "evidence": [{"documento_id": 1, "page_number": pagina, "quote": cita}],
    }


def _respuesta(*criterios: dict) -> str:
    return json.dumps({"award_criteria": list(criterios)})


@pytest.fixture
def modelos(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[dict[str, Any]]]:
    """Qué contesta cada modelo; devuelve las llamadas que se van haciendo."""

    def _fijar(
        respuestas: dict[str, str | Exception], *, medidas: dict[str, float] | None = None
    ) -> list[dict[str, Any]]:
        filas = [
            ModeloEvaluado(
                modelo=m,
                tarea="fichas",
                estado="apto",
                medida=medida,
                casos=6,
                latencia_s=2.0,
                motivo=None,
                evaluado_at=datetime.now(UTC),
                titular_desde=datetime.now(UTC) if m == _A else None,
                referencia=0.9 if m == _A else None,
            )
            for m, medida in ({_A: 0.9, _B: 0.88} if medidas is None else medidas).items()
        ]
        llamadas: list[dict[str, Any]] = []

        def _lee(**kwargs: Any) -> Iterator[str]:
            llamadas.append(kwargs)
            contesta = respuestas[kwargs["model"]]
            if isinstance(contesta, Exception):
                raise contesta
            yield contesta

        modelos_llm.olvidar()
        monkeypatch.setattr(modelos_llm.repo, "listar", lambda: filas)
        monkeypatch.setattr("llm.disponibilidad._sondeos", {})
        monkeypatch.setattr("llm.disponibilidad.sondear", lambda _m: "ok")
        monkeypatch.setattr("llm.client.provider_key_available", lambda _p: True)
        monkeypatch.setattr(fs, "stream_llm_response", _lee)
        return llamadas

    return _fijar


def _extraer(**kwargs: Any) -> fs.ExtraccionHechos:
    paginas = _paginas()
    return fs._extraer_de_seleccion(paginas, paginas, licitacion_id="EXP", model=_A, **kwargs)


# ── el segundo lector ───────────────────────────────────────────────────────


def test_lo_dudoso_entra_si_otro_modelo_lee_lo_mismo_en_esa_pagina(modelos) -> None:
    llamadas = modelos(
        {_A: _respuesta(_criterio(60, _INVENTADA)), _B: _respuesta(_criterio(60, _PRECIO))}
    )
    e = _extraer()
    assert [c.weight_pct for c in e.facts.award_criteria] == [60]
    assert e.facts.award_criteria[0].evidence[0].quote == _PRECIO, "la cita es la comprobada"
    assert (e.confirmados, e.inverificables) == (1, 0)
    segunda = str(llamadas[-1]["docs"])
    assert llamadas[-1]["model"] == _B
    assert "Página de antes" in segunda and "Página de después" in segunda
    assert "Portada" not in segunda and "penalidades" not in segunda, "solo la citada y vecinas"
    assert _INVENTADA not in str(llamadas[-1]), "no se le dice qué leyó el primero"


@pytest.mark.parametrize(
    "segundo",
    [
        _respuesta(_criterio(50, _PRECIO)),
        _respuesta(_criterio(None, _PRECIO)),
        _respuesta(_criterio(60, _INVENTADA)),
        _respuesta(),
        "no es json",
        RuntimeError("proveedor caído"),
    ],
    ids=["otra cifra", "sin cifra", "tampoco lo cita", "no lo ve", "ilegible", "caido"],
)
def test_lo_que_no_se_confirma_se_descarta_y_lo_cierto_sigue(modelos, segundo) -> None:
    modelos(
        {
            _A: _respuesta(
                _criterio(60, _INVENTADA), _criterio(40, _CALIDAD, nombre="Calidad técnica")
            ),
            _B: segundo,
        }
    )
    e = _extraer()
    assert [c.name for c in e.facts.award_criteria] == ["Calidad técnica"]
    assert (e.confirmados, e.inverificables) == (0, 1)


def test_sin_modelo_de_otra_familia_lo_dudoso_se_descarta(modelos) -> None:
    respuesta = _respuesta(_criterio(60, _INVENTADA), _criterio(40, _CALIDAD, nombre="Calidad"))
    llamadas = modelos(
        {_A: respuesta, "nvidia/nemotron-b": respuesta},
        medidas={_A: 0.9, "nvidia/nemotron-b": 0.95},
    )
    assert [c.name for c in _extraer().facts.award_criteria] == ["Calidad"]
    assert {ll["model"] for ll in llamadas} == {_A}


def test_todo_lo_de_una_respuesta_cortada_se_confirma(modelos) -> None:
    modelos({_A: _cortada(), _B: _respuesta()})
    assert _extraer().facts.award_criteria == []
    modelos({_A: _cortada(), _B: _respuesta(_criterio(60, _PRECIO))})
    assert [c.weight_pct for c in _extraer().facts.award_criteria] == [60]


def test_lo_cierto_no_se_repite_aunque_tambien_saliera_en_duda(modelos) -> None:
    modelos(
        {
            _A: _respuesta(_criterio(60, _PRECIO), _criterio(60, _INVENTADA)),
            _B: _respuesta(_criterio(60, _PRECIO)),
        }
    )
    assert len(_extraer().facts.award_criteria) == 1


def test_con_todo_cierto_no_se_llama_al_segundo(modelos) -> None:
    llamadas = modelos({_A: _respuesta(_criterio(60, _PRECIO)), _B: _respuesta()})
    assert _extraer().inverificables == 0
    assert {ll["model"] for ll in llamadas} == {_A}


def test_paginas_a_releer_no_pasa_del_tope() -> None:
    dudosos = TenderFactSheet.model_validate(
        {"award_criteria": [_criterio(60, "x", pagina=3), _criterio(40, "y", pagina=99)]}
    )
    paginas = _paginas()
    assert [p["page_number"] for p in paginas_a_releer(dudosos, paginas, max_chars=9999)] == [
        2,
        3,
        4,
    ]
    solo = len(_TEXTOS[3])
    assert [p["page_number"] for p in paginas_a_releer(dudosos, paginas, max_chars=solo)] == [3]


def _con_cita(familia: str, **campos: Any) -> TenderFactSheet:
    cita = {"documento_id": 1, "page_number": 3, "quote": _PRECIO}
    hecho = {"description": "—", "confidence": 0.9, "evidence": [cita], **campos}
    return TenderFactSheet.model_validate({familia: [hecho]})


def _coinciden(familia: str, a: dict[str, Any], b: dict[str, Any]) -> bool:
    (ha,), (hb,) = (getattr(_con_cita(familia, **c), familia) for c in (a, b))
    return coinciden(familia, ha, hb) and coinciden(familia, hb, ha)


@pytest.mark.parametrize(
    ("familia", "a", "b"),
    [
        (
            "critical_deadlines",
            {"name": "Plazo de ejecución", "description": "24 meses"},
            {"name": "Plazo de ejecución", "description": "12 meses"},
        ),
        (
            "critical_deadlines",
            {"name": "Plazo", "description": "El plazo es de doce meses"},
            {"name": "Plazo", "description": "El plazo es de veinticuatro meses"},
        ),
        (
            "critical_deadlines",
            {"name": "Prórroga", "description": "No admite prórroga"},
            {"name": "Prórroga", "description": "Admite prórroga"},
        ),
        (
            "certifications",
            {"name": "ISO 27001", "description": "No se exige"},
            {"name": "ISO 27001", "description": "Obligatoria"},
        ),
        ("certifications", {"name": "ENS"}, {"name": "ENS categoría alta"}),
        (
            "economic_solvency",
            {"amount_eur": 300_000, "description": "Volumen anual de negocios"},
            {"amount_eur": 300_000, "description": "Seguro de responsabilidad civil"},
        ),
        (
            "guarantees",
            {"description": "Garantía definitiva del 5 % del precio"},
            {"description": "Garantía provisional del 5 % del precio"},
        ),
        (
            "subcontracting",
            {"description": "Se permite subcontratar hasta el 40 %"},
            {"description": "Se permite subcontratar hasta el 60 %"},
        ),
        (
            "subcontracting",
            {"description": "Se permite subcontratar hasta el 40 %"},
            {"description": "No se permite subcontratar más del 40 %"},
        ),
        (
            "award_criteria",
            {"name": "Oferta", "weight_pct": 40, "criterion_type": "price"},
            {"name": "Oferta", "weight_pct": 40, "criterion_type": "quality"},
        ),
        (
            "extensions",
            {"description": "Prórroga obligatoria para el contratista"},
            {"description": "Prórroga potestativa para el contratista"},
        ),
        (
            "subcontracting",
            {"description": "Se permite la subcontratación salvo las tareas críticas"},
            {"description": "No se permite la subcontratación de tareas críticas"},
        ),
        (
            "subcontracting",
            {"description": "Se permite subcontratar todo, no hay tareas críticas"},
            {"description": "No se permite subcontratar todo ni las tareas críticas"},
        ),
        (
            "subcontracting",
            {"description": "Subcontratación hasta el 60%"},
            {"description": "Subcontratación a partir del 60% requiere autorización"},
        ),
        (
            "economic_solvency",
            {"amount_eur": 300_000, "description": "Volumen anual de negocios mínimo"},
            {"amount_eur": 300_000, "description": "Patrimonio neto mínimo"},
        ),
        (
            "economic_solvency",
            {"amount_eur": 300_000, "description": "Volumen de negocios global"},
            {"amount_eur": 300_000, "description": "Volumen de negocios en el ámbito del contrato"},
        ),
        (
            "penalties",
            {"description": "Penalidad diaria de 0,60 € por cada 1.000 € por demora"},
            {"description": "Penalidad de 0,60 € por cada 1.000 € por cumplimiento defectuoso"},
        ),
        (
            "certifications",
            {"name": "ISO 27001", "description": "Se exige ISO 27001"},
            {"name": "ISO 27001", "description": "Se valora ISO 27001"},
        ),
        ("certifications", {"name": "ISO 27001:2013"}, {"name": "ISO 27001:2022"}),
        (
            "price_formula",
            {"formula_type": "inversa_precio", "max_points": 60},
            {"formula_type": "proporcional_inversa", "max_points": 60},
        ),
        (
            "award_criteria",
            {"name": "Oferta económica", "weight_pct": 60, "criterion_type": "price"},
            {"name": "Precio", "weight_pct": 40, "criterion_type": "price"},
        ),
    ],
)
def test_dos_lecturas_contrarias_no_se_confirman(familia, a, b) -> None:
    assert not _coinciden(familia, a, b)


@pytest.mark.parametrize(
    ("familia", "a", "b"),
    [
        (
            "guarantees",
            {"description": "Garantía definitiva del 5 %"},
            {"description": "Garantía definitiva del 5,00 %"},
        ),
        (
            "economic_solvency",
            {"amount_eur": 300_000, "description": "Volumen anual de negocios"},
            {"amount_eur": 300_000, "description": "Volumen de negocios de 300.000,00 €"},
        ),
        (
            "extensions",
            {"description": "Admite prórroga de dos años"},
            {"description": "Se admite una prórroga de 2 años"},
        ),
        (
            "subcontracting",
            {"description": "Se permite subcontratar hasta el 40 %"},
            {"description": "Se permite la subcontratación hasta el 40 %"},
        ),
        ("certifications", {"name": "ISO 27001"}, {"name": "ISO 27001", "scope": "company"}),
        (
            "certifications",
            {"name": "ISO 9001", "description": "ISO 9001"},
            {"name": "UNE-EN ISO 9001:2015", "description": "Se exige ISO 9001:2015"},
        ),
        (
            "award_criteria",
            {
                "name": "Oferta económica",
                "description": "Oferta económica",
                "weight_pct": 60,
                "criterion_type": "price",
            },
            {
                "name": "Precio",
                "description": "Precio",
                "weight_pct": 60,
                "criterion_type": "price",
            },
        ),
        (
            "team_requirements",
            {"role": "Jefe de proyecto", "minimum_years": 5, "quantity": 1},
            {"role": "Jefe de proyecto", "minimum_years": 5, "description": "1 jefe de proyecto"},
        ),
        (
            "subcontracting",
            {"description": "No se permite subcontratar las tareas críticas"},
            {"description": "No se permite la subcontratación de las tareas críticas"},
        ),
    ],
)
def test_dos_formas_de_escribir_lo_mismo_se_confirman(familia, a, b) -> None:
    assert _coinciden(familia, a, b)


def test_lo_que_cada_lector_coloca_en_otro_sitio_queda_sin_decir() -> None:
    memoria = {"name": "Memoria técnica", "weight_pct": 40}
    a, b = (
        _con_cita("award_criteria", **memoria, criterion_type=t) for t in ("quality", "judgement")
    )
    (criterio,) = confirmados(a, b, ciertos=TenderFactSheet()).award_criteria
    assert (criterio.weight_pct, criterio.criterion_type) == (40, "other")
    a, b = (
        _con_cita("required_documents", name="DEUC", scope=s, subsanable=x)
        for s, x in (("sobre_a", None), ("sobre_b", True))
    )
    (deuc,) = confirmados(a, b, ciertos=TenderFactSheet()).required_documents
    assert (deuc.name, deuc.scope, deuc.subsanable) == ("DEUC", "otro", None)


# ── con el titular degradado ────────────────────────────────────────────────


@pytest.fixture
def anuncio(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Lo que publica el anuncio de EXP, y si el expediente está dividido en lotes."""

    def _fijar(oficial: CondicionesOficiales | None, *, con_lotes: bool = False) -> None:
        condiciones = {"EXP": oficial} if oficial else {}
        divididos = {"EXP"} if con_lotes else set()
        monkeypatch.setattr(ficha_vigente, "condiciones_oficiales_de", lambda _ids: condiciones)
        monkeypatch.setattr(ficha_vigente, "con_lotes", lambda _ids: divididos)

    _fijar(None)
    return _fijar


@pytest.fixture
def repos(monkeypatch: pytest.MonkeyPatch, anuncio: Callable[..., None]) -> MagicMock:
    documentos, fichas = MagicMock(), MagicMock()
    documentos.list_pages_by_licitacion.return_value = _paginas()
    fichas.get.return_value = {
        "licitacion_id": "EXP",
        "status": "extracted",
        "extraction_version": "v",
        "updated_at": "2026-12-30",
    }
    monkeypatch.setattr(fs, "DocumentosRepository", lambda: documentos)
    monkeypatch.setattr(fs, "TenderFactSheetsRepository", lambda: fichas)
    monkeypatch.setattr("llm.budget.get_budget_guard", MagicMock())
    return fichas


def test_degradado_solo_entra_lo_que_leen_los_dos(modelos, repos) -> None:
    modelos(
        {
            _A: _respuesta(_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad")),
            _B: _respuesta(_criterio(60, _PRECIO)),
        },
        medidas={_A: 0.8, _B: 0.7},
    )
    fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs
    assert guardado["status"] == "extracted"
    assert [c["weight_pct"] for c in guardado["facts"]["award_criteria"]] == [60]


def test_degradado_y_sin_segundo_lector_no_se_gasta_ni_se_toca_la_ficha(modelos, repos) -> None:
    llamadas = modelos({_A: _respuesta(_criterio(60, _PRECIO))}, medidas={_A: 0.8})
    with pytest.raises(fs.SinSegundoLectorError):
        fs.extract_fact_sheet("EXP", model=_A)
    assert llamadas == []
    repos.upsert.assert_not_called()


# ── lo que se guarda, y lo que no puede pisar a lo guardado ─────────────────


def _cortada() -> str:
    entera = _respuesta(_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad"))
    return entera[: entera.rindex("}]") - 40]


@pytest.mark.parametrize(
    "respuesta",
    [_respuesta(_criterio(60, _INVENTADA)), "{}", _respuesta(_criterio(45, _PRECIO))],
    ids=["nada confirmado", "sin hechos", "todo contradice al anuncio"],
)
def test_una_ficha_sin_nada_que_ensenar_es_un_fallo(modelos, repos, anuncio, respuesta) -> None:
    anuncio(_oficial(criterios=_PESOS))
    modelos({_A: respuesta, _B: _respuesta()})
    with pytest.raises(ValueError, match="se pudo confirmar"):
        fs.extract_fact_sheet("EXP", model=_A)
    assert repos.upsert.call_args.kwargs["status"] == "failed"


@pytest.mark.parametrize(
    "medidas", [{_A: 0.9}, {_A: 0.9, _B: 0.88}], ids=["no hay segundo", "el segundo se cae"]
)
def test_una_respuesta_cortada_que_nadie_mas_lee_es_un_fallo_del_proveedor(
    modelos, repos, monkeypatch, medidas
) -> None:
    """Antes salía `extracted` con los documentos sueltos, y nadie volvía a leerla."""
    deuc = fs.RequiredDocumentFact(name="DEUC", description="DEUC", confidence=0.9)
    monkeypatch.setattr(fs, "_extraer_documentos", lambda *_a, **_k: ([deuc], 0))
    modelos({_A: _cortada(), _B: RuntimeError("proveedor caído")}, medidas=medidas)
    with pytest.raises(fs.RespuestaCortadaError):
        fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs
    assert guardado["status"] == "failed"
    assert _del_proveedor(guardado["error_detail"]), "se reintenta sin gastar intentos"


def test_si_el_segundo_se_cae_la_ficha_se_guarda_para_releerla(modelos, repos) -> None:
    dudosa = _respuesta(_criterio(60, _INVENTADA), _criterio(40, _CALIDAD, nombre="Calidad"))
    modelos({_A: dudosa, _B: RuntimeError("proveedor caído")})
    fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs
    assert (guardado["status"], guardado["field_count"]) == ("needs_review", 1)


def _prorroga(cita: str) -> dict:
    return {
        "description": "Prórroga de un año",
        "confidence": 0.9,
        "evidence": [{"documento_id": 1, "page_number": 9, "quote": cita}],
    }


def _releida(
    modelos,
    repos,
    nueva: str,
    *,
    version: str = fs.EXTRACTION_VERSION,
    segundo: Any = None,
    **antes,
) -> dict[str, Any]:
    """Lo que se guarda al leer ``nueva`` con ``antes`` en la tabla."""
    repos.get.return_value |= {"facts": antes, "extraction_version": version}
    modelos({_A: nueva, _B: segundo or _respuesta()})
    fs.extract_fact_sheet("EXP", model=_A)
    return repos.upsert.call_args.kwargs["facts"]


def _pesos(facts: dict[str, Any]) -> list[tuple[str, float]]:
    return sorted((c["name"], c["weight_pct"]) for c in facts["award_criteria"])


def test_una_relectura_no_pierde_lo_que_la_guardada_tiene_en_el_pliego(modelos, repos) -> None:
    precio, calidad = _criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad técnica")
    solo_calidad = _respuesta(calidad)

    def _tras(cita: str) -> dict[str, Any]:
        antes = {"award_criteria": [precio, calidad], "extensions": [_prorroga(cita)]}
        return _releida(modelos, repos, solo_calidad, **antes)

    facts = _tras(_TEXTOS[9])
    assert _pesos(facts) == [("Calidad técnica", 40), ("Precio", 60)]
    assert [e["description"] for e in facts["extensions"]] == ["Prórroga de un año"]
    assert _tras(_INVENTADA)["extensions"] == [], "sin su cita no era cierto"


@pytest.mark.parametrize(
    ("antes", "nueva"),
    [
        ([("Precio", 45)], [("Precio", 60), ("Calidad", 40)]),
        ([("Oferta económica", 45)], [("Precio", 60)]),
        ([("Precio", 60), ("Memoria", 40)], [("Precio", 60), ("Metodología", 25), ("Equipo", 15)]),
    ],
    ids=["otro peso", "el precio, con otro nombre", "desglosado"],
)
def test_lo_guardado_que_contradice_a_la_lectura_nueva_no_vuelve(
    modelos, repos, antes, nueva
) -> None:
    def _filas(pesos: list[tuple[str, float]]) -> list[dict]:
        citas = [_PRECIO, _CALIDAD, _TEXTOS[9]]
        filas = [_criterio(p, c, nombre=n) for (n, p), c in zip(pesos, citas, strict=False)]
        for fila in filas:
            if fila["name"] == "Oferta económica":
                fila["criterion_type"] = "price"
            if fila["evidence"][0]["quote"] == _TEXTOS[9]:
                fila["evidence"][0]["page_number"] = 9
        return filas

    facts = _releida(modelos, repos, _respuesta(*_filas(nueva)), award_criteria=_filas(antes))
    assert _pesos(facts) == sorted(nueva)


@pytest.mark.parametrize(
    ("familia", "antes", "nueva", "faltan"),
    [
        (
            "guarantees",
            ["Garantía provisional del 3 %", "Garantía definitiva del 5 %"],
            ["Garantía definitiva del 10 %"],
            ["Garantía provisional del 3 %"],
        ),
        (
            "economic_solvency",
            ["Volumen anual de negocios de 300.000 €", "Seguro de responsabilidad civil"],
            ["Volumen anual de negocios de 400.000 €"],
            ["Seguro de responsabilidad civil"],
        ),
        (
            "technical_solvency",
            ["Tres servicios similares en sanidad", "Tres servicios similares en banca"],
            ["Tres servicios similares en sanidad"],
            ["Tres servicios similares en banca"],
        ),
        ("penalties", ["Penalidad por demora"], ["Penalidad leve"], []),
        ("penalties", ["Penalidad por demora"], [], ["Penalidad por demora"]),
    ],
)
def test_un_hecho_nuevo_corrige_solo_al_que_habla_de_lo_mismo(
    familia, antes, nueva, faltan
) -> None:
    """Todos con la misma cita, como cuando el pliego lo dice en un solo párrafo."""
    viejos, nuevos = (
        [h for d in textos for h in getattr(_con_cita(familia, description=d), familia)]
        for textos in (antes, nueva)
    )
    assert [h.description for h in lo_que_falta(familia, viejos, nuevos)] == faltan


def test_si_la_nueva_ya_reparte_los_100_no_se_rescata_el_resumen_guardado(modelos, repos) -> None:
    resumen = {**_criterio(60, _PRECIO, nombre="Criterios del contrato"), "weight_pct": None}
    nueva = _respuesta(_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad"))
    facts = _releida(modelos, repos, nueva, award_criteria=[resumen])
    assert _pesos(facts) == [("Calidad", 40), ("Precio", 60)]


def _lotes(cuantos: int) -> list[dict[str, Any]]:
    return [
        {"lot_number": str(n), "description": f"Lote {n}", "confidence": 0.9, "evidence": [_CITA_9]}
        for n in range(1, cuantos + 1)
    ]


@pytest.mark.parametrize("lotes", [1, 2])
def test_una_guardada_que_pasa_de_100_se_corrige_si_no_hay_lotes(modelos, repos, lotes) -> None:
    """El bloque y sus partes sumaban 140: con un solo lote, el bloque no vuelve."""
    partes = [_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Plan de trabajo")]
    bloque = {**_criterio(40, _TEXTOS[9], nombre="Juicio de valor"), "evidence": [_CITA_9]}
    facts = _releida(
        modelos, repos, _respuesta(*partes), award_criteria=[*partes, bloque], lots=_lotes(lotes)
    )
    assert sum(c["weight_pct"] for c in facts["award_criteria"]) == (100 if lotes == 1 else 140)


def test_una_relectura_no_pierde_el_umbral_eliminatorio_guardado(modelos, repos) -> None:
    precio, calidad = _criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad")
    antes = [precio, {**calidad, "minimum_threshold_points": 25}]
    facts = _releida(modelos, repos, _respuesta(precio, calidad), award_criteria=antes)
    leidos = [(c["weight_pct"], c["minimum_threshold_points"]) for c in facts["award_criteria"]]
    assert leidos == [(60, None), (40, None), (None, 25)]


def test_lo_confirmado_no_hace_pasar_de_100(modelos) -> None:
    """El segundo lector confirma el bloque de unos criterios que ya están."""
    partes = [_criterio(60, _PRECIO), _criterio(25, _CALIDAD, nombre="Plan de trabajo")]
    bloque = _criterio(40, _INVENTADA, nombre="Calidad técnica")
    modelos(
        {
            _A: _respuesta(*partes, bloque),
            _B: _respuesta(_criterio(40, _CALIDAD, nombre="Calidad técnica")),
        }
    )
    e = _extraer()
    assert [c.weight_pct for c in e.facts.award_criteria] == [60, 25]
    assert (e.confirmados, e.inverificables) == (0, 1)


def test_con_lotes_lo_confirmado_no_trae_el_total_de_un_bloque(modelos) -> None:
    partes = [
        _criterio(60, _PRECIO),
        _criterio(25, _CALIDAD, nombre="Plan de trabajo"),
        _criterio(15, _CALIDAD, nombre="Equipo"),
    ]
    bloque = _criterio(40, _INVENTADA, nombre="Juicio de valor")
    confirmado = _respuesta(_criterio(40, _CALIDAD, nombre="Juicio de valor"))
    leida = json.dumps({"award_criteria": [*partes, bloque], "lots": _lotes(2)})
    modelos({_A: leida, _B: confirmado})
    assert [c.weight_pct for c in _extraer().facts.award_criteria] == [60, 25, 15]


def test_si_los_pesos_no_cuadran_se_conserva_la_guardada(modelos, repos) -> None:
    """La nueva trae menos y con otro reparto: juntarlas pasaría de 100."""
    antes = [_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad")]
    nueva = _respuesta({**_criterio(50, _TEXTOS[9], nombre="Plazo"), "evidence": [_CITA_9]})
    with pytest.raises(fs.LecturaPeorError):
        _releida(modelos, repos, nueva, award_criteria=antes)
    assert repos.upsert.call_args.kwargs["status"] == "failed", "y un fallo no pisa la guardada"


@pytest.mark.parametrize(
    ("antes", "nueva", "quedan"),
    [([None, None], [60, 40, 40], [None, None]), ([60, 40, 40], [50, 40], [50, 40])],
    ids=["140 sobre ninguno", "90 sobre 140"],
)
def test_sin_lotes_una_relectura_no_deja_la_ficha_en_mas_de_100(
    modelos, repos, antes, nueva, quedan
) -> None:
    def _filas(pesos: list[int | None]) -> list[dict]:
        bases = [
            _criterio(60, _PRECIO),
            _criterio(40, _CALIDAD, nombre="Calidad"),
            {**_criterio(40, _TEXTOS[9], nombre="Juicio de valor"), "evidence": [_CITA_9]},
        ]
        return [{**b, "weight_pct": p} for b, p in zip(bases, pesos, strict=False)]

    facts = _releida(modelos, repos, _respuesta(*_filas(nueva)), award_criteria=_filas(antes))
    assert [c["weight_pct"] for c in facts["award_criteria"]] == quedan


def test_al_corregir_una_de_mas_de_100_no_se_pierde_el_umbral_del_bloque(modelos, repos) -> None:
    partes = [_criterio(60, _PRECIO), _criterio(40, _CALIDAD, nombre="Plan de trabajo")]
    bloque = {
        **_criterio(40, _TEXTOS[9], nombre="Juicio de valor"),
        "evidence": [_CITA_9],
        "minimum_threshold_points": 25,
    }
    equipo = {**bloque, "name": "Equipo", "weight_pct": None, "minimum_threshold_points": 10}
    nueva = _respuesta(_criterio(50, _PRECIO), partes[1])
    facts = _releida(modelos, repos, nueva, award_criteria=[*partes, bloque, equipo])
    leidos = [(c["weight_pct"], c["minimum_threshold_points"]) for c in facts["award_criteria"]]
    assert leidos == [(50, None), (40, None), (None, 10), (None, 25)]


@pytest.mark.parametrize("lotes", [1, 2])
def test_una_guardada_que_pasa_de_100_se_guarda_sin_el_total_aunque_la_nueva_no_sirva(
    modelos, repos, lotes
) -> None:
    def _de(peso: float, cita: str, nombre: str, tipo: str) -> dict:
        return {**_criterio(peso, cita, nombre=nombre), "criterion_type": tipo}

    antes = [
        _de(60, _PRECIO, "Precio", "price"),
        _de(40, _CALIDAD, "Juicio de valor", "judgement"),
        _de(25, _CALIDAD, "Plan de trabajo", "judgement"),
        _de(15, _CALIDAD, "Equipo", "judgement"),
    ]
    nueva = _respuesta({**_criterio(50, _TEXTOS[9], nombre="Plazo"), "evidence": [_CITA_9]})
    facts = _releida(modelos, repos, nueva, award_criteria=antes, lots=_lotes(lotes))
    assert [c["weight_pct"] for c in facts["award_criteria"]] == [60, 25, 15]

    otra_de_mas = _respuesta(
        _de(70, _PRECIO, "Precio", "price"),
        _de(35, _CALIDAD, "Plan de trabajo", "judgement"),
        _de(20, _CALIDAD, "Equipo", "judgement"),
    )
    facts = _releida(modelos, repos, otra_de_mas, award_criteria=antes, lots=_lotes(lotes))
    assert [c["weight_pct"] for c in facts["award_criteria"]] == [60, 25, 15]


def test_una_version_nueva_corrige_un_peso_aunque_deje_algo_en_duda(modelos, repos) -> None:
    calidad = _criterio(40, _CALIDAD, nombre="Calidad")
    nueva = _respuesta(
        _criterio(30, _PRECIO), calidad, _criterio(10, _INVENTADA, nombre="Plazo de entrega")
    )
    antes = [_criterio(45, _PRECIO), calidad]
    facts = _releida(modelos, repos, nueva, version="tender-facts-v7", award_criteria=antes)
    assert [c["weight_pct"] for c in facts["award_criteria"]] == [30, 40]


def test_de_otra_version_una_lectura_incompleta_no_borra_los_criterios(modelos, repos) -> None:
    antes = [
        _criterio(60, _PRECIO),
        _criterio(40, _CALIDAD, nombre="Calidad"),
        {**_criterio(40, _TEXTOS[9], nombre="Juicio de valor"), "evidence": [_CITA_9]},
    ]
    dudosa = _respuesta(_criterio(30, _INVENTADA, nombre="Otro"))
    dudosa = json.dumps(json.loads(dudosa) | {"extensions": [_prorroga(_TEXTOS[9])]})
    facts = _releida(modelos, repos, dudosa, version="tender-facts-v7", award_criteria=antes)
    assert [c["weight_pct"] for c in facts["award_criteria"]] == [60, 40, 40]


@pytest.mark.parametrize(
    ("antes", "nueva"),
    [
        ([60], [None, None]),
        ([60, 25], [None, 25]),
        ([60], [30]),
        ([60, 40, 40], [None, None]),
        ([100, 100], [None, None]),
        ([92, 100], [10]),
    ],
    ids=[
        "todo sin peso",
        "uno sin peso",
        "menos peso",
        "pasaba de 100",
        "sumaba 200",
        "10 por 192",
    ],
)
def test_una_relectura_no_cambia_los_criterios_por_otros_con_menos_puntos(
    modelos, repos, antes, nueva
) -> None:
    """El resto de lo que trae la lectura nueva sí entra."""

    def _filas(pesos: list[int | None]) -> list[dict]:
        bases = [
            _criterio(60, _PRECIO),
            _criterio(40, _CALIDAD, nombre="Calidad"),
            {**_criterio(40, _TEXTOS[9], nombre="Juicio de valor"), "evidence": [_CITA_9]},
        ]
        return [{**b, "weight_pct": p} for b, p in zip(bases, pesos, strict=False)]

    leida = json.loads(_respuesta(*_filas(nueva))) | {"extensions": [_prorroga(_TEXTOS[9])]}
    facts = _releida(modelos, repos, json.dumps(leida), award_criteria=_filas(antes))
    assert [c["weight_pct"] for c in facts["award_criteria"]] == antes
    assert [e["description"] for e in facts["extensions"]] == ["Prórroga de un año"]


_CITA_9 = {"documento_id": 1, "page_number": 9, "quote": _TEXTOS[9]}


def test_una_version_nueva_puede_quitar_lo_que_la_anterior_leyo_mal(modelos, repos) -> None:
    antes = {
        "award_criteria": [_criterio(40, _CALIDAD, nombre="Calidad")],
        "extensions": [_prorroga(_TEXTOS[9])],
    }

    def _tras(*criterios: dict, segundo: Any = None, corta: bool = False) -> dict[str, Any]:
        nueva = _cortada() if corta else _respuesta(*criterios)
        return _releida(modelos, repos, nueva, version="tender-facts-v7", segundo=segundo, **antes)

    precio = _criterio(60, _PRECIO)
    facts = _tras(precio)
    assert (_pesos(facts), facts["extensions"]) == ([("Precio", 60)], []), "se fía de la nueva"

    facts = _tras(precio, _criterio(40, _INVENTADA, nombre="Calidad"))
    assert _pesos(facts) == [("Calidad", 40), ("Precio", 60)], "quedó un criterio sin confirmar"
    assert facts["extensions"] == [], "en las prórrogas no había dudas"

    facts = _tras(corta=True, segundo=_respuesta(precio))
    assert _pesos(facts) == [("Calidad", 40), ("Precio", 60)]
    assert len(facts["extensions"]) == 1, "de una cortada no se sabe qué faltaba"


def test_antes_del_primer_examen_entra_lo_que_tiene_la_cita_comprobada(
    modelos, repos, monkeypatch
) -> None:
    """Con ``llm_modelos`` vacía no hay segundo lector: no puede salir peor que sin él."""
    monkeypatch.setattr("llm.disponibilidad.modelo_servido", lambda modelo: modelo)
    llamadas = modelos({_A: _cortada()}, medidas={})
    fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs
    assert [c["weight_pct"] for c in guardado["facts"]["award_criteria"]] == [60]
    assert guardado["status"] == "needs_review", "se releerá cuando lo haya"
    assert {ll["model"] for ll in llamadas} == {_A}

    modelos({_A: _respuesta(_criterio(60, _PRECIO))}, medidas={})
    fs.extract_fact_sheet("EXP", model=_A)
    assert repos.upsert.call_args.kwargs["status"] == "extracted"


# ── el contraste con el anuncio ─────────────────────────────────────────────


def _oficial(**bloques: list[dict[str, Any]]) -> CondicionesOficiales:
    ambito = {
        k: [{"orden": i, **f} for i, f in enumerate(filas, 1)] for k, filas in bloques.items()
    }
    return CondicionesOficiales.model_validate({"licitacion_id": "EXP", "ambitos": [ambito]})


def _hechos(**familias: list[dict[str, Any]]) -> TenderFactSheet:
    return TenderFactSheet.model_validate(
        {
            familia: [{"confidence": 0.9, "description": "—", **h} for h in hechos]
            for familia, hechos in familias.items()
        }
    )


def _leidos(*criterios: tuple[str, str, float | None]) -> TenderFactSheet:
    return _hechos(
        award_criteria=[{"name": n, "criterion_type": t, "weight_pct": p} for n, t, p in criterios]
    )


_PESOS: list[dict[str, Any]] = [
    {"descripcion": "Oferta económica", "peso_pct": 60, "es_precio": True},
    {"descripcion": "Memoria técnica", "peso_pct": 40, "es_precio": False},
]
_MAL = _leidos(("Precio", "price", 45), ("Memoria", "judgement", 40))


def test_el_precio_que_contradice_al_anuncio_se_quita() -> None:
    limpia, quitados = contrastar(_MAL, _oficial(criterios=_PESOS))
    assert [c.name for c in limpia.award_criteria] == ["Memoria"]
    assert [familia for familia, _ in quitados] == ["award_criteria"]
    assert len(_MAL.award_criteria) == 2, "la original no se toca"


@pytest.mark.parametrize(
    ("facts", "precio", "quedan"),
    [
        (
            _leidos(("Equipo", "judgement", 70), ("Gestión del presupuesto", "judgement", 30)),
            100,
            [],
        ),
        (_leidos(("Equipo", "judgement", 70), ("Plan", "judgement", 30)), 60, []),
        (_leidos(("Equipo", "judgement", 70), ("Corte", "other", None)), 100, [70, None]),
        (_leidos(("Memoria", "judgement", 40), ("Automáticos", "automatic", 60)), 45, [40, 60]),
        (_leidos(("Memoria", "judgement", 40), ("Notas", "quality", 60)), 60, [40, 60]),
        (_leidos(("Memoria", "judgement", 40), ("Preu", "judgement", 60)), 60, [40, 60]),
        (_leidos(("Memoria", "judgement", 50), ("Plan", "judgement", 50)), 52, [50, 50]),
    ],
    ids=[
        "solo cuenta el precio",
        "no cabe",
        "no suman 100",
        "dentro va el precio",
        "de otro tipo",
        "el precio con otro nombre",
        "el anuncio publica ese peso",
    ],
)
def test_el_juicio_que_no_cabe_con_el_precio_del_anuncio_se_quita(facts, precio, quedan) -> None:
    """DTC-514/2026: la nota técnica es un mínimo para pasar y el precio vale 100."""
    criterios = [{"descripcion": "Precio", "peso_pct": precio, "es_precio": True}]
    if precio == 52:
        criterios.append({"descripcion": "Memoria", "peso_pct": 50, "es_precio": False})
    limpia, _ = contrastar(facts, _oficial(criterios=criterios))
    assert [c.weight_pct for c in limpia.award_criteria] == quedan


def test_al_quitar_el_juicio_sigue_su_minimo_para_pasar() -> None:
    facts = _leidos(("Evaluación técnica", "judgement", 100))
    facts.award_criteria[0].minimum_threshold_points = 70
    oficial = _oficial(criterios=[{"descripcion": "Precio", "peso_pct": 100, "es_precio": True}])
    limpia, quitados = contrastar(facts, oficial)
    assert contrastable(facts), "sin esto ni se lee el anuncio"
    leidos = [(c.weight_pct, c.minimum_threshold_points) for c in limpia.award_criteria]
    assert leidos == [(None, 70)]
    assert len(quitados) == 1


def test_un_criterio_sin_peso_no_apaga_el_contraste_si_los_demas_suman_100() -> None:
    facts = _leidos(("Precio", "price", 45), ("Memoria", "judgement", 55), ("Corte", "other", None))
    _, quitados = contrastar(facts, _oficial(criterios=_PESOS))
    assert [familia for familia, _ in quitados] == ["award_criteria"]


@pytest.mark.parametrize(
    "facts",
    [
        _leidos(("Precio", "price", 60), ("Memoria", "judgement", 40)),
        _leidos(("Criterios evaluables mediante fórmulas", "price", 75)),
        _leidos(("Criterios automáticos", "automatic", 75), ("Memoria", "judgement", 25)),
        _leidos(("Oferta económica", "price", 65), ("Precio hora", "price", 20)),
        _leidos(("Precio cuota", "price", 40), ("Precio hora", "automatic", 20)),
        _leidos(("Precio", "price", 48), ("Memoria", "judgement", 32)),
        _leidos(("Precio", "price", 0.6)),
        _leidos(("Precio", "price", None)),
        # 48 de 80 son los 60 del anuncio, pero falta un peso para saber que son 80.
        _leidos(("Precio", "price", 48), ("Memoria", "judgement", None)),
    ],
    ids=[
        "igual",
        "formulas",
        "automaticos",
        "dos",
        "partes",
        "puntos",
        "tanto por uno",
        "sin peso",
        "otro sin peso",
    ],
)
def test_un_peso_que_puede_ser_el_mismo_se_queda(facts) -> None:
    assert contrastar(facts, _oficial(criterios=_PESOS)) == (facts, [])


@pytest.mark.parametrize(
    "oficial",
    [
        None,
        _oficial(criterios=[{**_PESOS[0], "descripcion": "Aplicación de fórmulas"}, _PESOS[1]]),
        _oficial(criterios=[{**_PESOS[0], "descripcion": None}, _PESOS[1]]),
        _oficial(criterios=[*_PESOS, {"descripcion": "Precio de repuestos", "peso_pct": 5}]),
        _oficial(criterios=[*_PESOS, {"descripcion": "Cuota", "padre_orden": 1}]),
        _oficial(criterios=[{**_PESOS[0], "peso_pct": None}, _PESOS[1]]),
    ],
    ids=["sin anuncio", "formulas", "sin texto", "dos precios", "subcriterios", "sin peso"],
)
def test_si_el_anuncio_no_dice_claro_cual_es_el_precio_no_se_quita_nada(oficial) -> None:
    assert contrastar(_MAL, oficial) == (_MAL, [])


def test_con_lotes_no_se_contrasta() -> None:
    oficial = _oficial(criterios=_PESOS)
    assert contrastar(_MAL, oficial, con_lotes=True) == (_MAL, []), "aunque sean comunes"
    lotes = _hechos(lots=[{"lot_number": "1"}, {"lot_number": "2"}]).lots
    dos = _MAL.model_copy(update={"lots": lotes})
    assert contrastar(dos, oficial) == (dos, [])
    oficial.ambitos[0].lote_numero = "1"
    assert contrastar(_MAL, oficial) == (_MAL, [])


@pytest.mark.parametrize(
    ("leida", "publicada", "quitados"),
    [
        ("Garantía definitiva del 10 % del precio final ofertado, IVA excluido", 5, 1),
        ("Garantía definitiva del 5 % del precio", 5, 0),
        ("Garantía definitiva del 5 % del precio", 0.05, 0),
        ("Garantía definitiva del 5 % del precio", 0, 0),
        ("Retención del 10 % de cada factura como garantía definitiva", 5, 0),
        ("Garantía provisional del 3 %", 5, 0),
    ],
    ids=["otra", "igual", "tanto por uno", "cero", "habla de otra cosa", "otro tipo"],
)
def test_una_garantia_solo_se_quita_si_dice_otro_porcentaje(leida, publicada, quitados) -> None:
    facts = _hechos(guarantees=[{"description": leida}])
    oficial = _oficial(garantias=[{"tipo_codigo": "2", "porcentaje": publicada}])
    assert len(contrastar(facts, oficial)[1]) == quitados


def test_lo_contradicho_se_guarda_y_no_se_ensena(modelos, repos, anuncio) -> None:
    """Si el órgano rectifica, el hecho vuelve: por eso no se borra."""
    anuncio(_oficial(criterios=_PESOS))
    modelos({_A: _respuesta(_criterio(45, _PRECIO), _criterio(40, _CALIDAD, nombre="Calidad"))})
    fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs
    assert [c["name"] for c in guardado["facts"]["award_criteria"]] == ["Precio", "Calidad"]

    fila = {**repos.get.return_value, "facts": guardado["facts"], "field_count": 2}
    ficha = ficha_vigente.ficha_vigente(fila)
    assert ficha is not None and ficha.facts is not None
    assert [c.name for c in ficha.facts.award_criteria] == ["Calidad"]
    assert (ficha.field_count, ficha.evidence_count) == (1, 1)

    for condiciones, con_lotes in ((None, False), (_oficial(criterios=_PESOS), True)):
        anuncio(condiciones, con_lotes=con_lotes)
        entera = ficha_vigente.ficha_vigente(fila)
        assert entera is not None and entera.field_count == 2


def test_nadie_lee_una_ficha_sin_contrastarla() -> None:
    raiz = Path(__file__).resolve().parent.parent
    por_su_cuenta = {
        f.relative_to(raiz).as_posix()
        for paquete in ("services", "api", "scheduler", "mcp_server")
        for f in (raiz / paquete).rglob("*.py")
        if "TenderFactSheetRecord.model_validate(" in f.read_text(encoding="utf-8")
    }
    assert por_su_cuenta == {"services/rag/ficha_vigente.py"}


# ── el dato y su cita ───────────────────────────────────────────────────────

_VOLUMEN = "Volumen anual de negocios de al menos 1.500.000 euros"
#: Lo que cada familia exige además del dato que se comprueba.
_NOMBRADOS: dict[str, dict[str, Any]] = {
    "award_criteria": {"name": "Precio"},
    "critical_deadlines": {"name": "Fin del plazo"},
    "rate_cards": {"role": "Consultor"},
    "service_levels": {"name": "Disponibilidad"},
    "budget_breakdown": {"concept": "Gastos generales"},
}


def _con_su_cita(familia: str, cita: str, **campos: Any) -> TenderFactSheet:
    evidencia = [{"documento_id": 1, "page_number": 3, "quote": cita}]
    hecho = {**_NOMBRADOS.get(familia, {}), "evidence": evidencia, **campos}
    return _hechos(**{familia: [hecho]})


def _al_abrirla(facts: TenderFactSheet) -> TenderFactSheetRecord:
    """La ficha guardada con esos hechos, como la lee quien la abre."""
    fila = {
        "licitacion_id": "EXP",
        "status": "extracted",
        "extraction_version": "v",
        "updated_at": "2026-12-30",
        "facts": facts.model_dump(mode="json"),
        "field_count": 1,
        "evidence_count": 1,
    }
    ficha = ficha_vigente.ficha_vigente(fila)
    assert ficha is not None
    return ficha


@pytest.mark.parametrize(
    ("familia", "cita", "campo", "leido"),
    [
        ("economic_solvency", _VOLUMEN, "amount_eur", 150_000),
        ("economic_solvency", _VOLUMEN, "amount_eur", 0),
        ("economic_solvency", "volum de tres-cents mil euros", "amount_eur", 200_000),
        ("economic_solvency", "de vint persones i 300.000 euros", "amount_eur", 200_000),
        ("team_requirements", "amb tres anys d'experiència", "minimum_years", 5),
        ("award_criteria", _PRECIO, "weight_pct", 45),
        ("team_requirements", "con diez años de experiencia", "minimum_years", 3),
        ("critical_deadlines", "hasta el 15 de marzo de 2027", "date_value", "2027-03-13"),
        ("price_formula", "hasta 40 puntos", "max_points", 60),
        ("price_formula", "superiores en 10 unidades porcentuales", "umbral_temeridad", 0.25),
        ("rate_cards", "Consultor: 65 €/h", "max_rate_eur_hour", 56),
        ("service_levels", "disponibilidad del 99,9 %", "target", "95 % mensual"),
        ("budget_breakdown", "gastos generales, 13 %", "pct", 31),
        ("subrogation", "se subrogarán doce trabajadores", "num_personas", 2),
        ("economic_solvency", "al menos 1'5 millones de euros", "amount_eur", 5_000_000),
        ("economic_solvency", "al menos medio millón de euros", "amount_eur", 5_000_000),
        ("economic_solvency", "gutxienez 500.000 euroko bolumena", "amount_eur", 50_000),
        ("award_criteria", "hasta 12'5 puntos", "weight_pct", 5),
        ("award_criteria", "fins a 60 punts", "weight_pct", 45),
        ("award_criteria", "gehienez 60 puntuko balioa", "weight_pct", 45),
        ("award_criteria", "ehuneko 60", "weight_pct", 45),
        ("team_requirements", "3 anos e 6 meses de experiencia", "minimum_years", 6),
        ("team_requirements", "gutxienez 5 urteko esperientzia", "minimum_years", 3),
        ("team_requirements", "36 hilabeteko esperientzia", "minimum_years", 5),
        ("subrogation", "12 treballadors a subrogar", "num_personas", 2),
        ("subrogation", "12 langile subrogatuko dira", "num_personas", 2),
        ("team_requirements", "5 años y medio de experiencia", "minimum_years", 3),
        # De las dos lecturas de «y medio», ninguna redondea hacia el otro lado.
        ("team_requirements", "5 años y medio de experiencia", "minimum_years", 6),
        ("team_requirements", "año y medio de experiencia", "minimum_years", 2),
        ("team_requirements", "5 años y media jornada", "minimum_years", 4.5),
        ("award_criteria", "60 puntos y media ponderada", "weight_pct", 45),
        ("award_criteria", "sesenta por ciento un punto más", "weight_pct", 45),
    ],
)
def test_un_dato_que_su_cita_contradice_no_se_ensena(anuncio, familia, cita, campo, leido) -> None:
    ficha = _al_abrirla(_con_su_cita(familia, cita, **{campo: leido}))
    (hecho,) = getattr(ficha.facts, familia)
    assert not getattr(hecho, campo)
    assert hecho.evidence[0].quote == cita, "el hecho sigue, con su cita"


@pytest.mark.parametrize(
    ("familia", "cita", "campos"),
    [
        ("economic_solvency", "al menos 1.500.000,00 €", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1 500 000 €", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1.500.000.-€", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1'500.000 euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1,5 millones de euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "un millón quinientos mil euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1.500 miles de euros", {"amount_eur": 1_500_000}),
        ("guarantees", "no se exige garantía provisional", {"amount_eur": 0}),
        ("guarantees", "5 % del precio final ofertado", {"amount_eur": None}),
        ("award_criteria", "hasta sesenta (60) puntos", {"weight_pct": 60}),
        ("award_criteria", "ponderación de 0,60", {"weight_pct": 60}),
        ("award_criteria", "El precio es el único criterio", {"weight_pct": 100}),
        ("award_criteria", "mínimo del 50 %", {"minimum_threshold_pct": 50}),
        ("team_requirements", "treinta y seis meses de experiencia", {"minimum_years": 3}),
        ("team_requirements", "experiencia mínima de 36 meses", {"minimum_years": 3}),
        (
            "team_requirements",
            "dos consultores con tres años",
            {"minimum_years": 3, "quantity": 2},
        ),
        ("team_requirements", "jefe de proyecto con experiencia", {"quantity": 1}),
        ("critical_deadlines", "hasta el 15 de marzo de 2027", {"date_value": "2027-03-15"}),
        ("critical_deadlines", "hasta el 15/03/2027 a las 14:00", {"date_value": "2027-03-15"}),
        ("price_formula", "en 10 unidades porcentuales", {"umbral_temeridad": 0.10}),
        ("price_formula", "del 5 %, 40 puntos", {"params": {"0.05": 40}, "max_points": 40}),
        ("service_levels", "un máximo de cuatro horas", {"target": "4 horas"}),
        ("subrogation", "se subrogarán doce trabajadores", {"num_personas": 12}),
        ("certifications", "certificado UNE-ISO/IEC 27001", {"name": "ISO 27001:2022"}),
        ("certifications", "Esquema Nacional de Seguridad", {"name": "ENS"}),
        ("technologies", "migración a SAP S/4HANA", {"name": "SAP S/4HANA"}),
        ("technologies", "migración a S/4 HANA de SAP", {"name": "SAP S/4HANA"}),
        ("technologies", "soporte de Service Now", {"name": "ServiceNow"}),
        ("technical_solvency", "por 1,5 millones de euros", {"description": "Por 1.500.000 €"}),
        ("economic_solvency", "de tres-cents mil euros", {"amount_eur": 300_000}),
        ("economic_solvency", "un milió cinc-cents mil euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "2,5 milions d'euros", {"amount_eur": 2_500_000}),
        ("team_requirements", "dos consultors amb tres anys", {"minimum_years": 3}),
        # Un número del que solo se entiende el final no contradice a nadie.
        ("economic_solvency", "de vint-i-cinc mil euros", {"amount_eur": 25_000}),
        ("economic_solvency", "de trescents mil euros", {"amount_eur": 300_000}),
        ("economic_solvency", "dous millóns cincocentos mil euros", {"amount_eur": 2_500_000}),
        ("economic_solvency", "hirurehun mila euro", {"amount_eur": 300_000}),
        # Lo que la cita no dice, o de lo que solo da la cuenta, no lo contradice.
        ("economic_solvency", "según el siguiente cuadro", {"amount_eur": 1_500_000}),
        ("economic_solvency", "tres veces 500.000 euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1.500. 000 €", {"amount_eur": 1_500_000}),
        ("economic_solvency", "en el apartado 5. 300 euros", {"amount_eur": 300}),
        ("guarantees", "el 5 % sobre 200.000 euros", {"amount_eur": 10_000}),
        ("lots", "60.000 € de licencias y 40.000 € de soporte", {"amount_eur": 100_000}),
        ("award_criteria", "hasta 48 puntos sobre un total de 80", {"weight_pct": 60}),
        ("award_criteria", "mínimo del 50 % de la puntuación", {"minimum_threshold_points": 25}),
        ("team_requirements", "trabajos en los últimos tres años", {"minimum_years": 5}),
        ("critical_deadlines", "quince días desde el 1/3/2027", {"date_value": "2027-03-16"}),
        ("price_formula", "baja temeraria desde el 25 %", {"max_points": 60}),
        # El decimal con apóstrofo, y las mitades.
        ("award_criteria", "Memoria técnica: hasta 12'5 puntos", {"weight_pct": 12.5}),
        ("award_criteria", "Memoria técnica: hasta 12\u20195 puntos", {"weight_pct": 12.5}),
        ("award_criteria", "Memoria técnica: hasta 12\u00b45 puntos", {"weight_pct": 12.5}),
        ("award_criteria", "hasta 12 puntos y medio", {"weight_pct": 12.5}),
        ("award_criteria", "hasta doce y medio puntos", {"weight_pct": 12.5}),
        ("economic_solvency", "al menos 1'5 millones de euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1\u00b4500.000 euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "al menos 1.234'50 euros", {"amount_eur": 1234.5}),
        ("economic_solvency", "al menos medio millón de euros", {"amount_eur": 500_000}),
        ("economic_solvency", "un milió i mig d'euros", {"amount_eur": 1_500_000}),
        ("economic_solvency", "2,5 millóns de euros", {"amount_eur": 2_500_000}),
        ("economic_solvency", "milioi eta erdi euro", {"amount_eur": 1_500_000}),
        ("rate_cards", "Consultor: 35'50 €/hora", {"max_rate_eur_hour": 35.5}),
        ("price_formula", "superiores en un 12'5 %", {"umbral_temeridad": 0.125}),
        ("service_levels", "disponibilidad 99'95 %", {"target": "99,95 %"}),
        ("team_requirements", "3'5 años de experiencia", {"minimum_years": 3.5}),
        ("team_requirements", "tres años y medio de experiencia", {"minimum_years": 3.5}),
        ("team_requirements", "3 años y 6 meses de experiencia", {"minimum_years": 3.5}),
        ("team_requirements", "tres (3) años y seis (6) meses", {"minimum_years": 3.5}),
        ("team_requirements", "año y medio de experiencia", {"minimum_years": 1.5}),
        ("team_requirements", "tres anys i mig d'experiència", {"minimum_years": 3.5}),
        ("team_requirements", "3 anos e 6 meses de experiencia", {"minimum_years": 3.5}),
        ("team_requirements", "3 urte eta erdiko esperientzia", {"minimum_years": 3.5}),
        ("team_requirements", "bi urte eta erdi", {"minimum_years": 2.5}),
        ("team_requirements", "azken 5 urteetan egindako lanak", {"minimum_years": 3}),
        ("award_criteria", "el 60 % de los 40 puntos", {"minimum_threshold_points": 24}),
        ("award_criteria", "60 puntuación máxima", {"weight_pct": 45}),
        # Donde la mitad puede ser otra cosa valen las dos lecturas.
        ("award_criteria", "60 puntos y media ponderada", {"weight_pct": 60}),
        ("team_requirements", "5 años y media docena de proyectos", {"minimum_years": 5}),
        ("team_requirements", "5 años y media de tres certificados", {"minimum_years": 5}),
        ("team_requirements", "5 años y medio propio", {"minimum_years": 5.5}),
        ("team_requirements", "5 años y medio propio", {"minimum_years": 5}),
        ("team_requirements", "año y medio propio", {"minimum_years": 1}),
        ("team_requirements", "5 años y media jornada", {"minimum_years": 5.5}),
        ("team_requirements", "5 años (y medio) de experiencia", {"minimum_years": 5.5}),
        # Un porcentaje en letra, solo o seguido de otra cifra.
        ("award_criteria", "sesenta por ciento", {"weight_pct": 60}),
        ("award_criteria", "sesenta por ciento cuarenta por ciento", {"weight_pct": 40}),
        ("award_criteria", "el 60 por ciento un punto más", {"weight_pct": 60}),
    ],
)
def test_lo_que_la_cita_dice_con_otras_palabras_se_queda(anuncio, familia, cita, campos) -> None:
    facts = _con_su_cita(familia, cita, **campos)
    assert _al_abrirla(facts).facts == facts


def test_lo_que_la_descripcion_anade_a_la_cita_no_se_ensena(anuncio) -> None:
    """Quitado el dato, el hecho no puede seguir diciéndolo en la descripción."""

    def _descripcion(familia: str, cita: str, **campos: Any) -> str:
        (hecho,) = getattr(_al_abrirla(_con_su_cita(familia, cita, **campos)).facts, familia)
        return hecho.description

    leido = "Volumen de 150.000 euros"
    assert _descripcion("economic_solvency", _VOLUMEN, description=leido) == _VOLUMEN
    assert _descripcion("technical_solvency", _VOLUMEN, description=leido) == _VOLUMEN
    diez = "Jefe de proyecto con diez años"
    tres = {"role": "Jefe", "minimum_years": 3}
    assert _descripcion("team_requirements", diez, description="Con tres años", **tres) == diez
    assert _descripcion("team_requirements", diez, description="Titulado", **tres) == "Titulado"


def test_una_certificacion_con_otra_norma_que_la_de_su_cita(anuncio) -> None:
    cita = "certificado ISO 9001 en vigor"
    (certificado,) = _al_abrirla(
        _con_su_cita("certifications", cita, name="ISO 27001")
    ).facts.certifications
    assert certificado.name == cita, "se exige una, y es la que dice el pliego"


def test_lo_que_su_cita_contradice_se_guarda_tal_como_se_leyo(modelos, repos) -> None:
    modelos({_A: _respuesta(_criterio(45, _PRECIO))})
    fs.extract_fact_sheet("EXP", model=_A)
    guardado = repos.upsert.call_args.kwargs["facts"]
    assert [c["weight_pct"] for c in guardado["award_criteria"]] == [45]


# ── la pregunta ─────────────────────────────────────────────────────────────


def test_la_pregunta_vigente_no_se_edita() -> None:
    """Cambiarla aquí se saltaría el examen: la nueva va en ``PREGUNTA_CANDIDATA``."""
    huella = hashlib.sha256(fs._EXTRACTION_QUESTION.encode()).hexdigest()
    assert (
        (fs.EXTRACTION_VERSION, huella)
        == (
            "tender-facts-v10",
            # La huella del texto, no una clave.
            "a580b60ab846096b108ce731e3f3b2ad32745c6d1c6850cba2b67c9628046acb",  # pragma: allowlist secret
        )
    )


@pytest.mark.parametrize(
    ("examen", "version"),
    [(None, fs.EXTRACTION_VERSION), (False, fs.EXTRACTION_VERSION), (True, "tender-facts-v11")],
)
def test_la_pregunta_nueva_entra_solo_si_aprobo(monkeypatch, examen, version) -> None:
    monkeypatch.setattr(fs, "PREGUNTA_CANDIDATA", fs.Pregunta("tender-facts-v11", "Otra"))
    fila = None if examen is None else MagicMock(ok=examen)
    monkeypatch.setattr(fs.registros, "leer", lambda _tipo, _periodo: fila)
    assert fs.pregunta_vigente().version == version
