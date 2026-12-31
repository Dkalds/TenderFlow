"""F2.6 — el guion de la oferta en PDF, sin volver a llamar al LLM.

El PDF sale **del guion ya generado** (la descarga nunca gasta presupuesto), que
la generación deja cacheado por firma de ficha y páginas.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pypdf import PdfReader

from llm.client import FALLBACK_MODELS
from llm.prompts import build_messages
from scraper._document_extractors import _extract_docx_paginas
from services.memoria_organizacion import CitaOrganizacion
from services.rag import guion_oferta as mod
from services.rag.guion_oferta import (
    GuionCriterio,
    GuionOferta,
    PuntoGuion,
    a_pdf,
    generar_guion,
    guion_generado,
    guion_pdf,
)
from services.rag.memoria_docx import componer_memoria
from shared.cache import get_cache, reset_cache
from shared.tender_facts import EvidenceRef, TenderFactSheet, WeightedCriterion

_PAGINA = {
    "documento_id": 7,
    "page_number": 3,
    "tipo": "technical",
    "filename": "ppt.pdf",
    "texto": "Memoria técnica: detallar el plan de trabajo del proyecto.",
}

_GUION = GuionOferta(
    licitacion_id="EXP-1",
    firma="abc123",
    criterios=[
        GuionCriterio(
            criterio="Memoria técnica <b>",
            peso_pct=40,
            puntos=[
                PuntoGuion(
                    texto="Describir la metodología & el plan.",
                    evidencia=[EvidenceRef(documento_id=7, page_number=3, quote="metodología")],
                ),
                PuntoGuion(texto="Proponer un piloto.", sin_base=True),
            ],
        )
    ],
)


def _con_propias(guion: GuionOferta) -> GuionOferta:
    cita = CitaOrganizacion(
        attachment_id=11,
        filename="Propuesta.pdf",
        page_number=3,
        # Con `<`: el extracto es texto del cliente y `Paragraph` interpreta marcado.
        cita="Migramos el ERP <en> nueve meses.",
        pursuit_id=42,
        licitacion_id="EXP-0",
    )
    criterios = [c.model_copy(update={"citas_organizacion": [cita]}) for c in guion.criterios]
    return guion.model_copy(update={"criterios": criterios})


def _texto(pdf: bytes | None) -> str:
    assert pdf is not None
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


class TestPdf:
    def test_es_un_pdf_con_el_esquema(self) -> None:
        pdf = a_pdf(_GUION, {7: "pliego-tecnico.pdf"})
        assert pdf.startswith(b"%PDF")
        texto = _texto(pdf)
        assert "Memoria técnica <b> (40 puntos)" in texto
        assert "Describir la metodología & el plan." in texto
        assert "pliego-tecnico.pdf p. 3" in texto
        # La cita es una referencia, no el texto citado: el pliego ya lo tiene.
        assert "metodología" not in texto.replace("Describir la metodología", "")
        assert "sin base en el pliego" in texto
        assert "De tus documentos" not in texto
        assert "No se pudieron consultar" not in texto

    def test_sin_nombre_cita_el_id(self) -> None:
        assert "doc 7 p. 3" in _texto(a_pdf(_GUION))

    def test_sin_guion_lo_dice(self) -> None:
        pdf = a_pdf(GuionOferta(licitacion_id="EXP-1", sin_guion="No hay criterios."))
        assert "No hay criterios." in _texto(pdf)

    def test_lleva_las_citas_propias_con_extracto_fichero_y_pagina(self) -> None:
        texto = _texto(a_pdf(_con_propias(_GUION)))
        assert "De tus documentos" in texto
        assert "Migramos el ERP <en> nueve meses." in texto
        assert "Propuesta.pdf p. 3" in texto

    def test_si_fallo_la_busqueda_de_citas_lo_dice(self) -> None:
        """Un fallo no es «no había nada»."""
        fallido = _GUION.model_copy(update={"citas_organizacion_fallidas": True})
        assert "No se pudieron consultar" in _texto(a_pdf(fallido))


def _criterio(nombre: str, peso: float | None) -> WeightedCriterion:
    return WeightedCriterion(
        name=nombre,
        weight_pct=peso,
        description=nombre,
        confidence=0.9,
        evidence=[EvidenceRef(documento_id=7, page_number=3, quote="plan de trabajo")],
    )


_FICHA = TenderFactSheet(
    award_criteria=[_criterio("Precio", 60), _criterio("Memoria", 40), _criterio("Mejoras", None)]
)


def _respuesta_llm(*_a: object, **_k: object) -> Iterator[str]:
    evidencia = [{"documento_id": 7, "page_number": 3, "quote": "plan de trabajo"}]
    puntos = [{"texto": "Describir el plan.", "evidencia": evidencia}]
    yield json.dumps({"criterios": [{"numero": 2, "puntos": puntos}]})


class TestCacheYDescarga:
    @pytest.fixture(autouse=True)
    def paginas(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
        """La ficha y las páginas de EXP-1, que no es republicación de nada, sin BD."""
        documentos = "db.repositories.documentos.DocumentosRepository"
        paginas = MagicMock(return_value=[_PAGINA])
        dobles: dict[str, Any] = {
            "services.dedupe.expediente_del_pliego": lambda licitacion_id: licitacion_id,
            "services.rag.fact_sheet.get_fact_sheet": lambda *_a, **_k: SimpleNamespace(
                facts=_FICHA
            ),
            f"{documentos}.list_pages_by_licitacion": paginas,
            f"{documentos}.list_by_licitacion": lambda *_a, **_k: [
                {"id": 7, "filename": "ppt.pdf", "tipo": "technical"}
            ],
        }
        for objetivo, doble in dobles.items():
            monkeypatch.setattr(objetivo, doble)
        get_cache(mod.GUION_CACHE_NAMESPACE).clear()
        yield paginas
        reset_cache(mod.GUION_CACHE_NAMESPACE)

    @pytest.fixture(autouse=True)
    def llm(self, paginas: MagicMock) -> Iterator[MagicMock]:
        with patch("llm.client.stream_llm_response", side_effect=_respuesta_llm) as llm:
            yield llm

    def test_sin_generar_no_hay_pdf_ni_llm(self, llm: MagicMock) -> None:
        assert guion_generado("EXP-1") is None
        assert guion_pdf("EXP-1") is None
        llm.assert_not_called()

    def test_descarta_colecciones_que_no_son_listas_en_la_respuesta_del_llm(
        self, llm: MagicMock
    ) -> None:
        respuesta = {
            "criterios": [
                {"numero": 1, "puntos": {"texto": "No es una lista"}},
                {
                    "numero": 2,
                    "puntos": [{"texto": "Describir el plan.", "evidencia": "sin citas"}],
                },
            ],
        }
        llm.side_effect = [iter([json.dumps(respuesta)])]
        guion = generar_guion("EXP-1")

        assert [criterio.criterio for criterio in guion.criterios] == ["Memoria"]
        assert guion.criterios[0].puntos[0].sin_base

    @pytest.mark.parametrize("peso", ["40", "85", "140", "-1", "NaN"])
    @pytest.mark.parametrize("numero", ["2", '"2"'])
    def test_el_nombre_y_el_peso_salen_de_la_ficha_en_los_tres_formatos(
        self, llm: MagicMock, numero: str, peso: str
    ) -> None:
        cuerpo = (
            '{"criterios": [{"numero": %s, "criterio": "Otro", "peso_pct": %s, '
            '"puntos": [{"texto": "Plan."}]}]}'
        )
        llm.side_effect = [iter([cuerpo % (numero, peso)])]

        guion = generar_guion("EXP-1")

        assert [(c.criterio, c.peso_pct) for c in guion.criterios] == [("Memoria", 40)]
        assert "Memoria (40 puntos)" in _texto(a_pdf(guion))
        assert "Vale 40 puntos." in "\n".join(_extract_docx_paginas(componer_memoria(guion)))

    def test_solo_salen_los_criterios_de_la_ficha_una_vez_y_en_su_orden(
        self, llm: MagicMock
    ) -> None:
        numeros = [3, 1, 3, 0, 4, -1, True, None, "Memoria"]
        criterios = [
            {"numero": numero, "criterio": "X", "puntos": [{"texto": f"Punto {i}."}]}
            for i, numero in enumerate(numeros)
        ]
        llm.side_effect = [iter([json.dumps({"criterios": criterios})])]

        guion = generar_guion("EXP-1")

        assert [(c.criterio, [p.texto for p in c.puntos]) for c in guion.criterios] == [
            ("Precio", ["Punto 1."]),
            ("Mejoras", ["Punto 0.", "Punto 2."]),
        ]

    def test_el_modelo_recibe_numerados_los_criterios_de_la_ficha(self, llm: MagicMock) -> None:
        generar_guion("EXP-1")
        llamada = llm.call_args.kwargs
        contexto = build_messages(llamada["question"], llamada["docs"], [], mode=llamada["mode"])[
            1
        ][-1]["content"]
        assert "1. Precio\n2. Memoria\n3. Mejoras" in contexto

    def test_un_guion_guardado_con_otra_pregunta_no_se_sirve(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        generar_guion("EXP-1")
        monkeypatch.setattr(mod, "_PREGUNTA", "otra pregunta")
        assert guion_generado("EXP-1") is None

    def test_generar_deja_el_guion_para_la_descarga(self, llm: MagicMock) -> None:
        generado = generar_guion("EXP-1")
        assert generar_guion("EXP-1") == generado
        assert guion_generado("EXP-1") == generado
        # Sin organización (una clave sin `pursuits:read`) no se buscan citas propias.
        with patch.object(mod, "con_citas_de_organizacion") as citas:
            texto = _texto(guion_pdf("EXP-1"))
        citas.assert_not_called()
        assert "ppt.pdf p. 3" in texto
        assert "De tus documentos" not in texto
        assert llm.call_count == 1

    def test_el_guion_que_escribio_el_relevo_se_encuentra_al_descargar(
        self, llm: MagicMock
    ) -> None:
        relevo = FALLBACK_MODELS[1]
        with patch("llm.disponibilidad.modelo_servido", return_value=relevo):
            generado = generar_guion("EXP-1")
            assert relevo in (*llm.call_args.args, *llm.call_args.kwargs.values())
            assert guion_generado("EXP-1") == generado

    def test_si_cambia_el_pliego_la_descarga_no_sirve_el_viejo(self, paginas: MagicMock) -> None:
        generar_guion("EXP-1")
        paginas.return_value = [{**_PAGINA, "texto": "pliego nuevo"}]
        assert guion_generado("EXP-1") is None

    def test_la_descarga_con_organizacion_lleva_solo_sus_citas(self) -> None:
        generar_guion("EXP-1")
        with patch.object(
            mod, "con_citas_de_organizacion", side_effect=lambda guion, _org: _con_propias(guion)
        ) as citas:
            pdf = guion_pdf("EXP-1", 7)

        assert [llamada.args[1] for llamada in citas.call_args_list] == [7]
        assert "Propuesta.pdf p. 3" in _texto(pdf)
        # La caché sigue sin citas: es la misma para todas las organizaciones.
        cacheado = guion_generado("EXP-1")
        assert cacheado is not None
        assert all(c.citas_organizacion == [] for c in cacheado.criterios)

    def test_un_guion_vacio_no_se_cachea(self, llm: MagicMock) -> None:
        llm.side_effect = lambda *_a, **_k: iter(["no es json"])
        generar_guion("EXP-1")
        assert guion_generado("EXP-1") is None


def test_la_ruta_declara_pdf_404_y_la_organizacion_activa_como_el_post() -> None:
    """Sin ella, las citas propias serían las de la organización personal."""
    from api.app import app

    rutas = app.openapi()["paths"]
    pdf = rutas["/api/v1/licitaciones/{id_externo}/guion.pdf"]["get"]
    post = rutas["/api/v1/licitaciones/{id_externo}/guion"]["post"]
    assert "application/pdf" in pdf["responses"]["200"]["content"]
    assert "404" in pdf["responses"]
    nombres = {p["name"] for p in pdf.get("parameters", []) if p["in"] == "query"}
    assert "organization_id" in nombres
    assert nombres == {p["name"] for p in post.get("parameters", []) if p["in"] == "query"}
