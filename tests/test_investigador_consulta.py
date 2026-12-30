"""``services/investigador/consulta.py``: qué se entiende de una frase.

Cada patrón tiene dos mitades: lo que **sí** lee como filtro, y lo que se parece
y **no** lo es. La segunda importa más: un filtro mal entendido esconde
resultados sin que se note.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.terminos_busqueda import casa_con_todos_sql, terminos_de, variantes_de
from services.investigador.consulta import (
    ALIAS_CCAA,
    MAX_TERMINOS,
    ConsultaInterpretada,
    forma_acentuada,
    interpretar,
)
from shared.geo import NUTS3_TO_CCAA

HOY = date(2026, 10, 9)  # viernes


def _i(frase: str, **kw: Any) -> ConsultaInterpretada:
    return interpretar(frase, hoy=HOY, **kw)


def _lee(frase: str, **esperado: Any) -> None:
    r = _i(frase)
    assert {campo: getattr(r, campo) for campo in esperado} == esperado


@pytest.mark.parametrize(
    ("frase", "esperado"),
    [
        (
            "mantenimiento SAP en Andalucía",
            {"terminos": ("mantenimiento", "sap"), "ccaa": ("Andalucía",)},
        ),
        # Una petición hablada se queda con lo que nombra.
        (
            "Puedes mirar licitaciones relacionadas con licencia",
            {"terminos": ("licencia",), "tiene_filtros": False},
        ),
        ("Que licitaciones han tenido bajada temeraria?", {"terminos": ("bajada", "temeraria")}),
        # «S/4HANA» entero: Postgres lo guarda como un solo lexema.
        (
            "Buscar licitaciones de S/4HANA con importe mayor a 500K",
            {"terminos": ("s/4hana",), "importe_min": 500_000.0, "importe_max": None},
        ),
        (
            "¿Cuáles son las licitaciones más recientes?",
            {"terminos": (), "orden": "recientes", "tiene_texto": False},
        ),
        ("obras en Castilla y León y Galicia", {"ccaa": ("Castilla y León", "Galicia")}),
        (
            "sap sin adjudicar",
            {"solo_abiertas": True, "en_plazo": False, "terminos": ("sap",)},
        ),
        (
            "procedimiento abierto",
            {"solo_abiertas": False, "en_plazo": False, "procedimiento": ("1",)},
        ),
        (
            "oracle en los últimos 15 días",
            {"orden": "relevancia", "fecha_desde": "2026-09-24"},
        ),
        # Sin verbo de cierre, «esta semana» es la publicación.
        ("sap de esta semana", {"cierre_desde": None, "fecha_desde": "2026-10-05"}),
        ("contratos de 2025 euros", {"fecha_desde": None}),
        # El órgano acaba donde empieza otro filtro.
        (
            "limpieza del Ayuntamiento de Valencia que cierran esta semana",
            {"organo": ("Ayuntamiento de Valencia",), "cierre_desde": "2026-10-09"},
        ),
        (
            "obras del Ayuntamiento de Leganés en Madrid",
            {"organo": ("Ayuntamiento de Leganés",), "ccaa": ("Madrid",)},
        ),
    ],
)
def test_que_se_entiende_de_una_frase(frase: str, esperado: dict[str, Any]) -> None:
    _lee(frase, **esperado)


@pytest.mark.parametrize(
    ("frase", "palabra"),
    [
        # «Datos abiertos» es un tema: tacharlo borraría justo lo que se busca.
        ("portal de datos abiertos", "abiertos"),
        ("código abierto", "abierto"),
        ("obras plaza dos de mayo", "mayo"),
        ("plaza de mayo", "mayo"),
        ("sap que cierran antes del 31 de febrero", "sap"),  # no existe
        ("sap que cierran el 2 de octubre", "sap"),  # ya pasó
    ],
)
def test_lo_que_no_es_un_filtro_sigue_siendo_texto(frase: str, palabra: str) -> None:
    r = _i(frase)
    assert not r.tiene_filtros
    assert palabra in r.terminos


def test_los_alias_cubren_los_nombres_que_la_bd_guarda() -> None:
    """Un alias hacia otra grafía sería un filtro que no casa con nada."""
    assert set(ALIAS_CCAA.values()) == set(NUTS3_TO_CCAA.values())


@pytest.mark.parametrize(
    ("frase", "esperado"),
    [
        ("sap en Madrid", ("Madrid",)),
        ("sap en la Comunidad de Madrid", ("Madrid",)),
        ("sap en el País Vasco", ("País Vasco",)),
        ("sap en Euskadi", ("País Vasco",)),
        ("sap en la Rioja", ("La Rioja",)),
        ("sap en Castilla-La Mancha", ("Castilla-La Mancha",)),
        ("sap en castilla la mancha", ("Castilla-La Mancha",)),
        ("sap en Castilla y León", ("Castilla y León",)),
        ("sap en Catalunya", ("Cataluña",)),
        ("sap en Valencia", ("Comunidad Valenciana",)),
        ("sap en la comunidad autónoma de Andalucía", ("Andalucía",)),
        ("sap en Madrid y Cataluña", ("Madrid", "Cataluña")),
        ("sap en Madrid, Galicia o Aragón", ("Madrid", "Galicia", "Aragón")),
    ],
)
def test_una_comunidad_detras_de_en_es_un_filtro(frase: str, esperado: tuple[str, ...]) -> None:
    # `provincia` vacía: donde el nombre es de las dos, manda la comunidad.
    _lee(frase, ccaa=esperado, provincia=(), terminos=("sap",))


@pytest.mark.parametrize(
    "frase",
    [
        "Ayuntamiento de Madrid ciberseguridad",
        "Metro de Madrid",
        "Universidad de Castilla-La Mancha",
        "suministro en madridejos",
    ],
)
def test_una_comunidad_sin_en_delante_es_una_palabra_mas(frase: str) -> None:
    """«Ayuntamiento de Madrid» nombra un órgano, no pide un ámbito."""
    _lee(frase, ccaa=())


@pytest.mark.parametrize(
    ("frase", "provincia", "terminos"),
    [
        ("sap en Sevilla", "Sevilla", ("sap",)),
        ("sap en la provincia de Málaga", "Málaga", ("sap",)),
        ("obras en Cuenca", "Cuenca", ("obras",)),
        ("obras en la provincia de Cuenca", "Cuenca", ("obras",)),
        ("obras en La Palma", "La Palma", ("obras",)),
        ("obras en Palma", "Mallorca", ("obras",)),
    ],
)
def test_provincias(frase: str, provincia: str, terminos: tuple[str, ...]) -> None:
    _lee(frase, provincia=(provincia,), ccaa=(), terminos=terminos)


@pytest.mark.parametrize(
    "frase",
    [
        "obras en la cuenca del Ebro",
        "restauración en cuenca hidrográfica",
        "limpieza en Palma del Río",
        "limpieza en La Palma del Condado",
    ],
)
def test_un_nombre_que_dice_otra_cosa_no_es_la_provincia(frase: str) -> None:
    _lee(frase, provincia=())


@pytest.mark.parametrize(
    ("frase", "minimo", "maximo"),
    [
        ("sap de más de 500K", 500_000.0, None),
        ("sap de más de 500 k", 500_000.0, None),
        ("sap mayor de 1,5 M€", 1_500_000.0, None),
        ("sap superior a 2 millones", 2_000_000.0, None),
        ("sap de más de 500.000 €", 500_000.0, None),
        ("sap de más de 500.000 euros", 500_000.0, None),
        ("sap con importe mayor a 500000", 500_000.0, None),
        ("sap con presupuesto superior a 1.000.000", 1_000_000.0, None),
        ("sap > 250k", 250_000.0, None),
        ("sap de menos de 100.000 €", None, 100_000.0),
        ("sap hasta 300 mil euros", None, 300_000.0),
        ("sap inferior a 1M", None, 1_000_000.0),
        ("sap entre 100.000 y 500.000 euros", 100_000.0, 500_000.0),
        ("sap entre 500k y 100k", 100_000.0, 500_000.0),
        ("sap de más de 100k y menos de 2M", 100_000.0, 2_000_000.0),
        # Como se dice de viva voz.
        ("sap de más de un millón de euros", 1_000_000.0, None),
        ("sap de más de medio millón", 500_000.0, None),
        ("sap hasta un millón y medio de euros", None, 1_500_000.0),
        ("sap de más de 2 millones de euros", 2_000_000.0, None),
        # La unidad del final vale para las dos cifras.
        ("sap entre 1 y 2 millones", 1_000_000.0, 2_000_000.0),
        ("sap entre 100 y 500 mil euros", 100_000.0, 500_000.0),
        ("sap entre 100.000 y 2 millones", 100_000.0, 2_000_000.0),
        ("sap entre medio millón y un millón de euros", 500_000.0, 1_000_000.0),
    ],
)
def test_importes(frase: str, minimo: float | None, maximo: float | None) -> None:
    _lee(frase, importe_min=minimo, importe_max=maximo, terminos=("sap",))


@pytest.mark.parametrize(
    "frase",
    [
        "más de 500 usuarios de Salesforce",
        "obras de más de 2 m de altura",
        "menos de 30 días de plazo",
        "desde 2024",
        "hasta 2025",
    ],
)
def test_una_cifra_sin_unidad_no_es_un_importe(frase: str) -> None:
    _lee(frase, importe_min=None, importe_max=None)


@pytest.mark.parametrize(
    ("frase", "desde", "hasta"),
    [
        ("erp en 2025", "2025-01-01", "2025-12-31"),
        ("erp de 2025", "2025-01-01", "2025-12-31"),
        ("erp del año 2025", "2025-01-01", "2025-12-31"),
        ("erp desde 2024", "2024-01-01", None),
        ("erp hasta 2024", None, "2024-12-31"),
        ("erp desde 2024 hasta 2025", "2024-01-01", "2025-12-31"),
        ("erp este año", "2026-01-01", None),
        ("erp de este mes", "2026-10-01", None),
        ("erp esta semana", "2026-10-05", None),
        ("erp en los últimos 30 días", "2026-09-09", None),
        ("erp de las últimas 2 semanas", "2026-09-25", None),
        ("erp en el último mes", "2026-09-09", None),
        ("erp publicado en marzo", "2026-03-01", "2026-03-31"),
        ("erp en marzo de 2025", "2025-03-01", "2025-03-31"),
        ("erp durante el mes de septiembre", "2026-09-01", "2026-09-30"),
        # Diciembre aún no ha llegado este año: el último fue el pasado.
        ("erp en diciembre", "2025-12-01", "2025-12-31"),
        ("erp en febrero 2024", "2024-02-01", "2024-02-29"),
    ],
)
def test_fechas_de_publicacion(frase: str, desde: str | None, hasta: str | None) -> None:
    _lee(frase, fecha_desde=desde, fecha_hasta=hasta, terminos=("erp",))


@pytest.mark.parametrize("frase", ["expediente 2025/0034", "plan 2025", "horizonte 2030"])
def test_un_numero_de_expediente_o_un_nombre_no_es_una_fecha(frase: str) -> None:
    _lee(frase, fecha_desde=None, fecha_hasta=None)


@pytest.mark.parametrize(
    ("frase", "desde", "hasta"),
    [
        ("sap que cierran esta semana", "2026-10-09", "2026-10-11"),
        ("sap que vencen hoy", "2026-10-09", "2026-10-09"),
        ("sap que cierran mañana", "2026-10-10", "2026-10-10"),
        ("sap que cierran este mes", "2026-10-09", "2026-10-31"),
        ("sap que cierran la semana que viene", "2026-10-12", "2026-10-18"),
        ("sap que acaban el mes que viene", "2026-11-01", "2026-11-30"),
        ("sap que vencen en los próximos 10 días", "2026-10-09", "2026-10-19"),
        ("sap que terminan en 2 semanas", "2026-10-09", "2026-10-23"),
        ("sap con plazo hasta el 30 de noviembre", "2026-10-09", "2026-11-30"),
        ("sap que cierran el 30 de noviembre", "2026-11-30", "2026-11-30"),
        ("sap que cierran antes del 1 de diciembre", "2026-10-09", "2026-11-30"),
        ("sap que cierran en noviembre", "2026-11-01", "2026-11-30"),
        ("sap que cierran en enero", "2027-01-01", "2027-01-31"),
        ("sap que cierran en octubre", "2026-10-09", "2026-10-31"),
        ("sap que vencen en 2027", "2027-01-01", "2027-12-31"),
        ("sap que vencen este año", "2026-10-09", "2026-12-31"),
        # Un año pasado dicho a propósito se respeta como cierre.
        ("sap que vencen en 2025", "2025-01-01", "2025-12-31"),
    ],
)
def test_con_un_verbo_de_cierre_la_fecha_es_del_fin_del_plazo(
    frase: str, desde: str, hasta: str
) -> None:
    _lee(
        frase,
        cierre_desde=desde,
        cierre_hasta=hasta,
        fecha_desde=None,
        fecha_hasta=None,
        terminos=("sap",),
        tiene_filtros=True,
    )


@pytest.mark.parametrize(
    "frase", ["sap abiertas", "sap que sigan abiertas", "sap todavía abiertas", "sap en plazo"]
)
def test_abiertas_es_poder_presentarse(frase: str) -> None:
    _lee(frase, en_plazo=True, terminos=("sap",))


@pytest.mark.parametrize(
    "frase", ["últimas licitaciones de oracle", "oracle más recientes", "lo último de oracle"]
)
def test_recientes(frase: str) -> None:
    _lee(frase, orden="recientes", terminos=("oracle",))


@pytest.mark.parametrize(
    ("frase", "codigos"),
    [
        ("contratos menores de ciberseguridad", ("6",)),
        ("ciberseguridad por contrato menor", ("6",)),
        ("ciberseguridad procedimiento abierto simplificado", ("9",)),
        ("ciberseguridad abierto simplificado", ("9",)),
        ("ciberseguridad procedimiento restringido", ("2",)),
        ("ciberseguridad negociado sin publicidad", ("3",)),
        ("ciberseguridad negociado con publicidad", ("4",)),
        ("ciberseguridad procedimiento negociado", ("3", "4")),
        ("ciberseguridad diálogo competitivo", ("5",)),
        ("ciberseguridad derivado de acuerdo marco", ("7",)),
    ],
)
def test_procedimientos(frase: str, codigos: tuple[str, ...]) -> None:
    _lee(frase, procedimiento=codigos, terminos=("ciberseguridad",))


@pytest.mark.parametrize(
    "frase", ["acuerdo marco de ciberseguridad", "obra menor", "datos abiertos"]
)
def test_lo_que_no_nombra_un_procedimiento(frase: str) -> None:
    _lee(frase, procedimiento=())


@pytest.mark.parametrize(
    ("frase", "organo", "terminos"),
    [
        (
            "mantenimiento del Ayuntamiento de Valencia",
            ("Ayuntamiento de Valencia",),
            ("mantenimiento",),
        ),
        (
            "limpieza viaria del Ayuntamiento de Madrid",
            ("Ayuntamiento de Madrid",),
            ("limpieza", "viaria"),
        ),
        # Con mayúsculas, el nombre llega hasta la última palabra con mayúscula.
        (
            "obras del Ayuntamiento de Madrid de limpieza",
            ("Ayuntamiento de Madrid",),
            ("obras", "limpieza"),
        ),
        (
            "obras de la Universidad Politécnica de Madrid",
            ("Universidad Politécnica de Madrid",),
            ("obras",),
        ),
        (
            "obras del Ayuntamiento de San Sebastián de los Reyes",
            ("Ayuntamiento de San Sebastián de los Reyes",),
            ("obras",),
        ),
        ("software de la Generalitat Valenciana", ("Generalitat Valenciana",), ("software",)),
        # Todo en minúsculas se corta en la primera palabra tras el enlace.
        (
            "limpieza del ayuntamiento de valencia mantenimiento",
            ("ayuntamiento de valencia",),
            ("limpieza", "mantenimiento"),
        ),
        (
            "limpieza de la universidad politecnica de madrid",
            ("universidad politecnica de madrid",),
            ("limpieza",),
        ),
        # La coma y las palabras de cierre acaban el nombre.
        (
            "obras del Ayuntamiento de Madrid, limpieza",
            ("Ayuntamiento de Madrid",),
            ("obras", "limpieza"),
        ),
        (
            "obras del cabildo de tenerife y del Ayuntamiento de Getafe",
            ("cabildo de tenerife", "Ayuntamiento de Getafe"),
            ("obras",),
        ),
    ],
)
def test_organos(frase: str, organo: tuple[str, ...], terminos: tuple[str, ...]) -> None:
    _lee(frase, organo=organo, terminos=terminos, tiene_filtros=True)


@pytest.mark.parametrize(
    "frase",
    [
        "mantenimiento del servicio de limpieza",
        "obras del Ayuntamiento",
        "obras del Ayuntamiento de",
        "ayuntamiento de Valencia",
        "obras del ayuntamiento en Madrid",
    ],
)
def test_lo_que_no_nombra_un_organo(frase: str) -> None:
    _lee(frase, organo=())


@pytest.mark.parametrize(
    ("frase", "terminos"),
    [
        ("SAP mantenimiento sap HANA", ("sap", "mantenimiento", "hana")),
        # Las siglas de dos letras cuentan.
        ("IA y BI", ("ia", "bi")),
        ("desarrollo C#", ("desarrollo", "c#")),
        ("suministro lote 2", ("suministro", "lote", "2")),
        # La cifra es de la petición, no de lo que se busca.
        ("dame 5 licitaciones de sap", ("sap",)),
        # «Contratos» nombra el corpus si abre la frase; dentro, es el tema.
        ("contratos de limpieza", ("limpieza",)),
        ("software de gestión de contratos", ("software", "gestión", "contratos")),
        ("¿ISO-27001, (S/4HANA)?", ("iso-27001", "s/4hana")),
        # En un pasaje de pliego se exigen todos: con «hablan», ninguno casa.
        ("¿Qué pliegos hablan de baja temeraria?", ("baja", "temeraria")),
        ("¿Qué hay de las licitaciones?", ()),
    ],
)
def test_que_cuenta_como_termino(frase: str, terminos: tuple[str, ...]) -> None:
    _lee(frase, terminos=terminos, tiene_texto=bool(terminos))


def test_tope_de_terminos() -> None:
    assert len(_i(" ".join(f"termino{i:02d}" for i in range(30))).terminos) == MAX_TERMINOS


@pytest.mark.parametrize(
    ("frase", "esperado"),
    [
        (
            'gestión documental "archivo electrónico" -obra',
            {
                "con_operadores": True,
                "texto": 'gestión documental "archivo electrónico" -obra',
                "terminos": (),
                "tiene_texto": True,
            },
        ),
        (
            '"gestión documental" en Madrid de más de 100k',
            {
                "con_operadores": True,
                "texto": '"gestión documental"',
                "ccaa": ("Madrid",),
                "importe_min": 100_000.0,
            },
        ),
        # Un guion dentro de una palabra no es una exclusión.
        ("pre-venta ISO-27001", {"con_operadores": False}),
    ],
)
def test_operadores(frase: str, esperado: dict[str, Any]) -> None:
    _lee(frase, **esperado)


@pytest.mark.parametrize(
    ("frase", "palabras"),
    [
        ("sap abiertas en Madrid de más de 500K", {"madrid", "abiertas"}),
        ("contratos menores de ciberseguridad", {"menores"}),
        ("mantenimiento del Ayuntamiento de Valencia", {"valencia"}),
    ],
)
def test_sin_interpretar_la_frase_queda_como_terminos(frase: str, palabras: set[str]) -> None:
    r = _i(frase, filtros=False)
    assert not r.tiene_filtros
    assert r.orden == "relevancia"
    assert palabras <= set(r.terminos)


def test_todo_junto() -> None:
    frase = "soporte SAP abiertas en Madrid y Cataluña de más de 1,5 M€ desde 2025"
    assert _i(frase) == ConsultaInterpretada(
        original=frase,
        texto="soporte sap",
        terminos=("soporte", "sap"),
        ccaa=("Madrid", "Cataluña"),
        importe_min=1_500_000.0,
        en_plazo=True,
        fecha_desde="2025-01-01",
    )


def test_sin_quita_solo_el_filtro_que_se_pide() -> None:
    r = _i("sap abiertas en Sevilla de más de 500K desde 2025")
    quitado = r.sin(["lugar", "importe"])

    assert (quitado.provincia, quitado.ccaa, quitado.importe_min) == ((), (), None)
    assert (quitado.en_plazo, quitado.fecha_desde) == (True, "2025-01-01")
    # La palabra no vuelve a la búsqueda: se quita el filtro, no se busca.
    assert quitado.terminos == ("sap",)
    assert r.sin([]) == r


@pytest.mark.parametrize(
    ("termino", "acentuada"),
    [
        ("instalacion", "instalación"),
        ("depuracion", "depuración"),
        ("energia", "energía"),
        ("energias", "energías"),
        ("tecnologia", "tecnología"),
        ("ingenierias", "ingenierías"),
        ("cartografia", "cartografía"),
        ("telefonia", "telefonía"),
        ("auditoria", "auditoría"),
        ("consultorias", "consultorías"),
        # La tilde no cambia la raíz: no hace falta otra forma.
        ("instalaciones", None),
        ("gestion", None),
        ("camion", None),
        # «-ia» sin tilde, o con una tilde que traería ruido («histor»).
        ("licencia", None),
        ("farmacia", None),
        ("historia", None),
        ("convocatoria", None),
        ("materia", None),
        ("periferia", None),
        # Ya trae tilde: es la que se quiso escribir.
        ("instalación", None),
        ("energía", None),
    ],
)
def test_la_tilde_que_casi_seguro_falta(termino: str, acentuada: str | None) -> None:
    assert forma_acentuada(termino) == acentuada


@pytest.mark.parametrize(
    ("frase", "esperado"),
    [
        (
            "instalacion de placas solares para energia",
            {
                "terminos": ("instalacion", "placas", "solares", "energia"),
                "acentuadas": ("instalación", "", "", "energía"),
                "texto_acentuado": "instalación placas solares energía",
            },
        ),
        ("mantenimiento de ascensores", {"texto_acentuado": None}),
        # Con operadores manda la expresión.
        ('"instalacion electrica" -baja', {"texto_acentuado": None}),
    ],
)
def test_la_consulta_alinea_las_tildes_con_sus_terminos(
    frase: str, esperado: dict[str, Any]
) -> None:
    _lee(frase, **esperado)


@pytest.mark.parametrize(
    ("termino", "variante"),
    [
        ("firewall", "firewalls"),
        ("firewalls", "firewall"),
        ("software", "programari"),
        ("SOC", "centro de operaciones de seguridad"),
        ("CPD", "centro de proceso de datos"),
        ("licencias", "llicències"),
    ],
)
def test_las_variantes_unen_plurales_anglicismos_y_catalan(termino: str, variante: str) -> None:
    assert variante in variantes_de(termino)


def test_la_consulta_sql_busca_tambien_las_variantes() -> None:
    sql, params = casa_con_todos_sql("l", terminos_de("firewall"))
    assert {"firewalls", "tallafocs"} <= set(params)
    assert "plainto_tsquery('spanish', %s)" in sql
