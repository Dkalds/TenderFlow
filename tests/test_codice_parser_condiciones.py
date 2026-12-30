"""Criterios, garantías y solvencia tipados desde ``cac:TenderingTerms``.

- ``peso_pct`` solo se rellena cuando la escala es deducible con la regla de
  ``parse_peso_precio`` (suma ~100 o ~1).
- Los códigos de tipo viajan crudos: las listas de CODICE no están en el repo.
- Un bloque sin ningún dato útil se descarta; uno ausente da listas vacías, que el
  upsert interpreta como «no lo trae», nunca como «bórralo».
"""

from __future__ import annotations

import pytest
from lxml import etree

from scraper.codice_parser import parse_condiciones, parse_entry_unfiltered, parse_peso_precio
from tests.codice_comun import LOS_DOS_PARSERS, entry


def _entry(*, terminos: str = "", lotes: str = "") -> etree._Element:
    return entry(terminos + lotes)


def _terminos(*bloques: str) -> str:
    return f"<cac:TenderingTerms>{''.join(bloques)}</cac:TenderingTerms>"


def _criterios(*criterios: str) -> str:
    return f"<cac:AwardingTerms>{''.join(criterios)}</cac:AwardingTerms>"


def _nodo(tag: str, hijos: str = "", **campos: str | None) -> str:
    """``cac:<tag>`` con sus ``cbc:``; los importes van en euros y los ``None`` se omiten."""
    cbc = "".join(
        f"<cbc:{campo}{' currencyID="EUR"' if campo.endswith('Amount') else ''}>{valor}</cbc:{campo}>"
        for campo, valor in campos.items()
        if valor is not None
    )
    return f"<cac:{tag}>{cbc}{hijos}</cac:{tag}>"


def _criterio(
    descripcion: str,
    peso: str | None,
    *,
    tipo: str | None = None,
    subtipo: str | None = None,
    nota: str | None = None,
    hijos: str = "",
    tag: str = "AwardingCriteria",
) -> str:
    codigo = "AwardingCriteria" if tag.endswith("Criteria") else "AwardingCriterion"
    campos = {
        f"{codigo}TypeCode": tipo,
        f"{codigo}SubTypeCode": subtipo,
        "Description": descripcion,
        "WeightNumeric": peso,
        "Note": nota,
    }
    return _nodo(tag, hijos, **campos)


def _lote(numero: str | None, terminos: str) -> str:
    return _nodo("ProcurementProjectLot", terminos, ID=numero)


def _garantia(**campos: str) -> str:
    return _nodo("RequiredFinancialGuarantee", **campos)


# ── Criterios de adjudicación ────────────────────────────────────────────────


@pytest.mark.parametrize("tag", ["AwardingCriteria", "AwardingCriterion"])
def test_criterios_del_expediente_en_las_dos_grafias(tag: str) -> None:
    """CODICE escribe ``...Criteria`` y UBL 2.1 ``...Criterion``; uno vacío ni se numera."""
    criterios = parse_condiciones(
        _entry(
            terminos=_terminos(
                _criterios(
                    f"<cac:{tag}/>",
                    _criterio("Precio", "60", tipo="1", subtipo="3", nota="Lineal", tag=tag),
                    _criterio("Memoria técnica", "40", tipo="2", tag=tag),
                )
            )
        )
    ).criterios

    assert [
        (c.orden, c.descripcion, c.peso, c.peso_pct, c.es_precio, c.tipo_codigo, c.subtipo_codigo)
        for c in criterios
    ] == [
        (1, "Precio", 60.0, 60.0, True, "1", "3"),
        (2, "Memoria técnica", 40.0, 40.0, False, "2", None),
    ]
    assert [(c.nota, c.lote_numero, c.padre_orden) for c in criterios] == [
        ("Lineal", None, None),
        (None, None, None),
    ]


@pytest.mark.parametrize(
    ("pesos", "esperado"),
    [
        pytest.param(("0.7", "0.3"), [(0.7, 70.0), (0.3, 30.0)], id="fracciones"),
        # Solo se publica un criterio de 60: el denominador no está en el feed.
        pytest.param(("60",), [(60.0, None)], id="escala-indeducible"),
    ],
)
def test_el_peso_publicado_se_conserva_y_el_porcentaje_se_deduce(
    pesos: tuple[str, ...], esperado: list[tuple[float, float | None]]
) -> None:
    terminos = _terminos(_criterios(*(_criterio("Precio", peso) for peso in pesos)))

    criterios = parse_condiciones(_entry(terminos=terminos)).criterios

    assert [(c.peso, c.peso_pct) for c in criterios] == esperado


def test_subcriterios_apuntan_a_su_padre_y_no_tienen_porcentaje() -> None:
    """La escala se deduce de los criterios raíz (55 + 45), no de los hijos."""
    sub = "SubordinateAwardingCriteria"
    hijos = _criterio("Hora senior", "60", tag=sub) + _criterio("Hora junior", "40", tag=sub)
    entry_ = _entry(
        terminos=_terminos(
            _criterios(_criterio("Oferta económica", "55", hijos=hijos), _criterio("Memoria", "45"))
        )
    )

    assert [
        (c.orden, c.padre_orden, c.descripcion, c.peso_pct)
        for c in parse_condiciones(entry_).criterios
    ] == [
        (1, None, "Oferta económica", 55.0),
        (2, 1, "Hora senior", None),
        (3, 1, "Hora junior", None),
        (4, None, "Memoria", 45.0),
    ]


# ── Qué criterio es el precio ────────────────────────────────────────────────
#
# PLACSP codifica el criterio como ``AwardingCriteriaTypeCode`` (``SUBJ`` juicio de
# valor, ``OBJ`` fórmulas) más un subtipo; bajo ``OBJ`` el ``1`` es el precio. Muchos
# órganos describen el criterio con la etiqueta genérica de la categoría, que menciona
# el precio para negarlo («…diferentes al precio»).

_FORMULAS_SIN_PRECIO = (
    "Elementos de la proposición cuya valoración depende de la mera aplicación"
    " de fórmulas, diferentes al precio"
)
_FORMULAS = "Elementos de la proposición cuya valoración depende de la mera aplicación de fórmulas."


@pytest.mark.parametrize(
    ("criterios", "es_precio", "peso_precio"),
    [
        pytest.param(
            [
                _criterio("Memoria técnica", "40", tipo="SUBJ", subtipo="99"),
                _criterio(_FORMULAS_SIN_PRECIO, "18", tipo="OBJ", subtipo="2", nota="Equipo"),
                _criterio(_FORMULAS, "42", tipo="OBJ", subtipo="1", nota="Precio ofertado"),
            ],
            [False, False, True],
            42.0,
            id="obj-1-es-el-precio-diga-lo-que-diga-la-descripcion",
        ),
        pytest.param(
            [
                _criterio("Criterios automáticos distintos del precio", "10"),
                _criterio("Mejoras distintas del precio", "10"),
                _criterio("Aspectos no relacionados con el precio", "10"),
                _criterio("Bolsa de horas adicionales sin coste", "10"),
                _criterio("Oferta económica", "60"),
            ],
            [False, False, False, False, True],
            60.0,
            id="sin-codigos-las-menciones-negadas-no-cuentan",
        ),
        # Hay órganos que codifican todo criterio de fórmula, precio incluido, como OBJ/2.
        pytest.param(
            [
                _criterio("Oferta económica", "85", tipo="OBJ", subtipo="2"),
                _criterio("Ampliación del plazo de garantía", "15", tipo="OBJ", subtipo="2"),
            ],
            [True, False],
            85.0,
            id="el-texto-que-lo-nombra-manda-sobre-el-subtipo",
        ),
        pytest.param(
            [
                _criterio("C1. OFERTA ECONÓMICA. Service Cloud", "50", tipo="OBJ", subtipo="1"),
                _criterio("C2. OFERTA ECONOMICA. Contact Center", "30", tipo="OBJ", subtipo="2"),
                _criterio("Plan de formación", "20", tipo="OBJ", subtipo="2"),
            ],
            [True, True, False],
            80.0,
            id="varias-partidas-aunque-solo-una-lleve-el-subtipo-1",
        ),
        # En SUBJ no basta «económica» o «coste»: aquí son módulos del software.
        pytest.param(
            [
                _criterio("Gestión económica y contabilidad", "20", tipo="SUBJ", subtipo="99"),
                _criterio("Herramienta de gestión de costes", "10", tipo="SUBJ", subtipo="99"),
                _criterio("Oferta económica", "70", tipo="SUBJ", subtipo="99"),
            ],
            [False, False, True],
            70.0,
            id="juicio-de-valor-solo-si-lo-dice-expresamente",
        ),
    ],
)
def test_que_criterio_es_el_precio(
    criterios: list[str], es_precio: list[bool], peso_precio: float
) -> None:
    entry_ = _entry(terminos=_terminos(_criterios(*criterios)))

    assert [c.es_precio for c in parse_condiciones(entry_).criterios] == es_precio
    assert parse_peso_precio(entry_) == peso_precio


# ── Por lote ─────────────────────────────────────────────────────────────────


def test_criterios_por_lote_llevan_su_numero_y_su_propia_escala() -> None:
    entry_ = _entry(
        terminos=_terminos(_criterios(_criterio("Precio", "100"))),
        lotes=_lote(
            "1", _terminos(_criterios(_criterio("Precio", "0.5"), _criterio("Plan", "0.5")))
        )
        + _lote("2", _terminos(_criterios(_criterio("Precio", "70"))))
        + _lote(None, _terminos(_criterios(_criterio("Huérfano", "100")))),
    )

    assert [
        (c.lote_numero, c.orden, c.descripcion, c.peso_pct)
        for c in parse_condiciones(entry_).criterios
    ] == [
        (None, 1, "Precio", 100.0),
        ("1", 1, "Precio", 50.0),
        ("1", 2, "Plan", 50.0),
        # El lote 2 publica solo 70: escala indeducible dentro de su ámbito.
        ("2", 1, "Precio", None),
    ]


def test_bloques_repetidos_del_mismo_ambito_se_numeran_seguidos() -> None:
    """Dos ``TenderingTerms`` del expediente, o dos lotes con el mismo número.

    Si cada bloque numerase desde 1, dos filas compartirían la clave ``(licitacion_id,
    lote_numero, orden)`` y fallaría la transacción entera de la licitación.
    """
    garantia = _garantia(AmountRate="5")
    condiciones = parse_condiciones(
        _entry(
            terminos=_terminos(_criterios(_criterio("Precio", "60")), garantia)
            + _terminos(_criterios(_criterio("Calidad", "40")), garantia),
            lotes=_lote("1", _terminos(_criterios(_criterio("Precio", "100"))))
            + _lote("1", _terminos(_criterios(_criterio("Repetido", "100")))),
        )
    )

    assert [(c.lote_numero, c.orden, c.peso_pct) for c in condiciones.criterios] == [
        (None, 1, 60.0),
        (None, 2, 40.0),
        ("1", 1, None),
        ("1", 2, None),
    ]
    assert [(g.lote_numero, g.orden) for g in condiciones.garantias] == [(None, 1), (None, 2)]


# ── Garantías y solvencia ────────────────────────────────────────────────────


def test_garantias_con_tipo_porcentaje_e_importe() -> None:
    """Un ``0`` es «no informado»: ni cifra ni moneda, y sin código ni siquiera hay fila."""
    garantias = parse_condiciones(
        _entry(
            terminos=_terminos(
                _garantia(GuaranteeTypeCode="2", AmountRate="5"),
                _garantia(AmountRate="0"),
                _garantia(
                    GuaranteeTypeCode="1", LiabilityAmount="3000.50", Description="Provisional"
                ),
                _garantia(GuaranteeTypeCode="3", AmountRate="0", LiabilityAmount="0"),
                _garantia(),
            ),
            lotes=_lote("3", _terminos(_garantia(AmountRate="3"))),
        )
    ).garantias

    assert [
        (g.lote_numero, g.orden, g.tipo_codigo, g.porcentaje, g.importe, g.moneda, g.descripcion)
        for g in garantias
    ] == [
        (None, 1, "2", 5.0, None, None, None),
        (None, 2, "1", None, 3000.5, "EUR", "Provisional"),
        (None, 3, "3", None, None, None, None),
        ("3", 1, None, 3.0, None, None, None),
    ]


def test_solvencia_tecnica_economica_y_clasificacion() -> None:
    """PLACSP publica el umbral en ``ThresholdQuantity``, sin moneda.

    En la económica es dinero (un 0 es «sin cifra»); en la técnica puede ser un número
    de trabajos, y no se lee como importe.
    """
    tecnica, economica = "TechnicalEvaluationCriteria", "FinancialEvaluationCriteria"
    solvencia = parse_condiciones(
        _entry(
            terminos=_terminos(
                _nodo(
                    "TendererQualificationRequest",
                    _nodo(
                        tecnica,
                        EvaluationCriteriaTypeCode="OSR-COMPTASK",
                        Description="Al menos dos obras",
                        ThresholdQuantity="2",
                    )
                    + _nodo(
                        economica,
                        EvaluationCriteriaTypeCode="1",
                        Description="Volumen anual",
                        ThresholdAmount="750000",
                    )
                    + _nodo(
                        economica, EvaluationCriteriaTypeCode="5", ThresholdQuantity="384396.37"
                    )
                    + _nodo(economica, EvaluationCriteriaTypeCode="ZZZ", ThresholdQuantity="0")
                    + _nodo(
                        "RequiredBusinessClassificationScheme",
                        _nodo("ClassificationCategory", CodeValue="V2", Name="Telecomunicaciones"),
                    ),
                )
            ),
            lotes=_lote(
                "1",
                _terminos(
                    _nodo(
                        "TendererQualificationRequest",
                        _nodo("FinancialEvaluationCriterion", EvaluationCriterionTypeCode="3")
                        + _nodo(tecnica),
                    )
                ),
            ),
        )
    ).solvencia

    assert [
        (
            s.lote_numero,
            s.orden,
            s.clase,
            s.tipo_codigo,
            s.descripcion,
            s.umbral_importe,
            s.moneda,
        )
        for s in solvencia
    ] == [
        (None, 1, "tecnica", "OSR-COMPTASK", "Al menos dos obras", None, None),
        (None, 2, "economica", "1", "Volumen anual", 750000.0, "EUR"),
        (None, 3, "economica", "5", None, 384396.37, None),
        (None, 4, "economica", "ZZZ", None, None, None),
        (None, 5, "clasificacion", "V2", "Telecomunicaciones", None, None),
        ("1", 1, "economica", "3", None, None, None),
    ]


# ── Ausencia y camino de producción ──────────────────────────────────────────


def test_sin_tendering_terms_las_listas_quedan_vacias() -> None:
    condiciones = parse_condiciones(_entry())

    assert (condiciones.criterios, condiciones.garantias, condiciones.solvencia) == ([], [], [])


@LOS_DOS_PARSERS
def test_parse_entry_lleva_las_condiciones_en_la_licitacion(parse) -> None:
    lic = parse(
        _entry(
            terminos=_terminos(
                _criterios(_criterio("Precio", "60"), _criterio("Calidad", "40")),
                _garantia(AmountRate="5"),
            )
        )
    )

    assert [c.descripcion for c in lic.condiciones.criterios] == ["Precio", "Calidad"]
    assert [g.porcentaje for g in lic.condiciones.garantias] == [5.0]
    # El agregado sale del mismo bloque, y coincide.
    assert lic.peso_precio_pct == 60.0


def test_unas_condiciones_ilegibles_no_tumban_la_licitacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Son un añadido: sin ellas la licitación entra igual, y no va a la cola de errores."""

    def _revienta(_entry: etree._Element) -> None:
        raise ValueError("TenderingTerms inesperado")

    monkeypatch.setattr("scraper.codice_parser.parse_condiciones", _revienta)

    presupuesto = _nodo("BudgetAmount", TaxExclusiveAmount="500000.00")
    lic = parse_entry_unfiltered(_entry(terminos=_nodo("ProcurementProject", presupuesto)))

    assert lic is not None
    assert lic.condiciones is None
    assert lic.importe == 500_000.0
