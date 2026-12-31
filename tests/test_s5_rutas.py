"""Las rutas que encolan y la que consulta el trabajo (plan v2, S5.2), contra Postgres."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from services.jobs import (
    TIPO_EXPORT_PDF,
    TIPO_FICHA_PLIEGO,
    TIPO_PASO_PIPELINE,
    ack,
    enqueue,
    obtener,
)
from tests.claves import clave_de_prueba
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario

_RUTAS = Path(__file__).resolve().parents[1] / "api/routes"
_PDF_GRANDE = "/api/v1/exports/download?format=pdf&limit=30000"


def test_background_tasks_queda_para_efectos_triviales() -> None:
    """Criterio de S5.2: un BackgroundTask muere con el despliegue, así que
    ``licitaciones`` no usa ninguno."""
    modulos = list((_RUTAS / "licitaciones").glob("*.py"))
    assert modulos, "sin módulos el bucle pasaría en vacío"
    for modulo in modulos:
        assert "BackgroundTasks" not in modulo.read_text(encoding="utf-8"), modulo.name

    # En exports, solo el `last_used` de la clave del calendario: el import y el parámetro
    # de `calendario_ics`, que nombra el tipo dos veces.
    modulos_export = [_RUTAS / "exports.py", *_RUTAS.glob("_exports_*.py")]
    exports = "".join(m.read_text(encoding="utf-8") for m in modulos_export)
    assert "background_tasks=background_tasks" in exports
    assert exports.count("BackgroundTasks") == 3


@pytest.fixture()
def user_id(api_db) -> int:
    return crear_usuario("cola@example.com")


@pytest.fixture()
def cabeceras(user_id) -> dict[str, str]:
    """Una clave CON propietario: ``require_organization`` resuelve su personal."""
    return {"X-API-Key": clave_de_prueba("cola-key", scopes="*", user_id=user_id)}


@pytest.fixture()
def otra_organizacion(user_id) -> int:
    from db.repositories.organizations import OrganizationRepository

    return int(OrganizationRepository().create_organization("Otro equipo", user_id)["id"])


def _extraer(client, cabeceras, id_externo):
    ruta = f"/api/v1/licitaciones/{id_externo}/ficha-pliego/extract-async"
    return client.post(ruta, headers=cabeceras)


def test_extract_async_devuelve_202_con_job_id_sin_llamar_al_llm(client, cabeceras, monkeypatch):
    """El pliego ya tiene texto: hecha en línea, la extracción llegaría al proveedor.

    El doble **apunta** la llamada además de reventar, porque
    ``run_background_extraction`` se tragaría la excepción. No hay cota de tiempo: en
    línea solo añade ~6 ms, y ningún umbral estable los separa de encolar.
    """
    from db.database import DocumentoReferencia
    from db.repositories.documentos import DocumentosRepository
    from services.rag.fact_sheet import get_fact_sheet

    llamadas: list[str] = []

    def _proveedor_prohibido(*_args, **_kwargs):
        llamadas.append("stream_llm_response")
        raise AssertionError("la ruta que encola no puede llamar al proveedor LLM")

    # Donde se importó por nombre y en su módulo de origen.
    monkeypatch.setattr("services.rag.fact_sheet.stream_llm_response", _proveedor_prohibido)
    monkeypatch.setattr("llm.client.stream_llm_response", _proveedor_prohibido)
    sembrar_licitacion("EXP-1", "Mantenimiento SAP")
    repo = DocumentosRepository()
    repo.upsert_meta(
        "EXP-1", [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")]
    )
    texto = "El criterio precio tendrá una ponderación del 60 por ciento."
    (documento,) = repo.list_by_licitacion("EXP-1")
    repo.mark_extracted(documento["id"], texto=texto, sha256="abc", pages=[texto])

    resp = _extraer(client, cabeceras, "EXP-1")

    assert resp.status_code == 202, resp.text
    cuerpo = resp.json()
    assert cuerpo["running"] is True
    assert isinstance(cuerpo["job_id"], int)
    assert llamadas == []
    job = obtener(cuerpo["job_id"])
    assert job is not None
    assert job.tipo == TIPO_FICHA_PLIEGO
    assert job.payload["licitacion_id"] == "EXP-1"
    # `intentos` sube al reclamar, y la extracción deja siempre una ficha, también si falla.
    assert (job.estado, job.intentos, job.locked_by, job.resultado) == ("pending", 0, None, None)
    assert get_fact_sheet("EXP-1") is None

    # Dos clics seguidos son un solo trabajo.
    assert _extraer(client, cabeceras, "EXP-1").json()["job_id"] == cuerpo["job_id"]


def test_extract_async_no_encola_lo_que_ya_lee_otro(client, cabeceras, otra_organizacion):
    """La ficha es de todos: leerla a la vez para dos la pagaría dos veces."""
    from db.database import connect_read

    sembrar_licitacion("EXP-1", "Mantenimiento SAP")
    sembrar_licitacion("EXP-2", "Mantenimiento SAP")
    enqueue(
        TIPO_FICHA_PLIEGO,
        {"licitacion_id": "EXP-1", "model": "m"},
        organization_id=otra_organizacion,
    )
    # La anticipada que espera turno no cuenta: quien la pide la adelanta.
    enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-2", "model": "m", "anticipada": True})

    ajena = _extraer(client, cabeceras, "EXP-1")
    adelantada = _extraer(client, cabeceras, "EXP-2")

    # Está en marcha, pero el trabajo no es suyo y su id no se publica.
    assert (ajena.status_code, ajena.json()["running"], ajena.json()["job_id"]) == (202, True, None)
    assert isinstance(adelantada.json()["job_id"], int)
    with connect_read() as c:
        filas = c.execute(
            "SELECT payload_json::jsonb ->> 'licitacion_id', COUNT(*) FROM jobs GROUP BY 1"
        ).fetchall()
    assert {str(lic): n for lic, n in filas} == {"EXP-1": 1, "EXP-2": 2}


def test_extract_async_404_antes_de_encolar(client, cabeceras):
    """Un id inexistente no deja un job girando contra una FK que lo rechaza."""
    from db.database import connect_read

    assert _extraer(client, cabeceras, "NO-EXISTE").status_code == 404
    with connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_el_estado_de_la_ficha_lee_la_cola(client, cabeceras):
    """``…/ficha-pliego/estado`` y ``/jobs/{id}`` siguen el trabajo hasta su resultado."""
    sembrar_licitacion("EXP-1", "Mantenimiento SAP")

    def _estado():
        ruta = "/api/v1/licitaciones/EXP-1/ficha-pliego/estado"
        return client.get(ruta, headers=cabeceras).json()

    def _job():
        resp = client.get(f"/api/v1/jobs/{job_id}", headers=cabeceras)
        assert resp.status_code == 200, resp.text
        return resp.json()

    assert _estado() == {
        "licitacion_id": "EXP-1",
        "running": False,
        "job_id": None,
        "etapa": None,
        "etapa_detalle": None,
    }

    job_id = _extraer(client, cabeceras, "EXP-1").json()["job_id"]
    assert _estado() == {
        "licitacion_id": "EXP-1",
        "running": True,
        "job_id": job_id,
        "etapa": "en_cola",
        "etapa_detalle": "En cola esperando turno de extracción…",
    }
    pendiente = {
        "id": job_id,
        "tipo": "ficha_pliego",
        "estado": "pending",
        "intentos": 0,
        "resultado": None,
    }
    assert pendiente.items() <= _job().items()

    ack(job_id, {"licitacion_id": "EXP-1", "estado_ficha": "extracted", "campos": 12})
    assert _estado()["running"] is False
    hecho = _job()
    assert hecho["estado"] == "done"
    # Los campos de otros tipos viajan nulos, no ausentes: es un solo modelo.
    resultado = {"licitacion_id": "EXP-1", "campos": 12, "descarga": None}
    assert resultado.items() <= hecho["resultado"].items()


def test_un_trabajo_que_no_es_suyo_es_404_y_no_403(client, cabeceras, otra_organizacion):
    """Con ids correlativos, un 403 convertiría la ruta en un contador del trabajo ajeno."""
    ficha = enqueue(
        TIPO_FICHA_PLIEGO,
        {"licitacion_id": "EXP-AJENO", "model": "m"},
        organization_id=otra_organizacion,
    )
    pdf = enqueue(
        TIPO_EXPORT_PDF, {"limit": 30000}, organization_id=otra_organizacion, deduplicar=False
    )
    # Los pasos del cierre no tienen organización, así que no son de nadie.
    del_sistema = enqueue(TIPO_PASO_PIPELINE, {"paso": "kpi_precompute"}, deduplicar=False)

    codigos = {
        ruta: client.get(f"/api/v1/{ruta}", headers=cabeceras).status_code
        for ruta in (
            f"jobs/{ficha}",
            f"jobs/{del_sistema}",
            "jobs/999999",
            f"exports/descargas/{pdf}",
        )
    }
    assert set(codigos.values()) == {404}, codigos


def test_get_job_sin_autenticar_responde_401(client):
    assert client.get("/api/v1/jobs/1").status_code == 401


@pytest.mark.parametrize(
    ("consulta", "tipo"),
    [
        # Con el `limit` por defecto, la petición de cualquier cliente sigue dando el fichero.
        ("format=pdf", "application/pdf"),
        # El umbral es del PDF: es la maquetación lo que no cabe en la petición.
        ("format=csv&limit=30000", "text/csv"),
    ],
)
def test_lo_que_cabe_en_la_peticion_devuelve_el_fichero(client, cabeceras, consulta, tipo):
    from config.settings import jobs_export_umbral_filas

    sembrar_licitacion("EXP-1", "Mantenimiento SAP")
    assert jobs_export_umbral_filas() > 10000  # el default de `limit` en la ruta

    resp = client.get(f"/api/v1/exports/download?{consulta}", headers=cabeceras)

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(tipo)


def test_download_no_acepta_un_identificador_de_trabajo() -> None:
    """Quien lleva el id es ``/exports/descargas/{job_id}``, que comprueba el dueño (issue #50)."""
    from api.routes.exports import download_export

    assert "job_id" not in inspect.signature(download_export).parameters


def test_el_pdf_grande_se_encola_y_se_descarga_cuando_acaba_el_worker(client, cabeceras):
    from scheduler.worker import Worker

    sembrar_licitacion("EXP-1", "Mantenimiento SAP")

    encolado = client.get(_PDF_GRANDE, headers=cabeceras)
    assert encolado.status_code == 202, encolado.text
    cuerpo = encolado.json()
    assert (cuerpo["tipo"], cuerpo["estado"]) == ("export_pdf", "pending")
    assert isinstance(cuerpo["id"], int)

    descarga = f"/api/v1/exports/descargas/{cuerpo['id']}"
    sin_terminar = client.get(descarga, headers=cabeceras)
    assert sin_terminar.status_code == 409, sin_terminar.text

    assert Worker(worker_id="test", tipos=(TIPO_EXPORT_PDF,)).procesar_tanda() == 1

    resp = client.get(descarga, headers=cabeceras)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content[:4] == b"%PDF"
