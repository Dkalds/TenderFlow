"""F2.6 — el guion de la oferta en PDF, sin volver a llamar al LLM.

El guion se exportaba solo a Markdown desde el navegador; el PDF no tenía ruta
en el backend. Dos cosas se fijan aquí: que el PDF sale **del guion ya
generado** —la descarga nunca gasta presupuesto— y que la generación deja ese
guion cacheado por firma de ficha y páginas, que es lo que el plan pedía y lo
que el frontend ya daba por hecho («regenerar sin que cambie el pliego no
cuesta»).
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pypdf import PdfReader

from llm.client import FALLBACK_MODELS
from services.memoria_organizacion import CitaOrganizacion
from services.rag import guion_oferta as mod
from services.rag.guion_oferta import (
    GuionCriterio,
    GuionOferta,
    PuntoGuion,
    a_markdown,
    a_pdf,
    generar_guion,
    guion_generado,
    guion_pdf,
)
from shared.tender_facts import EvidenceRef

_PAGINAS = [
    {
        "documento_id": 7,
        "page_number": 3,
        "tipo": "technical",
        "filename": "ppt.pdf",
        "texto": "Memoria técnica: detallar el plan de trabajo del proyecto.",
    }
]


def _guion() -> GuionOferta:
    return GuionOferta(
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


def _texto(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


@pytest.fixture(autouse=True)
def _cache_limpia() -> Iterator[None]:
    from shared.cache import get_cache, reset_cache

    get_cache(mod.GUION_CACHE_NAMESPACE).clear()
    yield
    reset_cache(mod.GUION_CACHE_NAMESPACE)


class TestPdf:
    def test_es_un_pdf_con_el_esquema(self) -> None:
        pdf = a_pdf(_guion(), {7: "pliego-tecnico.pdf"})
        assert pdf.startswith(b"%PDF")
        texto = _texto(pdf)
        assert "Memoria técnica <b> (40 puntos)" in texto
        assert "Describir la metodología & el plan." in texto
        assert "pliego-tecnico.pdf p. 3" in texto
        assert "sin base en el pliego" in texto

    def test_sin_nombre_cita_el_id(self) -> None:
        assert "doc 7 p. 3" in _texto(a_pdf(_guion()))

    def test_sin_guion_lo_dice(self) -> None:
        pdf = a_pdf(GuionOferta(licitacion_id="EXP-1", sin_guion="No hay criterios."))
        assert "No hay criterios." in _texto(pdf)

    def test_lleva_las_citas_propias_con_extracto_fichero_y_pagina(self) -> None:
        texto = _texto(a_pdf(_con_propias(_guion())))
        assert "De tus documentos" in texto
        assert "Migramos el ERP <en> nueve meses." in texto
        assert "Propuesta.pdf p. 3" in texto

    def test_sin_citas_propias_no_hay_bloque(self) -> None:
        assert "De tus documentos" not in _texto(a_pdf(_guion()))

    def test_si_fallo_la_busqueda_de_citas_lo_dice(self) -> None:
        """Un fallo no es «no había nada»: el PDF y el Markdown lo avisan."""
        fallido = _guion().model_copy(update={"citas_organizacion_fallidas": True})
        assert "No se pudieron consultar" in _texto(a_pdf(fallido))
        assert "No se pudieron consultar" in a_markdown(fallido)
        assert "No se pudieron consultar" not in a_markdown(_guion())

    def test_el_markdown_lleva_las_mismas_citas_propias(self) -> None:
        md = a_markdown(_con_propias(_guion()))
        assert "### De tus documentos" in md
        assert "- «Migramos el ERP <en> nueve meses.» _(Propuesta.pdf p. 3)_" in md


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


def _ficha() -> SimpleNamespace:
    facts = SimpleNamespace(award_criteria=["precio"], model_dump_json=lambda: '{"a":1}')
    return SimpleNamespace(facts=facts)


def _respuesta_llm(*_a: object, **_k: object) -> Iterator[str]:
    yield json.dumps(
        {
            "criterios": [
                {
                    "criterio": "Memoria",
                    "peso_pct": 40,
                    "puntos": [
                        {
                            "texto": "Describir el plan.",
                            "evidencia": [
                                {"documento_id": 7, "page_number": 3, "quote": "plan de trabajo"}
                            ],
                        }
                    ],
                }
            ]
        }
    )


class TestCacheYDescarga:
    @pytest.fixture(autouse=True)
    def _sin_republicaciones(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """EXP-1 no es republicación de nada: su pliego es el suyo, sin BD."""
        monkeypatch.setattr(
            "services.dedupe.expediente_del_pliego", lambda licitacion_id: licitacion_id
        )

    def _parches(self) -> ExitStack:
        pila = ExitStack()
        pila.enter_context(patch("services.rag.fact_sheet.get_fact_sheet", return_value=_ficha()))
        pila.enter_context(
            patch(
                "db.repositories.documentos.DocumentosRepository.list_pages_by_licitacion",
                return_value=_PAGINAS,
            )
        )
        pila.enter_context(
            patch(
                "db.repositories.documentos.DocumentosRepository.list_by_licitacion",
                return_value=[{"id": 7, "filename": "ppt.pdf", "tipo": "technical"}],
            )
        )
        return pila

    def test_sin_generar_no_hay_pdf_ni_llm(self) -> None:
        with (
            self._parches(),
            patch("llm.client.stream_llm_response", side_effect=AssertionError("LLM")),
        ):
            assert guion_generado("EXP-1") is None
            assert guion_pdf("EXP-1") is None

    def test_descarta_colecciones_que_no_son_listas_en_la_respuesta_del_llm(self) -> None:
        respuesta = json.dumps(
            {
                "criterios": [
                    {"criterio": "Inválido", "puntos": {"texto": "No es una lista"}},
                    {
                        "criterio": "Memoria",
                        "puntos": [{"texto": "Describir el plan.", "evidencia": "sin citas"}],
                    },
                ],
            }
        )
        with (
            self._parches(),
            patch("llm.client.stream_llm_response", return_value=iter([respuesta])),
        ):
            guion = generar_guion("EXP-1")

        assert [criterio.criterio for criterio in guion.criterios] == ["Memoria"]
        assert guion.criterios[0].puntos[0].sin_base

    def test_generar_deja_el_guion_para_la_descarga(self) -> None:
        with self._parches():
            with patch("llm.client.stream_llm_response", side_effect=_respuesta_llm) as llm:
                generado = generar_guion("EXP-1")
                # Segunda petición con el mismo pliego: de la caché, sin LLM.
                assert generar_guion("EXP-1") == generado
            assert llm.call_count == 1
            with patch("llm.client.stream_llm_response", side_effect=AssertionError("LLM")):
                assert guion_generado("EXP-1") == generado
                pdf = guion_pdf("EXP-1")
        assert pdf is not None
        assert "ppt.pdf p. 3" in _texto(pdf)

    def test_el_guion_que_escribio_el_relevo_se_encuentra_al_descargar(self) -> None:
        relevo = FALLBACK_MODELS[1]
        with (
            self._parches(),
            patch("llm.disponibilidad.modelo_servido", return_value=relevo),
            patch("llm.client.stream_llm_response", side_effect=_respuesta_llm) as llm,
        ):
            generado = generar_guion("EXP-1")
            assert relevo in (*llm.call_args.args, *llm.call_args.kwargs.values())
            assert guion_generado("EXP-1") == generado

    def test_si_cambia_el_pliego_la_descarga_no_sirve_el_viejo(self) -> None:
        with self._parches(), patch("llm.client.stream_llm_response", side_effect=_respuesta_llm):
            generar_guion("EXP-1")
        otras = [{**_PAGINAS[0], "texto": "pliego nuevo"}]
        with (
            patch("services.rag.fact_sheet.get_fact_sheet", return_value=_ficha()),
            patch(
                "db.repositories.documentos.DocumentosRepository.list_pages_by_licitacion",
                return_value=otras,
            ),
        ):
            assert guion_generado("EXP-1") is None

    def test_la_descarga_sin_organizacion_no_busca_citas_propias(self) -> None:
        """Una clave sin `pursuits:read` descarga el guion del pliego, sin extractos."""
        with self._parches(), patch("llm.client.stream_llm_response", side_effect=_respuesta_llm):
            generar_guion("EXP-1")
            with patch.object(mod, "con_citas_de_organizacion") as citas:
                pdf = guion_pdf("EXP-1")
        citas.assert_not_called()
        assert pdf is not None
        assert "De tus documentos" not in _texto(pdf)

    def test_la_descarga_con_organizacion_lleva_solo_sus_citas(self) -> None:
        pedidas: list[int] = []

        def _citas(guion: GuionOferta, organization_id: int) -> GuionOferta:
            pedidas.append(organization_id)
            return _con_propias(guion)

        with self._parches(), patch("llm.client.stream_llm_response", side_effect=_respuesta_llm):
            generar_guion("EXP-1")
            with patch.object(mod, "con_citas_de_organizacion", _citas):
                pdf = guion_pdf("EXP-1", 7)
            # La caché sigue sin citas: es la misma para todas las organizaciones.
            cacheado = guion_generado("EXP-1")
        assert pedidas == [7]
        assert pdf is not None
        assert "Propuesta.pdf p. 3" in _texto(pdf)
        assert cacheado is not None
        assert all(c.citas_organizacion == [] for c in cacheado.criterios)

    def test_un_guion_vacio_no_se_cachea(self) -> None:
        def _roto(*_a: object, **_k: object) -> Iterator[str]:
            yield "no es json"

        with self._parches(), patch("llm.client.stream_llm_response", side_effect=_roto):
            generar_guion("EXP-1")
            assert guion_generado("EXP-1") is None


class TestRuta:
    def test_declara_pdf_y_404(self) -> None:
        from api.app import app

        operacion = app.openapi()["paths"]["/api/v1/licitaciones/{id_externo}/guion.pdf"]["get"]
        assert "application/pdf" in operacion["responses"]["200"]["content"]
        assert "404" in operacion["responses"]

    def test_acepta_la_organizacion_activa_como_el_post(self) -> None:
        """Sin ella, las citas propias serían las de la organización personal."""
        from api.app import app

        rutas = app.openapi()["paths"]
        pdf = rutas["/api/v1/licitaciones/{id_externo}/guion.pdf"]["get"]
        post = rutas["/api/v1/licitaciones/{id_externo}/guion"]["post"]
        nombres = {p["name"] for p in pdf.get("parameters", []) if p["in"] == "query"}
        assert "organization_id" in nombres
        assert nombres == {p["name"] for p in post.get("parameters", []) if p["in"] == "query"}
