"""Composición de las condiciones oficiales de PLACSP por ámbito, sin Postgres."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from dateutil.easter import easter

import services.dedupe as dedupe
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from services.condiciones_oficiales import (
    _es_habil,
    _pascua,
    condiciones_oficiales,
    condiciones_oficiales_de,
    construir_condiciones,
    plazo_recurso_especial,
    sumar_dias_habiles,
)
from shared.dto import IndicioPliego

_AHORA = "2026-10-12T10:00:00Z"


def _datos(**extra: Any) -> dict[str, Any]:
    return {
        "criterios": [],
        "garantias": [],
        "solvencia": [],
        "lotes": {},
        "actualizado": None,
        "existe": True,
        "url": "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=X",
        **extra,
    }


def _criterio(orden: int, lote: str | None = None, **campos: Any) -> dict[str, Any]:
    return {
        "lote_numero": lote,
        "orden": orden,
        "padre_orden": None,
        "descripcion": f"Criterio {orden}",
        "peso": None,
        "peso_pct": None,
        "es_precio": False,
        "tipo_codigo": None,
        "subtipo_codigo": None,
        "nota": None,
        "fecha_extraccion": _AHORA,
        **campos,
    }


def _solvencia(
    clase: str,
    tipo: str | None,
    descripcion: str,
    umbral: float | None = None,
    lote: str | None = None,
) -> dict[str, Any]:
    return {
        "lote_numero": lote,
        "orden": 1,
        "clase": clase,
        "tipo_codigo": tipo,
        "descripcion": descripcion,
        "umbral_importe": umbral,
        "moneda": "EUR",
        "fecha_extraccion": _AHORA,
    }


def _indicios(**datos: Any) -> list[IndicioPliego]:
    return construir_condiciones("EXP-1", _datos(**datos)).indicios


# ── Ámbitos ──────────────────────────────────────────────────────────────────


def test_agrupa_por_ambito_con_el_expediente_primero_y_titulos_de_lote() -> None:
    garantia = {
        "lote_numero": "1",
        "orden": 1,
        "tipo_codigo": "1",
        "porcentaje": None,
        "importe": 4800.0,
        "moneda": "EUR",
        "descripcion": None,
        "fecha_extraccion": _AHORA,
    }
    datos = _datos(
        criterios=[
            _criterio(1, descripcion="Precio", peso=60.0, peso_pct=60.0, es_precio=True),
            _criterio(1, "2", descripcion="Precio lote 2"),
        ],
        garantias=[garantia],
        solvencia=[
            _solvencia("economica", "1", "Volumen anual de negocios", umbral=480000.0),
            _solvencia("tecnica", "1", "Experiencia", lote="2"),
        ],
        lotes={"1": "Licencias", "2": "Soporte"},
        actualizado=_AHORA,
    )

    condiciones = construir_condiciones("EXP-1", datos)

    assert condiciones.licitacion_id == "EXP-1"
    assert condiciones.fuente == "placsp"
    assert condiciones.actualizado == _AHORA
    assert condiciones.url_publicacion is not None
    assert [(a.lote_numero, a.lote_titulo) for a in condiciones.ambitos] == [
        (None, None),
        ("1", "Licencias"),
        ("2", "Soporte"),
    ]
    expediente, lote_1, lote_2 = condiciones.ambitos
    assert [(c.descripcion, c.es_precio) for c in expediente.criterios] == [("Precio", True)]
    assert [s.umbral_importe for s in expediente.solvencia] == [480000.0]
    assert [g.importe for g in lote_1.garantias] == [4800.0]
    assert [s.descripcion for s in lote_2.solvencia] == ["Experiencia"]
    assert lote_1.criterios == [] and lote_2.garantias == []


def test_sin_filas_no_hay_ambitos() -> None:
    condiciones = construir_condiciones("EXP-1", _datos())

    assert condiciones.ambitos == []
    assert condiciones.actualizado is None


def test_los_lotes_con_numero_van_por_numero_y_antes_que_los_que_no_lo_tienen() -> None:
    datos = _datos(criterios=[_criterio(1, lote) for lote in ("A", "10", None, "2")])

    ambitos = construir_condiciones("EXP-1", datos).ambitos

    # Sin fila en `lotes`, salen sin título.
    assert [(a.lote_numero, a.lote_titulo) for a in ambitos] == [
        (None, None),
        ("2", None),
        ("10", None),
        ("A", None),
    ]


# ── Indicios ─────────────────────────────────────────────────────────────────


def test_volumen_de_negocios_por_encima_de_1_5_veces_el_valor_estimado_es_indicio() -> None:
    (indicio,) = _indicios(
        valor_estimado=200_000.0,
        solvencia=[_solvencia("economica", "5", "Volumen anual de negocios", umbral=600_000.0)],
    )

    assert indicio.codigo == "solvencia_economica_excesiva"
    assert indicio.detalle == (
        "Pide 600.000 € de volumen anual de negocios, 3,0 veces el valor estimado del contrato (200.000 €)."
    )
    assert indicio.base_legal.startswith("Art. 87.1.a) LCSP")
    assert indicio.cita == "Volumen anual de negocios"


def test_volumen_del_doble_del_valor_estimado_es_indicio() -> None:
    """El tope es 1,5 veces (con un 5 % de margen): el doble ya lo pasa."""
    solvencia = [_solvencia("economica", "5", "Volumen", umbral=200_000.0)]

    condiciones = construir_condiciones(
        "EXP-1", _datos(valor_estimado=100_000.0, solvencia=solvencia)
    )

    assert condiciones.valor_estimado == 100_000.0
    assert [i.codigo for i in condiciones.indicios] == ["solvencia_economica_excesiva"]


@pytest.mark.parametrize(
    ("tipo", "umbral", "valor_estimado"),
    [
        pytest.param("5", 300_000.0, 200_000.0, id="justo-en-el-tope"),
        # Casos de producción: el tope redondeado al céntimo hacia arriba, y una
        # errata del órgano cuyo texto dice «una vez y media».
        pytest.param("5", 21_694.22, 14_462.81, id="tope-redondeado-al-centimo"),
        pytest.param("5", 218_280.0, 143_520.0, id="errata-del-organo-1-52"),
        pytest.param("3", 600_000.0, 200_000.0, id="seguro-no-tiene-tope"),
        pytest.param("5", 600_000.0, None, id="sin-valor-estimado"),
    ],
)
def test_volumen_dentro_del_tope_o_sin_base_no_es_indicio(
    tipo: str, umbral: float, valor_estimado: float | None
) -> None:
    solvencia = [_solvencia("economica", tipo, "Requisito económico", umbral=umbral)]
    assert _indicios(valor_estimado=valor_estimado, solvencia=solvencia) == []


def test_juicio_de_valor_por_encima_de_la_mitad_es_indicio_por_ambito() -> None:
    (indicio,) = _indicios(
        criterios=[
            _criterio(1, "1", peso_pct=40.0, tipo_codigo="OBJ", es_precio=True),
            _criterio(2, "1", peso_pct=60.0, tipo_codigo="SUBJ"),
            _criterio(3, "1", padre_orden=2, peso_pct=None, tipo_codigo="SUBJ"),
            _criterio(1, "2", peso_pct=50.0, tipo_codigo="OBJ"),
            _criterio(2, "2", peso_pct=50.0, tipo_codigo="SUBJ"),
        ]
    )

    assert (indicio.codigo, indicio.lote_numero) == ("juicio_de_valor_mayoritario", "1")
    assert indicio.detalle.startswith(
        "El 60 % de la puntuación depende de un juicio de valor y el 40 %"
    )


@pytest.mark.parametrize(
    ("pesos", "indicio"),
    [
        pytest.param([("SUBJ", 55.0), ("OBJ", 40.0)], True, id="suma-95"),
        pytest.param([("SUBJ", 60.0), ("OBJ", 45.0)], True, id="suma-105"),
        pytest.param([("SUBJ", 60.0), ("OBJ", 46.0)], False, id="suma-106"),
        pytest.param([("SUBJ", 60.0), ("OBJ", 45.0), (None, 0.0)], True, id="un-cero-no-suma"),
        pytest.param([("SUBJ", 51.0), ("OBJ", 49.0)], True, id="juicio-51"),
        pytest.param([("SUBJ", 50.0), ("SUBJ", 0.0), ("OBJ", 50.0)], False, id="juicio-justo-50"),
        pytest.param([("SUBJ", 99.0), ("OBJ", 1.0)], True, id="automatico-1"),
        pytest.param([("SUBJ", 100.0), ("OBJ", 0.0)], False, id="precio-de-relleno-a-0"),
        # Caso de producción: el anuncio publica solo «Según PPT y PCP».
        pytest.param([("SUBJ", 100.0)], False, id="relleno-sin-automatico"),
        pytest.param([("SUBJ", 30.0)], False, id="sin-escala-deducible"),
    ],
)
def test_el_juicio_de_valor_cuenta_solo_lo_que_pesa(
    pesos: list[tuple[str | None, float]], indicio: bool
) -> None:
    """La escala vale si suma entre 95 y 105; el juicio tiene que pasar de 50 y
    algún criterio automático pesar algo."""
    criterios = [
        _criterio(orden, peso_pct=peso, tipo_codigo=tipo)
        for orden, (tipo, peso) in enumerate(pesos, start=1)
    ]
    assert bool(_indicios(criterios=criterios)) is indicio


def test_los_subcriterios_no_suman_dos_veces_el_peso_de_su_padre() -> None:
    (indicio,) = _indicios(
        criterios=[
            _criterio(1, peso_pct=60.0, tipo_codigo="SUBJ"),
            _criterio(2, peso_pct=40.0, tipo_codigo="OBJ"),
            _criterio(3, padre_orden=1, peso_pct=30.0, tipo_codigo="SUBJ"),
            _criterio(4, padre_orden=1, peso_pct=30.0, tipo_codigo="SUBJ"),
        ]
    )

    assert indicio.codigo == "juicio_de_valor_mayoritario"
    assert indicio.base_legal.startswith("Art. 146.2.a) LCSP")


def test_certificado_sin_equivalentes_es_un_indicio_por_norma_y_ambito() -> None:
    indicios = _indicios(
        solvencia=[
            _solvencia("tecnica", "XSR-CALIDAD", "- Certificación ISO 9001 y ISO 14001."),
            _solvencia("tecnica", "XSR-CALIDAD", "Certificado UNE-EN ISO 9001 vigente."),
        ]
    )

    assert [(i.codigo, i.titulo) for i in indicios] == [
        ("certificado_sin_equivalente", "ISO 9001 sin mencionar equivalentes"),
        ("certificado_sin_equivalente", "ISO 14001 o EMAS sin mencionar equivalentes"),
    ]


@pytest.mark.parametrize(
    "descripcion",
    [
        "Certificación ISO 9001 o equivalente.",
        "Certificat ISO 9001 o equivalent.",
        "ISO 9001 ziurtagiria edo baliokidea.",
        "Con las siguientes certificaciones o similares: UNE-ISO 9001 de Gestión de Calidad",
        "Certificación ENS de categoría media.",
    ],
)
def test_certificado_que_admite_equivalentes_o_no_es_de_calidad_no_es_indicio(
    descripcion: str,
) -> None:
    assert _indicios(solvencia=[_solvencia("tecnica", "XSR-CALIDAD", descripcion)]) == []


@pytest.mark.parametrize(
    ("descripcion", "articulo"),
    [
        ("Certificado ISO 9001 vigente.", "Art. 93.1 LCSP"),
        ("Certificado ISO 14001 de gestión ambiental.", "Art. 94.1 LCSP"),
    ],
)
def test_cada_norma_cita_su_articulo(descripcion: str, articulo: str) -> None:
    (indicio,) = _indicios(
        solvencia=[
            _solvencia("economica", "1", "Patrimonio neto"),
            _solvencia("tecnica", "XSR-CALIDAD", descripcion),
        ]
    )

    assert indicio.base_legal.startswith(f"{articulo}:")


@pytest.mark.parametrize(
    ("descripcion", "cita"),
    [
        ("- Xestión da calidade: ISO 9001.", "Xestión da calidade: ISO 9001."),
        ("• ISO 9001\n   vigente", "ISO 9001 vigente"),
        ("ISO 9001 " + "a" * 271, "ISO 9001 " + "a" * 271),
        ("ISO 9001 " + "a" * 272, "ISO 9001 " + "a" * 270 + "…"),
    ],
)
def test_la_cita_quita_la_vineta_y_se_corta_en_280_caracteres(descripcion: str, cita: str) -> None:
    (indicio,) = _indicios(solvencia=[_solvencia("tecnica", "XSR-CALIDAD", descripcion)])

    assert indicio.cita == cita
    assert len(indicio.cita) <= 280


# ── Plazo del recurso especial (art. 50.1.b LCSP) ────────────────────────────


def test_pascua_coincide_con_un_calculo_independiente_en_todo_el_rango_gregoriano() -> None:
    # 1583-4099 es el rango de `easter`; con unos pocos años sobreviven mutaciones.
    assert [anio for anio in range(1583, 4100) if _pascua(anio) != easter(anio)] == []


# Los festivos nacionales comunes del calendario laboral del BOE, escritos aparte
# de la tabla del código para que una errata en ella no se dé por buena.
_FESTIVOS_BOE = {(1, 1), (1, 6), (5, 1), (8, 15), (10, 12), (11, 1), (12, 6), (12, 8), (12, 25)}


@pytest.mark.parametrize("anio", range(2020, 2031))
def test_los_inhabiles_del_anio_son_fines_de_semana_festivos_nacionales_y_viernes_santo(
    anio: int,
) -> None:
    dias = [date(anio, 1, 1) + timedelta(days=n) for n in range(366)]
    dias = [d for d in dias if d.year == anio]
    esperados = {d for d in dias if d.weekday() >= 5 or (d.month, d.day) in _FESTIVOS_BOE}
    esperados.add(easter(anio) - timedelta(days=2))

    assert {d for d in dias if not _es_habil(d)} == esperados


@pytest.mark.parametrize(
    ("publicada", "vence"),
    [
        # Viernes Santo (3 de abril de 2026) no cuenta: sin él vencería el 17.
        (date(2026, 3, 27), date(2026, 4, 20)),
        # El 8 de diciembre, martes, no cuenta; el 6 ya era domingo.
        (date(2026, 11, 30), date(2026, 12, 22)),
    ],
)
def test_quince_dias_habiles_saltan_fines_de_semana_y_festivos_nacionales(
    publicada: date, vence: date
) -> None:
    assert sumar_dias_habiles(publicada, 15) == vence


_ANUNCIOS = "DOC_CD,DOC_CN"


def test_servicios_por_encima_de_100_000_tienen_plazo_aunque_el_tipo_venga_en_catalan() -> None:
    plazo = plazo_recurso_especial("Serveis", 120_000.0, "2026-03-27", "ES511", _ANUNCIOS)

    assert plazo is not None
    assert (plazo.desde, plazo.vence, plazo.dias_habiles) == ("2026-03-27", "2026-04-20", 15)
    assert "50.1.b" in plazo.base_legal


@pytest.mark.parametrize(
    ("codigos", "avisa"), [("EU,PRTR", True), ("EU", True), ("NO-EU", False), (None, False)]
)
def test_con_fondos_europeos_dice_la_fecha_segura_para_recurrir_los_pliegos(
    codigos: str | None, avisa: bool
) -> None:
    """Los 10 naturales son contra la adjudicación, pero no todos lo leen así."""
    plazo = plazo_recurso_especial("2", 120_000.0, "2026-03-27", "ES30", _ANUNCIOS, codigos)

    assert plazo is not None
    assert plazo.vence == "2026-04-20"
    assert ("art. 58 del RDL 36/2020" in plazo.base_legal) is avisa
    assert ("06/04/2026" in plazo.base_legal) is avisa


@pytest.mark.parametrize(
    ("tipo", "valor", "fecha", "nuts", "anuncios"),
    [
        pytest.param("3", 2_000_000.0, "2026-03-27", "ES30", _ANUNCIOS, id="obras-bajo-3M"),
        pytest.param("8", 900_000.0, "2026-03-27", "ES30", _ANUNCIOS, id="privado-sin-umbral"),
        pytest.param(None, 900_000.0, "2026-03-27", "ES30", _ANUNCIOS, id="sin-tipo"),
        pytest.param("2", None, "2026-03-27", "ES30", _ANUNCIOS, id="sin-valor-estimado"),
        pytest.param("2", 900_000.0, "no-es-fecha", "ES30", _ANUNCIOS, id="fecha-ilegible"),
        pytest.param("2", 900_000.0, "9999-12-31", "ES30", _ANUNCIOS, id="fuera-del-calendario"),
        pytest.param("2", 900_000.0, "2026-03-27", "ES220", _ANUNCIOS, id="navarra"),
        # La fecha guardada sería la del anuncio previo, meses antes.
        pytest.param(
            "2", 900_000.0, "2026-03-27", "ES30", "DOC_CN,DOC_PIN_RTL", id="con-anuncio-previo"
        ),
        # Sin anuncio de licitación la fecha puede ser la de la última actualización.
        pytest.param("2", 900_000.0, "2026-03-27", "ES30", None, id="sin-anuncios"),
        pytest.param("2", 900_000.0, "2026-03-27", "ES30", "DOC_CD", id="sin-licitacion"),
    ],
)
def test_sin_sujecion_segura_o_sin_fecha_fiable_no_hay_plazo(
    tipo: str | None, valor: float | None, fecha: str, nuts: str, anuncios: str | None
) -> None:
    assert plazo_recurso_especial(tipo, valor, fecha, nuts, anuncios) is None


@pytest.mark.parametrize(
    ("tipo", "umbral"),
    [
        pytest.param("1", 100_000.0, id="suministros"),
        pytest.param("2", 100_000.0, id="servicios"),
        pytest.param("3", 3e6, id="obras"),
        pytest.param("22", 3e6, id="concesion-22"),
        pytest.param("32", 3e6, id="concesion-32"),
    ],
)
def test_cada_tipo_sujeto_tiene_plazo_desde_un_euro_por_encima_de_su_umbral(
    tipo: str, umbral: float
) -> None:
    """Art. 44.1.a LCSP dice «superior a»: en el umbral justo aún no hay recurso."""
    assert plazo_recurso_especial(tipo, umbral, "2026-03-27", "ES30", _ANUNCIOS) is None
    assert plazo_recurso_especial(tipo, umbral + 1, "2026-03-27", "ES30", _ANUNCIOS) is not None


def test_una_fecha_de_publicacion_con_hora_cuenta_desde_su_dia() -> None:
    # `fecha_publicacion` es texto en la BD y puede traer la hora del anuncio.
    plazo = plazo_recurso_especial("2", 120_000.0, "2026-03-27T09:15:00+01:00", None, "DOC_CN")

    assert plazo is not None
    assert (plazo.desde, plazo.vence) == ("2026-03-27", "2026-04-20")


@pytest.mark.parametrize(
    ("nuts", "vence"),
    [
        ({}, "2026-12-22"),
        # Navarra tiene su propia reclamación: el plazo del art. 50 no es el suyo.
        ({"nuts_code": "ES220"}, None),
    ],
    ids=["sin-nuts", "navarra"],
)
def test_construir_condiciones_trae_el_plazo_de_recurso(
    nuts: dict[str, str], vence: str | None
) -> None:
    datos = _datos(
        valor_estimado=500_000.0,
        tipo_contrato="2",
        fecha_publicacion="2026-11-30",
        tipos_anuncio=_ANUNCIOS,
        **nuts,
    )

    plazo = construir_condiciones("EXP-1", datos).plazo_recurso

    assert (plazo.vence if plazo else None) == vence


# ── Lectura: la canónica de una republicación ────────────────────────────────


def _repositorio(
    monkeypatch: pytest.MonkeyPatch,
    existentes: dict[str, dict[str, Any]],
    originales: dict[str, str],
) -> None:
    def datos_de(lic: str) -> dict[str, Any]:
        return existentes.get(lic) or _datos(existe=False)

    monkeypatch.setattr(dedupe, "expediente_del_pliego", lambda lic: originales.get(lic, lic))
    monkeypatch.setattr(
        dedupe, "expedientes_del_pliego", lambda ids: {i: originales.get(i, i) for i in ids}
    )
    monkeypatch.setattr(CondicionesOficialesRepository, "get", lambda _self, lic: datos_de(lic))
    monkeypatch.setattr(
        CondicionesOficialesRepository,
        "get_varios",
        lambda _self, ids: {lic: datos_de(lic) for lic in ids},
    )


@pytest.mark.parametrize(
    ("existentes", "esperado"),
    [
        pytest.param({"PLACSP-1", "TED-1"}, "PLACSP-1", id="lee-la-del-original"),
        pytest.param({"TED-1"}, "TED-1", id="sin-original-lee-la-propia"),
        pytest.param(set(), None, id="ninguna"),
    ],
)
def test_una_republicacion_sirve_las_condiciones_de_su_original(
    monkeypatch: pytest.MonkeyPatch, existentes: set[str], esperado: str | None
) -> None:
    _repositorio(
        monkeypatch,
        {lic: _datos(criterios=[_criterio(1)]) for lic in existentes},
        {"TED-1": "PLACSP-1"},
    )

    resultado = condiciones_oficiales("TED-1")

    assert (resultado.licitacion_id if resultado else None) == esperado


def test_condiciones_de_varios_aplica_la_misma_regla_y_salta_lo_que_no_valida(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Original si existe, si no la propia; las que no existen no salen, y una con
    datos que no validan no deja sin condiciones a las que van detrás."""
    existentes = {lic: _datos(criterios=[_criterio(1)]) for lic in ("A0", "B", "C", "F")}
    existentes["E"] = _datos(criterios=[_criterio(0)])
    _repositorio(monkeypatch, existentes, {"A": "A0", "C": "C0"})

    resultado = condiciones_oficiales_de(["A", "B", "A", "C", "D", "E", "F"])

    assert {lic: c.licitacion_id for lic, c in resultado.items()} == {
        "A": "A0",
        "B": "B",
        "C": "C",
        "F": "F",
    }
