"""Cuándo se espera el concurso siguiente: el grupo, el margen, la tabla y su control."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.repositories.relicitacion import DatosProrroga, ExpedienteRow
from services import relicitacion
from services.relicitacion import (
    ConcursoPublicado,
    TablaRelicitacion,
    calcular_tabla,
    cuando_prepararse,
    esta_vivo,
    estimar,
    grupo_de,
    turno,
)
from shared.dto import EstimacionRelicitacion
from tests.relicitacion_comun import tabla_de_ejemplo as _tabla

INICIO = date(2025, 1, 1)
FIN = date(2027, 1, 1)
HOY = date(2027, 1, 2)


def _datos(**campos: Any) -> DatosProrroga:
    fila: dict[str, Any] = {
        "licitacion_id": "L-1",
        "titulo": "Soporte de la sede electrónica",
        "cpv": "72250000",
        "sistema_contratacion": None,
        "fecha_inicio": INICIO.isoformat(),
        "duracion_meses": 24.0,
        "importe_base_sin_iva": 100_000.0,
        "valor_estimado": 200_000.0,
        **campos,
    }
    return DatosProrroga(**fila)  # type: ignore[typeddict-item]  # fila de test hecha por claves


@pytest.mark.parametrize(
    ("valor_estimado", "grupo"),
    [
        (100_000.0, "ninguna"),
        (114_000.0, "ninguna"),
        (116_000.0, "parcial"),
        (160_000.0, "parcial"),
        (162_000.0, "una"),
        (200_000.0, "una"),
        (229_000.0, "una"),
        (232_000.0, "varias"),
        (None, "sin_dato"),
        (0.0, "sin_dato"),
        # Menor que la base o siete veces mayor no es una prórroga: es un dato mal puesto.
        (50_000.0, "sin_dato"),
        (700_000.0, "sin_dato"),
    ],
)
def test_el_grupo_sale_de_lo_que_el_valor_estimado_anade_a_la_base(
    valor_estimado: float | None, grupo: str
) -> None:
    assert grupo_de(_datos(valor_estimado=valor_estimado), FIN) == grupo


def test_una_prorroga_ya_aplicada_se_descuenta() -> None:
    assert grupo_de(_datos(), date(2029, 1, 1), "prorroga") == "ninguna"
    assert grupo_de(_datos(valor_estimado=300_000.0), date(2029, 1, 1), "prorroga") == "una"


def test_una_fecha_puesta_a_mano_se_descuenta_igual() -> None:
    assert grupo_de(_datos(), date(2028, 1, 1), "manual") == "parcial"


def test_acabar_antes_de_su_duracion_no_es_tener_prorroga() -> None:
    """El importe no cuenta ninguna, y la ficha diría «Admite prórroga»."""
    assert grupo_de(_datos(valor_estimado=100_000.0), date(2026, 1, 1)) == "ninguna"


def test_si_la_prorroga_esta_dentro_de_la_duracion_publicada_no_se_sabe_lo_que_queda() -> None:
    """La fuente alargó la duración: el fin coincide con ella y el cociente ya no dice nada."""
    assert grupo_de(_datos(), FIN, "prorroga") == "sin_dato"


def test_sin_inicio_se_cuenta_desde_el_fin_salvo_que_se_haya_movido() -> None:
    sin_inicio = _datos(fecha_inicio=None)
    assert grupo_de(sin_inicio, FIN) == "una"
    assert grupo_de(sin_inicio, FIN, "manual") == "sin_dato"
    assert grupo_de(sin_inicio, FIN, "prorroga") == "sin_dato"


@pytest.mark.parametrize(
    "campos",
    [
        {"sistema_contratacion": "marco"},
        {"sistema_contratacion": "basado_sda"},
        {"titulo": "Acuerdo marco de servicios informáticos"},
        {"duracion_meses": 3.0},
        {"duracion_meses": 96.0},
    ],
)
def test_lo_que_no_se_estima(campos: dict[str, Any]) -> None:
    assert grupo_de(_datos(**campos), FIN) is None


# ── Estimar ────────────────────────────────────────────────────────────────


def test_la_estimacion_es_un_margen_con_su_muestra() -> None:
    assert estimar(_tabla(), _datos(), FIN) == EstimacionRelicitacion(
        relicitacion_desde=date(2027, 6, 2),
        relicitacion_central=date(2027, 11, 20),
        relicitacion_hasta=date(2028, 3, 5),
        # Tres meses antes de que empiece el margen.
        relicitacion_preparar=date(2027, 3, 3),
        relicitacion_n=91,
        relicitacion_grupo="una",
    )


def test_la_familia_con_muestra_propia_manda_y_la_de_otro_patron_no_se_estima() -> None:
    assert estimar(_tabla(), _datos(cpv="48000000"), FIN).relicitacion_n == 40
    varias = _datos(cpv="48000000", valor_estimado=300_000.0)
    assert estimar(_tabla(), varias, FIN) == EstimacionRelicitacion()
    assert estimar(_tabla(), _datos(valor_estimado=300_000.0), FIN).relicitacion_n == 63


def test_lo_ya_publicado_gana_a_la_estimacion() -> None:
    tabla = _tabla(
        publicados={"L-1": ConcursoPublicado(licitacion_id="L-2", limite=date(2027, 2, 1))}
    )
    assert estimar(tabla, _datos(), FIN) == EstimacionRelicitacion(
        relicitacion_licitacion_id="L-2", relicitacion_limite=date(2027, 2, 1)
    )


@pytest.mark.parametrize(
    ("tabla", "campos", "fin"),
    [
        pytest.param(None, {}, FIN, id="sin_precalculo"),
        pytest.param(_tabla(), {}, None, id="sin_fecha_de_fin"),
        pytest.param(_tabla(), {"valor_estimado": 100_000.0}, FIN, id="grupo_sin_muestra"),
        pytest.param(_tabla(), {"sistema_contratacion": "marco"}, FIN, id="acuerdo_marco"),
        pytest.param(_tabla(), {"fecha_inicio": None}, date.max, id="fuera_del_calendario"),
    ],
)
def test_sin_estimar(tabla: TablaRelicitacion | None, campos: dict[str, Any], fin: date) -> None:
    assert estimar(tabla, _datos(**campos), fin) == EstimacionRelicitacion()


AYER, MANANA = HOY - timedelta(days=1), HOY + timedelta(days=1)


@pytest.mark.parametrize(
    ("fin", "estimado", "vivo"),
    [
        pytest.param(None, {}, True, id="no_consta_el_fin"),
        pytest.param(HOY, {}, True, id="acaba_hoy"),
        pytest.param(AYER, {}, False, id="acabado"),
        pytest.param(AYER, {"relicitacion_hasta": HOY}, True, id="margen_abierto"),
        pytest.param(AYER, {"relicitacion_hasta": AYER}, False, id="margen_cerrado"),
        pytest.param(AYER, {"relicitacion_limite": HOY}, True, id="concurso_en_plazo"),
        pytest.param(AYER, {"relicitacion_limite": AYER}, False, id="concurso_cerrado"),
    ],
)
def test_hasta_cuando_esta_vivo_un_contrato(
    fin: date | None, estimado: dict[str, Any], vivo: bool
) -> None:
    assert esta_vivo(fin, EstimacionRelicitacion(**estimado), HOY) is vivo


@pytest.mark.parametrize(
    ("estimado", "dia"),
    [
        pytest.param({}, None, id="sin_estimar"),
        pytest.param({"relicitacion_preparar": AYER}, AYER, id="ya_toca"),
        pytest.param({"relicitacion_limite": MANANA}, MANANA, id="ya_ha_salido"),
        pytest.param({"relicitacion_limite": AYER}, None, id="plazo_pasado"),
    ],
)
def test_cuando_hay_que_prepararse(estimado: dict[str, Any], dia: date | None) -> None:
    assert cuando_prepararse(EstimacionRelicitacion(**estimado), HOY) == dia


@pytest.mark.parametrize(
    ("estimado", "puesto"),
    [
        pytest.param({"relicitacion_limite": HOY}, (0, HOY), id="aun_se_llega"),
        pytest.param({"relicitacion_limite": AYER}, (2, date.max), id="plazo_pasado"),
        pytest.param(
            {"relicitacion_central": MANANA, "relicitacion_hasta": MANANA},
            (1, MANANA),
            id="se_espera",
        ),
        pytest.param(
            {"relicitacion_central": AYER, "relicitacion_hasta": HOY}, (1, HOY), id="se_espera_ya"
        ),
        pytest.param(
            {"relicitacion_central": AYER, "relicitacion_hasta": AYER},
            (2, date.max),
            id="margen_pasado",
        ),
        pytest.param({}, (2, date.max), id="sin_estimar"),
    ],
)
def test_en_que_orden_salen_los_concursos(
    estimado: dict[str, Any], puesto: tuple[int, date]
) -> None:
    assert turno(EstimacionRelicitacion(**estimado), HOY) == puesto


# ── La tabla ───────────────────────────────────────────────────────────────


def _expediente(licitacion_id: str, organo: int, publicacion: date, **campos: Any) -> ExpedienteRow:
    fila: dict[str, Any] = {
        **_datos(licitacion_id=licitacion_id, fecha_inicio=None),
        "organo_id": organo,
        "publicacion": publicacion,
        "fecha_limite": None,
        "fin": None,
        **campos,
    }
    return ExpedienteRow(**fila)  # type: ignore[typeddict-item]  # fila de test hecha por claves


def _pareja(
    organo: int, meses_tras_el_fin: float, *, fin: date = date(2025, 1, 1), **campos: Any
) -> list[ExpedienteRow]:
    """Un contrato acabado y su concurso siguiente, publicado a esos meses del fin."""
    siguiente = fin + timedelta(days=round(meses_tras_el_fin * 30.4375))
    limite = (siguiente + timedelta(days=30)).isoformat()
    return [
        _expediente(
            f"{organo}-A", organo, fin - timedelta(days=800), fin=fin.isoformat(), **campos
        ),
        _expediente(f"{organo}-B", organo, siguiente, fecha_limite=limite, **campos),
    ]


@pytest.fixture
def calcular(monkeypatch: pytest.MonkeyPatch) -> Any:
    def _calcular(expedientes: list[ExpedienteRow]) -> TablaRelicitacion:
        monkeypatch.setattr(relicitacion, "load_expedientes", lambda: expedientes)
        monkeypatch.setattr(relicitacion, "hoy_peninsular", lambda: HOY)
        return calcular_tabla()

    return _calcular


def _muchas(n: int, retrasos: tuple[float, ...] = (8, 10, 12), **campos: Any) -> list[Any]:
    return [
        fila
        for organo in range(n)
        for fila in _pareja(organo, retrasos[organo % len(retrasos)], **campos)
    ]


def test_la_tabla_aprende_lo_que_tardo_el_concurso_siguiente(calcular: Any) -> None:
    tabla = calcular(_muchas(45))
    margen = tabla.margenes["72"]["una"]
    assert margen.n == 45
    assert (margen.p25, margen.p50, margen.p75) == pytest.approx((8, 10, 12), abs=0.05)
    assert tabla.margenes[""]["una"] == margen
    assert tabla.casos == 45
    assert tabla.error_tabla_meses < 2 < 14 < tabla.error_regla_meses


def test_con_menos_de_treinta_casos_no_hay_margen(calcular: Any) -> None:
    tabla = calcular(_muchas(29))
    assert tabla.casos == 29
    assert estimar(tabla, _datos(), FIN) == EstimacionRelicitacion()


def test_si_la_regla_de_seis_a_tres_meses_acierta_mas_la_tabla_no_se_publica(
    calcular: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    avisos: list[str] = []
    monkeypatch.setattr(relicitacion.log, "warning", lambda evento, **_: avisos.append(evento))
    # Repartidos alrededor de la regla: quitar un órgano aleja la mitad de los demás de ella.
    tabla = calcular(_muchas(60, (-9, -6, -4.5, -3, 0)))
    assert tabla.error_regla_meses < tabla.error_tabla_meses
    assert tabla.margenes == {}
    assert avisos == ["relicitacion_tabla_no_publicada"]


def test_una_familia_con_pocos_casos_usa_la_general_si_no_la_desmiente(calcular: Any) -> None:
    igual = [fila for organo in range(100, 112) for fila in _pareja(organo, 10, cpv="48000000")]
    distinta = [fila for organo in range(200, 212) for fila in _pareja(organo, 30, cpv="90000000")]
    tabla = calcular([*_muchas(60), *igual, *distinta])
    assert estimar(tabla, _datos(cpv="48000000"), FIN).relicitacion_n == 84
    assert estimar(tabla, _datos(cpv="90000000"), FIN).relicitacion_n is None


@pytest.mark.parametrize(
    "cambio",
    [
        pytest.param({"titulo": "Limpieza de edificios municipales"}, id="otro_objeto"),
        pytest.param({"publicacion": date(2023, 2, 1)}, id="antes_de_180_dias"),
        pytest.param({"publicacion": date(2023, 12, 1)}, id="mas_de_un_ano_antes_del_fin"),
        pytest.param({"cpv": "79000000"}, id="otro_cpv"),
    ],
)
def test_lo_que_no_es_el_concurso_siguiente(calcular: Any, cambio: dict[str, Any]) -> None:
    contrato, siguiente = _pareja(1, 10)
    siguiente.update(cambio)  # type: ignore[typeddict-item]  # cambio de test, por claves
    filas = sorted([contrato, siguiente], key=lambda f: (str(f["cpv"])[:4], f["publicacion"]))
    assert calcular(filas).casos == 0


def test_dos_contratos_paralelos_con_el_mismo_titulo_no_se_emparejan(calcular: Any) -> None:
    contrato, siguiente = _pareja(1, 10)
    paralelo = _expediente("1-P", 1, contrato["publicacion"] + timedelta(days=30))
    assert calcular([contrato, paralelo, siguiente]).casos == 0


def test_guarda_los_vigentes_cuyo_concurso_ya_ha_salido(calcular: Any) -> None:
    """También el que acabó hace poco: si no, seguiría vivo por su margen."""
    vigente = _pareja(1, -2, fin=date(2027, 2, 1))
    acabado = _pareja(2, 3, fin=date(2026, 8, 1))
    antiguo = _pareja(3, 10, fin=date(2020, 1, 1))
    publicados = calcular([*vigente, *acabado, *antiguo]).publicados
    assert publicados == {
        "1-A": ConcursoPublicado(licitacion_id="1-B", limite=date(2027, 1, 1)),
        "2-A": ConcursoPublicado(licitacion_id="2-B", limite=date(2026, 11, 30)),
    }


@pytest.mark.parametrize(
    ("acabo_hace", "campos", "se_guarda"),
    [
        pytest.param(700, {}, True, id="su_prorroga_de_dos_anos_sigue"),
        pytest.param(760, {}, False, id="su_prorroga_ya_se_agoto"),
        pytest.param(700, {"valor_estimado": 100_000.0}, False, id="sin_prorroga"),
        # Empezó dos años antes de lo que dice su duración: la prórroga ya está gastada.
        pytest.param(
            700,
            {"fecha_inicio": (HOY - timedelta(days=700 + 1100)).isoformat()},
            False,
            id="parte_ya_gastada",
        ),
    ],
)
def test_el_concurso_que_salio_hace_mas_de_un_ano_se_guarda_mientras_quepa_la_prorroga(
    calcular: Any, acabo_hace: int, campos: dict[str, Any], se_guarda: bool
) -> None:
    """Renovaciones sigue enseñando ese contrato, y diría que su concurso no consta."""
    pareja = _pareja(1, 2, fin=HOY - timedelta(days=acabo_hace), **campos)
    assert ("1-A" in calcular(pareja).publicados) is se_guarda


@pytest.mark.parametrize(
    ("sistema", "limite", "se_guarda"),
    [("sda", AYER, None), ("sda", MANANA, MANANA), ("marco", AYER, AYER)],
)
def test_un_sda_no_cierra_con_el_plazo_de_su_primera_fase(
    calcular: Any, sistema: str, limite: date, se_guarda: date | None
) -> None:
    contrato, siguiente = _pareja(1, -2, fin=date(2027, 2, 1))
    siguiente.update(sistema_contratacion=sistema, fecha_limite=limite.isoformat())
    assert calcular([contrato, siguiente]).publicados["1-A"].limite == se_guarda


def test_el_plazo_es_el_dia_peninsular_del_cierre(calcular: Any) -> None:
    contrato, siguiente = _pareja(1, -2, fin=date(2027, 2, 1))
    siguiente["fecha_limite"] = "2027-02-28T23:00:00+00:00"
    assert calcular([contrato, siguiente]).publicados["1-A"].limite == date(2027, 3, 1)
