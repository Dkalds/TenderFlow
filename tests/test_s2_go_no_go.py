"""Contraste ficha × capacidad: golden y reglas que lo sostienen.

El golden (``tests/fixtures/golden_go_no_go.jsonl``) está escrito a mano: fija
el veredicto que un humano espera por familia en diez fichas sintéticas.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from services.go_no_go import evaluate
from shared.dto import CondicionesOficiales, OrganizationCapabilities
from tests.go_no_go_comun import familia, ficha, hecho

_GOLDEN = Path(__file__).parent / "fixtures" / "golden_go_no_go.jsonl"
_CASOS = [
    json.loads(linea) for linea in _GOLDEN.read_text(encoding="utf-8").splitlines() if linea.strip()
]


def _evaluar(
    facts: dict[str, Any] | None,
    *,
    plazo: date | None = None,
    hoy: str = "2026-11-02",
    oficiales: CondicionesOficiales | None = None,
    **perfil: Any,
) -> Any:
    """El checklist de esos hechos (``None``: sin ficha) contra el perfil declarado."""
    return evaluate(
        licitacion_id="EXP-1",
        organization_id=3,
        record=None if facts is None else ficha(facts),
        capabilities=OrganizationCapabilities.model_validate(perfil),
        hoy=date.fromisoformat(hoy),
        fecha_presentacion=plazo,
        oficiales=oficiales,
    )


def test_el_golden_tiene_diez_casos() -> None:
    assert len(_CASOS) == 10


@pytest.mark.parametrize("caso", _CASOS, ids=lambda c: str(c["caso"]))
def test_golden_veredicto_por_familia(caso: dict[str, Any]) -> None:
    checklist = _evaluar(caso["facts"], hoy=caso["hoy"], **caso["capabilities"])

    obtenido = {familia.familia: familia.veredicto for familia in checklist.familias}
    assert obtenido == caso["esperado"], caso.get("nota", "")
    assert set(obtenido) == {
        "certifications",
        "economic_solvency",
        "technical_solvency",
        "team_requirements",
    }
    # Ningún «cumple» sin evidencia que lo sostenga.
    items = [item for familia in checklist.familias for item in familia.items]
    assert [i.requisito for i in items if i.veredicto == "cumple" and not i.evidencia] == []


def test_sin_ficha_las_cuatro_familias_son_desconocido() -> None:
    """La capacidad declarada no basta: no hay hecho que contrastar."""
    checklist = _evaluar(None, facturacion=[{"ejercicio": 2025, "importe_eur": 5_000_000}])
    assert {f.veredicto for f in checklist.familias} == {"desconocido"}
    assert checklist.ficha_estado is None
    assert checklist.extraction_version is None


def test_una_ficha_sin_hechos_solo_trae_el_aviso_de_cada_familia() -> None:
    """El aviso de familia vacía es un ítem, pero no un requisito del pliego."""
    checklist = _evaluar({})
    # Un veredicto sin decir sobre qué ficha se calculó no se puede auditar.
    assert checklist.extraction_version == "v3"
    assert checklist.ficha_actualizada == "2026-09-01T00:00:00+00:00"
    assert checklist.ficha_estado == "extracted"

    assert all(familia.sin_hechos for familia in checklist.familias)
    assert (checklist.requisitos_extraidos, checklist.desconocido_extraidos) == (0, 0)
    assert checklist.total_requisitos == checklist.desconocido == len(checklist.familias)
    assert checklist.total_requisitos == sum(len(f.items) for f in checklist.familias)
    assert checklist.cumple + checklist.no_cumple == 0


_EQUIPO = {
    "team_requirements": [
        hecho("Jefe de proyecto con 3 años", role="Jefe de proyecto", minimum_years=3),
        hecho("Arquitecto con 10 años", role="Arquitecto", minimum_years=10),
    ]
}


def test_familia_se_queda_con_el_peor_veredicto() -> None:
    """Un requisito incumplido no se diluye con otro que sí se cumple."""
    checklist = _evaluar(
        _EQUIPO,
        perfiles_equipo=[
            {"rol": "Jefe de proyecto", "anios": 9, "cantidad": 1},
            {"rol": "Arquitecto", "anios": 2, "cantidad": 1},
        ],
    )
    equipo = familia(checklist, "team_requirements")
    assert equipo.veredicto == "no_cumple"
    assert {item.veredicto for item in equipo.items} == {"cumple", "no_cumple"}


def test_los_extraidos_cuentan_solo_las_familias_con_hechos() -> None:
    checklist = _evaluar(_EQUIPO)
    equipo = familia(checklist, "team_requirements")
    assert [f.familia for f in checklist.familias if f.sin_hechos] == [
        "certifications",
        "economic_solvency",
        "technical_solvency",
    ]
    assert checklist.requisitos_extraidos == len(equipo.items) == 2
    assert checklist.desconocido_extraidos == sum(
        1 for item in equipo.items if item.veredicto == "desconocido"
    )


def _certificacion(pedida: str, *declaradas: dict[str, Any], **kwargs: Any) -> Any:
    """El ítem de una certificación pedida, con esas declaradas."""
    pedido = {"certifications": [hecho(pedida, name=pedida, scope="company")]}
    checklist = _evaluar(pedido, certificaciones=list(declaradas), **kwargs)
    certificaciones = familia(checklist, "certifications")
    (item,) = certificaciones.items
    assert certificaciones.veredicto == item.veredicto
    return item


def test_solo_papeleo_administrativo_no_es_haber_declarado_certificaciones() -> None:
    """Quien solo declaró la AEAT no ha dicho nada de su ISO: el checklist no
    puede castigar a quien rellenó otra familia."""
    aeat = {"nombre": "Certificado AEAT", "tipo": "corriente_aeat", "vigente_hasta": "2027-01-31"}
    assert _certificacion("ISO/IEC 27001", aeat).veredicto == "desconocido"


def test_un_documento_administrativo_que_el_pliego_pide_si_cuenta() -> None:
    nombre = "Clasificación empresarial grupo V"
    item = _certificacion(
        nombre,
        {"nombre": nombre, "tipo": "clasificacion_empresarial", "vigente_hasta": "2027-06-30"},
    )
    assert item.veredicto == "cumple"
    assert item.evidencia


_PLAZO = date(2026, 11, 20)


def _iso_hasta(vigente_hasta: str) -> dict[str, Any]:
    return {
        "nombre": "ISO/IEC 27001",
        "tipo": "certificacion_tecnica",
        "vigente_hasta": vigente_hasta,
    }


def test_una_certificacion_que_caduca_antes_del_plazo_no_cumple() -> None:
    """CU-06 — Vigente hoy, caducada el día que se presenta la oferta: la solvencia se
    acredita a la fecha límite (art. 140.4 LCSP), y el motivo dice las dos fechas
    para que se pueda renovar a tiempo."""
    item = _certificacion("ISO/IEC 27001", _iso_hasta("2026-11-10"), plazo=_PLAZO)
    assert item.veredicto == "no_cumple"
    assert "2026-11-10" in item.motivo and "2026-11-20" in item.motivo
    assert item.evidencia


@pytest.mark.parametrize(
    ("vigente_hasta", "plazo"),
    # El día del plazo todavía está vigente; sin plazo conocido se juzga contra hoy.
    [("2026-11-20", _PLAZO), ("2026-11-10", None)],
    ids=["cubre_el_plazo", "sin_plazo_conocido"],
)
def test_una_certificacion_vigente_en_su_fecha_cumple(
    vigente_hasta: str, plazo: date | None
) -> None:
    item = _certificacion("ISO/IEC 27001", _iso_hasta(vigente_hasta), plazo=plazo)
    assert item.veredicto == "cumple"


_ISO_CADUCADA = {"nombre": "ISO 27001", "vigente_hasta": "2025-01-31"}
_ISO_RENOVADA = {"nombre": "ISO 27001:2022", "vigente_hasta": "2028-01-31"}
_ISO_SIN_FECHA = {"nombre": "ISO 27001 (AENOR)", "vigente_hasta": None}
_ISO_LARGA = {"nombre": "UNE-EN ISO/IEC 27001:2022", "vigente_hasta": "2028-01-31"}
_OTRA_NORMA = {"nombre": "ISO 27017", "vigente_hasta": "2030-01-31"}
_LAS_DOS = {"nombre": "ISO 27001 y 27017", "vigente_hasta": "2026-11-10"}
_ENS_A_SECAS = {"nombre": "ENS", "vigente_hasta": None}
_ENS_CADUCADO = {"nombre": "ENS", "vigente_hasta": "2025-01-31"}
_ENS_CON_SU_NOMBRE = {"nombre": "Esquema Nacional de Seguridad", "vigente_hasta": None}
_ENS_ALTA = {"nombre": "ENS, categoría alta", "vigente_hasta": "2028-01-31"}


@pytest.mark.parametrize(
    ("pedida", "declaradas", "veredicto", "gana"),
    [
        # La caducada, declarada antes o después, no tapa a la que la renovó.
        ("ISO 27001", (_ISO_CADUCADA, _ISO_RENOVADA), "cumple", "ISO 27001:2022"),
        ("ISO 27001", (_ISO_RENOVADA, _ISO_CADUCADA), "cumple", "ISO 27001:2022"),
        # Sin fecha se lee como vigente, así que cuenta como la más lejana.
        ("ISO 27001", (_ISO_CADUCADA, _ISO_SIN_FECHA), "cumple", "ISO 27001 (AENOR)"),
        # Dos normas: hacen falta las dos.
        ("ISO 27001 e ISO 27017", ({"nombre": "ISO 27001"}, _OTRA_NORMA), "cumple", "ISO 27001"),
        # Otra norma vigente no acredita la caducada.
        ("ISO 27001 e ISO 27017", (_ISO_CADUCADA, _OTRA_NORMA), "no_cumple", "ISO 27001"),
        ("ISO 27001", (_ISO_CADUCADA, _OTRA_NORMA), "no_cumple", "ISO 27001"),
        # Renovada con otra redacción de la misma norma.
        ("ISO 27001", (_ISO_CADUCADA, _ISO_LARGA), "cumple", _ISO_LARGA["nombre"]),
        # Pide dos: con una falta la otra, y con las dos se cumple.
        ("ISO 27001 e ISO 27017", (_ISO_RENOVADA,), "no_cumple", "ISO 27001:2022"),
        ("ISO 27001 y 27017", (_ISO_LARGA,), "no_cumple", _ISO_LARGA["nombre"]),
        ("ISO 27001 y 27017", (_ISO_LARGA, _OTRA_NORMA), "cumple", _OTRA_NORMA["nombre"]),
        ("ISO 27001 o 27017", (_ISO_LARGA,), "cumple", _ISO_LARGA["nombre"]),
        # Lo que se puede leer de dos maneras, o un ENS sin categoría, se mira a mano.
        ("ISO 27001 y 27017 o EMAS", (_ISO_RENOVADA,), "desconocido", "ISO 27001:2022"),
        ("ENS / ISO 27001", (_ISO_RENOVADA,), "desconocido", "ISO 27001:2022"),
        ("ISO 27001 y ENS alto", (_ISO_RENOVADA, _ENS_A_SECAS), "desconocido", "ENS"),
        # El que cubre las dos y caduca antes del plazo no tapa a los sueltos vigentes.
        ("ISO 27001 y 27017", (_LAS_DOS, _ISO_LARGA, _OTRA_NORMA), "cumple", "ISO 27017"),
        # Un ENS sin su categoría no tapa a quien la dice.
        ("ENS categoría ALTA", (_ENS_A_SECAS, _ENS_ALTA), "cumple", _ENS_ALTA["nombre"]),
        # Y solo, no dice si llega a la que se pide, con sus siglas o con su nombre.
        ("ENS categoría ALTA", (_ENS_A_SECAS,), "desconocido", "ENS"),
        ("ENS categoría ALTA", (_ENS_CON_SU_NOMBRE,), "desconocido", _ENS_CON_SU_NOMBRE["nombre"]),
        ("Esquema Nacional de Seguridad, nivel alto", (_ENS_A_SECAS,), "desconocido", "ENS"),
        (
            "Esquema Nacional de Seguridad, nivel alto",
            (_ENS_CON_SU_NOMBRE,),
            "desconocido",
            _ENS_CON_SU_NOMBRE["nombre"],
        ),
        (
            "ISO 27001 o ENS alto",
            (_ENS_CON_SU_NOMBRE,),
            "desconocido",
            _ENS_CON_SU_NOMBRE["nombre"],
        ),
        ("ENS", (_ENS_CON_SU_NOMBRE,), "cumple", _ENS_CON_SU_NOMBRE["nombre"]),
        # Si además falta otra norma, la categoría da igual.
        ("ISO 27001 y ENS alto", (_ENS_A_SECAS,), "no_cumple", "ENS"),
        # Uno caducado con otra redacción no tapa al vigente.
        (
            "ENS categoría ALTA",
            (_ENS_CADUCADO, _ENS_CON_SU_NOMBRE),
            "desconocido",
            _ENS_CON_SU_NOMBRE["nombre"],
        ),
        # Ni a los que cubren cada uno una norma.
        (
            "ISO 27001 y ENS alto",
            (_ENS_CADUCADO, _ENS_CON_SU_NOMBRE, _ISO_LARGA),
            "desconocido",
            _ISO_LARGA["nombre"],
        ),
        (
            "ISO 27001 y ENS alto",
            (_ISO_CADUCADA, _ISO_LARGA, _ENS_A_SECAS),
            "desconocido",
            "ENS",
        ),
        (
            "ENS nivel medio / ISO 27001",
            ({**_ENS_CON_SU_NOMBRE, "vigente_hasta": "2025-01-31"}, _ENS_ALTA),
            "desconocido",
            _ENS_ALTA["nombre"],
        ),
        # Si no queda claro que haga falta la caducada, tampoco descarta.
        ("ISO 27001 / ISO 27017", (_ISO_CADUCADA, _OTRA_NORMA), "desconocido", "ISO 27017"),
        ("ISO 27001, 9001 o 27017", (_ISO_CADUCADA, _OTRA_NORMA), "desconocido", "ISO 27017"),
        ("Al menos 1: ISO 27001, 27017", (_ISO_CADUCADA, _OTRA_NORMA), "desconocido", "ISO 27017"),
    ],
)
def test_varias_certificaciones_para_el_mismo_requisito(
    pedida: str, declaradas: tuple[dict[str, Any], ...], veredicto: str, gana: str | None
) -> None:
    item = _certificacion(pedida, *declaradas, plazo=_PLAZO)
    assert (item.veredicto, item.dato_organizacion) == (veredicto, gana)


@pytest.mark.parametrize(
    ("pedida", "declarada", "falta"),
    [
        ("ENS categoría ALTA", _ENS_CON_SU_NOMBRE, True),
        # Dudas del pliego: declarar más no las resuelve.
        (
            "ENS nivel medio en el lote 1 y nivel alto en el lote 2",
            {"nombre": "ENS media", "vigente_hasta": None},
            False,
        ),
        ("ENS / ISO 27001", _ISO_RENOVADA, False),
        ("ENS categoría ALTA", _ENS_ALTA, False),
    ],
)
def test_la_categoria_del_ens_la_completa_la_empresa(
    pedida: str, declarada: dict[str, Any], falta: bool
) -> None:
    item = _certificacion(pedida, declarada, plazo=_PLAZO)
    assert item.falta_declarar is falta
    assert ("Falta la categoría del ENS declarado." in item.motivo) is falta


@pytest.mark.parametrize(
    "pedida",
    [
        "Cada una de las siguientes: ISO 9001, ISO 27001 o ENS",
        "Al menos dos de las siguientes: ISO 9001, ISO 27001 o ENS",
        "Al menos una de las siguientes: ISO 9001, además de ISO 27001 o ENS",
        "Una de las siguientes: ISO 9001, ISO 14001, ENS, siendo este último obligatorio",
        "Al menos una de las siguientes: ISO 9001 (lote 1), ISO 27001 o ENS (lote 2)",
        "ISO 9001 o ENS, según el lote al que se licite",
        "ISO 9001 o equivalente, como el ENS",
        "ISO 9001, ISO 27001, ENS (a elección del licitador)",
        "ISO 9001 / ENS",
    ],
)
def test_si_no_queda_claro_que_baste_una_no_hay_veredicto(pedida: str) -> None:
    assert _certificacion(pedida, {"nombre": "ISO 9001"}).veredicto == "desconocido"
    # Tampoco consta que la caducada haga falta.
    caducada = {"nombre": "ISO 9001", "vigente_hasta": "2025-01-31"}
    assert _certificacion(pedida, caducada, {"nombre": "ENS"}).veredicto == "desconocido"


@pytest.mark.parametrize(
    ("pedida", "alcanza", "se_queda_corta"),
    [
        ("ENS categoría MITJANA o superior", "ENS categoría media", "ENS categoría básica"),
        ("ENS nivell mínim mitjà", "ENS medio", "ENS básico"),
        ("ENS nivell ALT", "ENS nivel alto", "ENS nivel mitjà"),
        ("Certificació de l'Esquema Nacional de Seguretat, nivell alt", "ENS alto", "ENS bàsic"),
        ("ENS maila ertaina", "ENS erdi maila", "ENS oinarrizkoa"),
        ("ENS goi maila", "ENS alto", "ENS erdi maila"),
    ],
)
def test_la_categoria_del_ens_se_lee_tambien_en_catalan_y_en_euskera(
    pedida: str, alcanza: str, se_queda_corta: str
) -> None:
    assert _certificacion(pedida, {"nombre": alcanza}).veredicto == "cumple"
    assert _certificacion(pedida, {"nombre": se_queda_corta}).veredicto == "no_cumple"


@pytest.mark.parametrize(
    ("exige", "gana"),
    [
        ({"minimum_years": 8}, "Consultor SAP sénior"),
        # El sénior es uno solo: la cantidad la cubre el perfil genérico.
        ({"minimum_years": 2, "quantity": 3}, "Consultor SAP"),
    ],
)
def test_un_perfil_no_tapa_al_que_si_cubre_el_requisito(exige: dict[str, int], gana: str) -> None:
    cita = f"{exige.get('quantity', 1)} consultores SAP con {exige['minimum_years']} años"
    checklist = _evaluar(
        {"team_requirements": [hecho("SAP", cita=cita, role="Consultor SAP", **exige)]},
        perfiles_equipo=[
            {"rol": "Consultor SAP", "anios": 3, "cantidad": 5},
            {"rol": "Consultor SAP sénior", "anios": 12, "cantidad": 1},
        ],
    )
    (item,) = familia(checklist, "team_requirements").items
    assert item.veredicto == "cumple"
    assert item.dato_organizacion.startswith(f"{gana}:")


@pytest.mark.parametrize(
    ("declaradas", "veredicto"),
    [(2, "no_cumple"), (3, "cumple")],
    ids=["falta-una-persona", "las-justas"],
)
def test_el_equipo_tiene_que_llegar_al_numero_de_personas(declaradas: int, veredicto: str) -> None:
    """Con la experiencia de sobra, faltar gente también deja fuera."""
    texto = "Tres consultores SAP con dos años"
    pedido = hecho(texto, role="Consultor SAP", quantity=3, minimum_years=2)
    checklist = _evaluar(
        {"team_requirements": [pedido]},
        perfiles_equipo=[{"rol": "Consultor SAP", "anios": 5, "cantidad": declaradas}],
    )
    (item,) = familia(checklist, "team_requirements").items
    assert item.veredicto == veredicto
    if veredicto == "no_cumple":
        assert item.motivo == "El pliego exige 3 personas y la plantilla declara 2."
        assert item.dato_organizacion == "Consultor SAP: 2 personas, 5 años"


# ── Sin la cifra en la cita no hay veredicto ────────────────────────────────

_VOLUMEN = "Volumen anual de negocios de al menos 1.500.000 euros"
_SERVICIOS = "Servicios similares por importe de 1,5 millones de euros"
_CONSULTORES = "Cuatro consultores SAP con diez años de experiencia"
_CON_ANOS = "Consultores SAP con diez años de experiencia"
_CATALAN = "Quatre consultors SAP amb deu anys d'experiència"


def _con_cita(nombre: str, requisito: dict[str, Any]) -> Any:
    """El ítem de ese requisito para quien declara 5 años, 3 personas y 200.000 euros."""
    checklist = _evaluar(
        {nombre: [requisito]},
        facturacion=[{"ejercicio": 2025, "importe_eur": 200_000}],
        referencias=[{"organo": "SEPE", "anio": 2025, "importe_eur": 200_000, "tecnologia": "SAP"}],
        perfiles_equipo=[{"rol": "Consultor SAP", "anios": 5, "cantidad": 3}],
        certificaciones=[{"nombre": "ISO 9001"}],
    )
    (item,) = familia(checklist, nombre).items
    return item


@pytest.mark.parametrize(
    ("nombre", "requisito"),
    [
        ("economic_solvency", hecho("Volumen", cita=_VOLUMEN, amount_eur=150_000)),
        ("economic_solvency", hecho("Volumen", cita="según el cuadro", amount_eur=9_000_000)),
        ("technical_solvency", hecho("Servicios por 150.000 euros", cita=_SERVICIOS)),
        # El requisito no dice el importe que su cita sí exige.
        *(
            ("technical_solvency", hecho("Servicios de SAP", cita=cita))
            for cita in (
                _SERVICIOS,
                "contratos SAP por importe mínimo de medio millón de euros",
                "contratos SAP por un cuarto de millón de euros",
                "contractes SAP per un import de mig milió d'euros",
                "contratos SAP por importe de 2 millóns de euros",
                "SAP kontratuak, gutxienez 500.000 euroko zenbatekoa",
                "SAP kontratuak, milioi erdi euroko zenbatekoa",
            )
        ),
    ],
)
def test_una_cifra_que_no_esta_en_la_cita_no_da_veredicto(
    nombre: str, requisito: dict[str, Any]
) -> None:
    item = _con_cita(nombre, requisito)
    assert item.veredicto == "desconocido"
    assert "cita" in item.motivo


@pytest.mark.parametrize(
    ("cita", "leido"),
    [
        (_CONSULTORES, {"minimum_years": 2}),
        (_CON_ANOS, {"minimum_years": 3}),
        (_CON_ANOS, {}),
        (_CONSULTORES, {"quantity": 2, "minimum_years": 10}),
        # Diez son los años, no las personas.
        ("Consultores SAP con cinco años", {"quantity": 5, "minimum_years": 5}),
        # No decir cuántos es decir uno, salvo que la cita diga otra cantidad.
        ("Cuatro consultores SAP", {"quantity": 1}),
        ("Cuatro consultores SAP", {}),
        ("Consultores SAP:4", {"quantity": 1}),
        ("Cuatro consultores SAP con una certificación", {"quantity": 1}),
        (_CATALAN, {"quantity": 1}),
        ("Consultors SAP amb deu anys d'experiència", {}),
        ("Consultor SAP amb 10 anys i mig d'experiència", {}),
        ("Consultor SAP con 10 anos de experiencia", {}),
        ("1 consultor SAP con 10 o más años de experiencia", {"quantity": 1}),
        ("1 consultor SAP amb 10 o més anys d'experiència", {"quantity": 1}),
        ("1 consultor SAP, 10+ años de experiencia", {"quantity": 1}),
        ("Consultor SAP con año y medio de experiencia", {}),
        ("SAP aholkularia, gutxienez 10 urteko esperientziarekin", {"quantity": 1}),
        ("SAP aholkularia, 120 hilabeteko esperientzia", {}),
        ("SAP aholkularia, hiru urteko esperientzia", {}),
        ("SAP aholkularia, bi urteko esperientzia", {}),
        ("SAP aholkularia, urte bateko esperientzia", {}),
        ("Bi aholkulari SAP", {"quantity": 1}),
    ],
)
def test_el_equipo_no_cumple_con_una_cifra_que_la_cita_no_respalda(
    cita: str, leido: dict[str, int]
) -> None:
    item = _con_cita("team_requirements", hecho("C", cita=cita, role="Consultor SAP", **leido))
    assert item.veredicto == ("no_cumple" if leido.get("minimum_years") == 10 else "desconocido")
    assert "cita" in item.motivo or item.veredicto == "no_cumple"


@pytest.mark.parametrize(
    "cita",
    [
        "un consultor SAP",
        "Consultor SAP S/4HANA certificado en ISO 27001",
        "1 consultor SAP y 4 programadores",
        "Lote 2: consultor SAP a jornada completa de 40 horas",
        "consultor SAP con experiencia en los últimos tres años",
        "consultor de SAP ERP 6.0 en los tres últimos ejercicios",
        "Consultor SAP con certificación ITIL 4",
        "Consultor SAP, con Grado de 240 ECTS",
        "Consultor BI y SAP",
        "SAP aholkularia, azken 5 urteetan",
    ],
)
def test_una_persona_vale_si_la_cita_no_dice_otra_cantidad(cita: str) -> None:
    pedido = hecho("C", cita=cita, role="Consultor SAP", quantity=1)
    assert _con_cita("team_requirements", pedido).veredicto == "cumple"


@pytest.mark.parametrize(
    ("cita", "anos", "veredicto"),
    [
        # «Media» y «medio» pueden empezar otra cosa.
        ("Consultor SAP con 5 años y media docena de proyectos", 5, "cumple"),
        ("Consultor SAP con 5 años y medio rural", 5, "cumple"),
        ("Consultor SAP con 5 años y media anual de proyectos", 5, "cumple"),
        ("Consultor SAP con 5 años y medio de experiencia", 5.5, "no_cumple"),
        ("Consultor SAP con 5 años y medio acreditados", 5.5, "no_cumple"),
        # La cita pide medio año más de lo leído.
        ("Consultor SAP con 5 años y medio de experiencia", 5, "desconocido"),
        ("Consultor SAP con 5 años y medio continuado", 5, "desconocido"),
        # Lo que sigue no aclara si la mitad se suma: ni se cumple ni se incumple.
        ("Consultor SAP con 5 años y media mínimo", 5, "desconocido"),
        ("Consultor SAP con 5 años y media experiencia", 5, "desconocido"),
        ("Consultor SAP con experiencia de 5 años y media acreditada", 5, "desconocido"),
        ("Consultor SAP amb 5 anys i mitja acreditada", 5, "desconocido"),
        # Y aquí es otra cosa.
        ("Consultor SAP con 5 años y media jornada", 5, "cumple"),
        ("Consultor SAP amb 5 anys i mitja jornada", 5, "cumple"),
        ("Consultor SAP con 5 años de experiencia y media acreditada", 5, "cumple"),
    ],
)
def test_la_mitad_solo_suma_si_lo_que_sigue_lo_admite(
    cita: str, anos: float, veredicto: str
) -> None:
    pedido = hecho("C", cita=cita, role="Consultor SAP", minimum_years=anos)
    assert _con_cita("team_requirements", pedido).veredicto == veredicto


def test_no_se_afirma_que_una_cifra_sean_personas() -> None:
    cita = "Consultor SAP con tres proyectos similares"
    item = _con_cita("team_requirements", hecho("C", cita=cita, role="Consultor SAP"))
    assert item.veredicto == "desconocido"
    assert "quizá el número de personas" in item.motivo


def test_quitado_lo_que_la_cita_contradice_se_contrasta_con_lo_que_dice() -> None:
    volumen = _con_cita("economic_solvency", hecho("Volumen de 150.000 euros", cita=_VOLUMEN))
    assert (volumen.requisito, volumen.veredicto) == (_VOLUMEN, "no_cumple")
    dos = "certificados ISO 9001 e ISO 14001"
    norma = _con_cita("certifications", hecho("Norma", cita=dos, name="ISO 27001"))
    assert (norma.requisito, norma.veredicto) == (dos, "no_cumple")


@pytest.mark.parametrize(
    "cita",
    [
        "al menos 200 000 €",
        "al menos 0,2 millones de euros",
        "doscientos mil euros",
        "ejercicio 2025 por doscientos mil euros",
        "Volumen anual exigido: 200.000",
        "al menos 0'2 millones de euros",
        "al menos 200\u00b4000 €",
        "volum de dos-cents mil euros",
        "polo menos 0,2 millóns de euros",
        "gutxienez 200.000 euroko negozio-bolumena",
        "gutxienez 200 mila euro",
    ],
)
def test_la_cifra_vale_como_la_escriba_el_pliego(cita: str) -> None:
    for factura, veredicto in ((200_000, "cumple"), (199_000, "no_cumple")):
        checklist = _evaluar(
            {"economic_solvency": [hecho("Volumen", cita=cita, amount_eur=200_000)]},
            facturacion=[{"ejercicio": 2025, "importe_eur": factura}],
        )
        assert familia(checklist, "economic_solvency").veredicto == veredicto


@pytest.mark.parametrize(
    ("cita", "importe"),
    [
        ("Volumen anual de negocios por cien mil euros", 100_000),
        ("Volumen anual de negocios por ciento cincuenta mil euros", 150_000),
        ("Volumen en 2025 por ciento veinticinco mil euros", 125_000),
        ("Volumen anual de negocios por cien millones de euros", 100_000_000),
        ("Volum anual de negocis per cent mil euros", 100_000),
    ],
)
def test_por_cien_mil_es_un_importe_y_no_un_porcentaje(cita: str, importe: int) -> None:
    for factura, veredicto in ((importe, "cumple"), (importe - 1000, "no_cumple")):
        checklist = _evaluar(
            {"economic_solvency": [hecho("Volumen", cita=cita, amount_eur=importe)]},
            facturacion=[{"ejercicio": 2025, "importe_eur": factura}],
        )
        assert familia(checklist, "economic_solvency").veredicto == veredicto


@pytest.mark.parametrize(
    ("texto", "veredicto"),
    [
        ("Seguro de responsabilidad civil por 150.000 euros", "desconocido"),
        ("Patrimonio neto de al menos 150.000 euros", "desconocido"),
        ("Pòlissa per un import de 150.000 euros", "desconocido"),
        ("Fons propis mínims de 150.000 €", "desconocido"),
        ("Seguro de responsabilidade civil de 150.000 €", "desconocido"),
        ("Erantzukizun zibileko asegurua: 150.000 €", "desconocido"),
        ("Ondare garbia, gutxienez 150.000 €", "desconocido"),
        ("Fakturazioa 150.000 €, edo asegurua", "cumple"),
        ("Volumen de negocios de 150.000 euros, o seguro de responsabilidad civil", "cumple"),
        ("Acreditar al menos 150.000 euros", "cumple"),
    ],
)
def test_solo_el_volumen_de_negocios_se_mide_con_la_facturacion(texto: str, veredicto: str) -> None:
    checklist = _evaluar(
        {"economic_solvency": [hecho(texto, amount_eur=150_000)]},
        facturacion=[{"ejercicio": 2025, "importe_eur": 200_000}],
    )
    assert familia(checklist, "economic_solvency").veredicto == veredicto


# ── Solvencia técnica acumulada anual (art. 90.1.a LCSP) ────────────────────


def _solvencia_tecnica(umbral: str, *referencias: tuple[str, int, int]) -> Any:
    texto = f"Servicios similares por importe igual o superior a {umbral} EUR."
    checklist = _evaluar(
        {"technical_solvency": [hecho(texto)]},
        referencias=[
            {"organo": organo, "anio": anio, "importe_eur": importe}
            for organo, anio, importe in referencias
        ],
    )
    (item,) = familia(checklist, "technical_solvency").items
    return item


def test_solvencia_tecnica_suma_las_referencias_del_mismo_anio() -> None:
    item = _solvencia_tecnica(
        "500.000",
        ("Ayuntamiento A", 2025, 200_000),
        ("Diputación B", 2025, 200_000),
        ("Consejería C", 2025, 200_000),
        ("Ministerio D", 2024, 300_000),
    )
    assert item.veredicto == "cumple"
    assert "2025" in item.motivo and "600.000 €" in item.motivo
    assert "3 contratos en 2025" in item.dato_organizacion


def test_solvencia_tecnica_excluye_referencias_anteriores_a_tres_anios() -> None:
    item = _solvencia_tecnica("300.000", ("SEPE", 2020, 900_000))
    assert item.veredicto == "no_cumple"
    assert "últimos tres años" in item.motivo


# ── Clasificación empresarial estructurada (art. 77.1.b LCSP) ───────────────


def _clasificacion(nombre: str, vigente_hasta: str = "2028-01-01") -> dict[str, Any]:
    return {
        "nombre": nombre,
        "tipo": "clasificacion_empresarial",
        "vigente_hasta": vigente_hasta,
    }


def test_clasificacion_superior_cubre_categoria_inferior() -> None:
    pedida = "Clasificación empresarial Grupo V, Subgrupo 2, Categoría 3"
    assert _certificacion(pedida, _clasificacion("V-2-5")).veredicto == "cumple"

    corta = _certificacion(pedida, _clasificacion("Grupo V, Subgrupo 2, Categoría 2"))
    assert corta.veredicto == "no_cumple"
    assert "Categoría 2" in corta.motivo and "Categoría 3" in corta.motivo


#: Solvencia publicada: importes y, en su lugar, clasificación V-2-4.
_OFICIALES = CondicionesOficiales.model_validate(
    {
        "licitacion_id": "EXP-1",
        "url_publicacion": "https://contrataciondelestado.es/exp",
        "actualizado": "2026-10-12T10:00:00Z",
        "ambitos": [
            {
                "solvencia": [
                    {
                        "orden": 1,
                        "clase": "economica",
                        "tipo_codigo": "5",
                        "umbral_importe": 2_000_000,
                    },
                    {
                        "orden": 2,
                        "clase": "tecnica",
                        "descripcion": "Contratos similares por 1.000.000 €",
                    },
                    {
                        "orden": 3,
                        "clase": "clasificacion",
                        "tipo_codigo": "V2",
                        "descripcion": "Grupo V, Subgrupo 2, Categoría 4",
                    },
                ]
            }
        ],
    }
)


@pytest.mark.parametrize(
    ("nombre", "vigente_hasta", "plazo", "veredicto"),
    [
        pytest.param(
            "Grupo V, Subgrupo 2, Categoría 5", "2028-01-01", None, "cumple", id="en-letra"
        ),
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
    nombre: str, vigente_hasta: str, plazo: date | None, veredicto: str
) -> None:
    """Decir «cumple» con otra clasificación manda a presentarse a quien quedará excluido."""
    checklist = _evaluar(
        None,
        oficiales=_OFICIALES,
        plazo=plazo,
        certificaciones=[_clasificacion(nombre, vigente_hasta)],
    )
    for solvencia in ("economic_solvency", "technical_solvency"):
        de_la_familia = familia(checklist, solvencia)
        assert de_la_familia.veredicto == veredicto, solvencia
        if veredicto == "cumple":
            assert "art. 77.1.b" in de_la_familia.items[0].motivo
