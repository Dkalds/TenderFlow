"""Escenario del acuerdo marco como entidad de la ficha (CU-36)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.aggregates import AggregateRepository
from shared.dates import hoy_peninsular
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import declarar_nif, exigir, sembrar_adjudicacion, sembrar_lote
from tests.semilla_ficha import duplicado

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: NIF de prueba de la organización del escenario.
NIF_PROPIO = "B11223344"  # pragma: allowlist secret -- NIF de prueba

MARCO = "AM-TI-2026"
#: Un marco y su basado tal como llegan de TED, que sí publica el enlace.
MARCO_TED = "ted:649072-2024"
BASADO_TED = "ted:684052-2026"


def _admitir(licitacion_id: str, nombre: str, nif: str, lote_id: int | None = None) -> None:
    """Lo que escribe la ingesta cuando el marco se adjudica: una fila por admitido y lote."""
    sembrar_adjudicacion(
        licitacion_id, nombre, nif=nif, lote_id=lote_id, fecha_adjudicacion="2026-03-01"
    )


def _basado_ted(licitacion_id: str, titulo: str, marco_ref: str) -> None:
    sembrar_licitacion(
        licitacion_id,
        titulo,
        fuente="ted",
        sistema_contratacion="basado_marco",
        marco_ref=marco_ref,
    )


def test_cu36_acuerdo_marco_en_la_ficha(client, api_db):
    """CU-36 — admitidos, vigencia, pertenencia, basados enlazados o sin dato, y Renovaciones."""
    fin = (datetime.now().astimezone() + timedelta(days=90)).date().isoformat()
    sembrar_licitacion(
        MARCO,
        "Acuerdo marco de servicios de desarrollo SAP",
        estado="RES",
        sistema_contratacion="marco",
        fecha_fin=fin,
        tecnologia="SAP",
    )
    lote_1, lote_2 = sembrar_lote(MARCO, "1"), sembrar_lote(MARCO, "2")
    _admitir(MARCO, "Mi Empresa SL", NIF_PROPIO, lote_1)
    _admitir(MARCO, "Mi Empresa SL", NIF_PROPIO, lote_2)
    _admitir(MARCO, "Rival Uno SA", "A28000001", lote_1)
    # PLACSP dice que es un basado, pero no de qué marco: solo lo nombra el título.
    sembrar_licitacion(
        "CB-2026-014",
        "Desarrollo SAP para la Agencia, basado en el AM-TI-2026",
        sistema_contratacion="basado_marco",
    )
    sembrar_licitacion("EXP-ABIERTO-2026", "Soporte SAP", sistema_contratacion="ninguno")
    # Un marco que aún se licita: la fuente publica cuánto dura, no desde cuándo.
    sembrar_licitacion(
        "AM-EN-LICITACION",
        "Acuerdo marco de ciberseguridad",
        sistema_contratacion="marco",
        duracion_valor=4,
        duracion_unidad="ANN",
    )
    # TED sí publica el marco de cada basado.
    sembrar_licitacion(
        MARCO_TED,
        "Acuerdo marco de servicios de nube",
        fuente="ted",
        estado="RES",
        sistema_contratacion="marco",
    )
    _admitir(MARCO_TED, "Mi Empresa SL", NIF_PROPIO)
    _admitir(MARCO_TED, "Rival Dos SA", "A28000002")
    _basado_ted(BASADO_TED, "Servicios de nube para la Consejería", MARCO_TED)
    # Un basado que cita una fila recogida antes de v178: existe, pero no consta como marco.
    sembrar_licitacion("ted:500000-2025", "Acuerdo marco de licencias", fuente="ted", estado="RES")
    _admitir("ted:500000-2025", "El Único Guardado SA", "A28000003")
    _basado_ted("ted:700002-2026", "Licencias para el Instituto", "ted:500000-2025")
    # Un basado cuyo marco no es de TI: la referencia está, la fila no.
    _basado_ted(
        "ted:700001-2026", "Licencias ofimáticas, basado en acuerdo marco", "ted:111111-2020"
    )

    sesion = abrir_sesion("marcos@example.com", client)
    org = {"organization_id": sesion.organization_id}

    def marco_de(licitacion_id: str, codigo: int = 200) -> Any:
        return exigir(sesion.get(f"/licitaciones/{licitacion_id}/marco", params=org), codigo)

    # La ficha dice qué es el expediente: de ahí decide la pantalla si pide el marco.
    assert exigir(sesion.get(f"/licitaciones/{MARCO}"))["sistema_contratacion"] == "marco"

    # Sin NIF declarado: admitidos y vigencia sí, pertenencia no se afirma.
    marco = marco_de(MARCO)
    assert marco["sistema"] == "marco"
    assert marco["identidad_conocida"] is False
    assert marco["organizacion_admitida"] is None
    # Tres filas de adjudicación, dos empresas.
    assert marco["admitidos_total"] == 2
    assert (marco["vigencia"]["fecha_fin"], marco["vigencia"]["origen"]) == (fin, "real")
    assert marco["vigencia"]["dias_restantes"] in (89, 90, 91)
    # Ningún basado lo cita —PLACSP no publica ese enlace—: sin dato, no cero.
    assert (marco["basados_total"], marco["basados"]) == (None, [])

    declarar_nif(sesion, NIF_PROPIO)

    # Con NIF: tu organización está, va la primera y con sus dos lotes.
    marco = marco_de(MARCO)
    assert (marco["identidad_conocida"], marco["organizacion_admitida"]) == (True, True)
    propia, rival = marco["admitidos"]
    assert (propia["es_tu_organizacion"], propia["lotes"]) == (True, ["1", "2"])
    assert (rival["nombre"], rival["es_tu_organizacion"]) == ("Rival Uno SA", False)

    # Un basado sin enlace dice que lo es y deja lo demás sin dato: el título no se interpreta.
    basado = marco_de("CB-2026-014")
    assert (basado["sistema"], basado["admitidos"]) == ("basado_marco", [])
    for campo in (
        "marco",
        "marco_referencia",
        "admitidos_total",
        "organizacion_admitida",
        "vigencia",
    ):
        assert basado[campo] is None, campo

    # Un basado con su marco: compiten los admitidos del marco, y tu organización es uno.
    enlazado = marco_de(BASADO_TED)
    assert enlazado["sistema"] == "basado_marco"
    assert enlazado["marco"]["licitacion_id"] == MARCO_TED
    assert enlazado["marco"]["titulo"] == "Acuerdo marco de servicios de nube"
    assert (enlazado["admitidos_total"], enlazado["organizacion_admitida"]) == (2, True)
    assert enlazado["basados_total"] is None  # los basados son del marco, no de otro basado

    # Y el marco enseña los contratos basados que lo citan.
    con_basados = marco_de(MARCO_TED)
    assert con_basados["basados_total"] == 1
    assert [b["licitacion_id"] for b in con_basados["basados"]] == [BASADO_TED]

    # La PSCP también lo publica, con el identificador que lleva la fila de su marco.
    marco_pscp = "pscp:54375341-9cf5-b603-fd2e-74ab51c2c8de:CTTI-2019-20131"
    sembrar_licitacion(
        marco_pscp, "Acord marc", fuente="pscp", estado="EJEC", sistema_contratacion="marco"
    )
    _admitir(marco_pscp, "Rival Uno SA", "A28000001")
    for basado, ref in (("pscp:B1", marco_pscp), ("pscp:B2", "pscp:1be79c99:2021.07")):
        sembrar_licitacion(
            basado, "Basat", fuente="pscp", sistema_contratacion="basado_marco", marco_ref=ref
        )
    catalan = marco_de("pscp:B1")
    assert (catalan["marco"]["licitacion_id"], catalan["admitidos_total"]) == (marco_pscp, 1)
    assert marco_de(marco_pscp)["basados_total"] == 1
    assert marco_de("pscp:B2")["marco_referencia"] == "PSCP 2021.07"

    # La fila citada no consta como marco: se enlaza, pero su adjudicatario no se da por admitido.
    antiguo = marco_de("ted:700002-2026")
    assert antiguo["marco"]["licitacion_id"] == "ted:500000-2025"
    assert (antiguo["admitidos_total"], antiguo["organizacion_admitida"]) == (None, None)

    # El marco existe pero no está en el producto: se da la referencia, no admitidos.
    fuera = marco_de("ted:700001-2026")
    assert (fuera["marco"], fuera["marco_referencia"]) == (None, "TED 111111-2020")
    assert fuera["admitidos_total"] is None

    # Sin inicio ni adjudicación no hay fecha de fin, pero la duración publicada sí viaja.
    en_licitacion = marco_de("AM-EN-LICITACION")["vigencia"]
    assert (en_licitacion["fecha_fin"], en_licitacion["origen"]) == (None, "desconocida")
    assert (en_licitacion["duracion_valor"], en_licitacion["duracion_unidad"]) == (4, "ANN")

    # Un expediente corriente no es un marco.
    corriente = marco_de("EXP-ABIERTO-2026")
    assert (corriente["sistema"], corriente["admitidos_total"]) == ("ninguno", None)

    marco_de("NO-EXISTE", 404)

    # El fin del marco está en Renovaciones, rotulado como marco: una fila por admitido y lote.
    renovaciones = exigir(sesion.get("/competitive/renovaciones", params={"months": 6}))
    del_marco = [
        (r["sistema_contratacion"], r["fecha_fin_efectiva"])
        for r in renovaciones["items"]
        if r["licitacion_id"] == MARCO
    ]
    assert del_marco == [("marco", fin)] * 3


def _sembrar_organo(organo_id: int, nombre: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado) "
            "VALUES (%s, %s, %s)",
            (organo_id, nombre, nombre.lower()),
        )


def test_cu36_en_que_marcos_y_sda_conviene_entrar(client, api_db):
    """CU-36 — lo que generan los que admiten empresas: lo enlazado y lo del órgano, aparte."""
    hoy = hoy_peninsular()
    reciente, antiguo = (str(hoy - timedelta(days=d)) for d in (30, 400))
    _sembrar_organo(1, "Agencia de Compras")
    _sembrar_organo(2, "Consorcio")
    comun = {"organo_id": 1, "sistema_contratacion": "basado_sda", "estado": "RES"}

    def basado(licitacion_id: str, *importes: float | None, fecha: str = reciente, **campos: Any):
        sembrar_licitacion(
            licitacion_id, f"Basado {licitacion_id}", fecha_limite=None, **{**comun, **campos}
        )
        for i, importe in enumerate(importes):
            sembrar_adjudicacion(
                licitacion_id, f"Empresa {i}", importe_adjudicado=importe, fecha_adjudicacion=fecha
            )

    # Dos SDA del mismo órgano: PLACSP no dice de cuál sale cada basado. El Consorcio no ha
    # adjudicado ninguno.
    for ident, organo_id in (("SDA-1", 1), ("SDA-2", 1), ("SDA-NUEVO", 2)):
        sembrar_licitacion(
            ident, "SDA de software", organo_id=organo_id, sistema_contratacion="sda"
        )
    basado("B-1", 100_000.0)
    # Una UTE: una fila por empresa, con el importe del contrato en cada una.
    basado("B-UTE", 50_000.0, 50_000.0, fecha=str(hoy))
    basado("B-ANTIGUO", 900_000.0, fecha=antiguo)
    basado("B-ANULADO", 900_000.0, estado="ANUL")
    basado("B-DE-MARCO", 900_000.0, sistema_contratacion="basado_marco")
    # Dos adjudicatarios de un expediente sin lotes se suman, y un cero es que no se publicó.
    basado("B-DOS", 30_000.0, 10_000.0)
    basado("B-SIN-IMPORTE", 0.0)
    # Su fuente dice de qué sistema es, aunque ese no esté en la base: no es «del órgano».
    basado("B-DE-FUERA", 900_000.0, marco_ref="pscp:no-esta")
    basado("B-DE-FUERA-2", 900_000.0)
    basado("pscp:b2", 900_000.0, fuente="pscp", marco_ref="pscp:no-esta")
    duplicado("pscp:b2", "B-DE-FUERA-2", "confirmed")
    # La PSCP sí enlaza, y la fila que enseña el producto es la de PLACSP.
    sembrar_licitacion("pscp:sda", "SDA de software", fuente="pscp", sistema_contratacion="sda")
    duplicado("pscp:sda", "SDA-1", "confirmed")
    basado("B-ENLAZADO", 20_000.0, importe=0.0)
    basado("pscp:b", 20_000.0, fuente="pscp", marco_ref="pscp:sda")
    duplicado("pscp:b", "B-ENLAZADO", "confirmed")

    sesion = abrir_sesion("entrar@example.com", client)
    org = {"organization_id": sesion.organization_id}
    del_organo = {"contratos": 4, "importe": 190_000.0}
    enlazado = {"contratos": 1, "importe": 20_000.0}

    en_plazo = exigir(sesion.get("/licitaciones/en-plazo"))["items"]
    assert {
        i["id_externo"]: (i["negocio_enlazado"], i["negocio_del_organo"]) for i in en_plazo
    } == {
        "SDA-1": (enlazado, del_organo),
        "SDA-2": (None, del_organo),
        # Nada que contar es «sin dato», no cero.
        "SDA-NUEVO": (None, None),
    }

    ficha = exigir(sesion.get("/licitaciones/SDA-1/marco", params=org))
    assert (ficha["negocio_enlazado"], ficha["negocio_del_organo"]) == (enlazado, del_organo)
    assert [(b["licitacion_id"], b["importe"]) for b in ficha["basados"]] == [("B-ENLAZADO", None)]
    assert ficha["ultimos_del_organo"] == [
        {
            "licitacion_id": ident,
            "titulo": f"Basado {ident}",
            "importe_adjudicado": importe,
            "fecha_adjudicacion": fecha,
        }
        for ident, importe, fecha in (
            ("B-UTE", 50_000.0, str(hoy)),
            ("B-1", 100_000.0, reciente),
            ("B-DOS", 40_000.0, reciente),
            ("B-SIN-IMPORTE", None, reciente),
        )
    ]
    assert ficha["admite_empresas"] is True

    sin_nada = exigir(sesion.get("/licitaciones/SDA-NUEVO/marco", params=org))
    assert (sin_nada["negocio_del_organo"], sin_nada["ultimos_del_organo"]) == (None, [])
    # Se ha contado y no hay; sin saber qué órgano es, no se ha podido contar.
    sembrar_licitacion("SDA-SIN-ORGANO", "SDA", organo_id=None, sistema_contratacion="sda")
    sin_organo = exigir(sesion.get("/licitaciones/SDA-SIN-ORGANO/marco", params=org))
    assert (sin_nada["sin_organo"], sin_organo["sin_organo"]) == (False, True)


def test_el_radar_solo_descarta_con_la_lista_de_un_acuerdo_marco(api_db):
    """De un SDA o de una fila sin sistema no hay lista de admitidos de la que quedar fuera."""
    for ident, sistema in (("AM", "marco"), ("SDA", "sda"), ("SIN-SISTEMA", None)):
        sembrar_licitacion(ident, ident, estado="RES", sistema_contratacion=sistema)
        _admitir(ident, "Rival Uno SA", "A28000001")

    admitidos = AggregateRepository().admitidos_de_marcos(["AM", "SDA", "SIN-SISTEMA"])

    assert admitidos == {"AM": ({"A28000001"}, False)}
