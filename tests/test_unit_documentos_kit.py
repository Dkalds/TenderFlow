"""Los documentos del kit prerrellenados (CU-46): qué dicen, qué callan y qué marcan."""

from __future__ import annotations

import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import get_args

import pytest

from db.repositories.documentos import PaginaConCita
from scraper._document_extractors import _extract_docx_paginas
from services import documentos_kit
from services.documentos_kit import modelos_del_pliego
from services.docx_minimo import componer_docx
from services.kit_presentacion import plantilla_de
from services.plantillas_kit import DatosDocumento, TipoDocumento, redactar
from shared.dto import DatosLicitador, RecursoAdjudicacion

_VACIO = DatosDocumento(
    licitacion_id="EXP-1",
    titulo="Soporte <ERP> & más",
    organo="Ayuntamiento de Pruebas",
    lote=None,
    precio=None,
    iva_pct=None,
    razon_social=None,
    nif=None,
    licitador=DatosLicitador(),
    capacidad={"certificaciones": [], "facturacion": [], "referencias": [], "perfiles_equipo": []},
    hoy=date(2026, 10, 1),
)
_COMPLETO = replace(
    _VACIO,
    lote="Lote 2 — Licencias",
    precio=Decimal("100000.05"),
    iva_pct=Decimal("21"),
    razon_social="Consultora Zeta, S. L.",
    nif="B00000000",
    licitador=DatosLicitador(
        domicilio="Calle Mayor, 1, Madrid",
        persona_contacto="Departamento de licitaciones",
        telefono="910000000",
        email="ofertas@example.com",
        pyme=True,
        firmante_nombre="Persona Firmante",
        firmante_cargo="administración única",
    ),
    capacidad={
        "certificaciones": [
            {
                "nombre": "ISO 27001",
                "tipo": "certificacion_tecnica",
                "ambito": "company",
                "vigente_hasta": date(2027, 5, 31),
            },
            {
                "nombre": "ISO 9001",
                "tipo": "certificacion_tecnica",
                "ambito": "company",
                "vigente_hasta": date(2026, 9, 30),
            },
            {
                "nombre": "ROLECE",
                "tipo": "rolece",
                "ambito": "company",
                "vigente_hasta": None,
            },
        ],
        "facturacion": [{"ejercicio": 2025, "importe_eur": 1_234_567.5}],
        "referencias": [
            {"organo": "Diputación de Pruebas", "anio": 2024, "importe_eur": 80_000.0, "cpv": None}
        ],
        "perfiles_equipo": [{"rol": "Consultor SAP", "anios": 5.0, "cantidad": 3}],
    },
    solvencia_economica=["«Volumen anual de 300.000 €» [PCAP.pdf p. 12]"],
)
_DOCUMENTOS = get_args(TipoDocumento)


def _docx(plantilla: TipoDocumento, datos: DatosDocumento) -> bytes:
    return componer_docx(redactar(plantilla, datos).cuerpo, titulo="t")


def _texto(plantilla: TipoDocumento, datos: DatosDocumento) -> str:
    return "\n".join(_extract_docx_paginas(_docx(plantilla, datos)))


@pytest.mark.parametrize(
    ("nombre", "esperada"),
    [
        ("Documento Europeo Único de Contratación (DEUC)", "deuc"),
        ("DEUC o declaración responsable", "deuc"),
        ("Declaración responsable", "declaracion_responsable"),
        ("DECLARACIÓN RESPONSABLE según Anexo II", "declaracion_responsable"),
        ("Proposición económica", "oferta_economica"),
        ("Modelo de oferta económica", "oferta_economica"),
        ("Declaración responsable de pertenencia a grupo empresarial", None),
        ("Declaración responsable sobre subcontratación", None),
        ("Declaración de confidencialidad", None),
        ("Justificación de la oferta económica", None),
        ("Memoria técnica", None),
    ],
)
def test_que_plantilla_toca_a_cada_documento(nombre: str, esperada: str | None) -> None:
    assert plantilla_de(nombre) == esperada


@pytest.mark.parametrize("plantilla", _DOCUMENTOS)
@pytest.mark.parametrize("datos", [_VACIO, _COMPLETO], ids=["vacio", "completo"])
def test_la_lista_de_huecos_es_la_del_documento(
    plantilla: TipoDocumento, datos: DatosDocumento
) -> None:
    """Lo que la pantalla promete que falta es exactamente lo que sale marcado."""
    marcados = set(re.findall(r"\[Completar: ([^\]]*)\]", _texto(plantilla, datos)))
    huecos = redactar(plantilla, datos).huecos
    assert {h.campo for h in huecos} == marcados
    assert len(huecos) == len(marcados)


@pytest.mark.parametrize("plantilla", _DOCUMENTOS)
def test_es_un_docx_valido_con_los_huecos_resaltados(plantilla: TipoDocumento) -> None:
    with zipfile.ZipFile(io.BytesIO(_docx(plantilla, _VACIO))) as archivo:
        for nombre in archivo.namelist():
            ET.fromstring(archivo.read(nombre))  # noqa: S314 -- XML propio
        documento = archivo.read("word/document.xml").decode()
    resaltados = re.findall(
        r'<w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t[^>]*>([^<]*)</w:t>', documento
    )
    assert resaltados
    assert all(texto.startswith("[Completar: ") for texto in resaltados)
    assert len(resaltados) == documento.count("[Completar: ")


@pytest.mark.parametrize(
    "plantilla", ["declaracion_responsable", "oferta_economica", "acceso_expediente"]
)
def test_el_dni_nunca_se_da_por_sabido(plantilla: TipoDocumento) -> None:
    pide_dni = [h for h in redactar(plantilla, _COMPLETO).huecos if "DNI" in h.campo]
    assert [h.donde for h in pide_dni] == ["documento"]


@pytest.mark.parametrize(
    ("clase", "lcsp", "interesado"),
    [
        ("especial", True, False),
        ("ordinario", False, True),
        ("foral", False, True),
        ("sin_determinar", True, True),
    ],
)
def test_la_solicitud_de_acceso_cita_el_articulo_que_la_ampara(
    clase: str, lcsp: bool, interesado: bool
) -> None:
    """CU-57 — artículos 52 de la LCSP y 53.1.a de la Ley 39/2015, consultados el 2027-01-02."""
    recurso = RecursoAdjudicacion.model_validate(
        {
            "clase": clase,
            "nombre": "x",
            "explicacion": "x",
            "base_legal": "x",
            "acceso": "x",
            "notificada_el": date(2026, 9, 28),
        }
    )
    datos = replace(_COMPLETO, licitacion_id="placsp:L01280796:EXP-1", recurso=recurso)
    texto = _texto("acceso_expediente", datos)
    assert ("artículo 52 de la Ley 9/2017" in texto) is lcsp
    # Los cinco días los da el artículo 52: sin él no se piden.
    assert ("cinco días hábiles" in texto) is lcsp
    assert ("artículo 53.1.a de la Ley 39/2015" in texto) is interesado
    assert "Que el 28/09/2026 se le notificó" in texto
    # El número que entiende el órgano, no la clave interna.
    assert "expediente EXP-1, Lote 2 — Licencias" in texto
    assert "placsp" not in texto


# Anexo 2 del Reglamento de Ejecución (UE) 2016/7, DO L 3 de 6.1.2016, pp. 22-34,
# consultado el 2026-12-27. Si esto falla, el texto se contrasta con esa fuente
# (enlace en services/plantillas_kit.py): no se ajusta la lista a lo que salga.
_APARTADOS_DEUC = [
    "Parte I: Información sobre el procedimiento de contratación y el poder adjudicador o la "
    "entidad adjudicadora",
    "Información sobre el procedimiento de contratación",
    "Parte II: Información sobre el operador económico",
    "A: Información sobre el operador económico",
    "B: Información sobre los representantes del operador económico",
    "C: Información sobre el recurso a la capacidad de otras entidades",
    "D: Información relativa a los subcontratistas en cuya capacidad no se basa el operador "
    "económico",
    "Parte III: Motivos de exclusión",
    "A: Motivos referidos a condenas penales",
    "B: Motivos referidos al pago de impuestos o de cotizaciones a la seguridad social",
    "C: Motivos referidos a la insolvencia, los conflictos de intereses o la falta profesional",
    "D: Otros motivos de exclusión que pueden estar previstos en la legislación nacional del "
    "Estado miembro del poder adjudicador o de la entidad adjudicadora",
    "Parte IV: Criterios de selección",
    "\N{GREEK SMALL LETTER ALPHA}: Indicación global relativa a todos los criterios de selección",
    "A: Idoneidad",
    "B: Solvencia económica y financiera",
    "C: Capacidad técnica y profesional",
    "D: Sistemas de aseguramiento de la calidad y normas de gestión medioambiental",
    "Parte V: Reducción del número de candidatos cualificados",
    "Parte VI: Declaraciones finales",
]


@pytest.mark.parametrize("datos", [_VACIO, _COMPLETO], ids=["vacio", "completo"])
def test_los_apartados_del_deuc_son_los_del_reglamento(datos: DatosDocumento) -> None:
    cuerpo = "".join(redactar("deuc", datos).cuerpo)
    titulos = re.findall(r'<w:pStyle w:val="Heading[12]"/></w:pPr>(.*?)</w:p>', cuerpo)
    assert [re.sub(r"<[^>]+>", "", titulo) for titulo in titulos] == _APARTADOS_DEUC


def test_los_puntos_numerados_de_la_parte_iv_son_los_del_reglamento() -> None:
    parte_4 = _texto("deuc", _COMPLETO).split("Parte IV:", 1)[1].split("Parte V:", 1)[0]
    secciones = re.split(r"(?m)^[A-D]: ", parte_4)[1:]
    puntos = [re.findall(r"(?m)(?:^|\| ?|Y/o )(\d{1,2}[ab]?)\) ", s) for s in secciones]
    assert puntos == [
        ["1", "2"],
        ["1a", "1b", "2a", "2b", "3", "4", "5", "6"],
        ["1a", "1b", *(str(n) for n in range(2, 13))],
        [],
    ]


def test_los_motivos_de_exclusion_salen_sin_contestar() -> None:
    texto = _texto("deuc", _COMPLETO)
    parte_3 = texto.split("Parte III:", 1)[1].split("Parte IV:", 1)[0]
    assert "☒" not in parte_3
    # Condenas, 2; impuestos y cotizaciones, 1 y tres por duplicado; conducta, 12; nacionales, 2.
    assert parte_3.count("☐ Sí") == parte_3.count("☐ No") == 23


def test_la_declaracion_cubre_lo_que_pide_la_ley_y_sale_sin_marcar() -> None:
    """Artículos 140.1, 71.1.d y 159.4.c de la LCSP, consultados el 2026-12-27."""
    texto = _texto("declaracion_responsable", _COMPLETO)
    assert "☒" not in texto
    assert texto.count("☐") == 10
    for exigencia in (
        "válidamente constituida",  # 140.1.a.1.º
        "debida representación",
        "clasificación, en su caso, o cumple los requisitos de solvencia",  # 140.1.a.2.º
        "por sí misma ni por extensión como consecuencia de la aplicación del artículo 71.3",
        "Dirección de correo electrónico que se designa para las notificaciones",  # 140.1.a.4.º
        "jurisdicción de los juzgados y tribunales españoles de cualquier orden",  # 140.1.f
        "obligaciones tributarias y de Seguridad Social",  # 71.1.d
        "al menos el 2 por ciento de sus empleados son trabajadores con discapacidad",
        "plan de igualdad",
        "autorizaciones necesarias para ejercer la actividad",  # 159.4.c
        "artículo 75.2",
    ):
        assert exigencia in texto, exigencia


def test_el_deuc_lleva_lo_que_se_sabe() -> None:
    texto = _texto("deuc", _COMPLETO)
    for dato in (
        "Consultora Zeta, S. L.",
        "B00000000",
        "Calle Mayor, 1, Madrid",
        "Persona Firmante",
        "Lote 2 — Licencias",
        "1.234.567,50 €",
        "Diputación de Pruebas",
        "80.000,00 €",
        "3 (5 años de experiencia)",
        "ISO 27001 (vigente hasta el 31/05/2027)",
        "ROLECE (sin caducidad declarada)",
        "El pliego dice: «Volumen anual de 300.000 €» [PCAP.pdf p. 12]",
        "Soporte <ERP> & más",
    ):
        assert dato in texto, dato
    # Un certificado caducado no se declara, y se dice.
    assert "Caducados en tu perfil, no se han incluido: ISO 9001 (hasta el 30/09/2026)." in texto
    assert "ISO 9001 (vigente" not in texto


def test_la_vigencia_se_juzga_con_el_hoy_peninsular(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pasada la medianoche peninsular, lo que venció ayer no se declara vigente.

    Con la fecha del servidor, en UTC, el DEUC lo incluía durante una hora (dos en verano).
    """

    class _Repo:
        def get(self, organization_id: int, pursuit_id: int = 0) -> dict[str, object]:
            fila = {"licitacion_id": "EXP-1", "tender_title": "T", "tender_organo": "O"}
            return {**_COMPLETO.capacidad, **fila, "lote_numero": None, "offer_price_eur": None}

        def get_settings(self, organization_id: int) -> dict[str, object]:
            return {}

    for repo in (
        "PursuitRepository",
        "OrganizationRepository",
        "OrganizationCapabilitiesRepository",
    ):
        monkeypatch.setattr(documentos_kit, repo, _Repo)
    # El día siguiente al último de la ISO 9001.
    monkeypatch.setattr(documentos_kit, "hoy_peninsular", lambda: date(2026, 10, 1))

    datos = documentos_kit._reunir(
        7, 1, ve_identidad=False, plantilla="oferta_economica", iva_pct=None
    )

    assert "no se han incluido: ISO 9001 (hasta el 30/09/2026)." in _texto("deuc", datos)


def test_pyme_sin_declarar_no_es_que_no_lo_sea() -> None:
    assert "si es microempresa, pequeña o mediana empresa" in {
        h.campo for h in redactar("deuc", _VACIO).huecos
    }
    no = replace(_COMPLETO, licitador=DatosLicitador(pyme=False))
    assert "☐ Sí" in _texto("deuc", no)
    assert "☒ No" in _texto("deuc", no)


def test_la_oferta_separa_el_iva_y_redondea_al_centimo() -> None:
    texto = _texto("oferta_economica", _COMPLETO)
    assert "100.000,05 €" in texto
    assert "21 %" in texto
    # El 21 % de 100.000,05 es 21.000,0105.
    assert "21.000,01 €" in texto
    assert "121.000,06 €" in texto


def test_sin_tipo_de_iva_ni_cuota_ni_total() -> None:
    sin_iva = replace(_COMPLETO, iva_pct=None)
    campos = {h.campo for h in redactar("oferta_economica", sin_iva).huecos}
    assert {"tipo de IVA", "importe del IVA", "precio total, IVA incluido"} <= campos
    assert "100.000,05 €" in _texto("oferta_economica", sin_iva)


def test_cada_hueco_dice_donde_se_arregla() -> None:
    donde = {h.campo: h.donde for h in redactar("oferta_economica", _VACIO).huecos}
    assert donde["NIF"] == "identidad_fiscal"
    assert donde["domicilio"] == "organizacion"
    assert donde["precio de la oferta, sin IVA"] == "oportunidad"
    assert donde["DNI de quien firma"] == "documento"
    deuc = {h.campo: h.donde for h in redactar("deuc", _VACIO).huecos}
    assert deuc["volumen de negocios por ejercicio"] == "capacidad"
    assert deuc["principales servicios o suministros realizados"] == "capacidad"
    # Con el tipo de IVA puesto, el total solo espera al precio.
    con_tipo = redactar("oferta_economica", replace(_VACIO, iva_pct=Decimal("21"))).huecos
    assert {h.campo: h.donde for h in con_tipo}["precio total, IVA incluido"] == "oportunidad"


def test_un_dato_guardado_no_puede_colar_marcado() -> None:
    raro = replace(_COMPLETO, licitador=DatosLicitador(domicilio="Calle <b>1</b> & \x0b 2"))
    assert "Calle <b>1</b> & 2" in _texto("deuc", raro)


def _pagina(numero: int, texto: str, inicio: int = 0) -> PaginaConCita:
    return {
        "documento_id": 7,
        "page_number": numero,
        "texto": texto,
        "start_offset": inicio,
        "end_offset": inicio + len(texto),
        "ocr": False,
        "tipo": "legal",
        "filename": "PCAP.pdf",
        "uri": "https://example.com/pcap.pdf",
    }


def test_encuentra_el_modelo_por_su_encabezado_y_cita_su_sitio() -> None:
    texto = "Pie anterior\nANEXO II\n\nMODELO DE DECLARACIÓN RESPONSABLE\nD./Dª ........ con DNI"
    modelos = modelos_del_pliego([_pagina(3, texto, 500)], "declaracion_responsable")
    assert [m.titulo for m in modelos] == ["ANEXO II MODELO DE DECLARACIÓN RESPONSABLE"]
    cita = modelos[0].evidencia
    assert (cita.documento_id, cita.page_number) == (7, 3)
    assert cita.start_offset is not None and cita.end_offset is not None
    assert texto[cita.start_offset - 500 : cita.end_offset - 500].strip() == cita.quote


@pytest.mark.parametrize(
    "texto",
    [
        # Índices, con puntos guía o con muchos anexos seguidos.
        "ANEXO II. MODELO DE DECLARACIÓN RESPONSABLE ........ 3",
        "ANEXO I Datos\nANEXO II Declaración responsable\nANEXO III Oferta",
        # Prosa que nombra el anexo.
        "Anexo II del pliego, la declaración responsable se presentará firmada",
        "Se presentará conforme al ANEXO II, declaración responsable.",
        # Otro anexo cuyo texto menciona el documento más abajo.
        "ANEXO V\nPERSONAL A SUBROGAR\nLa relación se facilita a título informativo.\n"
        "La declaración responsable se presenta aparte.",
    ],
)
def test_no_propone_lo_que_no_es_el_anexo(texto: str) -> None:
    assert modelos_del_pliego([_pagina(1, texto)], "declaracion_responsable") == []


def test_cada_plantilla_encuentra_el_suyo() -> None:
    paginas = [
        _pagina(3, "ANEXO Nº 2 - MODELO DE DECLARACIÓN RESPONSABLE"),
        _pagina(4, "Anexo 3: Modelo de proposición económica"),
    ]
    assert [m.evidencia.page_number for m in modelos_del_pliego(paginas, "oferta_economica")] == [4]
    assert modelos_del_pliego(paginas, "deuc") == []


def test_no_devuelve_mas_de_cinco() -> None:
    paginas = [_pagina(n, "ANEXO II\nDECLARACIÓN RESPONSABLE") for n in range(1, 9)]
    assert len(modelos_del_pliego(paginas, "declaracion_responsable")) == 5


def test_buscar_el_modelo_no_depende_de_lo_largo_del_renglon() -> None:
    """De menos a más: si vuelve a crecer de más, falla en el primero en vez de no acabar."""
    for relleno, renglones in (
        ("." * 1_500, 1),
        ("." * 200, 200),
        ("." * 100_000, 1),
        (" " * 100_000, 1),
        ("...   " * 15_000, 1),
    ):
        texto = "\n".join([f"ANEXO I. {relleno}x"] * renglones)
        inicio = time.process_time()
        assert modelos_del_pliego([_pagina(1, texto)], "deuc") == []
        assert time.process_time() - inicio < 1, (relleno[:6], len(relleno), renglones)
