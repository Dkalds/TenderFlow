"""Competencia esperada de la ficha contra Postgres: segmentos, ventanas y paridad.

Cada regla del repositorio tiene en la muestra una fila que la rompería si faltara:

- ``OBJ`` es el expediente consultado y ya está adjudicado: si se colara, la
  competencia «esperada» incluiría su propio resultado.
- ``H5`` es del mismo órgano con otra grafía y sin ``organo_id``.
- ``DUP`` es un duplicado confirmado: no cuenta ni en la cuota ni en las ofertas.
- ``X1`` es de otro universo, ``X2`` de otro CPV, ``X3`` cae fuera de las dos
  ventanas y ``X4`` solo fuera de la de ofertas (24 meses frente a 36).
- ``H4`` lo ganó la propia organización; ``H0`` es el contrato anterior del
  mismo objeto, que ganó ALFA: el incumbente.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from db.database import connect, now_utc_iso
from db.kpi_precompute import compute_and_persist_snapshots, get_all_latest
from db.repositories.aggregates import AggregateRepository
from db.repositories.competencia_esperada import (
    Segmento,
    expedientes_por_nivel,
    ofertas_del_segmento,
    ofertas_guardadas,
    rivales_del_segmento,
)
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.pricing import PricingRepository
from db.upsert import (
    Adjudicacion,
    Licitacion,
    replace_adjudicaciones_batch,
    upsert_licitaciones,
)
from scheduler.kpi_precompute import run_kpi_precompute
from services.analytics.scoring_signals import corte_ventana_competencia_iso
from services.competitive import competencia_esperada as ce
from services.ml import pricing_scenarios
from services.precalculo import filas_precalculadas
from services.watchlist_rules import WatchlistRule, ids_abiertas_que_casan
from tests.usuarios import (
    autenticado_como,
    crear_usuario,
    crear_usuario_con_organizacion,
    principal_de_sesion,
)

AHORA = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
CORTE_OFERTAS = corte_ventana_competencia_iso(ahora=AHORA)
CORTE_RIVALES = "2023-10-01"
ORGANO = "Ayuntamiento de Pruebas"
ORGANO_ID = 900
NIF_PROPIO = "B99999999"  # pragma: allowlist secret
SEGMENTO = Segmento(
    cpv4="7226", organo_id=ORGANO_ID, organo_norm="ayuntamiento de pruebas", ccaa="Madrid"
)


def _lic(
    id_externo: str, titulo: str, publicacion: str, importe: float, **campos: Any
) -> Licitacion:
    """Una licitación de la muestra; por defecto, del órgano y del CPV-4 7226."""
    por_defecto = {
        "organo_contratacion": ORGANO,
        "cpv": "72267000",
        "ccaa": "Madrid",
        "estado": "ADJ",
    }
    return Licitacion(
        id_externo=id_externo,
        titulo=titulo,
        fecha_publicacion=publicacion,
        importe=importe,
        **{**por_defecto, **campos},
    )


_SAP = "Mantenimiento de la plataforma SAP S/4HANA"
_LICITACIONES = [
    _lic("OBJ", _SAP, "2026-09-15", 400_000.0, cpv="72267100"),
    _lic("H0", f"{_SAP} del Ayuntamiento", "2022-01-10", 380_000.0, cpv="72267100"),
    _lic("H1", "Desarrollo de aplicación móvil turística", "2025-01-10", 100_000.0),
    _lic("H2", "Licencias de ofimática y correo", "2025-04-10", 200_000.0),
    _lic("H3", "Auditoría de seguridad informática", "2025-07-10", 50_000.0),
    _lic("H4", "Migración de servidores a la nube", "2025-11-10", 300_000.0),
    _lic("DUP", "Licencias de ofimática y correo (reenvío)", "2025-12-10", 500_000.0),
    _lic("X1", "Otro universo", "2025-02-10", 90_000.0, analysis_universe="pscp_observed"),
    _lic("X2", "Otro CPV", "2025-02-10", 90_000.0, cpv="79510000"),
    _lic("X3", "Fuera de las dos ventanas", "2022-10-10", 90_000.0),
    _lic("X4", "Solo en la ventana larga", "2024-04-10", 150_000.0),
    _lic("OBJ2", "Otro expediente abierto", "2026-09-20", 100_000.0, cpv="72267100", estado="PUB"),
]
_SIN_ORGANO_ID = [
    _lic(
        "H5",
        "Portal de transparencia web",
        "2026-01-10",
        80_000.0,
        organo_contratacion="AYUNTAMIENTO DE PRUEBAS",
    ),
    _lic("O1", "Soporte de red", "2025-03-10", 400_000.0, organo_contratacion="Diputación Vecina"),
    _lic(
        "O2",
        "Soporte de sistemas",
        "2025-05-10",
        600_000.0,
        organo_contratacion="Junta Lejana",
        ccaa="Andalucía",
    ),
]

#: (licitación, nombre, nif, importe adjudicado, fecha, ofertas, oferta mínima)
_ADJUDICACIONES: list[tuple[str, str, str, float, str, int, float | None]] = [
    ("OBJ", "OMEGA SA", "A00000001", 300_000.0, "2026-09-20", 12, None),
    ("H0", "ALFA SA", "A10000001", 330_000.0, "2022-03-14", 3, None),
    ("H1", "ALFA SA", "A10000001", 90_000.0, "2025-03-10", 2, 85_000.0),
    ("H2", "ALFA SA", "A10000001", 170_000.0, "2025-06-10", 3, 150_000.0),
    ("H3", "BETA SL", "B20000002", 49_000.0, "2025-09-10", 1, None),
    ("H4", "NOSOTROS SL", NIF_PROPIO, 240_000.0, "2026-01-10", 4, None),
    ("H5", "GAMMA SA", "A30000003", 72_000.0, "2026-03-10", 2, None),
    ("DUP", "ALFA SA", "A10000001", 450_000.0, "2026-02-10", 5, None),
    ("X1", "OTRO UNIVERSO SA", "A40000004", 80_000.0, "2025-03-10", 7, None),
    ("X2", "OTRO CPV SA", "A50000005", 80_000.0, "2025-03-10", 7, None),
    ("X3", "VIEJA SA", "A60000006", 80_000.0, "2023-01-10", 7, None),
    ("X4", "DELTA SA", "A70000007", 120_000.0, "2024-06-10", 9, 110_000.0),
    ("O1", "EPSILON SA", "A80000008", 300_000.0, "2025-05-10", 6, None),
    ("O2", "ZETA SA", "A90000009", 450_000.0, "2025-07-10", 8, None),
]


@pytest.fixture
def muestra(tmp_db: object) -> None:
    upsert_licitaciones([*_LICITACIONES, *_SIN_ORGANO_ID])
    _total, _descartadas, fallidas = replace_adjudicaciones_batch(
        {
            lic_id: [
                Adjudicacion(
                    licitacion_id=lic_id,
                    nombre=nombre,
                    nif=nif,
                    importe_adjudicado=importe,
                    fecha_adjudicacion=fecha,
                    n_ofertas_recibidas=ofertas,
                    oferta_minima=minima,
                )
            ]
            for lic_id, nombre, nif, importe, fecha, ofertas, minima in _ADJUDICACIONES
        }
    )
    assert fallidas == 0

    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (%s, %s, %s, %s, %s)",
            (ORGANO_ID, ORGANO, "ayuntamiento de pruebas", ahora, ahora),
        )
        c.execute(
            "UPDATE licitaciones SET organo_id = %s WHERE id_externo = ANY(%s)",
            (ORGANO_ID, [lic.id_externo for lic in _LICITACIONES]),
        )
        c.execute(
            "INSERT INTO empresas (empresa_id, nif_canonico, nombre_canonico, es_ute, "
            "created_at, updated_at) VALUES (%s, %s, %s, 0, %s, %s)",
            (101, "A10000001", "ALFA CONSULTORÍA SA", ahora, ahora),
        )
        c.execute("UPDATE adjudicaciones SET empresa_id = 101 WHERE nif = 'A10000001'")
        # H5 está `pending`: es métrica, así que sigue contando (ADR-026 D23).
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, "
            "status, detectado_en) VALUES ('DUP', 'H2', 1.0, 'confirmed', %s), "
            "('H5', 'H1', 0.5, 'pending', %s)",
            (ahora, ahora),
        )


@pytest.mark.usefixtures("muestra")
def test_ofertas_por_nivel_ex_ante_y_con_lectura_dual() -> None:
    fila = ofertas_del_segmento(SEGMENTO, excluir="OBJ", desde_iso=CORTE_OFERTAS)
    # CPV-4 en 24 meses: H1-H5, O1 y O2. Ni OBJ (ex ante), ni DUP, ni X1-X4.
    assert fila["cpv4_adjudicados"] == 7
    assert fila["cpv4_expedientes"] == 7
    assert fila["cpv4_media"] == pytest.approx(26 / 7)
    assert (fila["cpv4_banda_1"], fila["cpv4_banda_2_4"], fila["cpv4_banda_5"]) == (1, 4, 2)
    # El órgano: H1-H4 por `organo_id` y H5 por el nombre plegado.
    assert fila["organo_expedientes"] == 5
    assert fila["organo_media"] == pytest.approx(12 / 5)
    assert (fila["organo_banda_1"], fila["organo_banda_2_4"], fila["organo_banda_5"]) == (1, 4, 0)

    sin_organo = ofertas_del_segmento(Segmento(cpv4="7226"), excluir="OBJ", desde_iso=CORTE_OFERTAS)
    assert (sin_organo["organo_expedientes"], sin_organo["cpv4_expedientes"]) == (0, 7)


@pytest.mark.usefixtures("muestra")
def test_la_media_del_cpv_es_la_de_la_senal_del_score() -> None:
    """La barra del Radar y el bloque no pueden contradecirse."""
    # OBJ2 no tiene adjudicaciones: excluirlo no cambia el universo del score.
    fila = ofertas_del_segmento(SEGMENTO, excluir="OBJ2", desde_iso=CORTE_OFERTAS)
    por_cpv4, media_global = AggregateRepository().competencia_ofertas_por_cpv4(
        cutoff_iso=CORTE_OFERTAS
    )
    media_score = {str(f["cpv4"]): float(f["media_ofertas"]) for f in por_cpv4}["7226"]
    assert fila["cpv4_media"] == pytest.approx(media_score)
    # Los 7 de arriba, OBJ (12 ofertas) y X2 (otro CPV, 7); DUP no cuenta en ninguna.
    assert media_score == pytest.approx(38 / 8)
    assert media_global == pytest.approx(45 / 9)


@pytest.mark.usefixtures("muestra")
def test_expedientes_por_nivel_anidados_y_sin_duplicados() -> None:
    niveles = expedientes_por_nivel(SEGMENTO, excluir="OBJ", desde_iso=CORTE_RIVALES)
    # Órgano: H1-H5 y X4 (36 meses); DUP no (duplicado confirmado), OBJ tampoco.
    assert niveles == {"organo_cpv4": 6, "cpv4_ccaa": 7, "cpv4": 8}


@pytest.mark.usefixtures("muestra")
def test_rivales_cuota_sobre_el_segmento_y_parte_propia() -> None:
    datos = rivales_del_segmento(
        SEGMENTO,
        "organo_cpv4",
        excluir="OBJ",
        desde_iso=CORTE_RIVALES,
        limite=10,
        propios_nifs=[NIF_PROPIO],
    )
    total = datos["total"]
    assert total["expedientes"] == 6
    assert total["importe_total"] == pytest.approx(741_000.0)
    # La parte propia se calcula sobre el segmento entero, no sobre los rivales.
    assert (total["propia_expedientes"], total["propia_importe"]) == (1, 240_000.0)
    # Bajas por fila: 2, 10, 10, 15, 20, 20 → mediana 12,5.
    assert total["baja_mediana_pct"] == pytest.approx(12.5)
    assert total["bajas_n"] == 6
    # Oferta más baja: H1 15 %, H2 25 %, X4 26,7 % → mediana 25.
    assert total["baja_oferta_minima_mediana_pct"] == pytest.approx(25.0)
    assert total["ofertas_minimas_n"] == 3

    assert [(r["nombre"], r["importe"]) for r in datos["rivales"]] == [
        # El nombre del maestro manda sobre la grafía de la fila.
        ("ALFA CONSULTORÍA SA", 260_000.0),
        ("NOSOTROS SL", 240_000.0),
        ("DELTA SA", 120_000.0),
        ("GAMMA SA", 72_000.0),
        ("BETA SL", 49_000.0),
    ]
    alfa = datos["rivales"][0]
    assert (alfa["empresa_id"], alfa["expedientes"], alfa["bajas_n"]) == (101, 2, 2)
    assert alfa["baja_mediana_pct"] == pytest.approx(12.5)
    assert str(alfa["ultima_adjudicacion"]).startswith("2025-06-10")


@pytest.mark.usefixtures("muestra")
def test_rivales_sin_ninguna_adjudicacion_devuelven_el_denominador() -> None:
    datos = rivales_del_segmento(
        Segmento(cpv4="1111"), "cpv4", excluir="OBJ", desde_iso=CORTE_RIVALES, limite=5
    )
    assert datos["rivales"] == []
    assert datos["total"]["expedientes"] == 0


def _organizacion_con_nif() -> int:
    _, organizacion = crear_usuario_con_organizacion("competencia@example.test")
    OrganizationNifRepository().replace_all(
        organizacion, nifs=[{"nif": NIF_PROPIO, "principal": True}]
    )
    return organizacion


@pytest.mark.usefixtures("muestra")
def test_servicio_responde_las_tres_preguntas() -> None:
    resultado = ce.competencia_esperada("OBJ", organization_id=_organizacion_con_nif(), ahora=AHORA)
    assert resultado is not None

    ofertas = resultado.ofertas
    # Media del órgano, 12/5; la copia DUP la subía a 17/6 y la estimación, a 3.
    assert (ofertas.estimacion_nivel, ofertas.estimacion) == ("organo_cpv4", 2)
    assert ofertas.cpv4 is not None
    assert ofertas.cpv4.media == pytest.approx(3.71, abs=0.01)

    incumbente = resultado.incumbente
    assert incumbente is not None
    assert (incumbente.licitacion_id, incumbente.adjudicatario) == ("H0", "ALFA SA")
    assert incumbente.empresa_id == 101
    assert incumbente.metodo == "fts"
    assert not incumbente.es_propia

    rivales = resultado.rivales
    assert (rivales.nivel, rivales.muestra_suficiente) == ("organo_cpv4", True)
    assert [(r.nombre, r.cuota_pct) for r in rivales.items] == [
        ("ALFA CONSULTORÍA SA", 35.1),
        ("DELTA SA", 16.2),
        ("GAMMA SA", 9.7),
        ("BETA SL", 6.6),
    ]
    assert rivales.items[0].es_incumbente
    assert rivales.propia is not None
    assert rivales.propia.cuota_pct == 32.4
    assert rivales.identidad_conocida

    assert resultado.puja is not None
    assert resultado.puja.baja_ganadora_mediana_pct == 12.5
    assert resultado.calculado_en.startswith("2026-10-01T12:00:00")


@pytest.mark.usefixtures("muestra")
def test_la_probabilidad_es_la_de_los_escenarios_de_precio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dos bloques de la misma ficha no pueden dar dos probabilidades."""
    historico = [
        {
            "organo_contratacion": ORGANO,
            "cpv": "72267100",
            "importe_licitacion": 100.0,
            "importe_adjudicado": 90.0,
            "n_ofertas_recibidas": i % 7,
        }
        for i in range(120)
    ]
    monkeypatch.setattr(PricingRepository, "load_history", lambda *_a, **_kw: historico)
    pricing_scenarios.clear_historico_cache()
    try:
        competencia = ce.competencia_esperada("OBJ2", ahora=AHORA)
        precios = pricing_scenarios.get_price_scenarios("OBJ2")
        adjudicado = ce.competencia_esperada("OBJ", ahora=AHORA)
    finally:
        pricing_scenarios.clear_historico_cache()

    assert competencia is not None and precios is not None and adjudicado is not None
    assert competencia.ofertas.probabilidad is not None
    assert competencia.ofertas.probabilidad.n_organo_cpv4 == 120
    assert competencia.ofertas.probabilidad == precios.probabilidad_competencia
    assert adjudicado.ofertas.probabilidad is None
    assert adjudicado.ofertas.sin_probabilidad == "El expediente ya está adjudicado."


@pytest.mark.usefixtures("muestra")
def test_si_falla_la_probabilidad_el_resto_sigue(monkeypatch: pytest.MonkeyPatch) -> None:
    def _cae(_id: str) -> None:
        raise RuntimeError("statement timeout")

    monkeypatch.setattr(ce, "probabilidad_competencia", _cae)
    resultado = ce.competencia_esperada("OBJ2", ahora=AHORA)

    assert resultado is not None and resultado.rivales.items
    assert resultado.ofertas.probabilidad is None
    assert resultado.ofertas.sin_probabilidad


@pytest.mark.usefixtures("muestra")
def test_servicio_sin_identidad_cuenta_a_todos() -> None:
    resultado = ce.competencia_esperada("OBJ", organization_id=None, ahora=AHORA)
    assert resultado is not None
    assert "NOSOTROS SL" in [r.nombre for r in resultado.rivales.items]
    assert resultado.rivales.propia is None
    assert not resultado.rivales.identidad_conocida


#: Expedientes sin adjudicar del mismo CPV-4, uno por cada nivel que se rankea.
_ABIERTOS = {"OBJ2": "organo_cpv4", "AB-CCAA": "cpv4_ccaa", "AB-CPV": "cpv4"}


@pytest.fixture
def precalcular(muestra: None, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Siembra los expedientes abiertos y devuelve la función que precalcula en ``AHORA``."""
    upsert_licitaciones(
        [
            _lic(
                id_externo,
                f"Abierto de {ccaa}",
                "2026-09-20",
                100_000.0,
                organo_contratacion=f"Órgano nuevo de {ccaa}",
                cpv="72261000",
                ccaa=ccaa,
                estado="PUB",
            )
            for id_externo, ccaa in (("AB-CCAA", "Madrid"), ("AB-CPV", "Asturias"))
        ]
    )
    with connect() as c:
        # La fuente también publica NIF sin normalizar: la parte propia los cuenta.
        c.execute(
            "UPDATE adjudicaciones SET nif = 'b-9999999.9', empresa_id = NULL "
            "WHERE licitacion_id = 'H4'"
        )

    monkeypatch.setattr(ce, "MIN_ADJUDICACIONES_SEGMENTO_GRANDE", 2)
    segmentos = replace(ce.SEGMENTOS, calcular=partial(ce._calcular_segmentos, ahora=AHORA))
    monkeypatch.setattr(ce, "SEGMENTOS", segmentos)
    return lambda: compute_and_persist_snapshots(adicionales=filas_precalculadas([segmentos]))


@pytest.mark.parametrize("con_identidad", [True, False])
def test_precalculado_da_lo_mismo_que_en_vivo(
    precalcular: Callable[[], None], monkeypatch: pytest.MonkeyPatch, con_identidad: bool
) -> None:
    organizacion = _organizacion_con_nif() if con_identidad else None

    def _respuestas() -> dict[str, Any]:
        return {
            i: ce.competencia_esperada(i, organization_id=organizacion, ahora=AHORA)
            for i in _ABIERTOS
        }

    en_vivo = _respuestas()
    assert {i: r.rivales.nivel for i, r in en_vivo.items()} == _ABIERTOS
    assert all((r.rivales.propia is not None) is con_identidad for r in en_vivo.values())

    precalcular()
    assert ce.SEGMENTOS.leer("7226") is not None
    niveles_en_vivo: list[str] = []
    original = ce.repo.rivales_del_segmento

    def _espia(segmento: Any, nivel: Any, **kwargs: Any) -> Any:
        niveles_en_vivo.append(nivel)
        return original(segmento, nivel, **kwargs)

    monkeypatch.setattr(ce.repo, "rivales_del_segmento", _espia)
    assert _respuestas() == en_vivo
    # El segmento entero ya no se recorre: solo el órgano.
    assert niveles_en_vivo == ["organo_cpv4"]


def test_un_expediente_adjudicado_no_lee_el_precalculo(precalcular: Callable[[], None]) -> None:
    """Lo precalculado incluye su propio resultado, y la competencia es ex ante."""
    en_vivo = ce.competencia_esperada("OBJ", ahora=AHORA)
    precalcular()

    guardado = ce.SEGMENTOS.leer("7226")
    assert guardado is not None
    assert guardado["ofertas"]["cpv4_expedientes"] == 8
    assert ce.competencia_esperada("OBJ", ahora=AHORA) == en_vivo
    # Un segmento pequeño (una sola adjudicación) no se precalcula.
    assert ce.SEGMENTOS.leer("7951") is None


@pytest.mark.usefixtures("muestra")
def test_un_negociado_sin_publicidad_ni_cuenta_ni_tiene_estimacion() -> None:
    """El órgano eligió a cuántos invitar: su única oferta no dice nada de la competencia."""
    with connect() as c:
        c.execute("UPDATE licitaciones SET procedimiento = '3' WHERE id_externo IN ('H3', 'OBJ2')")
    fila = ofertas_del_segmento(SEGMENTO, excluir="OBJ", desde_iso=CORTE_OFERTAS)
    # Sin H3, que tuvo una oferta: del órgano quedan H1, H2, H4 y H5.
    assert (fila["organo_expedientes"], fila["organo_banda_1"]) == (4, 0)
    assert fila["cpv4_media"] == pytest.approx(25 / 6)
    por_cpv4, _ = AggregateRepository().competencia_ofertas_por_cpv4(cutoff_iso=CORTE_OFERTAS)
    # El score cuenta además OBJ (12 ofertas), y tampoco cuenta H3.
    assert {f["cpv4"]: float(f["media_ofertas"]) for f in por_cpv4}["7226"] == pytest.approx(37 / 7)

    negociado = ce.competencia_esperada("OBJ2", ahora=AHORA)
    assert negociado is not None
    assert negociado.ofertas.estimacion is None
    assert negociado.ofertas.sin_datos == pricing_scenarios.SIN_PUBLICIDAD
    ce.recalcular_ofertas_esperadas(ahora=AHORA)
    assert ofertas_guardadas("OBJ2") is None


def _casan(maximo: int) -> set[str]:
    return set(ids_abiertas_que_casan([WatchlistRule(max_ofertas_esperadas=maximo)]))


@pytest.mark.parametrize("con_segmentos", [True, False])
def test_la_regla_la_lista_y_la_ficha_dan_el_mismo_numero(
    precalcular: Callable[[], None], con_segmentos: bool
) -> None:
    # X6: un solo contrato de su CPV dice cuántas ofertas tuvo. No se estima.
    upsert_licitaciones([_lic("X6", "Sin muestra", "2026-09-20", 1.0, cpv="79510000")])
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET estado = 'PUB', fecha_limite = '2099-01-15' "
            "WHERE id_externo IN ('OBJ2', 'AB-CCAA', 'AB-CPV', 'X6')"
        )
    en_vivo = {i: ce.competencia_esperada(i, ahora=AHORA) for i in (*_ABIERTOS, "X6")}
    estimaciones = {i: r.ofertas.estimacion for i, r in en_vivo.items() if r}
    # OBJ2, por su órgano: 24 ofertas en 6 contratos; los otros, por el CPV: 38 en 8.
    assert estimaciones == {"OBJ2": 4, "AB-CCAA": 5, "AB-CPV": 5, "X6": None}
    assert en_vivo["X6"] is not None and en_vivo["X6"].ofertas.sin_datos

    if con_segmentos:
        precalcular()
    assert ce.recalcular_ofertas_esperadas(ahora=AHORA) == 3

    for id_externo, antes in en_vivo.items():
        ahora = ce.competencia_esperada(id_externo, ahora=AHORA)
        assert ahora is not None and antes is not None
        assert ahora.ofertas == antes.ofertas
    lista = {
        f["id_externo"]: f["ofertas_esperadas"]
        for f in LicitacionRepository().list_de_ids(list(estimaciones))
    }
    assert lista == estimaciones
    assert [_casan(n) for n in (3, 4, 5)] == [set(), {"OBJ2"}, {"OBJ2", "AB-CCAA", "AB-CPV"}]


def test_recalcular_no_reescribe_lo_igual_y_quita_lo_que_ya_no_toca(
    precalcular: Callable[[], None],
) -> None:
    def _guardadas() -> dict[str, Any]:
        with connect() as c:
            filas = c.execute("SELECT licitacion_id, calculado_en FROM ofertas_esperadas")
            return dict(filas.fetchall())

    ce.recalcular_ofertas_esperadas(ahora=AHORA)
    primera = _guardadas()
    assert set(primera) == set(_ABIERTOS)
    ce.recalcular_ofertas_esperadas(ahora=AHORA)
    assert _guardadas() == primera

    with connect() as c:
        c.execute("UPDATE licitaciones SET procedimiento = '3' WHERE id_externo = 'AB-CPV'")
    replace_adjudicaciones_batch({"AB-CCAA": [Adjudicacion(licitacion_id="AB-CCAA", nombre="X")]})
    ce.recalcular_ofertas_esperadas(ahora=AHORA)
    # La adjudicada se queda: es lo que se esperaba antes de saber cuántas llegaron.
    assert _guardadas().keys() == {"OBJ2", "AB-CCAA"}


def test_sin_fecha_limite_la_regla_la_sigue_ensenando_pasados_los_90_dias(
    precalcular: Callable[[], None],
) -> None:
    """Una consulta preliminar cuenta un año para las reglas: la estimación, también."""
    hace_200 = (AHORA.date() - timedelta(days=200)).isoformat()
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_limite = NULL, fecha_publicacion = %s "
            "WHERE id_externo = 'OBJ2'",
            (hace_200,),
        )
    ce.recalcular_ofertas_esperadas(ahora=AHORA)
    assert ofertas_guardadas("OBJ2") is not None


def test_si_falla_la_estimacion_el_paso_falla_con_las_metricas_guardadas(
    precalcular: Callable[[], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    def _cae() -> int:
        raise RuntimeError("canceling statement due to statement timeout")

    monkeypatch.setattr(ce, "recalcular_ofertas_esperadas", _cae)
    with pytest.raises(RuntimeError, match="statement timeout"):
        run_kpi_precompute()
    assert get_all_latest()


@pytest.fixture
def cliente(client: TestClient) -> Iterator[TestClient]:
    """``client`` con sesión de un usuario propio de este módulo.

    Email propio: la respuesta se cachea por usuario, y la caché en memoria
    sobrevive entre tests del mismo proceso.
    """
    email = "ruta-competencia@example.test"
    with autenticado_como(principal_de_sesion(crear_usuario(email), email=email, user_key=email)):
        yield client


@pytest.mark.usefixtures("muestra")
def test_ruta_devuelve_el_contrato_tipado(cliente: TestClient) -> None:
    resp = cliente.get("/api/v1/licitaciones/OBJ/competencia-esperada")
    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert cuerpo["licitacion_id"] == "OBJ"
    assert set(cuerpo) >= {"ofertas", "incumbente", "rivales", "puja", "calculado_en"}
    assert cuerpo["incumbente"]["adjudicatario"] == "ALFA SA"
    # Ningún NIF en la respuesta.
    assert "A10000001" not in resp.text
    assert NIF_PROPIO not in resp.text


@pytest.mark.usefixtures("muestra")
def test_similares_con_predecesor_responde_sin_publicar_su_nif(cliente: TestClient) -> None:
    resp = cliente.get("/api/v1/licitaciones/OBJ/similares")
    assert resp.status_code == 200, resp.text
    predecesor = resp.json()["predecesor"]
    assert (predecesor["id_externo"], predecesor["adjudicatario"]) == ("H0", "ALFA SA")
    assert "adjudicatario_nif" not in predecesor
    assert "A10000001" not in resp.text


def test_ruta_404_si_no_existe(cliente: TestClient) -> None:
    resp = cliente.get("/api/v1/licitaciones/NO-EXISTE/competencia-esperada")
    assert resp.status_code == 404


def test_ruta_resuelve_un_id_con_barra_y_un_expediente_sin_ccaa(cliente: TestClient) -> None:
    con_barra = "PA-S 2026/000058"
    upsert_licitaciones([_lic(con_barra, "Con barra", "2026-09-20", 1.0, estado="PUB", ccaa=None)])
    resp = cliente.get(f"/api/v1/licitaciones/{con_barra}/competencia-esperada")
    assert resp.status_code == 200, resp.text
    assert resp.json()["licitacion_id"] == con_barra


def test_ruta_403_con_una_organizacion_ajena(cliente: TestClient) -> None:
    resp = cliente.get(
        "/api/v1/licitaciones/OBJ/competencia-esperada", params={"organization_id": 999999}
    )
    assert resp.status_code == 403
