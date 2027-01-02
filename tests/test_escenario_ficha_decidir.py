"""Escenario de la ficha como sitio donde se decide si presentarse (CU-35)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from db.database import connect
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.ml_comun import sembrar_prediccion
from tests.recorridos import (
    abrir_oportunidad,
    declarar_nif,
    exigir,
    insertar,
    sembrar_adjudicacion,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: NIF de prueba de la organización del escenario.
NIF_PROPIO = "B11223344"  # pragma: allowlist secret -- NIF de prueba


def _instante(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _ganado(licitacion_id: str, importe: float, hace: timedelta) -> None:
    """Relativo a hoy: una fecha fija entra en los tres años o sale de ellos según el día."""
    sembrar_adjudicacion(
        licitacion_id,
        "Mi Empresa SL",
        nif=NIF_PROPIO,
        importe_adjudicado=importe,
        fecha_adjudicacion=(datetime.now().astimezone() - hace).date().isoformat(),
    )


def _ampliar_plazo(licitacion_id: str, *, antes: str, despues: str) -> None:
    """Lo que escribe la ingesta cuando el órgano amplía el plazo."""
    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET fecha_limite = %s WHERE id_externo = %s",
            (despues, licitacion_id),
        )
    insertar(
        "licitaciones_history",
        id_externo=licitacion_id,
        captured_at="2099-01-01T00:00:00+00:00",
        source="test",
        changed_fields=json.dumps(["fecha_limite"]),
        snapshot_json=json.dumps({"fecha_limite": antes}),
    )


def test_cu35_el_precio_empieza_por_lo_ya_adjudicado(client, api_db):
    """CU-35 — contratos parecidos que se pueden abrir, y la estimación sin cifra única."""
    sin_iva = {"cpv": "72267100", "importe_tipo": "sin_iva", "importe_base_sin_iva": 100_000.0}
    sembrar_licitacion("EXP-PRECIO", "Soporte SAP 2026", **sin_iva)
    for i in range(8):
        parecido = f"EXP-PARECIDO-{i}"
        plazo = (datetime.now().astimezone() - timedelta(days=60)).isoformat()
        sembrar_licitacion(
            parecido, f"Soporte SAP {i}", estado="RES", fecha_limite=plazo, **sin_iva
        )
        _ganado(parecido, 90_000.0 - 1_000 * i, timedelta(days=10 + i))
    with connect() as conn:
        sembrar_prediccion(conn, "EXP-PRECIO", 0.02, 0.1, 0.37, version=1)
    sesion = abrir_sesion("precio@example.com", client)

    precio = exigir(sesion.get("/licitaciones/EXP-PRECIO/escenarios-precio"))
    assert precio["distribution"]["n"] == len(precio["comparables"]) == 8
    ultimo = precio["comparables"][0]
    assert (ultimo["licitacion_id"], ultimo["titulo"]) == ("EXP-PARECIDO-0", "Soporte SAP 0")
    assert ultimo["discount"] == pytest.approx(0.1)
    exigir(sesion.get(f"/licitaciones/{ultimo['licitacion_id']}"))

    # Sin una versión que mejore a la mediana, la API no da la suya por buena.
    estimacion = exigir(sesion.get("/licitaciones/EXP-PRECIO/prediccion-baja"))
    assert (estimacion["p10"], estimacion["p90"]) == (0.02, 0.37)
    assert not estimacion.get("p50_fiable")


def test_cu35_decidir_desde_la_ficha(client, api_db):
    """CU-35 — novedades, ¿cumplo?, indicios, historial propio, referencias, dossier y oportunidad."""
    del_segmento = {"cpv": "72267100", "organo_contratacion": "Ayuntamiento de Getafe"}
    sembrar_licitacion("EXP-DEC-2024", "Soporte SAP 2024", estado="RES", **del_segmento)
    sembrar_licitacion(
        "EXP-DEC-2026",
        "Soporte SAP 2026",
        valor_estimado=300_000.0,
        tipo_contrato="2",
        tipos_anuncio="DOC_CD,DOC_CN",
        **del_segmento,
    )
    # Otro órgano y otro CPV, para que no cuente en el historial del segmento;
    # adjudicado hace cien días, dentro de los tres años de las referencias.
    sembrar_licitacion(
        "EXP-DEC-OTRO",
        "Licencias Microsoft",
        cpv="48000000",
        organo_contratacion="Diputación de Toledo",
        estado="RES",
    )
    _ganado("EXP-DEC-2024", 200_000.0, timedelta(days=4 * 365))
    _ganado("EXP-DEC-OTRO", 90_000.0, timedelta(days=100))
    sesion = abrir_sesion("decide@example.com", client)
    org = {"organization_id": sesion.organization_id}
    ficha = "/licitaciones/EXP-DEC-2026"

    # Primera visita: no hay con qué comparar, así que no hay novedades.
    primera = exigir(sesion.post(f"{ficha}/visita"))
    assert (primera["desde"], primera["items"]) == (None, [])

    # El órgano amplía el plazo; la siguiente visita lo cuenta.
    _ampliar_plazo(
        "EXP-DEC-2026", antes="2027-01-15T10:00:00+00:00", despues="2027-01-30T10:00:00+00:00"
    )
    segunda = sesion.post(f"{ficha}/visita").json()
    assert segunda["desde"] is not None
    assert [n["licitacion_id"] for n in segunda["items"]] == ["EXP-DEC-2026"]

    # Visitar la ficha no mueve la «última visita» del Resumen: sin otra marca,
    # su corte es el tope de 14 días, anterior a la primera visita a la ficha.
    resumen = exigir(sesion.get("/analytics/resumen/desde-mi-ultima-visita"))
    assert _instante(resumen["desde"]) < _instante(primera["visto_en"])

    # ¿Cumplo? sin abrir la oportunidad: sin ficha ni condiciones no hay requisitos.
    checklist = exigir(sesion.get(f"{ficha}/checklist", params=org))
    assert (checklist["organization_id"], checklist["cumple"]) == (sesion.organization_id, 0)
    exigir(sesion.get("/licitaciones/NO-EXISTE/checklist", params=org), 404)

    # El anuncio (CODICE, v148) pide un volumen de negocios de 3 veces el valor
    # estimado: indicio con su artículo.
    insertar(
        "licitacion_solvencia",
        licitacion_id="EXP-DEC-2026",
        orden=1,
        clase="economica",
        tipo_codigo="5",
        descripcion="Volumen anual de negocios del mejor ejercicio",
        umbral_importe=900_000.0,
        moneda="EUR",
        fecha_extraccion="2026-09-01T08:00:00+00:00",
    )
    condiciones = exigir(sesion.get(f"{ficha}/condiciones-oficiales"))
    (indicio,) = condiciones["indicios"]
    assert indicio["codigo"] == "solvencia_economica_excesiva"
    assert indicio["base_legal"].startswith("Art. 87.1.a) LCSP")
    # Servicios de más de 100.000 €: recurso especial, 15 días hábiles desde el 1 de septiembre.
    assert condiciones["plazo_recurso"]["vence"] == "2026-09-22"

    # Sin NIF declarado, el historial lo dice en vez de enseñar ceros.
    sin_nif = sesion.get(f"{ficha}/historial-propio", params=org).json()
    assert sin_nif["identidad_conocida"] is False
    declarar_nif(sesion, NIF_PROPIO)

    # Con NIF: lo ganado con el órgano y en el CPV, sin contar el propio expediente.
    historial = sesion.get("/licitaciones/EXP-DEC-2024/historial-propio", params=org).json()
    assert historial["identidad_conocida"] is True
    assert historial["con_organo"]["expedientes"] == 0  # el propio expediente no cuenta
    historial = sesion.get(f"{ficha}/historial-propio", params=org).json()
    assert historial["con_organo"]["expedientes"] == 1
    assert historial["en_cpv4"]["expedientes"] == 1
    assert [a["licitacion_id"] for a in historial["recientes"]] == ["EXP-DEC-2024"]

    # Con NIF, la capacidad propone como referencia lo ganado en los últimos tres años.
    capacidad = exigir(sesion.get(f"/organizations/{sesion.organization_id}/capabilities"))
    assert [(r["expediente_id"], r["organo"]) for r in capacidad["referencias_sugeridas"]] == [
        ("EXP-DEC-OTRO", "Diputación de Toledo")
    ]

    # El dossier de decisión es un PDF.
    dossier = sesion.get(f"{ficha}/dossier.pdf", params=org)
    assert dossier.status_code == 200, dossier.text
    assert dossier.headers["content-type"] == "application/pdf"
    assert dossier.content.startswith(b"%PDF")

    # Abrir la oportunidad desde la ficha, y encontrarla por el expediente exacto.
    def abiertas(licitacion_id: str) -> list[int]:
        filtro = {**org, "licitacion_id": licitacion_id}
        encontradas = sesion.get("/pursuits", params=filtro).json()
        assert encontradas["total"] == len(encontradas["items"])
        return [p["id"] for p in encontradas["items"]]

    assert abiertas("EXP-DEC-2026") == []
    creada = abrir_oportunidad(sesion, "EXP-DEC-2026")
    assert abiertas("EXP-DEC-2026") == [creada["id"]]
    # Igualdad exacta: un prefijo del id no la encuentra.
    assert abiertas("EXP-DEC") == []
