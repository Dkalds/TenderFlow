"""Ficha del pliego v6 y cobertura de documentos: las causas medidas el 2026-09-28.

Cada test fija una de las causas por las que, en producción, la ficha salía
vacía o el pliego no llegaba a leerse. Sin BD: son las funciones puras.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any
from unittest.mock import patch

import pytest

from services.rag import _fact_sheet_parsing as parsing
from services.rag import fact_sheet as fs
from shared.tender_facts import EvidenceRef

PAGINA_21 = (
    "CRITERIO: Equipo de implantación, puesta en marcha y migración, hasta 12 puntos. "
    "Se valorará la experiencia del equipo."
)
PAGINA_22 = (
    "(*) PUNTUACIÓN: \n \nPara determinar la puntuación económica de una oferta (PE) se "
    "procederá del siguiente modo: \n•  Se asignarán 70 puntos a la oferta más económica "
    "( OEmax) y que no haya sido rechazada. \n•  Se asignarán 0 puntos al presupuesto de "
    "licitación  (PL)."
)


def _indice(*paginas: tuple[int, int, str]) -> dict[tuple[int, int], dict[str, Any]]:
    return {
        (doc, num): {"documento_id": doc, "page_number": num, "texto": texto, "start_offset": 0}
        for doc, num, texto in paginas
    }


class TestVerificacionDeCitas:
    def test_los_blancos_del_extractor_de_pdf_no_invalidan_la_cita(self):
        """«( OEmax)» en la página y «(OEmax)» en la cita: la fórmula de precio
        de un pliego real se descartaba por ese espacio."""
        cita = EvidenceRef(
            documento_id=1,
            page_number=22,
            quote="Se asignarán 70 puntos a la oferta más económica (OEmax) y que no haya "
            "sido rechazada.",
        )
        assert fs._validated_evidence(cita, _indice((1, 22, PAGINA_22))) is not None

    def test_una_cita_abreviada_con_elipsis_vale_si_cada_trozo_es_literal(self):
        cita = EvidenceRef(
            documento_id=1,
            page_number=22,
            quote="Para determinar la puntuación económica de una oferta (PE)... "
            "Se asignarán 0 puntos al presupuesto de licitación (PL).",
        )
        assert fs._validated_evidence(cita, _indice((1, 22, PAGINA_22))) is not None

    def test_la_elipsis_no_deja_pasar_texto_inventado(self):
        cita = EvidenceRef(
            documento_id=1,
            page_number=22,
            quote="Para determinar la puntuación económica de una oferta (PE)... "
            "[fórmula implícita de proporcional inversa]",
        )
        assert fs._validated_evidence(cita, _indice((1, 22, PAGINA_22))) is None

    def test_los_trozos_tienen_que_ir_en_orden(self):
        cita = EvidenceRef(
            documento_id=1,
            page_number=22,
            quote="Se asignarán 0 puntos al presupuesto de licitación (PL)... "
            "Para determinar la puntuación económica de una oferta (PE)",
        )
        assert fs._validated_evidence(cita, _indice((1, 22, PAGINA_22))) is None

    def test_una_elipsis_entre_trozos_triviales_no_prueba_nada(self):
        cita = EvidenceRef(documento_id=1, page_number=22, quote="de la... se... oferta")
        assert fs._validated_evidence(cita, _indice((1, 22, PAGINA_22))) is None

    def test_se_corrige_la_pagina_contigua_del_mismo_documento(self):
        cita = EvidenceRef(
            documento_id=1,
            page_number=22,
            quote="CRITERIO: Equipo de implantación, puesta en marcha y migración, hasta 12 puntos.",
        )
        validada = fs._validated_evidence(cita, _indice((1, 21, PAGINA_21), (1, 22, PAGINA_22)))
        assert validada is not None
        assert validada.page_number == 21
        assert validada.start_offset == 0

    def test_no_se_busca_en_otro_documento(self):
        """La misma frase en el PCAP y en el PPT puede decir cosas distintas."""
        cita = EvidenceRef(
            documento_id=1,
            page_number=1,
            quote="CRITERIO: Equipo de implantación, puesta en marcha y migración, hasta 12 puntos.",
        )
        assert (
            fs._validated_evidence(cita, _indice((1, 1, "otra cosa"), (2, 21, PAGINA_21))) is None
        )

    #: Texto tal como sale del PCAP de la oportunidad 17 (p. 6), con las letras
    #: cambiadas por la fuente del PDF.
    PAGINA_CAMBIADA = (
        "Sobre nº1: “Documentación General”. ContendrÆ el DEUC. En caso de que el "
        "empresario recurra a la solvencia y medios de otras empresas, tambiØn deberÆ "
        "presentar un DEUC. Servicio Pœblico de Empleo, tres aæos, ECONOM˝A SOCIAL."
    )

    def test_la_cita_bien_escrita_casa_con_el_texto_de_letras_cambiadas(self):
        """El modelo escribe «Contendrá»; el PDF dice «ContendrÆ». Así se perdía el DEUC."""
        for quote in (
            "Sobre nº1: “Documentación General”. Contendrá el DEUC.",
            "también deberá presentar un DEUC",
            "Servicio Público de Empleo, tres años, ECONOMÍA SOCIAL",
        ):
            cita = EvidenceRef(documento_id=1, page_number=6, quote=quote)
            assert fs._validated_evidence(cita, _indice((1, 6, self.PAGINA_CAMBIADA))) is not None

    def test_la_cita_copiada_con_las_letras_cambiadas_sigue_casando(self):
        cita = EvidenceRef(documento_id=1, page_number=6, quote="ContendrÆ el DEUC. En caso de")
        assert fs._validated_evidence(cita, _indice((1, 6, self.PAGINA_CAMBIADA))) is not None

    def test_las_letras_cambiadas_no_dejan_pasar_otra_palabra(self):
        """Solo se igualan los pares medidos: «ContendrÆ» no casa con «Contendrí»."""
        cita = EvidenceRef(documento_id=1, page_number=6, quote="Contendrí el DEUC. En caso de que")
        assert fs._validated_evidence(cita, _indice((1, 6, self.PAGINA_CAMBIADA))) is None

    #: La fórmula del precio tal como sale del PPT de la oportunidad 18 (p. 37):
    #: la fracción OV·X/O pierde la raya y el denominador baja de línea.
    PAGINA_FRACCION = (
        "simple. \nPuntuación a asignar al resto empresas licitadoras = OV * X \n"
        "                                                O              \n Donde: \n"
        " OV:   Oferta licitadora presentada más ventajosa (de menor importe) \n"
    )

    def test_la_fraccion_citada_con_barra_casa_con_la_del_pdf(self):
        """El modelo cita «OV * X / O»; en el texto no hay barra. Así se perdía la fórmula."""
        cita = EvidenceRef(
            documento_id=1,
            page_number=37,
            quote="Puntuación a asignar al resto empresas licitadoras = OV * X / O",
        )
        assert fs._validated_evidence(cita, _indice((1, 37, self.PAGINA_FRACCION))) is not None

    def test_la_barra_no_deja_pasar_otro_denominador(self):
        cita = EvidenceRef(
            documento_id=1,
            page_number=37,
            quote="Puntuación a asignar al resto empresas licitadoras = OV * X / P",
        )
        assert fs._validated_evidence(cita, _indice((1, 37, self.PAGINA_FRACCION))) is None


#: Viñeta de la fuente Symbol tal como sale del PDF (área de uso privado).
_VINETA_SYMBOL = chr(0xF0A1)
#: Guion blando (U+00AD), invisible en el PDF y presente en el texto extraído.
_GUION_BLANDO = chr(0xAD)
#: Apóstrofo tipográfico (U+2019) de los PDF en catalán.
_APOSTROFO = chr(0x2019)


def _valida(quote: str, texto: str) -> bool:
    cita = EvidenceRef(documento_id=1, page_number=1, quote=quote)
    return fs._validated_evidence(cita, _indice((1, 1, texto))) is not None


class TestSignosQueElModeloReescribe:
    """Citas buenas que se descartaban por un signo sin contenido.

    Los textos tienen la forma de páginas reales de producción (2026-11-07):
    un PCAP catalán de la PSCP y un PCAP del Ministerio de Defensa en PLACSP.
    """

    #: PCAP catalán: apóstrofos tipográficos, corte de línea tras guion,
    #: punto volado y comillas curvas.
    PAGINA_CATALANA = (
        f"la composen. \nLes proposicions s{_APOSTROFO}han de signar pels representants "
        "legals de les empreses licitadores i, en cas de tractar-\n"
        f"se d{_APOSTROFO}empreses que concorrin amb el compromís de constituir-se en UTE si resulten adjudicatàries. \n"
        "El conveni col·lectiu de referència utilitzat pel càlcul del pressupost base"
    )
    #: PCAP de Defensa: lista con viñetas Symbol y comillas curvas.
    PAGINA_VINETAS = (
        "ormidad por el adjudicatario, en el mismo acto de formalización del contrato, está "
        f"constituida por: \n{_VINETA_SYMBOL} El presente Pliego de Cláusulas Administrativas "
        f"Particulares. \n{_VINETA_SYMBOL} El Pliego de Prescripciones Técnicas. \n"
        "deberá estar en posesión de la “Habilitación Personal de Seguridad” \n"
        "de grado igual o superior al de dicha información."
    )

    def test_el_apostrofo_recto_casa_con_el_tipografico(self):
        assert _valida(
            "Les proposicions s'han de signar pels representants legals",
            self.PAGINA_CATALANA,
        )

    def test_la_palabra_cortada_a_final_de_linea_casa_unida_o_con_guion(self):
        for quote in (
            "en cas de tractarse d'empreses que concorrin",
            "en cas de tractar-se d'empreses que concorrin",
        ):
            assert _valida(quote, self.PAGINA_CATALANA), quote

    def test_el_corte_con_guion_blando_casa_con_la_palabra_entera(self):
        texto = f"Se procederá a la adjudi{_GUION_BLANDO}\ncación del contrato en el plazo de diez días."
        assert _valida("Se procederá a la adjudicación del contrato en el plazo", texto)

    def test_el_punto_volado_se_ignora(self):
        assert _valida(
            "El conveni collectiu de referència utilitzat pel càlcul", self.PAGINA_CATALANA
        )

    def test_una_lista_citada_sin_sus_vinetas_casa(self):
        assert _valida(
            "constituida por: El presente Pliego de Cláusulas Administrativas Particulares. "
            "El Pliego de Prescripciones Técnicas.",
            self.PAGINA_VINETAS,
        )

    def test_las_comillas_rectas_casan_con_las_curvas(self):
        assert _valida(
            'deberá estar en posesión de la "Habilitación Personal de Seguridad"',
            self.PAGINA_VINETAS,
        )

    def test_el_superindice_casa_con_el_digito(self):
        assert _valida(
            "una superficie útil de 120 m2 en planta baja",
            "una superficie útil de 120 m² en planta baja",
        )

    def test_la_tilde_descompuesta_del_pdf_casa_con_la_compuesta(self):
        texto = "La garanti" + chr(0x301) + "a definitiva sera" + chr(0x301) + " del 5 por ciento."
        assert _valida("La garantía definitiva será del 5 por ciento.", texto)

    def test_ignorar_signos_no_deja_pasar_otra_palabra(self):
        assert not _valida(
            "Les proposicions s'han de presentar pels representants legals",
            self.PAGINA_CATALANA,
        )

    def test_ignorar_signos_no_deja_pasar_otra_cifra(self):
        """Comas, puntos y dígitos siguen contando: «10.000» no es «100,00»."""
        texto = "El presupuesto base de licitación asciende a 10.000,00 euros."
        assert not _valida("El presupuesto base de licitación asciende a 100,0000 euros.", texto)


def test_las_citas_descartadas_dejan_ejemplos_en_el_log():
    """La ficha no guarda lo descartado: el log es el único rastro para medir por qué."""
    facts, _ = fs._parse_facts(
        {
            "penalties": [
                {
                    "description": f"Penalidad {n}",
                    "confidence": 0.8,
                    "evidence": [{"documento_id": 1, "page_number": 1, "quote": f"inventada {n}"}],
                }
                for n in range(7)
            ]
        }
    )
    pagina = {"documento_id": 1, "page_number": 1, "texto": "otra cosa", "start_offset": 0}
    with patch.object(parsing, "log") as log:
        _, rechazados = fs._validate_fact_evidence(facts, [pagina])
    assert rechazados == 7
    ejemplos = log.info.call_args.kwargs["ejemplos"]
    assert len(ejemplos) == 5
    assert ejemplos[0] == "penalties doc:1 p.1: inventada 0"


class TestNormalizacionDeHechos:
    def _hecho(self, **extra: Any) -> dict[str, Any]:
        return {"description": "Garantía definitiva", "confidence": 0.8, **extra}

    def test_una_cita_larga_se_recorta_en_vez_de_tirar_el_hecho(self):
        payload = {
            "guarantees": [
                self._hecho(evidence=[{"documento_id": 1, "page_number": 1, "quote": "a" * 900}])
            ]
        }
        facts, invalidos = fs._parse_facts(payload)
        assert invalidos == 0
        assert len(facts.guarantees[0].evidence[0].quote) == parsing._MAX_QUOTE_CHARS

    def test_evidence_como_objeto_suelto_se_envuelve(self):
        payload = {
            "guarantees": [
                self._hecho(
                    evidence={"documento_id": 1, "page_number": 1, "quote": "cinco por ciento"}
                )
            ]
        }
        facts, invalidos = fs._parse_facts(payload)
        assert invalidos == 0
        assert facts.guarantees[0].evidence[0].quote == "cinco por ciento"

    def test_la_prosa_en_params_no_tira_la_formula(self):
        payload = {
            "price_formula": [
                self._hecho(
                    formula_type="con_umbral_temeridad",
                    params={"OEM": "oferta económica más baja", "umbral": "0,25", "tramos": 3},
                )
            ]
        }
        facts, invalidos = fs._parse_facts(payload)
        assert invalidos == 0
        assert facts.price_formula[0].params == {"umbral": 0.25, "tramos": 3.0}

    def test_sin_confidence_el_hecho_se_descarta_y_se_dice_por_que(self):
        """No se inventa una confianza que el modelo no dio; se registra el
        motivo, que hasta v6 era invisible (`invalid=14` a secas)."""
        payload = {"guarantees": [{"description": "Garantía", "evidence": []}]}
        with patch.object(parsing.log, "info") as info:
            facts, invalidos = fs._parse_facts(payload)
        assert invalidos == 1
        assert facts.guarantees == []
        motivos = info.call_args.kwargs["motivos"]
        assert motivos == {"guarantees.confidence:missing": 1}


class TestSeleccionDePaginas:
    def test_la_portada_de_un_anexo_no_se_reserva(self):
        """El DEUC se comía presupuesto antes que las páginas puntuadas."""
        # Con la regla anterior, portada del PCAP (14) + portada del anexo (38)
        # dejaban sin sitio a la página de la fórmula (40) en un presupuesto de 60.
        relleno = "texto sin términos " * 2
        paginas = [
            {"documento_id": 1, "page_number": 1, "tipo": "legal", "texto": "Cuadro resumen"},
            {"documento_id": 1, "page_number": 2, "tipo": "legal", "texto": "fórmula " * 5},
            {"documento_id": 2, "page_number": 1, "tipo": "additional", "texto": relleno},
        ]
        elegidas = fs._select_pages(paginas, presupuesto=60)
        claves = [(p["documento_id"], p["page_number"]) for p in elegidas]
        assert claves == [(1, 1), (1, 2)]

    def test_la_formula_de_precio_puntua(self):
        assert parsing._page_score({"texto": "La fórmula de la oferta económica"}) >= 2


class TestRespuestaVacia:
    def test_un_stream_vacio_se_dice_como_tal_y_no_como_json_invalido(self):
        pagina = {
            "documento_id": 1,
            "page_number": 1,
            "texto": "pliego",
            "tipo": "legal",
            "filename": "PCAP.pdf",
        }
        with (
            patch.object(fs, "DocumentosRepository") as docs,
            patch.object(fs, "TenderFactSheetsRepository") as fichas,
            patch.object(fs, "stream_llm_response", return_value=iter([])),
        ):
            docs.return_value.list_pages_by_licitacion.return_value = [pagina]
            with pytest.raises(ValueError, match="respuesta vacía"):
                fs.extract_fact_sheet("EXP-1", model="gpt-6-luna")
        persistida = fichas.return_value.upsert.call_args.kwargs
        assert persistida["status"] == "failed"
        assert "respuesta vacía" in persistida["error_detail"]


class TestEstadoDeLaFicha:
    @pytest.mark.parametrize(
        ("aceptados", "invalidos", "inverificables", "cortada", "estado"),
        [
            (30, 0, 0, False, "extracted"),
            (30, 1, 3, False, "extracted"),
            (8, 1, 1, False, "extracted"),  # justo el 20 %
            (8, 1, 2, False, "needs_review"),
            (0, 0, 1, False, "needs_review"),
            # Cortada no se sabe cuánto falta: aunque lo que llegó sea perfecto.
            (30, 0, 0, True, "needs_review"),
        ],
    )
    def test_a_revisar_cuando_se_descarta_mas_de_la_quinta_parte(
        self, aceptados, invalidos, inverificables, cortada, estado
    ):
        from services.rag.fact_sheet import ExtraccionHechos, _estado_de
        from shared.tender_facts import TenderFactSheet

        extraccion = ExtraccionHechos(
            facts=TenderFactSheet(),
            invalidos=invalidos,
            inverificables=inverificables,
            seleccionadas=[],
            cortada=cortada,
        )
        assert _estado_de(extraccion, aceptados) == estado


class TestReintentoDelProveedor:
    def test_la_saturacion_sin_codigo_http_se_reintenta(self):
        """NIM manda «Service temporarily overloaded» como evento SSE, sin
        ``status_code``: no se reintentaba y la ficha caía en ~250 ms."""
        from llm.providers.openai_provider import _is_retryable

        class APIError(Exception):
            pass

        assert _is_retryable(APIError("Service temporarily overloaded"))
        assert not _is_retryable(APIError("Invalid request: bad parameter"))


def _zip(entradas: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archivo:
        for nombre, datos in entradas.items():
            archivo.writestr(nombre, datos)
    return buffer.getvalue()


class TestFormatoPorContenido:
    def test_docx_con_content_type_mal_escrito_se_reconoce(self):
        """1.964 documentos de producción caían en `unsupported` por el guion
        que falta en el tipo que manda PLACSP."""
        from scraper.document_fetcher import CONTENT_TYPE_DOCX, _resolver_content_type

        malo = "application/vnd.openxmlformatsofficedocument.wordprocessingml.document"
        docx = _zip({"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w/>"})
        assert _resolver_content_type(docx, malo) == CONTENT_TYPE_DOCX

    def test_pdf_como_octet_stream_se_reconoce(self):
        from scraper.document_fetcher import CONTENT_TYPE_PDF, _resolver_content_type

        assert _resolver_content_type(b"%PDF-1.7\n...", "application/octet-stream") == (
            CONTENT_TYPE_PDF
        )

    def test_odt_y_zip_real(self):
        from scraper._document_extractors import (
            CONTENT_TYPE_ODT,
            CONTENT_TYPE_ZIP,
            _resolver_content_type,
        )

        odt = _zip({"mimetype": CONTENT_TYPE_ODT.encode(), "content.xml": b"<x/>"})
        assert _resolver_content_type(odt, "application/octet-stream") == CONTENT_TYPE_ODT
        expediente = _zip({"PCAP.pdf": b"%PDF-1.4", "PPT.pdf": b"%PDF-1.4"})
        assert _resolver_content_type(expediente, "application/x-zip-compressed") == (
            CONTENT_TYPE_ZIP
        )

    def test_una_presentacion_conserva_su_tipo_y_sigue_sin_soporte(self):
        from scraper._document_extractors import _resolver_content_type, supported_content_types

        pptx_tipo = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        pptx = _zip({"ppt/presentation.xml": b"<x/>"})
        assert _resolver_content_type(pptx, pptx_tipo) == pptx_tipo
        assert pptx_tipo not in supported_content_types()

    def test_sin_firma_manda_el_tipo_declarado(self):
        from scraper.document_fetcher import CONTENT_TYPE_TEXT, _resolver_content_type

        assert _resolver_content_type(b"texto plano", CONTENT_TYPE_TEXT) == CONTENT_TYPE_TEXT
        assert _resolver_content_type(b"???", None) is None
