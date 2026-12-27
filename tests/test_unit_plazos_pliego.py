"""Los plazos del pliego: qué pide cada uno y qué día vence, si se sabe.

Dominio puro. Lo que se fija aquí es sobre todo lo que **no** se calcula: una
fecha inventada en la agenda es peor que el texto del pliego sin fecha.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services import plazos_pliego as pp
from services.condiciones_oficiales import restar_dias_habiles, sumar_dias_habiles
from shared.tender_facts import DeadlineFact, EvidenceRef

ANCLAS = pp.Anclas(
    presentacion=date(2026, 6, 15),  # lunes
    publicacion=date(2026, 5, 11),  # lunes
    adjudicacion=date(2026, 9, 1),  # martes
)


def _hecho(
    name: str,
    description: str,
    *,
    fecha: date | None = None,
    quote: str | None = None,
    documento: int = 7,
) -> DeadlineFact:
    return DeadlineFact(
        name=name,
        description=description,
        confidence=0.9,
        date_value=fecha,
        evidence=[EvidenceRef(documento_id=documento, page_number=4, quote=quote or description)],
    )


# ── Qué pide ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("nombre", "tipo"),
    [
        ("Plazo de consultas", "consultas"),
        ("Solicitud de información adicional", "consultas"),
        ("Aclaraciones al pliego", "consultas"),
        ("Aclaración de la oferta anormalmente baja", "otro"),
        ("Visita a las instalaciones", "visita"),
        ("Entrega de muestras", "muestras"),
        ("Subsanación de la documentación", "subsanacion"),
        ("Presentación de documentación justificativa", "documentacion"),
        ("Requerimiento al licitador con mejor oferta", "documentacion"),
        ("Constitución de garantía definitiva", "garantia"),
        ("Plazo de garantía", "ejecucion"),
        ("Formalización del contrato", "formalizacion"),
        ("Apertura de proposiciones", "apertura"),
        ("Fin del plazo de presentación de ofertas", "presentacion"),
        ("Duración del contrato", "ejecucion"),
        ("Reunión de arranque", "otro"),
    ],
)
def test_clasifica_por_el_nombre_del_pliego(nombre: str, tipo: str) -> None:
    assert pp.clasificar(nombre) == tipo


# ── Plazos relativos ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("texto", "regla"),
    [
        (
            "Hasta 10 días naturales antes de la fecha límite de presentación de ofertas",
            (10, "naturales", "antes", "presentacion"),
        ),
        (
            "Con una antelación mínima de doce (12) días hábiles a la finalización del plazo de "
            "presentación de proposiciones",
            (12, "habiles", "antes", "presentacion"),
        ),
        (
            "En los 5 días hábiles siguientes al fin del plazo de presentación",
            (5, "habiles", "despues", "presentacion"),
        ),
        (
            "Quince días naturales contados desde la publicación del anuncio de licitación",
            (15, "naturales", "despues", "publicacion"),
        ),
        (
            "15 días hábiles a contar desde la adjudicación",
            (15, "habiles", "despues", "adjudicacion"),
        ),
    ],
)
def test_lee_la_regla_entera(texto: str, regla: tuple[Any, ...]) -> None:
    assert pp.leer_regla(texto) == regla


@pytest.mark.parametrize(
    "texto",
    [
        # El ancla no consta en ningún dato publicado.
        "10 días hábiles desde el requerimiento",
        "10 días hábiles siguientes a aquel en que reciba la notificación de la adjudicación",
        "15 días hábiles desde la publicación de la adjudicación",
        "15 días naturales desde la publicación en el DOUE",
        "Tres días hábiles desde la apertura de ofertas",
        # No dice naturales o hábiles.
        "10 días antes de la fecha límite de presentación",
        # No dice si es antes o después.
        "10 días hábiles para la fecha límite de presentación",
        # La presentación de cada oferta no es el fin del plazo.
        "10 días hábiles desde la presentación de la oferta",
        # Dos plazos, o la cifra y la letra no cuadran.
        "10 días hábiles desde la publicación, o 5 días hábiles desde la adjudicación",
        "diez (12) días naturales desde la publicación",
        "Un mes desde la publicación",
        "Sin plazo",
    ],
)
def test_sin_todas_las_piezas_no_hay_regla(texto: str) -> None:
    assert pp.leer_regla(texto) is None


def test_calcula_y_dice_desde_que_fecha() -> None:
    fecha, explicacion = pp.calcular(
        pp.ReglaRelativa(10, "naturales", "antes", "presentacion"), ANCLAS
    ) or (None, "")
    assert fecha == date(2026, 6, 5)
    assert explicacion == (
        "Calculada: 10 días naturales antes del fin del plazo de presentación (15/06/2026)."
    )


def test_el_calculo_en_dias_habiles_se_declara_orientativo() -> None:
    fecha, explicacion = pp.calcular(
        pp.ReglaRelativa(1, "habiles", "despues", "publicacion"), ANCLAS
    ) or (None, "")
    assert fecha == date(2026, 5, 12)
    assert "1 día hábil desde la publicación del anuncio (11/05/2026)" in explicacion
    assert "Orientativa" in explicacion


def test_sin_ancla_no_se_calcula() -> None:
    regla = pp.ReglaRelativa(10, "habiles", "despues", "adjudicacion")
    assert pp.calcular(regla, pp.Anclas(presentacion=date(2026, 6, 15))) is None


def test_contar_dias_habiles_hacia_atras_es_el_inverso() -> None:
    # Del martes 8 de diciembre (festivo) hacia atrás: lunes 7, viernes 4.
    assert restar_dias_habiles(date(2026, 12, 9), 2) == date(2026, 12, 4)
    assert sumar_dias_habiles(date(2026, 12, 4), 2) == date(2026, 12, 9)


# ── Hitos ───────────────────────────────────────────────────────────────────


def _unico(hecho: DeadlineFact, anclas: pp.Anclas = ANCLAS) -> pp.HitoPliego:
    [hito] = pp.hitos_del_pliego([hecho], anclas)
    return hito


def test_la_fecha_escrita_manda_y_se_dice_leida() -> None:
    hito = _unico(
        _hecho("Consultas", "Consultas hasta el 2 de junio de 2026", fecha=date(2026, 6, 2))
    )
    assert (hito.fecha, hito.origen_fecha, hito.nombre) == (
        date(2026, 6, 2),
        "leida",
        "Fin de consultas",
    )
    assert hito.explicacion is None
    assert hito.cita is not None and hito.cita.page_number == 4


def test_una_fecha_que_el_extractor_calculo_no_es_leida() -> None:
    """El pliego dice «10 días»; el día lo puso el modelo sin decir desde dónde."""
    hito = _unico(
        _hecho(
            "Garantía definitiva", "10 días hábiles desde el requerimiento", fecha=date(2026, 7, 1)
        )
    )
    assert (hito.fecha, hito.origen_fecha) == (None, None)
    assert hito.explicacion is not None and hito.explicacion.startswith("Sin fecha")


def test_un_plazo_relativo_con_la_fecha_en_la_cita_si_es_leida() -> None:
    hito = _unico(
        _hecho(
            "Consultas",
            "10 días naturales antes del fin del plazo de presentación",
            fecha=date(2026, 6, 4),
            quote="10 días naturales antes, esto es, el 04/06/2026",
        )
    )
    assert (hito.fecha, hito.origen_fecha) == (date(2026, 6, 4), "leida")


def test_descripcion_y_cita_que_no_cuadran_no_se_calculan() -> None:
    hito = _unico(
        _hecho(
            "Consultas",
            "10 días naturales antes del fin del plazo de presentación",
            quote="hasta 6 días naturales antes del fin del plazo de presentación",
        )
    )
    assert hito.fecha is None


def test_se_cae_el_que_solo_repite_la_presentacion() -> None:
    hechos = [
        _hecho("Presentación de ofertas", "Hasta el 10 de junio de 2026", fecha=date(2026, 6, 10)),
        _hecho("Fecha tope", "Hasta el 15 de junio de 2026", fecha=date(2026, 6, 15)),
    ]
    assert pp.hitos_del_pliego(hechos, ANCLAS) == []
    # Si el anuncio no trae la fecha, la del pliego es la única que hay.
    assert len(pp.hitos_del_pliego(hechos[:1], pp.Anclas())) == 1


def test_se_cae_lo_que_solo_cita_un_documento_retirado() -> None:
    hecho = _hecho("Visita", "Visita el 1 de junio de 2026", fecha=date(2026, 6, 1), documento=7)
    assert pp.hitos_del_pliego([hecho], ANCLAS, documentos_retirados=frozenset({7})) == []

    vigente = EvidenceRef(documento_id=8, page_number=2, quote="Visita el 1 de junio de 2026")
    con_otra = hecho.model_copy(update={"evidence": [*hecho.evidence, vigente]})
    [hito] = pp.hitos_del_pliego([con_otra], ANCLAS, documentos_retirados=frozenset({7}))
    assert hito.cita == vigente


def test_el_mismo_hito_leido_dos_veces_sale_una() -> None:
    hechos = [
        _hecho("Visita", "Visita el 1 de junio de 2026", fecha=date(2026, 6, 1)),
        _hecho("Visita", "La visita será el 01/06/2026", fecha=date(2026, 6, 1), documento=9),
        _hecho("Visita al CPD", "Al CPD, el 1 de junio de 2026", fecha=date(2026, 6, 1)),
    ]
    hitos = pp.hitos_del_pliego(hechos, ANCLAS)
    assert len(hitos) == 2
    assert len({h.clave for h in hitos}) == 2


# ── Qué sigue pendiente ─────────────────────────────────────────────────────


def _tipos(estado: str, *, presentable: bool = True, hoy: date = date(2026, 5, 20)) -> set[str]:
    hechos = [
        _hecho("Consultas", "Hasta el 2 de junio de 2026", fecha=date(2026, 6, 2)),
        _hecho("Visita", "A convenir con el responsable"),
        _hecho("Subsanación", "Tres días hábiles desde el requerimiento"),
        _hecho("Garantía definitiva", "10 días hábiles desde la adjudicación"),
        _hecho("Duración del contrato", "24 meses"),
        _hecho("Reunión de arranque", "Quincenal"),
    ]
    hitos = pp.hitos_del_pliego(hechos, ANCLAS)
    vivos = pp.pendientes(hitos, hoy=hoy, estado=estado, presentable=presentable)
    return {h.tipo for h in vivos}


def test_preparando_la_oferta_interesa_lo_de_antes_y_lo_que_tenga_fecha() -> None:
    assert _tipos("preparing") == {"consultas", "visita", "garantia", "otro"}
    assert _tipos("preparing", presentable=False) == set()


def test_con_la_oferta_presentada_interesa_lo_de_despues() -> None:
    assert _tipos("submitted", presentable=False) == {"subsanacion", "garantia"}


def test_ganada_solo_lo_del_adjudicatario_y_perdida_nada() -> None:
    assert _tipos("won", presentable=False) == {"garantia"}
    assert _tipos("lost") == set()
    assert _tipos("withdrawn") == set()


def test_lo_pasado_no_se_reclama() -> None:
    assert "consultas" not in _tipos("preparing", hoy=date(2026, 6, 3))
    assert "consultas" in _tipos("preparing", hoy=date(2026, 6, 2))


# ── Consultas al órgano ─────────────────────────────────────────────────────


def test_plazo_de_consultas_prefiere_el_que_tiene_fecha() -> None:
    hechos = [
        _hecho("Consultas técnicas", "A través de la plataforma"),
        _hecho("Consultas", "6 días naturales antes de la fecha límite de presentación"),
    ]
    hito = pp.plazo_de_consultas(hechos, ANCLAS)
    assert hito is not None
    assert (hito.fecha, hito.origen_fecha) == (date(2026, 6, 9), "calculada")
    assert pp.plazo_de_consultas(hechos[:1], ANCLAS) is not None
    assert pp.plazo_de_consultas([], ANCLAS) is None
