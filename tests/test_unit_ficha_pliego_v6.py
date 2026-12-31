"""Ficha del pliego v6 y cobertura de documentos.

Cada test fija una de las causas por las que, en producción, la ficha salía
vacía o el pliego no llegaba a leerse. Sin BD: son las funciones puras.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any
from unittest.mock import patch

import pytest

from scraper._document_extractors import (
    CONTENT_TYPE_DOCX,
    CONTENT_TYPE_ODT,
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_TEXT,
    CONTENT_TYPE_ZIP,
    _resolver_content_type,
    supported_content_types,
)
from services.rag import _fact_sheet_parsing as parsing
from services.rag import fact_sheet as fs
from shared.tender_facts import EvidenceRef

_CITA_EQUIPO = "CRITERIO: Equipo de implantación, puesta en marcha y migración, hasta 12 puntos."
PAGINA_21 = f"{_CITA_EQUIPO} Se valorará la experiencia del equipo."
PAGINA_22 = (
    "(*) PUNTUACIÓN: \n \nPara determinar la puntuación económica de una oferta (PE) se "
    "procederá del siguiente modo: \n•  Se asignarán 70 puntos a la oferta más económica "
    "( OEmax) y que no haya sido rechazada. \n•  Se asignarán 0 puntos al presupuesto de "
    "licitación  (PL)."
)
#: PCAP con las letras cambiadas por la fuente del PDF.
PAGINA_CAMBIADA = (
    "Sobre nº1: “Documentación General”. ContendrÆ el DEUC. En caso de que el "
    "empresario recurra a la solvencia y medios de otras empresas, tambiØn deberÆ "
    "presentar un DEUC. Servicio Pœblico de Empleo, tres aæos, ECONOM˝A SOCIAL."
)
#: La fracción OV·X/O pierde la raya y el denominador baja de línea.
PAGINA_FRACCION = (
    "simple. \nPuntuación a asignar al resto empresas licitadoras = OV * X \n"
    "                                                O              \n Donde: \n"
    " OV:   Oferta licitadora presentada más ventajosa (de menor importe) \n"
)
#: PCAP catalán: apóstrofos tipográficos (U+2019), corte de línea tras guion,
#: punto volado y comillas curvas.
PAGINA_CATALANA = (
    "la composen. \nLes proposicions s\u2019han de signar pels representants "
    "legals de les empreses licitadores i, en cas de tractar-\n"
    "se d\u2019empreses que concorrin amb el compromís de constituir-se en UTE si resulten "
    "adjudicatàries. \nEl conveni col·lectiu de referència utilitzat pel càlcul del pressupost base"
)
#: PCAP de Defensa: viñetas de la fuente Symbol (U+F0A1, uso privado) y comillas curvas.
PAGINA_VINETAS = (
    "ormidad por el adjudicatario, en el mismo acto de formalización del contrato, está "
    "constituida por: \n\uf0a1 El presente Pliego de Cláusulas Administrativas "
    "Particulares. \n\uf0a1 El Pliego de Prescripciones Técnicas. \n"
    "deberá estar en posesión de la “Habilitación Personal de Seguridad” \n"
    "de grado igual o superior al de dicha información."
)
_PE = "Para determinar la puntuación económica de una oferta (PE)"
_PL = "Se asignarán 0 puntos al presupuesto de licitación (PL)"
_RESTO = "Puntuación a asignar al resto empresas licitadoras = OV * X"


def _validar(quote: str, *paginas: tuple[int, int, str], pagina: int = 1) -> EvidenceRef | None:
    """Valida una cita del documento 1 contra ``(documento, página, texto)``."""
    indice = {
        (doc, num): {"documento_id": doc, "page_number": num, "texto": texto, "start_offset": 0}
        for doc, num, texto in paginas
    }
    return fs._validated_evidence(
        EvidenceRef(documento_id=1, page_number=pagina, quote=quote), indice
    )


class TestVerificacionDeCitas:
    @pytest.mark.parametrize(
        ("quote", "texto"),
        [
            pytest.param(
                "Se asignarán 70 puntos a la oferta más económica (OEmax) y que no haya "
                "sido rechazada.",
                PAGINA_22,
                id="blancos_del_extractor",
            ),
            pytest.param(f"{_PE}... {_PL}.", PAGINA_22, id="elipsis_entre_trozos_literales"),
            pytest.param(
                "Sobre nº1: “Documentación General”. Contendrá el DEUC.",
                PAGINA_CAMBIADA,
                id="letras_cambiadas_a",
            ),
            pytest.param(
                "también deberá presentar un DEUC", PAGINA_CAMBIADA, id="letras_cambiadas_e"
            ),
            pytest.param(
                "Servicio Público de Empleo, tres años, ECONOMÍA SOCIAL",
                PAGINA_CAMBIADA,
                id="letras_cambiadas_u_ene_i",
            ),
            pytest.param(
                "ContendrÆ el DEUC. En caso de", PAGINA_CAMBIADA, id="copiada_con_ellas_cambiadas"
            ),
            pytest.param(f"{_RESTO} / O", PAGINA_FRACCION, id="fraccion_con_barra"),
            pytest.param(
                "Les proposicions s'han de signar pels representants legals",
                PAGINA_CATALANA,
                id="apostrofo_recto",
            ),
            pytest.param(
                "en cas de tractarse d'empreses que concorrin",
                PAGINA_CATALANA,
                id="corte_de_linea_unido",
            ),
            pytest.param(
                "en cas de tractar-se d'empreses que concorrin",
                PAGINA_CATALANA,
                id="corte_de_linea_con_guion",
            ),
            pytest.param(
                "Se procederá a la adjudicación del contrato en el plazo",
                "Se procederá a la adjudi\u00ad\ncación del contrato en el plazo de diez días.",
                id="guion_blando",
            ),
            pytest.param(
                "El conveni collectiu de referència utilitzat pel càlcul",
                PAGINA_CATALANA,
                id="punto_volado",
            ),
            pytest.param(
                "constituida por: El presente Pliego de Cláusulas Administrativas Particulares. "
                "El Pliego de Prescripciones Técnicas.",
                PAGINA_VINETAS,
                id="lista_sin_vinetas",
            ),
            pytest.param(
                'deberá estar en posesión de la "Habilitación Personal de Seguridad"',
                PAGINA_VINETAS,
                id="comillas_rectas",
            ),
            pytest.param("Precio: 60 %", "Criterios. Precio: 60 %", id="fila_corta_de_un_cuadro"),
            pytest.param(
                "una superficie útil de 120 m2 en planta baja",
                "una superficie útil de 120 m² en planta baja",
                id="superindice",
            ),
            pytest.param(
                "La garantía definitiva será del 5 por ciento.",
                "La garanti\u0301a definitiva sera\u0301 del 5 por ciento.",
                id="tilde_descompuesta",
            ),
        ],
    )
    def test_una_cita_buena_casa_aunque_cambien_los_signos(self, quote, texto):
        assert _validar(quote, (1, 1, texto)) is not None

    @pytest.mark.parametrize(
        ("quote", "texto"),
        [
            pytest.param(
                f"{_PE}... [fórmula implícita de proporcional inversa]",
                PAGINA_22,
                id="texto_inventado_tras_la_elipsis",
            ),
            pytest.param(f"{_PL}... {_PE}", PAGINA_22, id="trozos_en_otro_orden"),
            pytest.param("de la... se... oferta", PAGINA_22, id="trozos_triviales"),
            pytest.param("de la", "Objeto de la licitación", id="cita_que_esta_en_cualquiera"),
            # Solo se igualan los pares medidos: «ContendrÆ» no casa con «Contendrí».
            pytest.param(
                "Contendrí el DEUC. En caso de que", PAGINA_CAMBIADA, id="letra_no_medida"
            ),
            pytest.param(f"{_RESTO} / P", PAGINA_FRACCION, id="otro_denominador"),
            pytest.param(
                "Les proposicions s'han de presentar pels representants legals",
                PAGINA_CATALANA,
                id="otra_palabra",
            ),
            # Comas, puntos y dígitos siguen contando.
            pytest.param(
                "El presupuesto base de licitación asciende a 100,0000 euros.",
                "El presupuesto base de licitación asciende a 10.000,00 euros.",
                id="otra_cifra",
            ),
        ],
    )
    def test_ignorar_signos_no_deja_pasar_otra_cosa(self, quote, texto):
        assert _validar(quote, (1, 1, texto)) is None

    @pytest.mark.parametrize(
        "quote",
        [
            *("ISO 9001", "ENS alto", "5 puntos", "12 meses", "SAP ERP", "S/4HANA", "Oracle"),
            *("60 ptos", "1 año", "dos años", "100 %", "99,9 %", "12'5 %", "24 hores"),
            *("5 anys", "60 punts", "3 anos", "dous anos", "5 urte", "60 puntu", "3 langile"),
        ],
    )
    def test_una_cita_corta_vale_si_dice_algo_por_si_sola(self, quote):
        assert _validar(quote, (1, 1, f"Se requiere {quote}, según el cuadro")) is not None

    @pytest.mark.parametrize(
        "quote",
        [
            *("de la", "1. Obj", "Anexo 1", "art. 5", "Precio", "une las", "ens del", "5 y 6"),
            *("5 %", "un año", "2 lotes"),
        ],
    )
    def test_una_cita_corta_que_no_dice_nada_no_prueba_nada(self, quote):
        assert _validar(quote, (1, 1, f"Se requiere {quote}, según el cuadro")) is None

    @pytest.mark.parametrize("texto", ["hasta 15 puntos", "hasta 2,5 puntos", "hasta 1.5 puntos"])
    def test_una_cifra_corta_no_casa_dentro_de_otra(self, texto):
        assert _validar("5 puntos", (1, 1, texto)) is None

    @pytest.mark.parametrize(
        "texto",
        ["treinta y dos años", "VEINTIDOS AÑOS", "ciento dos años", "vint-i-dos años"],
    )
    def test_una_cifra_corta_en_letra_tampoco(self, texto):
        assert _validar("dos años", (1, 1, f"experiencia de {texto}")) is None

    def test_una_cita_corta_solo_prueba_en_la_pagina_que_dice(self):
        """«5 puntos» está en medio pliego: en otra página habla de otra cosa."""
        otras = (1, 1, "Precio, 60 puntos"), (1, 2, "Mejoras, 5 puntos")
        assert _validar("5 puntos", *otras) is None
        assert _validar("5 puntos", *otras, pagina=2) is not None

    def test_el_resaltado_de_una_cifra_corta_no_cae_en_otra(self):
        validada = _validar("5 puntos", (1, 1, "Precio, 15 puntos. Mejoras, 5 puntos"))
        assert validada is not None
        assert validada.start_offset == 28

    def test_se_corrige_la_pagina_contigua_del_mismo_documento(self):
        validada = _validar(_CITA_EQUIPO, (1, 21, PAGINA_21), (1, 22, PAGINA_22), pagina=22)
        assert validada is not None
        assert (validada.page_number, validada.start_offset) == (21, 0)

    def test_no_se_busca_en_otro_documento(self):
        """La misma frase en el PCAP y en el PPT puede decir cosas distintas."""
        assert _validar(_CITA_EQUIPO, (1, 1, "otra cosa"), (2, 21, PAGINA_21)) is None


def _hecho(**extra: Any) -> dict[str, Any]:
    return {"description": "Garantía definitiva", "confidence": 0.8, **extra}


def test_las_citas_descartadas_dejan_ejemplos_en_el_log():
    """La ficha no guarda lo descartado: el log es el único rastro para medir por qué."""
    citas = [{"documento_id": 1, "page_number": 1, "quote": f"inventada {n}"} for n in range(7)]
    facts, _ = fs._parse_facts({"penalties": [_hecho(evidence=[cita]) for cita in citas]})
    pagina = {"documento_id": 1, "page_number": 1, "texto": "otra cosa", "start_offset": 0}
    with patch.object(parsing, "log") as log:
        _, rechazados = fs._validate_fact_evidence(facts, [pagina])
    assert rechazados == 7
    ejemplos = log.info.call_args.kwargs["ejemplos"]
    assert len(ejemplos) == 5
    assert ejemplos[0] == "penalties doc:1 p.1: inventada 0"


class TestNormalizacionDeHechos:
    @pytest.mark.parametrize(
        ("quote", "suelta"),
        [("a" * 900, False), ("cinco por ciento", True)],
        ids=["cita_larga_se_recorta", "objeto_suelto_se_envuelve"],
    )
    def test_una_evidence_mal_formada_no_tira_el_hecho(self, quote, suelta):
        cita = {"documento_id": 1, "page_number": 1, "quote": quote}
        facts, invalidos = fs._parse_facts(
            {"guarantees": [_hecho(evidence=cita if suelta else [cita])]}
        )
        assert invalidos == 0
        assert facts.guarantees[0].evidence[0].quote == quote[: parsing._MAX_QUOTE_CHARS]

    def test_la_prosa_en_params_no_tira_la_formula(self):
        formula = _hecho(
            formula_type="con_umbral_temeridad",
            params={"OEM": "oferta económica más baja", "umbral": "0,25", "tramos": 3},
        )
        facts, invalidos = fs._parse_facts({"price_formula": [formula]})
        assert invalidos == 0
        assert facts.price_formula[0].params == {"umbral": 0.25, "tramos": 3.0}

    def test_sin_confidence_el_hecho_se_descarta_y_se_dice_por_que(self):
        """No se inventa una confianza que el modelo no dio."""
        with patch.object(parsing.log, "info") as info:
            facts, invalidos = fs._parse_facts(
                {"guarantees": [{"description": "Garantía", "evidence": []}]}
            )
        assert invalidos == 1
        assert facts.guarantees == []
        assert info.call_args.kwargs["motivos"] == {"guarantees.confidence:missing": 1}


class TestSeleccionDePaginas:
    def test_la_portada_de_un_anexo_no_se_reserva(self):
        # Reservándola, portada del PCAP (14) + portada del anexo (38) dejaban
        # sin sitio a la página de la fórmula (40) en un presupuesto de 60.
        paginas = [
            {"documento_id": doc, "page_number": num, "tipo": tipo, "texto": texto}
            for doc, num, tipo, texto in (
                (1, 1, "legal", "Cuadro resumen"),
                (1, 2, "legal", "fórmula " * 5),
                (2, 1, "additional", "texto sin términos " * 2),
            )
        ]
        elegidas = fs._select_pages(paginas, presupuesto=60)
        assert [(p["documento_id"], p["page_number"]) for p in elegidas] == [(1, 1), (1, 2)]

    def test_la_formula_de_precio_puntua(self):
        assert parsing._page_score({"texto": "La fórmula de la oferta económica"}) >= 2


def test_un_stream_vacio_se_persiste_como_tal_y_no_como_json_invalido():
    pagina = {"documento_id": 1, "page_number": 1, "texto": "pliego", "tipo": "legal"}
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


def test_la_saturacion_sin_codigo_http_se_reintenta():
    """NIM manda «Service temporarily overloaded» como evento SSE, sin ``status_code``."""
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


_TIPO_PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@pytest.mark.parametrize(
    ("contenido", "declarado", "tipo"),
    [
        pytest.param(
            _zip({"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w/>"}),
            # Así, sin guion, lo manda PLACSP.
            "application/vnd.openxmlformatsofficedocument.wordprocessingml.document",
            CONTENT_TYPE_DOCX,
            id="docx_mal_declarado",
        ),
        pytest.param(b"%PDF-1.7\n...", "application/octet-stream", CONTENT_TYPE_PDF, id="pdf"),
        pytest.param(
            _zip({"mimetype": CONTENT_TYPE_ODT.encode(), "content.xml": b"<x/>"}),
            "application/octet-stream",
            CONTENT_TYPE_ODT,
            id="odt",
        ),
        pytest.param(
            _zip({"PCAP.pdf": b"%PDF-1.4", "PPT.pdf": b"%PDF-1.4"}),
            "application/x-zip-compressed",
            CONTENT_TYPE_ZIP,
            id="zip_de_verdad",
        ),
        pytest.param(
            _zip({"ppt/presentation.xml": b"<x/>"}), _TIPO_PPTX, _TIPO_PPTX, id="presentacion"
        ),
        pytest.param(b"texto plano", CONTENT_TYPE_TEXT, CONTENT_TYPE_TEXT, id="sin_firma"),
        pytest.param(b"???", None, None, id="sin_firma_ni_tipo"),
    ],
)
def test_el_formato_sale_del_contenido(contenido, declarado, tipo):
    assert _resolver_content_type(contenido, declarado) == tipo


def test_una_presentacion_sigue_sin_soporte():
    assert _TIPO_PPTX not in supported_content_types()
