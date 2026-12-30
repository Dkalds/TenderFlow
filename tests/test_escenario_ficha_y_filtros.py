"""Escenarios de la ficha del expediente y de los filtros por etiqueta y plazo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, exigir, sembrar_adjudicacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_NIF = "B87654321"  # pragma: allowlist secret -- NIF de prueba


def test_cu02_la_ficha_dice_quien_lo_gano_y_que_se_le_parece(client, api_db):
    """CU-02 — el expediente con su adjudicatario, su predecesor y sus parecidos."""
    titulo = "Mantenimiento de la plataforma SAP S/4HANA municipal"
    comun = {
        "cpv": "72267100",
        "organo_contratacion": "Ayuntamiento de Getafe",
        "tecnologia": "SAP",
    }
    sembrar_licitacion(
        "EXP-FIC-2024",
        titulo,
        estado="ADJ",
        importe=300_000.0,
        fecha_publicacion="2024-03-01",
        **comun,
    )
    sembrar_licitacion("EXP-FIC-2026", titulo, importe=320_000.0, **comun)
    ganado = {
        "nombre": "Integra Sistemas SL",
        "nif": _NIF,
        "importe_adjudicado": 255_000.0,
        "n_ofertas_recibidas": 5,
    }
    sembrar_adjudicacion("EXP-FIC-2024", fecha_adjudicacion="2024-06-15", **ganado)
    sesion = abrir_sesion("ficha@example.com", client)

    # La ficha del contrato anterior dice quién lo ganó, por cuánto y contra cuántos.
    [ganador] = exigir(sesion.get("/licitaciones/EXP-FIC-2024"))["adjudicatarios"]
    assert {campo: ganador[campo] for campo in ganado} == ganado
    # El vigente aún no tiene adjudicatario: lista vacía, no un hueco inventado.
    assert sesion.get("/licitaciones/EXP-FIC-2026").json()["adjudicatarios"] == []

    # Desde el vigente, el predecesor es el anterior y trae a su incumbente.
    parecidos = exigir(sesion.get("/licitaciones/EXP-FIC-2026/similares"))
    assert parecidos["predecesor"]["id_externo"] == "EXP-FIC-2024"
    assert parecidos["predecesor"]["adjudicatario"] == "Integra Sistemas SL"
    assert "EXP-FIC-2024" in {s["id_externo"] for s in parecidos["similares"]}
    assert parecidos["n"] >= 1


def test_cu28_acotar_detalle_y_tablero_por_etiqueta_responsable_y_plazo(client, api_db):
    """CU-28 — lo etiquetado y lo urgente, sobre el conjunto entero y no sobre una página."""
    ana = abrir_sesion("ana.cu28@example.com", client, nombre="Ana Ruiz")
    en = {"organization_id": ana.organization_id}
    # Los cuatro, con una oportunidad abierta cada uno.
    pursuits: dict[str, int] = {}
    for exp, titulo, dias in (
        ("EXP-CU28-A", "Soporte SAP de nóminas", 3),
        ("EXP-CU28-B", "Licencias SAP para hacienda", 20),
        ("EXP-CU28-C", "Migración SAP a la nube", -2),
        ("EXP-CU28-D", "Portal SAP del empleado", 45),
    ):
        plazo = (datetime.now(UTC) + timedelta(days=dias)).strftime("%Y-%m-%dT10:00:00+00:00")
        sembrar_licitacion(exp, titulo, tecnologia="SAP", fecha_limite=plazo)
        pursuits[exp] = abrir_oportunidad(ana, exp)["id"]

    def etiquetar(nombre: str, tipo: str, *objetos: object) -> int:
        nueva = {"nombre": nombre, "color": "#2563eb"}
        etiqueta = int(ana.post("/etiquetas", params=en, json=nueva).json()["id"])
        for objeto in objetos:
            marca = {"etiqueta_id": etiqueta, "objeto_tipo": tipo, "objeto_id": str(objeto)}
            exigir(ana.post("/etiquetas/aplicar", params=en, json=marca))
        return etiqueta

    # En Detalle, etiqueta «Q4» a dos expedientes y filtra por ella.
    q4 = etiquetar("Q4", "favorito", "EXP-CU28-A", "EXP-CU28-C")
    filtro = {"etiqueta": q4, "with_total": "true", **en}
    detalle = exigir(ana.get("/licitaciones/cursor", params=filtro))
    assert {i["id_externo"] for i in detalle["items"]} == {"EXP-CU28-A", "EXP-CU28-C"}
    assert detalle["total"] == 2

    # Marca «Prioritaria» a dos oportunidades.
    dos = (pursuits["EXP-CU28-B"], pursuits["EXP-CU28-D"])
    prioritaria = etiquetar("Prioritaria", "oportunidad", *dos)

    def tablero(**filtros: object) -> tuple[set[str], int]:
        cuerpo = exigir(ana.get("/pursuits", params={"limit": 200, **en, **filtros}))
        return {i["licitacion_id"] for i in cuerpo["items"]}, cuerpo["total"]

    # En el tablero: por etiqueta, por plazo y combinados; el total es el filtrado.
    assert tablero(etiqueta=prioritaria) == ({"EXP-CU28-B", "EXP-CU28-D"}, 2)
    assert tablero(plazo="vencido") == ({"EXP-CU28-C"}, 1)
    assert tablero(plazo="7d") == ({"EXP-CU28-A"}, 1)
    assert tablero(plazo="30d", etiqueta=prioritaria) == ({"EXP-CU28-B"}, 1)
    # Por responsable (todas son de Ana, que las abrió) y por texto.
    assert tablero(responsible_user_id=ana.user_id)[1] == 4
    assert tablero(q="nominas") == ({"EXP-CU28-A"}, 1)
