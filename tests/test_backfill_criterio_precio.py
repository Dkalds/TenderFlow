"""Backfill de ``es_precio``/``peso_precio_pct`` con la regla nueva del precio.

Recalcular desde las filas guardadas tiene que dar lo mismo que el parser sobre el
XML del que salieron: si divergieran, el backfill y la siguiente re-ingesta se
pisarían el uno al otro.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.criterios_precio import CriterioGuardado, CriteriosDeLicitacion, recalcular_lote
from db.database import connect
from db.upsert import CondicionesCodice, CriterioAdjudicacion, Licitacion, upsert_licitaciones
from scraper.codice_parser import parse_condiciones, parse_peso_precio
from scripts.backfill_criterio_precio import main, recalcular
from tests.test_codice_parser_condiciones import (
    _FORMULAS,
    _FORMULAS_SIN_PRECIO,
    _criterio,
    _criterios,
    _entry,
    _lote,
    _terminos,
)

# ─── La regla sobre filas guardadas ──────────────────────────────────────────


def _guardado(
    id_: int,
    descripcion: str,
    peso: float | None,
    tipo: str | None = None,
    subtipo: str | None = None,
    *,
    es_precio: bool = False,
    lote: str | None = None,
    padre: int | None = None,
) -> CriterioGuardado:
    return CriterioGuardado(
        id=id_,
        lote_numero=lote,
        padre_orden=padre,
        peso=peso,
        es_precio=es_precio,
        tipo_codigo=tipo,
        subtipo_codigo=subtipo,
        descripcion=descripcion,
    )


def test_recalcula_las_marcas_y_el_peso_de_fogasa() -> None:
    """Las filas de 20/2026 tal como las dejó la regla vieja: el 18 como precio."""
    recalculo = recalcular(
        CriteriosDeLicitacion(
            "20/2026",
            18.0,
            (
                _guardado(1, "Memoria técnica", 40, "SUBJ", "99"),
                _guardado(2, _FORMULAS_SIN_PRECIO, 18, "OBJ", "2", es_precio=True),
                _guardado(3, _FORMULAS, 42, "OBJ", "1"),
            ),
        )
    )

    assert recalculo.es_precio == {1: False, 2: False, 3: True}
    assert (recalculo.peso_antes, recalculo.peso_despues) == (18.0, 42.0)


def test_el_peso_sale_solo_de_los_criterios_raiz_del_expediente() -> None:
    """Los lotes y los subcriterios llevan su marca, pero no entran en la suma."""
    recalculo = recalcular(
        CriteriosDeLicitacion(
            "L-1",
            None,
            (
                _guardado(1, "Oferta económica", 70, "OBJ", "2"),
                _guardado(2, "Plazo de entrega", 30, "OBJ", "2"),
                _guardado(3, _FORMULAS, 60, "OBJ", "1", lote="1"),
                _guardado(4, "Memoria técnica", 40, "SUBJ", "99", lote="1"),
                _guardado(5, "Precio unitario", 100, "OBJ", "2", padre=1),
            ),
        )
    )

    assert recalculo.es_precio == {1: True, 2: False, 3: True, 4: False, 5: True}
    assert recalculo.peso_despues == 70.0


# Lo que publica la Junta de Contratación Centralizada: dos pesos de plantilla (50 y 50)
# y la remisión al pliego.
_PLANTILLA_FORMULAS = (
    "Si existen criterios cuantificables automáticamente están definidos en el "
    "documento de licitación, junto a su peso"
)
_PLANTILLA_JUICIO = (
    "Si existen criterios de juicios de valor están definidos en el documento de "
    "licitación, junto a su peso"
)
_TERMINOS_PLANTILLA = _terminos(
    _criterios(
        _criterio(_PLANTILLA_JUICIO, "50", tipo="SUBJ", subtipo="99"),
        _criterio(_PLANTILLA_FORMULAS, "50", tipo="OBJ", subtipo="2"),
    )
)


@pytest.mark.parametrize(
    "terminos",
    [
        pytest.param(_TERMINOS_PLANTILLA, id="plantilla-que-remite-al-pliego"),
        pytest.param(
            _terminos(
                _criterios(
                    _criterio("Memoria técnica", "40", tipo="SUBJ", subtipo="99"),
                    _criterio(_FORMULAS_SIN_PRECIO, "18", tipo="OBJ", subtipo="2"),
                    _criterio(_FORMULAS, "42", tipo="OBJ", subtipo="1"),
                )
            ),
            id="fogasa",
        ),
        pytest.param(
            _terminos(
                _criterios(
                    _criterio("Oferta económica", "0.85", tipo="OBJ", subtipo="2"),
                    _criterio("Formación sin coste", "0.15", tipo="OBJ", subtipo="2"),
                )
            ),
            id="todo-obj-2-en-fracciones",
        ),
        pytest.param(
            _terminos(
                _criterios(
                    _criterio(
                        "Oferta económica",
                        "55",
                        hijos=_criterio("Precio hora", "100", tag="SubordinateAwardingCriteria"),
                    ),
                    _criterio("Criterios distintos del precio", "45"),
                )
            ),
            id="sin-codigos-con-subcriterio",
        ),
    ],
)
def test_paridad_con_el_parser(terminos: str) -> None:
    entry = _entry(
        terminos=terminos,
        lotes=_lote("1", _terminos(_criterios(_criterio("Precio", "100", tipo="OBJ")))),
    )
    parseados = parse_condiciones(entry).criterios
    # Las filas, como las guarda el upsert, pero con todas las marcas a False:
    # el recálculo no puede apoyarse en lo que traen.
    guardados = tuple(
        _guardado(
            i,
            c.descripcion or "",
            c.peso,
            c.tipo_codigo,
            c.subtipo_codigo,
            lote=c.lote_numero,
            padre=c.padre_orden,
        )
        for i, c in enumerate(parseados)
    )

    recalculo = recalcular(CriteriosDeLicitacion("P-1", None, guardados))

    assert recalculo.es_precio == {i: c.es_precio for i, c in enumerate(parseados)}
    assert recalculo.peso_despues == parse_peso_precio(entry)


def test_un_peso_de_plantilla_no_es_un_peso_publicado() -> None:
    solo_calidad = _terminos(_criterios(_criterio("Memoria técnica", "100", tipo="SUBJ")))

    assert parse_peso_precio(_entry(terminos=_TERMINOS_PLANTILLA)) is None
    # El 0 de verdad (se adjudica solo por calidad) sigue siendo un dato.
    assert parse_peso_precio(_entry(terminos=solo_calidad)) == 0.0


# ─── Contra Postgres ─────────────────────────────────────────────────────────

# (descripción, peso, tipo, subtipo, es_precio guardado)
_FOGASA = (
    ("Memoria técnica", 40.0, "SUBJ", "99", False),
    (_FORMULAS_SIN_PRECIO, 18.0, "OBJ", "2", True),
    (_FORMULAS, 42.0, "OBJ", "1", False),
)
_PLANTILLA = (
    (_PLANTILLA_JUICIO, 50.0, "SUBJ", "99", False),
    (_PLANTILLA_FORMULAS, 50.0, "OBJ", "2", False),
)


def _guardar(
    id_externo: str,
    peso_precio_pct: float,
    filas: tuple[tuple[str, float, str, str, bool], ...] = _FOGASA,
) -> None:
    criterios = [
        CriterioAdjudicacion(
            orden=orden,
            descripcion=descripcion,
            peso=peso,
            tipo_codigo=tipo,
            subtipo_codigo=subtipo,
            es_precio=es_precio,
        )
        for orden, (descripcion, peso, tipo, subtipo, es_precio) in enumerate(filas, start=1)
    ]
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=id_externo,
                titulo="Servicio de Oficina de Ciberseguridad",
                peso_precio_pct=peso_precio_pct,
                condiciones=CondicionesCodice(criterios=criterios),
            )
        ]
    )


def _estado(id_externo: str) -> tuple[float | None, list[bool]]:
    with connect() as c:
        peso = c.execute(
            "SELECT peso_precio_pct FROM licitaciones WHERE id_externo = %s", (id_externo,)
        ).fetchone()[0]
        marcas = c.execute(
            "SELECT es_precio FROM licitacion_criterios_adjudicacion "
            "WHERE licitacion_id = %s ORDER BY orden",
            (id_externo,),
        ).fetchall()
    return peso, [bool(fila[0]) for fila in marcas]


def _main(*args: str) -> int:
    return main([*args, "--pausa", "0"])


def test_verificar_no_escribe_y_cuenta_lo_que_cambiaria(db: Any) -> None:
    _guardar("20/2026", 18.0)

    lote = recalcular_lote("", 100, recalcular, escribir=False)

    assert (lote.licitaciones, lote.criterios_reescritos, lote.pesos_reescritos) == (1, 2, 1)
    assert _main("--verificar") == 1
    assert _estado("20/2026") == (18.0, [False, True, False])


def test_un_pase_corrige_y_el_segundo_no_encuentra_nada(db: Any) -> None:
    _guardar("20/2026", 18.0)

    assert _main() == 0
    assert _estado("20/2026") == (42.0, [False, False, True])

    segundo = recalcular_lote("", 100, recalcular, escribir=True)
    assert (segundo.criterios_reescritos, segundo.pesos_reescritos, segundo.cambios) == (0, 0, ())
    assert _main("--verificar") == 0


def test_un_peso_que_no_salio_de_las_filas_no_se_pisa(db: Any) -> None:
    """La columna dice 50, y las marcas guardadas derivaban 18: no hay base."""
    _guardar("20/2026", 50.0)

    lote = recalcular_lote("", 100, recalcular, escribir=True)

    assert (lote.pesos_reescritos, lote.desalineadas) == (0, 1)
    assert lote.cambios[0].peso == "desalineada"
    assert _estado("20/2026") == (50.0, [False, False, True])


def test_una_plantilla_desalineada_no_deja_la_verificacion_en_rojo(db: Any) -> None:
    """El 70 no salió de estas filas: no se pisa, y no es trabajo pendiente."""
    _guardar("087/2026", 70.0, _PLANTILLA)

    assert _main() == 0
    assert _estado("087/2026") == (70.0, [False, False])
    assert _main("--verificar") == 0


def test_el_peso_de_plantilla_pasa_de_cero_a_desconocido(db: Any) -> None:
    """Un 0 aquí decía «el precio no puntúa» de contratos que no lo publican."""
    _guardar("087/2026", 0.0, _PLANTILLA)

    assert _main("--verificar") == 1
    assert _main() == 0
    assert _estado("087/2026") == (None, [False, False])
    # Las marcas no cambian, así que la idempotencia la da la columna.
    assert _main("--verificar") == 0


def test_recorre_por_lotes_y_reanuda_desde_la_ultima_clave(db: Any) -> None:
    for id_externo in ("A-1", "B-1", "C-1"):
        _guardar(id_externo, 18.0)

    primero = recalcular_lote("", 2, recalcular, escribir=True)
    segundo = recalcular_lote(primero.hasta or "", 2, recalcular, escribir=True)
    fin = recalcular_lote(segundo.hasta or "", 2, recalcular, escribir=True)

    assert (primero.hasta, primero.licitaciones) == ("B-1", 2)
    assert (segundo.hasta, segundo.licitaciones) == ("C-1", 1)
    assert fin.hasta is None
    assert all(_estado(i)[0] == 42.0 for i in ("A-1", "B-1", "C-1"))
