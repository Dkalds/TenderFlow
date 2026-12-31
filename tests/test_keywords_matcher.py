"""El matcher de keywords tolera la forma en que se escriben los títulos.

- El patrón casa sin tildes, en plural, con espacios de más, con guion o espacio y
  con el apóstrofo tipográfico, sin perder los límites de palabra.
- `matches_technology` y `matches_sap` devuelven la forma **canónica** de todas las
  keywords que aparecen: la puerta de PSCP compara con esa forma.
- El tier `rules` del clasificador compila por el mismo sitio.
- Cambiar el matcher cambia `filter_version`.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable

import pytest

import config.keywords as kw
import services.tecnologias_diccionario as diccionario
from config.keywords import (
    KEYWORDS_AMBIGUAS,
    KEYWORDS_DE_TRAMITACION,
    TECHNOLOGY_KEYWORDS,
    con_limites,
    etiquetas_con_senal_firme,
    patron_de_keywords,
    plegar,
)
from scraper import puerta_tecnologica
from scraper.connectors.pscp import (
    MOTIVO_ADMITIDA,
    MOTIVO_AMBIGUA_SIN_CPV_TI,
    MOTIVO_CPV_TI,
    MOTIVO_SIN_SENAL,
    senal_tecnologica,
)
from scraper.filters import matches_sap, matches_technology
from services.ml.classifier_pipeline import _augment_text, _keyword_fallback_score
from services.tech_signal import score_documents

pytestmark = pytest.mark.usefixtures("diccionario_semilla")


@pytest.mark.parametrize(
    ("keyword", "texto"),
    [
        # Sin tildes en el texto, o en la keyword.
        ("administración electrónica", "IMPLANTACION DE LA ADMINISTRACION ELECTRONICA"),
        ("administración electrónica", "Administracion electronica municipal"),
        ("gestió documental", "SERVEI DE GESTIO DOCUMENTAL"),
        ("historia clínica electrónica", "HISTORIA CLINICA ELECTRONICA"),
        ("migración", "MIGRACION DEL SISTEMA"),
        ("gestion documental", "Gestión documental"),
        # Plurales.
        ("firewall", "Adquisición de firewalls de nueva generación"),
        ("servidor", "Suministro de servidores para el CPD"),
        ("copia de seguridad", "Servicio de copias de seguridad"),
        ("sede electrónica", "Mantenimiento de las sedes electrónicas municipales"),
        ("gestión", "Gestiones varias"),
        # Espacios, guiones y apóstrofo tipográfico.
        ("copia de seguridad", "la copia  de\r\nseguridad"),
        ("económico-financiera", "económico financiera"),
        ("económico-financiera", "económico-financiera"),
        ("d'aplicacions", "desenvolupament d\u2019aplicacions"),
        # Un nombre de producto, en singular.
        ("concur", "Suministro de licencias SAP CONCUR para el Grupo RENFE"),
        ("migración sap", "MIGRACION  SAP AL NUEVO ENTORNO"),
        ("s/4hana", "Llicències SAP S/4HANA"),
        ("gis", "Plataforma GIS corporativa del Ayuntamiento"),
    ],
)
def test_el_patron_casa(keyword: str, texto: str) -> None:
    assert patron_de_keywords([keyword]).search(texto), (keyword, texto)


@pytest.mark.parametrize(
    ("keyword", "texto"),
    [
        # Límites de palabra.
        ("sap", "El proyecto desapareció del portal"),
        ("gis", "Registro de entrada"),
        ("erp", "Servicio de interpretación"),
        ("api", "Capital social"),
        ("sap", "Sapiencia"),
        # Un nombre de producto no tiene plural: «concurs» es concurso en catalán.
        ("concur", "Concurs de Castells de la Bisbal del Penedès"),
        ("concur", "Pagament Jurat Concurs Pedralbes_PR"),
        ("sap", "Saps com reciclar? Campanya de sensibilització"),
        ("oracle", "Els oracles de l'antiga Grècia: conferències"),
        ("licencias sap", "Licencias saps"),
        # La Gerencia de Informática de la Seguridad Social no es un SIG.
        ("gis", "Mantenimiento de sistemas de información de la GISS para el INSS"),
    ],
)
def test_el_patron_no_casa(keyword: str, texto: str) -> None:
    assert not patron_de_keywords([keyword]).search(texto), (keyword, texto)


@pytest.mark.parametrize(
    ("escrita", "vale_por"),
    [
        ("- sap", "sap"),
        (" .- sap -. ", "sap"),
        ("\u00b4sap", "sap"),
        ("- .net", ".net"),
        ("sap --- fi", "sap - fi"),
        ("sap\u00b7\u00b7fi", "sap - fi"),
        ("sap -.-.- fi", "sap -.- fi"),
    ],
)
def test_los_separadores_de_mas_no_cuentan(escrita: str, vale_por: str) -> None:
    assert con_limites(escrita) == con_limites(vale_por)


def test_una_racha_casa_con_cualquier_separador_pero_no_cruza_frases() -> None:
    patron = patron_de_keywords(["sap - fi"])
    casan = ("SAP - FI", "SAP FI", "SAP-FI", "SAP \u00b7 FI", "SAPFI", "SAP. Fi")
    assert [t for t in casan if patron.search(t)] == [
        "SAP - FI",
        "SAP FI",
        "SAP-FI",
        "SAP \u00b7 FI",
    ]


def test_una_keyword_sin_letras_ni_cifras_no_casa_con_nada() -> None:
    sueltas = ["--", " - ", "\uff9e", "\u0301", "_"]
    assert patron_de_keywords(sueltas).pattern == patron_de_keywords([]).pattern
    # El límite y la inicial salen de la keyword plegada, que es la que se busca.
    assert patron_de_keywords(["\uff9e[b", "\uff9e\\c", "sap"]).findall("sap [b \\c") == [
        "sap",
        "[b",
        "\\c",
    ]


def _alternancia_plana(keywords: Iterable[str]) -> re.Pattern[str]:
    """El patrón sin agrupar, de la keyword más larga a la más corta: la referencia."""
    ordenadas = sorted(dict.fromkeys(keywords), key=lambda k: len(plegar(k)), reverse=True)
    return re.compile("|".join(con_limites(k) for k in ordenadas), re.IGNORECASE)


class TestAgrupadoPorInicial:
    """Agrupar por inicial es solo velocidad: tiene que casar lo mismo, donde lo mismo."""

    def test_casa_en_las_mismas_posiciones_que_la_alternancia_plana(self) -> None:
        # Cada keyword de la semilla, tal cual, en mayúsculas sin tildes, en
        # plural y pegada a caracteres que tensan el límite de palabra o que
        # ``IGNORECASE`` iguala a una letra: la s larga, el signo kelvin y las
        # íes turcas con y sin punto.
        raros = "\u017f\u212a\u0130\u0131"
        semilla = [k for kws in TECHNOLOGY_KEYWORDS.values() for k in kws]
        texto = "".join(
            f"{k} {plegar(k).upper()}s, {k}{pegado}{k}{pegado}\n{k.replace(' ', chr(10))}."
            for k, pegado in zip(semilla, itertools.cycle(raros + "ñç_-./'"), strict=False)
        )
        texto += " \u017fap \u212aubernetes \u0130nteligencia artificial \u0131dm .NET asp.net"
        for label, keywords in TECHNOLOGY_KEYWORDS.items():
            esperado = [m.span() for m in _alternancia_plana(keywords).finditer(texto)]
            assert esperado, label
            assert [m.span() for m in patron_de_keywords(keywords).finditer(texto)] == esperado

    def test_mezcla_las_que_no_empiezan_por_letra(self) -> None:
        keywords = [".net", "asp.net", "c#", "ñandú", "nube", "çiutat", "365"]
        texto = "ASP.NET .NET x.net C# Nandu ÑANDÚ nubes Ciutat (365) c#a 365.net"
        spans = [m.span() for m in patron_de_keywords(keywords).finditer(texto)]
        assert spans == [m.span() for m in _alternancia_plana(keywords).finditer(texto)]
        assert len(spans) == 9  # todas menos `x.net` y `c#a`

    def test_respeta_la_caja_si_no_se_pide_ignorarla(self) -> None:
        patron = patron_de_keywords(["SQL", "sql server"], flags=0)
        assert patron.findall("SQL sql server sql Sql") == ["SQL", "sql server"]

    def test_un_solo_limite_de_palabra_para_todas(self) -> None:
        """Con un ``\\b`` por rama, puntuar un pliego costaba casi cinco veces más."""
        patron = patron_de_keywords(["sap", "hana", "oracle"]).pattern
        assert patron.count(r"\b") == 4  # el de apertura y el cierre de cada una


def _nfd(texto: str) -> str:
    """Como llega a menudo el texto de un PDF: la tilde como signo aparte."""
    return unicodedata.normalize("NFD", texto)


@pytest.mark.parametrize(
    ("texto", "label", "canonicas"),
    [
        (
            "SISTEMA DE GESTION ECONOMICO-FINANCIERA Y ADMINISTRACION ELECTRONICA",
            "ERP",
            {"sistema de gestión económico-financiera"},
        ),
        ("ADMINISTRACION ELECTRONICA", "ADMIN_ELECTRONICA", {"administración electrónica"}),
        (
            _nfd("Implantación de la administración electrónica"),
            "ADMIN_ELECTRONICA",
            {"administración electrónica"},
        ),
        ("Adquisición de firewalls de nueva generación", "CIBERSEGURIDAD", {"firewall"}),
        ("Suport SAP FI/CO i SAP MM", "SAP", {"sap", "sap fi/co", "sap mm"}),
    ],
    ids=["mayusculas-erp", "mayusculas-admin", "nfd", "plural", "todas-las-presentes"],
)
def test_matches_technology_devuelve_las_canonicas(
    texto: str, label: str, canonicas: set[str]
) -> None:
    _, por_tec = matches_technology(texto)
    assert canonicas <= set(por_tec[label])
    assert "firewalls" not in por_tec[label]


def test_matches_technology_no_repite_keywords() -> None:
    _, por_tec = matches_technology("SAP sap SAP", "mantenimiento SAP")
    assert por_tec["SAP"].count("sap") == 1


@pytest.mark.parametrize(
    "texto",
    [
        None,
        "anunci de felicitació a la Colla Castellera La Bisbal del Penedès "
        "amb motiu de la seva victòria en el concurs de castells",
    ],
    ids=["sin-texto", "concurso-en-catalan"],
)
def test_matches_technology_sin_senal(texto: str | None) -> None:
    assert matches_technology(texto, "") == (False, {})


def test_senal_de_pliegos_con_tildes_descompuestas() -> None:
    texto = _nfd("Implantación de la administración electrónica y del gestor de expedientes.")
    assert "ADMIN_ELECTRONICA" in score_documents([{"texto": texto, "tipo": "technical"}] * 2)


@pytest.mark.parametrize(
    ("texto", "canonicas"),
    [
        (_nfd("Migración SAP"), {"migración sap"}),
        ("MIGRACION SAP AL NUEVO ENTORNO", {"migración sap"}),
        ("Soporte SAP ERP", {"sap", "sap erp"}),
    ],
    ids=["nfd", "sin-tildes", "corta-y-larga"],
)
def test_matches_sap_devuelve_las_canonicas(texto: str, canonicas: set[str]) -> None:
    found, kws = matches_sap(texto)
    assert found
    assert canonicas <= set(kws)


def test_un_concurso_en_catalan_no_es_sap() -> None:
    assert matches_sap("Concurs de Castells de la Bisbal del Penedès") == (False, [])


# ── La puerta de PSCP compara con la forma canónica ─────────────────────────


@pytest.mark.parametrize(
    ("titulo", "cpv", "motivo", "tecnologias"),
    [
        # En la forma del texto («gestio») no estaría en `KEYWORDS_AMBIGUAS`.
        ("SISTEMA INTEGRAT DE GESTIO DE LA QUALITAT", "79132000-8", MOTIVO_AMBIGUA_SIN_CPV_TI, ()),
        ("Suport SAP FI/CO i SAP MM", "79411000-8", MOTIVO_ADMITIDA, ("SAP",)),
        ("Concurs de Castells de la Bisbal del Penedès", "79952100-3", MOTIVO_SIN_SENAL, ()),
        (
            "anunci de felicitació a la Colla Castellera La Bisbal del Penedès "
            "amb motiu de la seva victòria en el concurs de castells",
            "79341000-6",
            MOTIVO_SIN_SENAL,
            (),
        ),
        ("Pagament Jurat Concurs Pedralbes_PR", "71210000-3", MOTIVO_SIN_SENAL, ()),
        # Con CPV 72 la fila es TI, pero «concurs» no la hace SAP.
        ("Concurs de projectes per a la nova web", "72413000-8", MOTIVO_CPV_TI, ()),
        # «Concurs» sin la ese y partido por un guion de final de línea: `concur`
        # a secas es ambigua y necesita un CPV de software.
        (
            "Concur monòlegs alumnat escola Rec Comtal.Tr.Vella",
            "98300000-6",
            MOTIVO_AMBIGUA_SIN_CPV_TI,
            (),
        ),
        (
            "Servicios y suministros necesarios para el desarrollo de la activi-dad "
            "(exhibiciones, competiciones y concur-sos deportivos)",
            "92600000",
            MOTIVO_AMBIGUA_SIN_CPV_TI,
            (),
        ),
        # Concur nombrado sin «SAP», corroborado por el CPV.
        (
            "Servicio de desarrollo y configuración de dietas para viajes "
            "internacionales en la aplicación Concur.",
            "72267100",
            MOTIVO_ADMITIDA,
            ("SAP",),
        ),
        # CPV de ingeniería, pero `sap concur` no es ambigua.
        (
            "Servei d'implantació del mòdul de gestió de despeses de viatges "
            "SAP Concur Expenses i aprovisionament de les llicències",
            "71356200-0",
            MOTIVO_ADMITIDA,
            ("SAP",),
        ),
        # Si todo es ambiguo decide el CPV.
        (
            "Ampliació de la cabina de backup del CPD",
            "30233000-1",
            MOTIVO_ADMITIDA,
            ("CLOUD_INFRA",),
        ),
    ],
    ids=[
        "ambigua-sin-tildes",
        "sap-con-su-modulo",
        "concurso-castells",
        "concurso-felicitacion",
        "concurso-jurado",
        "concurso-de-software",
        "concur-monologos",
        "concur-partido",
        "concur-con-cpv",
        "sap-concur",
        "todo-ambiguo",
    ],
)
def test_puerta_pscp(titulo: str, cpv: str, motivo: str, tecnologias: tuple[str, ...]) -> None:
    senal = senal_tecnologica(titulo, cpv)
    assert (senal.motivo, senal.tecnologias) == (motivo, tecnologias)


def test_una_ambigua_no_anade_etiqueta_a_una_fila_con_senal_firme() -> None:
    """«mantenimiento correctivo» es la frase del contrato de ascensores:
    junto a `s/4hana` no convierte la fila en DESARROLLO."""
    senal = senal_tecnologica("Mantenimiento correctivo de la plataforma SAP S/4HANA", "72267000-4")
    assert senal.motivo == MOTIVO_ADMITIDA
    assert senal.tecnologias == ("SAP",)
    assert "mantenimiento correctivo" not in senal.keywords


_DESARROLLO = {"DESARROLLO": ["mantenimiento correctivo"]}


@pytest.mark.parametrize(
    ("coincidencias", "cpv_ti", "esperado"),
    [
        ({"SAP": ["s/4hana", "sap"], **_DESARROLLO}, False, {"SAP": ["s/4hana", "sap"]}),
        (
            {"CLOUD_INFRA": ["cpd", "backup"], "CRM": ["crm"]},
            False,
            {"CLOUD_INFRA": ["cpd", "backup"], "CRM": ["crm"]},
        ),
        ({"SAP": ["sap"], "ERP": ["erp"], **_DESARROLLO}, False, {"ERP": ["erp"]}),
        (
            {"SAP": ["sap"], "ERP": ["erp"], **_DESARROLLO},
            True,
            {"SAP": ["sap"], "ERP": ["erp"]},
        ),
        # «CRM SAP» conserva las dos: volver firme `sap` no tira `crm`.
        ({"SAP": ["sap"], "CRM": ["crm"]}, True, {"SAP": ["sap"], "CRM": ["crm"]}),
    ],
    ids=[
        "cae-la-que-solo-sostiene-una-ambigua",
        "todas-ambiguas",
        "sap-a-secas-cae-sin-cpv",
        "con-cpv-de-ti-solo-sap-se-queda",
        "todas-ambiguas-con-cpv-de-ti",
    ],
)
def test_etiquetas_con_senal_firme(
    coincidencias: dict[str, list[str]], cpv_ti: bool, esperado: dict[str, list[str]]
) -> None:
    assert etiquetas_con_senal_firme(coincidencias, cpv_ti=cpv_ti) == esperado


def test_las_ambiguas_viven_en_config() -> None:
    """`services/` las necesita y no puede importar de `scraper/`."""
    assert puerta_tecnologica.KEYWORDS_AMBIGUAS is KEYWORDS_AMBIGUAS


def test_la_tramitacion_esta_en_la_semilla_y_no_decide_la_ingesta() -> None:
    """En el título, «Esquema Nacional de Seguridad» es ciberseguridad: el
    vocabulario de tramitación solo es ambiguo en los pliegos."""
    semilla = {k.casefold() for kws in TECHNOLOGY_KEYWORDS.values() for k in kws}
    assert semilla >= KEYWORDS_DE_TRAMITACION
    assert not KEYWORDS_DE_TRAMITACION & KEYWORDS_AMBIGUAS


_CPD = ["cpd", "kubernetes"]


@pytest.mark.parametrize(
    ("texto", "keywords", "score"),
    [
        (
            "SISTEMA DE GESTION ECONOMICO-FINANCIERA",
            ["sistema de gestión económico-financiera", "erp"],
            0.5,
        ),
        # Con un `\b…\b` propio del tier, `.net` no podría casar nunca.
        ("Desarrollo en plataforma .NET", [".net"], 1.0),
        # Mismo criterio que la puerta: «cpd» a secas es la limpieza de la sala.
        (_augment_text("Limpieza de la sala del CPD", cpv="90910000"), _CPD, 0.0),
        ("Limpieza de la sala del CPD", _CPD, 0.0),
        (_augment_text("Ampliación del CPD", cpv="72000000"), _CPD, 0.5),
        ("CPD con Kubernetes", _CPD, 1.0),
    ],
    ids=["sin-tildes", "punto-net", "cpv-ajeno", "sin-cpv", "cpv-ti", "con-una-firme"],
)
def test_tier_rules_del_clasificador(texto: str, keywords: list[str], score: float) -> None:
    assert _keyword_fallback_score(texto, keywords) == score


def test_cambiar_el_matcher_cambia_filter_version(monkeypatch: pytest.MonkeyPatch) -> None:
    antes = diccionario._hash_de(diccionario.semilla())
    monkeypatch.setattr(kw, "VERSION_MATCHER", "otra-version", raising=False)
    assert diccionario._hash_de(diccionario.semilla()) != antes
