"""Competencia esperada de la ficha: las piezas puras, sin BD.

- La cuota se calcula sobre lo adjudicado en el mismo segmento, y quitar a la
  propia organización no la recalcula.
- Cada estimación sale del nivel más concreto con muestra, y lo dice.
- Nada se rellena: sin dato, ``sin_datos`` o nota, nunca un cero.

Lo que exige Postgres está en ``test_competencia_esperada_sql.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from services import pursuits_ficha
from services.competitive import competencia_esperada as ce
from services.pursuit_awards import IdentidadFiscal
from services.similares import Candidato

_NIF_PROPIO = "B12345678"  # pragma: allowlist secret
_SIN_IDENTIDAD = IdentidadFiscal()

#: (adjudicados, con dato, media, con 1 oferta, con 2-4, con 5 o más)
_Segmento = tuple[int, int, float | None, int, int, int]
_VACIO: _Segmento = (0, 0, None, 0, 0, 0)
_CPV_CON_MUESTRA: _Segmento = (40, 30, 4.2, 3, 15, 12)


def _ofertas(
    cpv4: _Segmento = _VACIO, organo: _Segmento = _VACIO, media_global: float | None = None
) -> ce.OfertasEsperadas:
    """``construir_ofertas`` sobre una fila de ``ofertas_del_segmento``."""
    campos = ("adjudicados", "expedientes", "media", "banda_1", "banda_2_4", "banda_5")
    fila = {
        f"{prefijo}_{campo}": valor
        for prefijo, valores in (("cpv4", cpv4), ("organo", organo))
        for campo, valor in zip(campos, valores, strict=True)
    }
    return ce.construir_ofertas(fila, media_global=media_global, tiene_cpv=True)


def test_el_organo_con_muestra_manda() -> None:
    ofertas = _ofertas(cpv4=_CPV_CON_MUESTRA, organo=(8, 6, 2.5, 2, 4, 0))
    assert ofertas.estimacion_nivel == "organo_cpv4"
    # Redondeo comercial: 2,5 son 3 ofertas, no las 2 del redondeo de banquero.
    assert ofertas.estimacion == 3
    assert ofertas.organo_cpv4 is not None
    assert ofertas.organo_cpv4.expedientes == 6
    # El CPV sigue viniendo: es la cifra que explica la barra del score.
    assert ofertas.cpv4 is not None
    assert ofertas.cpv4.media == 4.2


def test_el_organo_sin_muestra_suficiente_no_se_publica() -> None:
    minimo = ce.MIN_EXPEDIENTES_ORGANO
    ofertas = _ofertas(cpv4=_CPV_CON_MUESTRA, organo=(minimo, minimo - 1, 1.0, minimo - 1, 0, 0))
    assert ofertas.organo_cpv4 is None
    assert (ofertas.estimacion_nivel, ofertas.estimacion) == ("cpv4", 4)


def test_sin_muestra_en_el_cpv_no_estima_con_la_media_global() -> None:
    ofertas = _ofertas(cpv4=(3, 2, 7.0, 0, 1, 1), media_global=3.4)
    assert ofertas.cpv4 is None, "dos expedientes no son la media del CPV"
    assert (ofertas.estimacion_nivel, ofertas.estimacion) == (None, None)
    assert "menos de 3 contratos" in (ofertas.sin_datos or "")
    # Viene como referencia, sin hacerse pasar por lo que se espera aquí.
    assert ofertas.media_global == 3.4


def test_sin_ningun_dato_no_estima_y_explica() -> None:
    ofertas = _ofertas()
    assert ofertas.estimacion is None
    assert ofertas.estimacion_nivel is None
    assert "ofertas" in (ofertas.sin_datos or "")

    sin_cpv = ce.construir_ofertas(None, media_global=None, tiene_cpv=False)
    assert "CPV" in (sin_cpv.sin_datos or "")


def test_bandas_y_oferta_unica_sobre_los_expedientes_con_dato() -> None:
    segmento = _ofertas(cpv4=(20, 10, 3.0, 4, 5, 1)).cpv4
    assert segmento is not None
    assert [(b.banda, b.expedientes, b.pct) for b in segmento.bandas] == [
        ("1", 4, 40.0),
        ("2-4", 5, 50.0),
        ("5+", 1, 10.0),
    ]
    assert segmento.pct_oferta_unica == 40.0
    # La cobertura se declara: 10 con dato de 20 adjudicados.
    assert (segmento.expedientes, segmento.adjudicados) == (10, 20)


def test_nunca_estima_menos_de_una_oferta() -> None:
    assert _ofertas(cpv4=(5, 5, 0.2, 5, 0, 0)).estimacion == 1


@pytest.mark.parametrize(
    ("organo", "ccaa", "cpv", "con_ccaa", "esperado"),
    [
        pytest.param(
            ce.MIN_EXPEDIENTES_RIVALES, 50, 200, True, ("organo_cpv4", True), id="el-mas-estrecho"
        ),
        pytest.param(2, 50, 200, True, ("cpv4_ccaa", True), id="organo-corto-cede-a-la-ccaa"),
        pytest.param(1, 0, 9, False, ("cpv4", True), id="sin-ccaa-salta-al-cpv"),
        pytest.param(2, 3, 4, True, ("organo_cpv4", False), id="sin-muestra-lo-declara"),
        pytest.param(0, 0, 0, True, (None, False), id="sin-nada"),
    ],
)
def test_elegir_nivel(
    organo: int, ccaa: int, cpv: int, con_ccaa: bool, esperado: tuple[str | None, bool]
) -> None:
    conteos = {"organo_cpv4": organo, "cpv4_ccaa": ccaa, "cpv4": cpv}
    assert ce.elegir_nivel(conteos, con_organo=True, con_ccaa=con_ccaa) == esperado


def _rival(clave: str, importe: float, **campos: Any) -> dict[str, Any]:
    return {
        "clave": clave,
        "empresa_id": None,
        "nifs": [],
        "nombre": clave,
        "expedientes": 1,
        "importe": importe,
        "baja_mediana_pct": None,
        "bajas_n": 0,
        "ultima_adjudicacion": None,
        **campos,
    }


def _datos(rivales: list[dict[str, Any]], **total: Any) -> dict[str, Any]:
    return {
        "total": {
            "expedientes": 10,
            "importe_total": 1000.0,
            "baja_mediana_pct": None,
            "bajas_n": 0,
            "baja_oferta_minima_mediana_pct": None,
            "ofertas_minimas_n": 0,
            "propia_expedientes": 0,
            "propia_importe": 0.0,
            **total,
        },
        "rivales": rivales,
    }


def _rivales(
    *rivales: dict[str, Any],
    suficiente: bool = True,
    identidad: IdentidadFiscal = _SIN_IDENTIDAD,
    incumbente: str | None = None,
    **total: Any,
) -> ce.RivalesEsperados:
    return ce.construir_rivales(
        _datos(list(rivales), **total),
        nivel="organo_cpv4",
        suficiente=suficiente,
        identidad=identidad,
        incumbente_clave=incumbente,
    )


def test_la_cuota_es_sobre_lo_adjudicado_en_el_segmento_y_marca_al_incumbente() -> None:
    rivales = _rivales(_rival("A", 600.0), _rival("B", 150.0), incumbente="B")
    assert [(r.nombre, r.cuota_pct, r.es_incumbente) for r in rivales.items] == [
        ("A", 60.0, False),
        ("B", 15.0, True),
    ]
    assert rivales.importe_total == 1000.0


def test_la_propia_organizacion_sale_de_la_lista_sin_recalcular_las_cuotas() -> None:
    rivales = _rivales(
        _rival("7", 500.0, empresa_id=7),
        # El NIF de la fila llega sin normalizar: guion, punto y minúscula.
        _rival(_NIF_PROPIO, 100.0, nifs=["b-1234567.8"]),
        _rival("C", 250.0),
        identidad=IdentidadFiscal(nifs=frozenset({_NIF_PROPIO}), empresa_ids=frozenset({7})),
        propia_expedientes=3,
        propia_importe=600.0,
    )
    # La cuota de C sigue siendo del mercado entero, nosotros incluidos.
    assert [(r.nombre, r.cuota_pct) for r in rivales.items] == [("C", 25.0)]
    assert rivales.propia is not None
    assert (rivales.propia.expedientes, rivales.propia.cuota_pct) == (3, 60.0)
    assert rivales.identidad_conocida


def test_sin_identidad_no_se_excluye_a_nadie_y_se_declara() -> None:
    rivales = _rivales(_rival("A", 10.0), suficiente=False)
    assert [r.nombre for r in rivales.items] == ["A"]
    assert not rivales.identidad_conocida
    assert not rivales.muestra_suficiente


def test_como_mucho_max_rivales() -> None:
    rivales = _rivales(*(_rival(str(i), 100.0 - i) for i in range(ce.MAX_RIVALES + 3)))
    assert len(rivales.items) == ce.MAX_RIVALES


def test_un_importe_corrupto_no_tumba_la_respuesta() -> None:
    rivales = _rivales(_rival("A", -50.0), _rival("B", 5000.0), importe_total=100.0)
    assert [r.cuota_pct for r in rivales.items] == [0.0, 100.0]


def test_baja_y_fecha_de_cada_rival() -> None:
    (rival,) = _rivales(
        _rival(
            "A",
            10.0,
            baja_mediana_pct=12.3456,
            bajas_n=4,
            ultima_adjudicacion="2026-05-02T00:00:00",
        )
    ).items
    assert (rival.baja_mediana_pct, rival.bajas_n) == (12.35, 4)
    assert rival.ultima_adjudicacion == "2026-05-02"


def test_si_solo_gana_la_propia_organizacion_lo_dice() -> None:
    rivales = _rivales(
        _rival("1", 10.0, empresa_id=1),
        identidad=IdentidadFiscal(nifs=frozenset({"B1"}), empresa_ids=frozenset({1})),
        propia_expedientes=1,
        propia_importe=10.0,
    )
    assert rivales.items == []
    assert "propia organización" in (rivales.sin_datos or "")


def test_la_clave_de_competidor_no_se_publica() -> None:
    """Sin `empresa_id`, la clave es el NIF; el de un autónomo es un dato personal."""
    assert "clave" not in ce.Rival.model_fields
    assert not any("nif" in campo for campo in ce.Rival.model_fields)
    assert not any("nif" in campo for campo in ce.Incumbente.model_fields)


def test_la_puja_publica_las_medianas_con_muestra() -> None:
    total = {
        "baja_mediana_pct": 12.3456,
        "bajas_n": 8,
        "baja_oferta_minima_mediana_pct": 20.01,
        "ofertas_minimas_n": 5,
    }
    puja = ce.construir_puja(_datos([], **total), nivel="cpv4")
    assert puja.baja_ganadora_mediana_pct == 12.35
    assert puja.baja_oferta_minima_mediana_pct == 20.01
    assert (puja.bajas_n, puja.ofertas_minimas_n) == (8, 5)
    assert puja.base == "mixta"


def test_la_puja_no_publica_la_mediana_de_dos_casos() -> None:
    total = {
        "baja_mediana_pct": 12.0,
        "bajas_n": ce.MIN_BAJAS - 1,
        "baja_oferta_minima_mediana_pct": 20.0,
        "ofertas_minimas_n": 1,
    }
    puja = ce.construir_puja(_datos([], **total), nivel="cpv4")
    assert puja.baja_ganadora_mediana_pct is None
    assert puja.baja_oferta_minima_mediana_pct is None
    # Pero sí cuántas había: el `n` explica el hueco.
    assert puja.bajas_n == ce.MIN_BAJAS - 1


_PREDECESOR = Candidato(
    id_externo="EXP-2023/1",
    titulo="Mantenimiento SAP",
    organo_contratacion="Ayuntamiento",
    cpv="72267100",
    importe=100_000.0,
    estado="ADJ",
    fecha_publicacion="2023-01-10",
    score=0.9,
    adjudicatario="ALFA SA",
    importe_adjudicado=86_000.0,
    fecha_adjudicacion="2023-03-14T00:00:00",
    baja_pct=14.0,
    adjudicatario_clave="42",
    adjudicatario_empresa_id=42,
    adjudicatario_nif="A11111111",
)


def test_el_incumbente_sale_del_predecesor() -> None:
    incumbente = ce.construir_incumbente(_PREDECESOR, metodo="embedding", identidad=_SIN_IDENTIDAD)
    assert incumbente is not None
    assert incumbente.adjudicatario == "ALFA SA"
    assert incumbente.empresa_id == 42
    assert incumbente.fecha_adjudicacion == "2023-03-14"
    assert incumbente.metodo == "embedding"
    assert not incumbente.es_propia

    assert ce.construir_incumbente(None, metodo="fts", identidad=_SIN_IDENTIDAD) is None


@pytest.mark.parametrize(
    "identidad",
    [
        IdentidadFiscal(nifs=frozenset({"A11111111"})),
        IdentidadFiscal(nifs=frozenset({"X"}), empresa_ids=frozenset({42})),
    ],
    ids=["por-nif", "por-empresa"],
)
def test_el_incumbente_puede_ser_la_propia_organizacion(identidad: IdentidadFiscal) -> None:
    incumbente = ce.construir_incumbente(_PREDECESOR, metodo="fts", identidad=identidad)
    assert incumbente is not None
    assert incumbente.es_propia


def _competencia(**campos: Any) -> ce.CompetenciaEsperada:
    datos: dict[str, Any] = {
        "ofertas": ce.OfertasEsperadas(ventana_meses=24),
        "rivales": ce.RivalesEsperados(ventana_meses=36),
        **campos,
    }
    return ce.CompetenciaEsperada(
        licitacion_id="EXP-2026/9",
        organo="Ayuntamiento",
        cpv4="7226",
        ccaa="Madrid",
        calculado_en="2026-10-04T10:00:00+00:00",
        **datos,
    )


def test_el_bloque_del_pdf_sin_nada_que_decir_se_omite_con_nota() -> None:
    bloque = ce.bloque_ficha(_competencia())
    assert not bloque.filas
    assert "Sin histórico comparable" in bloque.nota_vacio


def test_el_bloque_del_pdf_declara_universo_ventana_n_y_fecha() -> None:
    puja = _datos([], baja_mediana_pct=12.0, bajas_n=21)
    bloque = ce.bloque_ficha(
        _competencia(
            ofertas=_ofertas(cpv4=(20, 12, 2.8, 4, 7, 1)),
            incumbente=ce.construir_incumbente(_PREDECESOR, metodo="fts", identidad=_SIN_IDENTIDAD),
            rivales=_rivales(_rival("A", 600.0, nombre="ALFA SA"), incumbente="A", expedientes=23),
            puja=ce.construir_puja(puja, nivel="organo_cpv4"),
        )
    )
    assert [etiqueta for etiqueta, _ in bloque.filas] == [
        "Ofertas esperadas",
        "Incumbente",
        "Rivales principales",
        "Baja típica del ganador",
    ]
    filas = dict(bloque.filas)
    assert filas["Ofertas esperadas"].startswith("~3 (media 2.8 en el CPV 7226")
    assert "ALFA SA" in filas["Incumbente"]
    assert "EXP-2023/1" in filas["Incumbente"]
    assert filas["Rivales principales"] == "ALFA SA (60 %)"
    assert "12 expedientes con el dato de 20 adjudicados" in bloque.procedencia
    assert "23 expedientes adjudicados" in bloque.procedencia
    assert "últimos 24 meses" in bloque.procedencia
    assert "últimos 36 meses" in bloque.procedencia
    assert "Calculado el 2026-10-04" in bloque.procedencia
    # Ningún NIF en el papel.
    assert "A11111111" not in " ".join(filas.values())


def test_el_bloque_del_pdf_sin_incumbente_lo_dice_en_vez_de_un_guion() -> None:
    bloque = ce.bloque_ficha(_competencia(ofertas=_ofertas(cpv4=(20, 12, 2.8, 4, 7, 1))))
    assert dict(bloque.filas)["Incumbente"].startswith("Sin contrato anterior")


def test_un_fallo_del_calculo_no_tumba_el_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    def _revienta(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("timeout")

    monkeypatch.setattr(ce, "competencia_esperada", _revienta)
    bloque = pursuits_ficha._bloque_competencia("EXP-1", 1)
    assert not bloque.filas
    assert "No se pudo calcular" in bloque.nota_vacio
