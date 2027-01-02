"""Cuándo se espera el concurso siguiente: el grupo, el margen, la tabla y su control."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.repositories.relicitacion import DatosProrroga, ExpedienteRow
from services import relicitacion
from services.relicitacion import (
    ConcursoPublicado,
    Margen,
    TablaRelicitacion,
    calcular_tabla,
    estimar,
    grupo_de,
    preparar_desde,
)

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


def _tabla(**campos: Any) -> TablaRelicitacion:
    return TablaRelicitacion(
        **{
            "margenes": {
                "": {
                    "una": Margen(n=91, p25=5.0, p50=10.6, p75=14.1),
                    "varias": Margen(n=63, p25=0.0, p50=13.5, p75=24.8),
                },
                "48": {"una": Margen(n=40, p25=1.0, p50=2.0, p75=3.0), "varias": None},
            },
            "publicados": {},
            "casos": 154,
            "error_tabla_meses": 7.7,
            "error_regla_meses": 12.2,
            **campos,
        }
    )


def test_la_estimacion_es_un_margen_con_su_muestra() -> None:
    assert estimar(_tabla(), _datos(), FIN) == {
        "relicitacion_desde": "2027-06-02",
        "relicitacion_central": "2027-11-20",
        "relicitacion_hasta": "2028-03-05",
        "relicitacion_n": 91,
        "relicitacion_grupo": "una",
        "relicitacion_licitacion_id": None,
        "relicitacion_limite": None,
    }


def test_la_familia_con_muestra_propia_manda_y_la_de_otro_patron_no_se_estima() -> None:
    assert estimar(_tabla(), _datos(cpv="48000000"), FIN)["relicitacion_n"] == 40
    varias = _datos(cpv="48000000", valor_estimado=300_000.0)
    assert estimar(_tabla(), varias, FIN)["relicitacion_desde"] is None
    assert estimar(_tabla(), _datos(valor_estimado=300_000.0), FIN)["relicitacion_n"] == 63


def test_lo_ya_publicado_gana_a_la_estimacion() -> None:
    tabla = _tabla(
        publicados={"L-1": ConcursoPublicado(licitacion_id="L-2", limite=date(2027, 2, 1))}
    )
    estimado = estimar(tabla, _datos(), FIN)
    assert estimado["relicitacion_licitacion_id"] == "L-2"
    assert estimado["relicitacion_limite"] == "2027-02-01"
    assert (estimado["relicitacion_desde"], estimado["relicitacion_n"]) == (None, None)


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
    assert set(estimar(tabla, _datos(**campos), fin).values()) == {None}


def test_se_prepara_tres_meses_antes_de_que_empiece_el_margen() -> None:
    assert preparar_desde(date(2027, 6, 2)) == date(2027, 3, 3)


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
    assert estimar(tabla, _datos(), FIN)["relicitacion_desde"] is None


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
    assert estimar(tabla, _datos(cpv="48000000"), FIN)["relicitacion_n"] == 84
    assert estimar(tabla, _datos(cpv="90000000"), FIN)["relicitacion_n"] is None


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
