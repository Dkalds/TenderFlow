"""Cómo se entiende la hoja de ofertas de una empresa (CU-59): cabeceras, celdas y pistas."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from services.historico_reglas import (
    DatoIlegibleError,
    cabecera_y_filas,
    claves_de_expediente,
    codigo_de_motivo,
    columnas_de,
    es_el_mismo_organo,
    leer_euros,
    leer_fecha,
    leer_lote,
    pistas_de_enlace,
    resultado_de,
)
from shared.hoja_calculo import FilaDeHoja, Pestana, leer_hojas
from shared.public_ref import codificar_ref

_HOY = date(2027, 1, 2)
_PLANTILLA = Path(__file__).parents[1] / "web/public/plantilla-historico-ofertas.csv"


def test_la_plantilla_que_se_descarga_se_reconoce_entera() -> None:
    [(_, [cabecera])] = leer_hojas(_PLANTILLA.read_bytes())
    assert list(columnas_de(cabecera.celdas).values()) == list(range(len(cabecera.celdas)))
    assert len(cabecera.celdas) == 10


def test_la_cabecera_se_busca_bajo_los_titulos_y_en_la_hoja_que_la_tiene() -> None:
    portada = [FilaDeHoja(1, ["Informe comercial"])]
    datos = [
        FilaDeHoja(1, ["Ofertas 2025"]),
        FilaDeHoja(3, ["EXPTE.", "", "Importe con IVA", "ESTADO"]),
        FilaDeHoja(4, ["1/25", "x", "10", "Ganada", "suelta"]),
    ]
    tabla = cabecera_y_filas([Pestana("Portada", portada), Pestana("Datos", datos)])
    assert tabla.cabeceras == ["EXPTE.", "Columna 2", "Importe con IVA", "ESTADO", "Columna 5"]
    # El importe con IVA no se toma solo: la base de Outvey es sin impuestos.
    assert tabla.columnas == {"expediente": 0, "resultado": 3}
    assert [fila.n for _, fila in tabla.filas] == [4]
    assert (tabla.leidas, tabla.sin_leer) == (["Datos"], ["Portada"])


@pytest.mark.parametrize(
    ("texto", "euros"),
    [
        ("1.234.567,89 €", 1_234_567.89),
        ("100000", 100_000),
        ("100.000", 100_000),
        ("1234,5", 1234.5),
        ("1234.56", 1234.56),
        ("12,345.67", 12_345.67),
        ("0,126", 0.13),
        ("n/d", None),
        ("-", None),
    ],
)
def test_los_importes_se_leen_a_la_espanola(texto: str, euros: float | None) -> None:
    assert leer_euros(texto, "Precio") == euros


@pytest.mark.parametrize("texto", ["12,345", "aprox. 5000", "-300", "1.23.4", "9" * 13])
def test_un_importe_dudoso_no_se_adivina(texto: str) -> None:
    with pytest.raises(DatoIlegibleError, match="Precio"):
        leer_euros(texto, "Precio")


def test_las_fechas_son_dia_mes_y_ya_han_pasado() -> None:
    assert leer_fecha("3/4/2025", "F", _HOY) == date(2025, 4, 3)
    assert leer_fecha("03-04-25", "F", _HOY) == date(2025, 4, 3)
    assert leer_fecha("2025-04-03 00:00:00", "F", _HOY) == date(2025, 4, 3)
    assert leer_fecha("", "F", _HOY) is None
    for texto in ("04/25/2025", "abril", "03/01/2027", "01/01/0025"):
        with pytest.raises(DatoIlegibleError):
            leer_fecha(texto, "F", _HOY)


def test_el_lote_es_uno_y_sin_ceros_delante() -> None:
    assert [leer_lote(t) for t in ("Lote 02", "3", "", "Sin lotes", "Único")] == [
        "2",
        "3",
        None,
        None,
        None,
    ]
    with pytest.raises(DatoIlegibleError, match="una fila por lote"):
        leer_lote("1 y 2")


def test_adjudicada_a_secas_no_dice_quien_gano() -> None:
    assert resultado_de("GANADA") == "ganada"
    assert resultado_de("No adjudicada") == "perdida"
    assert resultado_de("No presentada") == "no_presentada"
    assert resultado_de("En evaluación") == "presentada"
    assert resultado_de("Adjudicada") is None
    assert resultado_de("") is None


def test_el_motivo_va_a_su_codigo_solo_si_apunta_a_uno() -> None:
    assert codigo_de_motivo("Precio demasiado alto", "lost") == "precio"
    assert codigo_de_motivo("Precio y puntuación técnica", "lost") == "otro"
    assert codigo_de_motivo("Falta de margen", "withdrawn") == "sin_rentabilidad"
    assert codigo_de_motivo("", "lost") is None


def test_el_enlace_se_busca_en_cada_forma_en_que_se_copia() -> None:
    lic = "https://contrataciondelestado.es/sindicacion/licitacionesPerfilContratante/123"
    interno = pistas_de_enlace(
        f"https://app.test/detalle?lic={lic.replace(':', '%3A').replace('/', '%2F')}"
    )
    assert lic in interno.ids
    publico = pistas_de_enlace(f"https://app.test/licitaciones/madrid/x/{codificar_ref(lic)}")
    assert lic in publico.ids
    ted = pistas_de_enlace("https://ted.europa.eu/es/notice/-/detail/666003-2026")
    assert "ted:666003-2026" in ted.ids
    placsp = pistas_de_enlace("https://contrataciondelestado.es/wps/poc?idEvl=AbC%2B1")
    assert placsp.id_evl
    assert pistas_de_enlace("-") == (frozenset(), None, None)


def test_el_numero_se_compara_sin_prefijo_ni_ceros() -> None:
    assert claves_de_expediente("Exp. nº 0012/2025") & claves_de_expediente("12/2025")
    assert claves_de_expediente("Expediente: SU-7") & claves_de_expediente("su 07")
    assert not claves_de_expediente("12/2025") & claves_de_expediente("12/2024")


def test_el_organo_tolera_abreviaturas_pero_no_una_palabra_generica() -> None:
    assert es_el_mismo_organo("Ayto. de Getafe", "Junta de Gobierno del Ayuntamiento de Getafe")
    assert not es_el_mismo_organo("Ayuntamiento", "Ayuntamiento de Getafe")
    assert not es_el_mismo_organo("Ayuntamiento de Parla", "Ayuntamiento de Getafe")
    assert not es_el_mismo_organo("Ayuntamiento de Parla", None)
    assert es_el_mismo_organo("Ayuntamiento de Parla (Madrid)", "Ajuntament de Parla - Madrid")
    assert es_el_mismo_organo(
        "Diputación de Cádiz", "Presidencia de la Diputación Provincial de Cádiz"
    )
    assert es_el_mismo_organo("Canal de Isabel II", "CANAL DE ISABEL II, S.A.")
    assert es_el_mismo_organo(
        "Hospital Universitario La Paz",
        "Servicio Madrileño de Salud - Hospital Universitario La Paz",
    )


@pytest.mark.parametrize(
    ("hoja", "publicado"),
    [
        ("Ayuntamiento de Santiago", "Ayuntamiento de Santiago del Teide"),
        ("Ayuntamiento de San Juan", "Ayuntamiento de San Juan de Alicante"),
        ("Universidad de Madrid", "Universidad Politécnica de Madrid"),
        # Sin decir qué es, lo de delante puede ser parte del topónimo.
        ("San Juan", "Ayuntamiento de Torres de San Juan"),
        (
            "Ayuntamiento de Parla - Concejalía de Obras",
            "Ayuntamiento de Getafe - Concejalía de Obras",
        ),
        ("Junta de Gobierno Local", "Secretaría de la Junta de Gobierno Local"),
    ],
)
def test_un_organo_con_parte_del_nombre_de_otro_lo_decide_la_persona(
    hoja: str, publicado: str
) -> None:
    assert not es_el_mismo_organo(hoja, publicado)
    assert not es_el_mismo_organo(publicado, hoja)


def test_las_pestanas_con_las_mismas_cabeceras_se_leen_juntas() -> None:
    """Una pestaña por año: se leía la más antigua y las demás se perdían sin decirlo."""
    titulos = ["Expte.", "Estado"]
    tabla = cabecera_y_filas(
        [
            Pestana("Resumen", [FilaDeHoja(1, ["Total", "12"])]),
            Pestana("2024", [FilaDeHoja(1, titulos), FilaDeHoja(2, ["1/24", "Ganada"])]),
            Pestana(
                "2025",
                [
                    FilaDeHoja(1, ["Ofertas de 2025"]),
                    FilaDeHoja(2, [" EXPTE. ", "estado"]),
                    FilaDeHoja(3, ["1/25", "Perdida", "nota suelta"]),
                ],
            ),
            Pestana("Clientes", [FilaDeHoja(1, ["Expte.", "Teléfono"]), FilaDeHoja(2, ["1", "2"])]),
            Pestana("2013", []),
        ]
    )
    assert tabla.cabeceras == ["Expte.", "Estado", "Columna 3"]
    assert [(pestana, fila.n) for pestana, fila in tabla.filas] == [("2024", 2), ("2025", 3)]
    assert (tabla.leidas, tabla.sin_leer) == (["2024", "2025"], ["Resumen", "Clientes", "2013"])
