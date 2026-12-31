"""``GET /admin/expedientes/{id}``: qué ha pasado con un expediente, de la fuente a la ficha."""

from __future__ import annotations

import pytest

from db import dlq
from db.database import DocumentoReferencia, connect
from db.repositories import organos
from db.repositories.documentos import DocumentosRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.reportes_dato import registrar_reporte
from shared.public_ref import codificar_ref
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.dedupe_comun import marcar
from tests.empresas_comun import adjudicar
from tests.escenarios import sembrar_licitacion
from tests.identidad_comun import NUEVO, VIEJO, sembrar_con_alias

RUTA = "/api/v1/admin/expedientes"
_ID = "placsp:123:2026/LIC/0049"


@pytest.fixture()
def admin(api_db) -> dict[str, str]:
    admin_id = dueno_de_prueba("admin", admin=True)
    return {"X-API-Key": clave_de_prueba("admin-ops", scopes="*", user_id=admin_id)}


def test_quien_no_es_administrador_no_entra(client) -> None:
    sembrar_licitacion(_ID, "Soporte SAP")
    propia = {"X-API-Key": clave_de_prueba("de-usuario", scopes="*")}
    assert client.get(f"{RUTA}/{_ID}", headers=propia).status_code == 403


def test_uno_que_no_existe_es_un_404_que_lo_dice(client, admin) -> None:
    r = client.get(f"{RUTA}/no/existe", headers=admin)
    assert r.status_code == 404
    assert r.json()["detail"] == "No hay ningún expediente con ese identificador."


def test_un_expediente_limpio_no_inventa_nada(client, admin) -> None:
    sembrar_licitacion(
        _ID, "Soporte SAP", tecnologia="SAP", primera_extraccion="2026-08-30T08:00:00+00:00"
    )

    r = client.get(f"{RUTA}/{_ID}", headers=admin)

    assert r.status_code == 200, r.text
    assert r.json() == {
        "id_externo": _ID,
        "titulo": "Soporte SAP",
        "fuente": "placsp",
        "primera_lectura_at": "2026-08-30T08:00:00+00:00",
        "ultima_lectura_at": "2026-09-01T08:00:00+00:00",
        "estado": "ABIERTO",
        "fecha_limite": "2099-01-15T10:00:00+00:00",
        "en_plazo": True,
        "copia_de": [],
        "copias": [],
        "documentos": [],
        "ficha": None,
        "tecnologias": [{"tecnologia": "SAP", "senales": ["titulo"]}],
        "organo": {"nombre": "Ayuntamiento de Pruebas", "canonico": None, "en_revision": False},
        "empresas_en_revision": [],
        "reportes_abiertos": [],
        "errores_ingesta": [],
    }


def test_se_encuentra_por_la_referencia_publica_y_por_un_id_anterior(client, admin) -> None:
    sembrar_con_alias()

    for pedido in (codificar_ref(NUEVO), VIEJO):
        r = client.get(f"{RUTA}/{pedido}", headers=admin)
        assert (r.status_code, r.json().get("id_externo")) == (200, NUEVO), pedido


def test_dice_de_quien_es_copia_y_que_copias_tiene(client, admin) -> None:
    for id_externo in ("BUENA", "COPIA", "DUDOSA", "DESCARTADA"):
        sembrar_licitacion(id_externo, f"Contrato {id_externo}")
    marcar("COPIA", "BUENA")
    marcar("DUDOSA", "BUENA", "pending")
    marcar("DESCARTADA", "BUENA", "rejected")

    copia = client.get(f"{RUTA}/COPIA", headers=admin).json()
    buena = client.get(f"{RUTA}/BUENA", headers=admin).json()

    assert copia["copia_de"] == [
        {"id_externo": "BUENA", "titulo": "Contrato BUENA", "confirmado": True}
    ]
    assert (copia["copias"], buena["copia_de"]) == ([], [])
    assert [(p["id_externo"], p["confirmado"]) for p in buena["copias"]] == [
        ("COPIA", True),
        ("DUDOSA", False),
    ]


def test_una_copia_confirmada_ensena_el_pliego_y_la_ficha_de_la_original(client, admin) -> None:
    for id_externo in ("ted:1-2026", "ted:2-2026", _ID):
        sembrar_licitacion(id_externo, "Soporte SAP")
    marcar("ted:1-2026", _ID)
    # Sin confirmar puede ser otro contrato, y su pliego no es suyo.
    marcar("ted:2-2026", _ID, "pending")
    DocumentosRepository().upsert_meta(
        _ID, [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")]
    )
    TenderFactSheetsRepository().upsert(
        licitacion_id=_ID,
        status="extracted",
        extraction_version="v1",
        model="modelo-a",
        facts={"lots": []},
        field_count=0,
        evidence_count=0,
    )

    copia = client.get(f"{RUTA}/ted:1-2026", headers=admin).json()
    dudosa = client.get(f"{RUTA}/ted:2-2026", headers=admin).json()

    assert copia["documentos"] == [{"estado": "pending", "motivo": None, "n": 1}]
    assert copia["ficha"]["estado"] == "extracted"
    assert (dudosa["documentos"], dudosa["ficha"]) == ([], None)


def test_los_documentos_se_agrupan_por_motivo_y_sin_el_token_del_enlace(client, admin) -> None:
    sembrar_licitacion(_ID, "Soporte SAP")
    repo = DocumentosRepository()
    repo.upsert_meta(
        _ID,
        [
            DocumentoReferencia(tipo="additional", uri=f"https://example.test/{n}.pdf")
            for n in range(3)
        ],
    )
    with connect() as c:
        ids = [int(f[0]) for f in c.execute("SELECT id FROM documentos ORDER BY id").fetchall()]
    for n in ids[:2]:
        repo.mark_error(
            n, error_detail=f"descarga fallida: url: /GetDocument?cifrado=SECRETO{n} " + "x" * 400
        )

    documentos = client.get(f"{RUTA}/{_ID}", headers=admin).json()["documentos"]

    assert [(d["estado"], d["n"]) for d in documentos] == [("error", 2), ("pending", 1)]
    assert documentos[0]["motivo"].startswith("descarga fallida: url: /GetDocument?… x")
    assert len(documentos[0]["motivo"]) == 300


def test_lo_que_la_fuente_anuncia_y_aun_no_sirve_no_es_una_descarga_pendiente(
    client, admin
) -> None:
    sembrar_licitacion(_ID, "Soporte SAP", tipos_anuncio="DOC_CN")
    DocumentosRepository().upsert_meta(
        _ID,
        [
            DocumentoReferencia(
                tipo="legal",
                uri="https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=1",
            )
        ],
    )

    documentos = client.get(f"{RUTA}/{_ID}", headers=admin).json()["documentos"]

    assert documentos == [{"estado": "sin_publicar", "motivo": None, "n": 1}]


def test_la_ficha_fallida_dice_por_que_con_que_modelo_y_cuantas_veces(client, admin) -> None:
    sembrar_licitacion(_ID, "Soporte SAP")
    for _ in range(2):
        TenderFactSheetsRepository().upsert(
            licitacion_id=_ID,
            status="failed",
            extraction_version="v1",
            model="modelo-a",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="El proveedor devolvió una respuesta vacía",
        )

    ficha = client.get(f"{RUTA}/{_ID}", headers=admin).json()["ficha"]

    assert ficha.pop("actualizada_at")
    assert ficha == {
        "estado": "failed",
        "motivo": "El proveedor de IA contestó en blanco",
        "error": "El proveedor devolvió una respuesta vacía",
        "intentos": 2,
        "modelo": "modelo-a",
    }


def test_dice_que_espera_en_cada_cola_y_no_quien_lo_reporto(client, admin) -> None:
    adjudicar(_ID, ("Consultora Dudosa SL", None))
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET organo_contratacion = 'Serv. de Salud' WHERE id_externo = %s",
            (_ID,),
        )
        c.execute(
            "INSERT INTO empresa_review_queue (nombre_original, alias_normalizado, score, status, "
            " created_at) SELECT nombre, nombre_normalizado, 0.9, 'pending', '2026-01-01' "
            "FROM adjudicaciones"
        )
    organos.encolar_revision(
        nombre_original=" SERV. de Salud", alias_normalizado="servicio de salud", score=0.9
    )
    persona = dueno_de_prueba("persona-que-reporta")
    registrar_reporte(
        id_externo=_ID, tipo="importe", comentario="Comentario privado", user_id=persona
    )
    # Tres fallos de este expediente y dos que se le parecen.
    error = ValueError("importe ilegible")
    dlq.record_failure(None, "placsp", error, scope="parse", payload_ref=_ID)
    dlq.record_failure(None, "placsp", error, scope="adjudicacion", payload_ref=f"{_ID}:B1:10.0")
    dlq.record_failure(None, "placsp", error, scope="parse", payload_ref=f"{_ID}9")
    dlq.record_failure(None, "placsp", error, scope="adjudicacion", payload_ref=f"{_ID}9:B1:10.0")
    dlq.record_failure(None, "placsp", error, scope="fetch")

    r = client.get(f"{RUTA}/{_ID}", headers=admin)

    datos = r.json()
    assert datos["organo"]["en_revision"] is True
    assert datos["empresas_en_revision"] == ["Consultora Dudosa SL"]
    assert [x["tipo"] for x in datos["reportes_abiertos"]] == ["importe"]
    assert [(x["error"], x["agotado"]) for x in datos["errores_ingesta"]] == [
        ("ValueError: importe ilegible", False)
    ] * 2
    assert "privado" not in r.text and "persona-que-reporta" not in r.text


def test_el_fallo_de_una_fuente_sin_prefijo_tambien_es_del_expediente(tmp_db) -> None:
    dlq.record_failure(None, "ted", ValueError("x"), scope="parse", payload_ref="123-2026")

    assert len(dlq.sin_resolver_de_expediente("ted:123-2026")) == 1
    assert dlq.sin_resolver_de_expediente("pscp:123-2026") == []
