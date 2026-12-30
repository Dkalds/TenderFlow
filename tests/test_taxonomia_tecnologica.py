"""La taxonomía tecnológica de `config/keywords.py`: forma, consumidores y detección.

Las categorías se detectan sobre títulos reales en las lenguas cooficiales y se suman a los
fabricantes sin reescribir lo que estos detectaban. Todo corre contra la **semilla**
(`_leer` parcheado), sin base de datos.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

import services.tecnologias_diccionario as diccionario
from config import settings
from config.keywords import (
    TECH_CATEGORIAS,
    TECH_DEFINICIONES,
    TECH_LABEL_TIPO,
    TECH_LABELS,
    TECHNOLOGY_KEYWORDS,
    patron_de_keywords,
)
from llm.client import MAX_INTERNAL_QUESTION_LEN
from scraper.filters import matches_technology
from services.analytics.tecnologias import _codes_for_label
from services.classification import TECHNOLOGY_LABELS, tecnologia_label
from services.llm_tech_labeling import build_question
from services.ml.classifier_pipeline import _keyword_fallback_score
from services.ml.tech_classifier import TechnologyClassifier
from services.organizations import _tecnologias_disponibles

FABRICANTES = frozenset(
    {"SAP", "SALESFORCE", "ORACLE", "MICROSOFT", "SERVICENOW", "WORKDAY", "IBM", "OPENTEXT"}
    | {"UNIT4", "META4", "SOPRA", "SAGE", "INFOR"}
)
FAMILIAS_NUEVAS = frozenset({"RRHH_NOMINA", "GESTION_DOCUMENTAL", "PUESTO_TRABAJO"})
CATEGORIAS = FAMILIAS_NUEVAS | {
    "ERP",
    "CRM",
    "CLOUD_INFRA",
    "CIBERSEGURIDAD",
    "DATOS_IA",
    "DESARROLLO",
    "GIS",
    "SANIDAD_DIGITAL",
    "ADMIN_ELECTRONICA",
}


@pytest.fixture(autouse=True)
def _desde_la_semilla(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Cada test ve la semilla, no la tabla, y parte de la caché vacía."""
    semilla = diccionario.semilla()
    monkeypatch.setattr(diccionario, "_leer", lambda: (semilla, diccionario._hash_de(semilla)))
    diccionario.invalidar()
    yield
    diccionario.invalidar()


def _detectadas(*textos: str) -> set[str]:
    _, por_tec = matches_technology(*textos)
    return set(por_tec)


def test_los_labels_son_los_trece_fabricantes_y_las_doce_categorias() -> None:
    assert {k for k, t in TECH_LABEL_TIPO.items() if t == "fabricante"} == FABRICANTES
    assert {k for k, t in TECH_LABEL_TIPO.items() if t == "categoria"} == CATEGORIAS
    assert set(TECH_LABELS) == set(TECH_LABEL_TIPO)
    assert set(TECH_LABELS) == set(TECH_CATEGORIAS) == set(TECH_DEFINICIONES)
    # Los índices de los trece históricos no se mueven: el clasificador construye la
    # matriz de labels por posición.
    assert set(TECH_LABELS[: len(FABRICANTES)]) == FABRICANTES


@pytest.mark.parametrize("label", TECH_LABELS)
def test_forma_de_cada_label(label: str) -> None:
    kws = TECHNOLOGY_KEYWORDS[label]
    assert len(kws) >= 5
    assert [kw for kw in kws if not kw or kw != kw.strip().lower()] == []
    # Toda keyword casa consigo misma: `.net` estuvo meses sin clasificar nada, porque
    # `\b` antes de un punto no casa tras un espacio.
    patron = patron_de_keywords(kws)
    assert [kw for kw in kws if not patron.search(f"objeto: {kw}.")] == []

    # La definición viaja en cada llamada al LLM: una frase, no un párrafo.
    definicion = TECH_DEFINICIONES[label]
    assert definicion == definicion.strip()
    assert "\n" not in definicion
    assert 20 <= len(definicion) <= 200


def test_cada_keyword_pertenece_a_un_solo_label() -> None:
    duenos = Counter(kw.casefold() for kws in TECHNOLOGY_KEYWORDS.values() for kw in kws)
    assert [kw for kw, veces in duenos.items() if veces > 1] == []


@pytest.mark.parametrize(
    ("label", "termino"),
    [
        # Lo que el nombre del label no dice y la definición sí.
        ("DESARROLLO", "mantenimiento"),
        ("RRHH_NOMINA", "nóminas"),
        ("CRM", "atención ciudadana"),
        ("CLOUD_INFRA", "copias de seguridad"),
        ("CIBERSEGURIDAD", "ENS"),
        ("GIS", "geoportal"),
        ("SANIDAD_DIGITAL", "historia clínica"),
        ("ADMIN_ELECTRONICA", "sede"),
        ("META4", "PeopleNet"),
        ("UNIT4", "Agresso"),
        ("GESTION_DOCUMENTAL", "gestor documental"),
        ("PUESTO_TRABAJO", "microinformática"),
        ("CLOUD_INFRA", "cableado estructurado"),
    ],
)
def test_la_definicion_cubre_lo_que_cubren_sus_keywords(label: str, termino: str) -> None:
    assert termino.casefold() in TECH_DEFINICIONES[label].casefold()
    assert any(termino.casefold() in kw for kw in TECHNOLOGY_KEYWORDS[label])


class TestConsumidores:
    def test_la_etiqueta_legible_se_deriva_del_unico_mapa(self) -> None:
        assert TECHNOLOGY_LABELS == TECH_CATEGORIAS
        assert tecnologia_label("GIS") == "GIS y geoinformación"
        assert tecnologia_label("SAP") == "SAP"
        assert tecnologia_label("MICROSOFT") == "Microsoft Dynamics / Azure"

    @pytest.mark.parametrize(
        "etiqueta", ["Cloud e infraestructura", "Infraestructura, cloud y redes"]
    )
    def test_la_etiqueta_antigua_de_cloud_sigue_resolviendo(self, etiqueta: str) -> None:
        """Los enlaces guardados a la analítica llevan el texto de la etiqueta."""
        assert "CLOUD_INFRA" in _codes_for_label(etiqueta)

    def test_semilla_ajustes_y_gating_ven_las_categorias(self) -> None:
        assert set(diccionario.semilla()) == set(TECH_LABELS)
        assert set(_tecnologias_disponibles()) >= CATEGORIAS
        # Añadir labels no los convierte en criterio de aceptación de la ingesta.
        assert not (set(settings.ML_TECH_GATING_PRACTICES) & CATEGORIAS)

    def test_el_vocabulario_cerrado_del_llm_las_incluye_y_sigue_cabiendo(self) -> None:
        """El tope es el de plantilla interna, no los 2000 caracteres de /ask."""
        pregunta = build_question()
        for label in TECH_LABELS:
            assert f"{label}: {TECH_DEFINICIONES[label]}" in pregunta
        assert len(pregunta) <= MAX_INTERNAL_QUESTION_LEN

    def test_el_clasificador_nace_con_las_categorias_en_tier_rules(self) -> None:
        """Sin positivos no hay modelo: la categoría clasifica por keywords."""
        clf = TechnologyClassifier()
        assert clf.labels == TECH_LABELS
        assert set(clf._fallback_keywords) >= CATEGORIAS
        clf._trained = True  # sin entrenar: todo label cae al tier rules
        salida = clf.predict_one("Servicio de SOC 24x7 e implantación de un SIEM corporativo")
        assert "CIBERSEGURIDAD" in salida["predicted"]
        assert salida["principal"] == "CIBERSEGURIDAD"

    @pytest.mark.parametrize(
        ("texto", "keywords", "score"),
        [
            # «gis» no está en «registro» ni «erp» en «interpretación».
            ("registro de interpretación", ["gis", "erp"], 0.0),
            ("Implantación de un ERP", ["gis", "erp"], 0.5),
            ("Implantación de SAP S/4HANA", ["sap", "s/4hana"], 1.0),
        ],
    )
    def test_el_tier_rules_respeta_limites_de_palabra(
        self, texto: str, keywords: list[str], score: float
    ) -> None:
        assert _keyword_fallback_score(texto, keywords) == score


def test_la_version_es_el_hash_del_contenido() -> None:
    """La resiembra corta la serie sola, sin contador que tocar."""
    base = diccionario.semilla()
    assert diccionario.version() == diccionario._hash_de(base)
    con_una_mas = base | {"GIS": [*base["GIS"], "visor de mapas"]}
    assert diccionario._hash_de(base) != diccionario._hash_de(con_una_mas)


#: Títulos en castellano, catalán, euskera y gallego. Ninguno nombra un producto.
TITULOS: dict[str, list[str]] = {
    "ADMIN_ELECTRONICA": [
        "Sede electrónica, registro electrónico y gestor de expedientes",
        "Servei de desenvolupament de programari a mida per a la gestió d'expedients de l'Ajuntament",
        "Implantació de la seu electrònica i el registre electrònic del Consell Comarcal",
        "Udalaren egoitza elektronikoa eta erregistro elektronikoa ezartzeko zerbitzua",
        "Implantación da sede electrónica e do rexistro electrónico do Concello",
    ],
    "CIBERSEGURIDAD": [
        "Adecuación al ENS y auditoría de seguridad de los sistemas",
        "Contracte de serveis de ciberseguretat i centre d'operacions de seguretat (SOC) "
        "per a la Generalitat de Catalunya",
        "Zibersegurtasun zerbitzuak eta segurtasun auditoretza Eusko Jaurlaritzarentzat",
        "Contratación de servizos de ciberseguridade e auditoría de seguridade",
    ],
    "CLOUD_INFRA": [
        "Servicios en la nube y copias de seguridad del CPD",
        "Subministrament de serveis al núvol i còpies de seguretat per als sistemes corporatius",
        "Hodeiko zerbitzuak eta segurtasun kopiak kontratatzea",
        "Subministración de servizos na nube e copias de seguranza",
        "Suministro de electrónica de red y cableado estructurado",
        "Suministro de electrónica de red para la red corporativa de datos",
        "Ampliación de la red corporativa de datos del Ayuntamiento",
        "Ampliació de la xarxa corporativa de dades de l'Ajuntament",
        "Ampliación da rede corporativa de datos do Concello",
    ],
    "CRM": ["Plataforma CRM de atención ciudadana"],
    "DATOS_IA": [
        "Cuadro de mando e inteligencia artificial para la gestión del agua",
        "Plataforma d'intel·ligència artificial i analítica de dades per a l'atenció ciutadana",
        "Adimen artifiziala eta datuen analitika osasun sistemarako",
        "Plataforma de intelixencia artificial e analítica de datos para a administración",
    ],
    "DESARROLLO": [
        "Mantenimiento evolutivo de la aplicación web de subvenciones",
        "Servei de desenvolupament de programari a mida per a la gestió d'expedients de l'Ajuntament",
        "Manteniment evolutiu i correctiu de l'aplicació web de gestió tributària",
        "Aplikazioen garapena eta mantentze ebolutiboa udal kudeaketarako",
        "Servizo de desenvolvemento de software á medida para a Xunta de Galicia",
        "Mantemento evolutivo e correctivo das aplicacións web corporativas",
    ],
    "ERP": [
        "Implantación de un ERP para la gestión económico-financiera",
        "Kudeaketa ekonomiko-finantzarioa eta aurrekontu kontabilitatea kudeatzeko sistema",
    ],
    "GESTION_DOCUMENTAL": [
        "Mantenimiento del gestor documental corporativo",
        "Subscripció al programari de gestió documental Alfresco",
    ],
    "GIS": [
        "Sistema de información geográfica y geoportal municipal",
        "Sistema d'informació geogràfica corporatiu i visor cartogràfic municipal",
        "Informazio geografikoko sistema korporatiboa eta geoportala",
        "Sistema de información xeográfica e cartografía dixital municipal",
    ],
    "PUESTO_TRABAJO": [
        "Suministro de ordenadores portátiles para el personal",
        "Servicio de centro de atención a usuarios y soporte microinformático",
        "Servicio de centro de atención a usuarios (CAU) informático",
        "Servei de centre d'atenció a l'usuari (CAU) informàtic",
    ],
    "RRHH_NOMINA": [
        "Implantación de un nuevo sistema de nóminas para el Ayuntamiento",
        "Subministrament del programari de nòmines i portal de l'empleat",
        "Giza baliabideen kudeaketa sistema berria ezartzea",
    ],
    "SANIDAD_DIGITAL": [
        "Historia clínica electrónica y receta electrónica",
        "Implantació de la història clínica electrònica compartida i la recepta electrònica",
        "Historia kliniko elektronikoa eta errezeta elektronikoa integratzeko zerbitzua",
        "Historia clínica electrónica e receita electrónica do Servizo Galego de Saúde",
    ],
}


@pytest.mark.parametrize(
    ("label", "titulo"), [(label, t) for label, titulos in TITULOS.items() for t in titulos]
)
def test_detecta_la_categoria_y_ningun_fabricante(label: str, titulo: str) -> None:
    detectadas = _detectadas(titulo)
    assert label in detectadas
    assert not detectadas & FABRICANTES


@pytest.mark.parametrize(
    ("texto", "prohibidas"),
    [
        # «gis» en «registro», «api» en «capital», contenedores de basura…
        ("Registro de la interpretación de las asociaciones en la capital", CATEGORIAS),
        ("Suministro de contenedores de residuos y servicio de limpieza", CATEGORIAS),
        ("Consultar las bases en la página web del ayuntamiento", CATEGORIAS),
        ("Servicio de teleasistencia domiciliaria para personas mayores", CATEGORIAS),
        ("Valoración de puestos de trabajo del personal municipal", FAMILIAS_NUEVAS),
        ("Curso de formación en ofimática para empleados", FAMILIAS_NUEVAS),
        ("Servicio de custodia y gestión documental de archivos en papel", FAMILIAS_NUEVAS),
        # Keywords que se mudaron de familia.
        ("Implantación de un nuevo sistema de nóminas", {"ERP"}),
        ("Giza baliabideen kudeaketa sistema berria ezartzea", {"ERP"}),
        ("Mantenimiento del gestor documental", {"ADMIN_ELECTRONICA"}),
        # «Software, nunca el servicio»: sin «sistema» es la gestión de personal.
        ("Giza baliabideen kudeaketa zerbitzua", {"RRHH_NOMINA"}),
        # Atención al público de un servicio, no soporte informático.
        ("Servicio de centro de atención a usuarios del transporte urbano", set(TECH_LABELS)),
        ("Servei de centre d'atenció a l'usuari del transport públic", set(TECH_LABELS)),
        # Telefonía de voz: D1 la deja fuera de TI.
        ("Servicios de telecomunicaciones de la red corporativa de voz", set(TECH_LABELS)),
        ("Serveis de telecomunicacions de la xarxa corporativa de veu", set(TECH_LABELS)),
        ("Servizos de telecomunicacións da rede corporativa de voz", set(TECH_LABELS)),
    ],
)
def test_no_dispara_donde_la_palabra_significa_otra_cosa(texto: str, prohibidas: set[str]) -> None:
    assert not _detectadas(texto) & prohibidas


@pytest.mark.parametrize(
    ("titulo", "fabricante"),
    [
        ("Mantenimiento SAP S/4HANA del Ministerio", "SAP"),
        ("Implantación de Salesforce Service Cloud", "SALESFORCE"),
        ("Licencias Oracle Database y soporte", "ORACLE"),
        ("Migración a Microsoft Dynamics 365", "MICROSOFT"),
        ("Soporte de ServiceNow ITSM", "SERVICENOW"),
        ("Mantenimiento de Meta4 PeopleNet", "META4"),
    ],
)
def test_los_fabricantes_siguen_casando(titulo: str, fabricante: str) -> None:
    assert fabricante in _detectadas(titulo)


def _golden() -> list[tuple[str, str]]:
    ruta = Path(__file__).parent / "fixtures" / "golden_set_tech.jsonl"
    filas = [
        json.loads(linea)
        for linea in ruta.read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]
    return [(f.get("titulo") or "", f.get("descripcion") or "") for f in filas]


def test_hay_golden_set() -> None:
    assert len(_golden()) > 20


@pytest.mark.parametrize(("titulo", "descripcion"), _golden())
def test_las_categorias_no_alteran_lo_que_ven_los_fabricantes(
    titulo: str, descripcion: str
) -> None:
    solo_fabricantes = {
        tec
        for tec in FABRICANTES
        if (patron := patron_de_keywords(TECHNOLOGY_KEYWORDS[tec])).search(titulo)
        or patron.search(descripcion)
    }
    assert _detectadas(titulo, descripcion) & FABRICANTES == solo_fabricantes
