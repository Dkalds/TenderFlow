"""Escenario del revisor de un documento de la oferta antes de presentarlo (CU-64)."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from reportlab.pdfgen import canvas

from tests.documentos_comun import binario
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    almacen,  # noqa: F401 -- fixture
    crear_equipo,
    exigir,
    hecho,
    insertar,
    mover,
    sembrar_documento,
    sembrar_ficha,
    subir_adjunto,
)
from tests.test_rls_tenant_scope_integration import rol_runtime  # noqa: F401 -- fixture

pytestmark = pytest.mark.usefixtures("kdf_barato", "almacen")

_PCAP = (
    "Expediente 2026/SER/0123 del Ayuntamiento de Soria. Presupuesto base: 120.000,00 euros. "
    "La memoria técnica tendrá una extensión máxima de 2 páginas."
)


def _pdf(paginas: Sequence[Sequence[str]]) -> bytes:
    buffer = io.BytesIO()
    lienzo = canvas.Canvas(buffer)
    for renglones in paginas:
        for i, renglon in enumerate(renglones):
            lienzo.drawString(72, 760 - 20 * i, renglon)
        lienzo.showPage()
    lienzo.save()
    return buffer.getvalue()


def _sembrar_pliego(licitacion_id: str) -> int:
    documento_id = sembrar_documento(licitacion_id, status="extracted")
    insertar(
        "documento_pages",
        documento_id=documento_id,
        page_number=1,
        texto=_PCAP,
        start_offset=0,
        end_offset=len(_PCAP),
        ocr=False,
    )
    return documento_id


def _sembrar_criterios(licitacion_id: str, documento_id: int) -> None:
    sembrar_ficha(
        licitacion_id,
        award_criteria=[
            hecho(
                documento_id,
                "Se valora la transición",
                name="Plan de transición",
                criterion_type="judgement",
            ),
            hecho(
                documento_id,
                "Se valoran las pruebas",
                name="Metodología de pruebas",
                criterion_type="judgement",
            ),
            hecho(documento_id, "Precio", name="Oferta económica", criterion_type="price"),
        ],
    )


def _trabajar() -> None:
    """Hace de worker: en los tests nadie consume la cola por su cuenta."""
    from services.jobs import procesar_uno

    while procesar_uno("escenario-revision") is not None:
        pass


def _documento(sesion: Sesion, pid: int, oid: int, adjunto_id: int) -> Any:
    control = exigir(
        sesion.get(f"/pursuits/{pid}/kit/control", params={"organization_id": oid}), 200
    )
    return next(a["documento"] for a in control["adjuntos"] if a["id"] == adjunto_id)


def test_cu64_revisar_la_memoria_antes_de_presentar(client, api_db, rol_runtime):  # noqa: F811
    """CU-64, CU-13 — el precio en el sobre técnico sale primero, con su página, y solo a su equipo."""
    sembrar_licitacion("EXP-REVISOR", "Soporte", importe=120000)
    pliego_id = _sembrar_pliego("EXP-REVISOR")
    _sembrar_criterios("EXP-REVISOR", pliego_id)
    duena = abrir_sesion("duena.revisor@example.com", client)
    lectora = abrir_sesion("lectora.revisor@example.com")
    ajena = abrir_sesion("ajena.revisor@example.com")
    oid = crear_equipo(duena, "Integradora Revisor", viewer=lectora)
    en = {"organization_id": oid}
    pid = abrir_oportunidad(duena, "EXP-REVISOR", oid)["id"]
    mover(duena, pid, oid=oid, offer_price_eur=98765.43)

    memoria = _pdf(
        [
            ["Memoria para el Ayuntamiento de Soria", "Expediente 2024/SER/0999"],
            ["1. Plan de transición", "El servicio cuesta 98.765,43 euros al año."],
            ["Anexo", "El presupuesto del contrato es de 120.000,00 euros."],
        ]
    )
    subida = subir_adjunto(duena, pid, "Memoria.pdf", memoria, "application/pdf", oid=oid)
    adjunto = exigir(subida, 201)
    uno = f"/pursuits/adjuntos/{adjunto['id']}/revision"
    assert _documento(duena, pid, oid, adjunto["id"]) is None

    # Quien solo lee no la pide, y otra organización no alcanza el documento.
    exigir(lectora.post(uno, params=en, json={}), 403)
    exigir(ajena.post(uno, json={}), 404)
    exigir(ajena.post(uno, params=en, json={}), 403)

    # La IA está apagada en este entorno: pedirla no la enciende.
    pedida = exigir(duena.post(uno, params=en, json={"con_ia": True}), 202)
    assert (pedida["estado"], pedida["con_ia"]) == ("pendiente", False)
    # Un doble clic devuelve la que ya está en marcha.
    otra = exigir(duena.post(uno, params=en, json={"sobre": "formulas"}), 202)
    assert otra == pedida

    _trabajar()
    hecha = _documento(lectora, pid, oid, adjunto["id"])
    assert (hecha["estado"], hecha["paginas"], hecha["revisar"]) == ("hecha", 3, False)
    assert hecha["sha256"] == pedida["sha256"]
    primero, *resto = hecha["hallazgos"]
    assert (primero["comprobacion"], primero["gravedad"]) == ("sobre", "exclusion")
    assert primero["citas"][0]["pagina"] == 2
    assert "98.765,43" in primero["citas"][0]["cita"]
    extension = next(h for h in resto if h["comprobacion"] == "extension")
    assert extension["gravedad"] == "puntos"
    assert extension["pliego"][0]["documento_id"] == pliego_id
    assert "2 páginas" in extension["pliego"][0]["quote"]
    assert any(h["comprobacion"] == "restos" and "expediente" in h["titulo"] for h in resto)
    # El presupuesto del pliego no cuenta como dato propio.
    assert not any("120.000" in c["cita"] for h in hecha["hallazgos"] for c in h["citas"])
    assert [(c["nombre"], c["estado"]) for c in hecha["criterios"]] == [
        ("Plan de transición", "tratado"),
        ("Metodología de pruebas", "no_encontrado"),
    ]

    # Si cambia el precio, lo revisado ya no vale.
    mover(duena, pid, oid=oid, offer_price_eur=90000)
    assert _documento(duena, pid, oid, adjunto["id"])["revisar"] is True

    # Se va con el documento.
    exigir(duena.delete(f"/pursuits/adjuntos/{adjunto['id']}", params=en), 204)
    assert _guardada(adjunto["id"]) is None


def test_cu64_un_escaneado_y_un_fichero_ilegible_no_se_dan_por_buenos(client, api_db, monkeypatch):
    """CU-64 — sin texto que leer se dice, y un job que muere no deja «Revisando» para siempre."""
    import scheduler.worker as worker
    from services.jobs import claim, reclamar_caducados
    from services.memoria_organizacion import TextoNoExtraible

    sembrar_licitacion("EXP-REVISOR-ESC", "Soporte")
    ana = abrir_sesion("ana.revisor@example.com", client)
    oid = ana.organization_id
    pid = abrir_oportunidad(ana, "EXP-REVISOR-ESC")["id"]
    subida = subir_adjunto(ana, pid, "Escaneado.pdf", _pdf([["x"]]), "application/pdf")
    adjunto = exigir(subida, 201)["id"]
    uno = f"/pursuits/adjuntos/{adjunto}/revision"

    def falla(exc: Exception) -> Any:
        def extraer(_contenido: bytes, _tipo: str, _sin_leer: list[str]) -> Any:
            raise exc

        return extraer

    monkeypatch.setattr(
        worker, "_paginas_leidas", falla(TextoNoExtraible("sin_texto", "Sin texto."))
    )
    exigir(ana.post(uno, json={}), 202)
    _trabajar()
    hecha = _documento(ana, pid, oid, adjunto)
    assert hecha["estado"] == "hecha"
    assert "escaneado" in hecha["hallazgos"][0]["titulo"]
    assert hecha["sin_mirar"]

    # El fallo que deja terminar al handler: en el último intento se cierra con error.
    monkeypatch.setattr(worker, "_paginas_leidas", falla(RuntimeError("roto")))
    monkeypatch.setenv("JOBS_MAX_INTENTOS", "1")
    exigir(ana.post(uno, json={}), 202)
    _trabajar()
    fallida = _documento(ana, pid, oid, adjunto)
    assert (fallida["estado"], fallida["hallazgos"]) == ("error", [])
    assert fallida["error"]

    # El que mata al proceso no cierra nada: lo cierra la barrida de la cola.
    exigir(ana.post(uno, json={}), 202)
    assert claim("worker-muerto") is not None
    assert _documento(ana, pid, oid, adjunto)["estado"] == "pendiente"
    reclamar_caducados(ttl_segundos=0)
    assert _documento(ana, pid, oid, adjunto)["estado"] == "error"


def test_cu64_lo_que_no_se_lee_de_un_zip_o_de_un_word_se_dice(client, api_db):
    """CU-64 — el precio puede estar en el fichero roto o en la cabecera: callarlo es dar el visto bueno."""
    sembrar_licitacion("EXP-REVISOR-ZIP", "Soporte")
    _sembrar_pliego("EXP-REVISOR-ZIP")
    eva = abrir_sesion("eva.revisor@example.com", client)
    oid = eva.organization_id
    pid = abrir_oportunidad(eva, "EXP-REVISOR-ZIP")["id"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archivo:
        archivo.writestr("Memoria.pdf", _pdf([["Memoria para el Ayuntamiento de Soria"]]))
        archivo.writestr("Precio.pdf", b"%PDF-1.4 cortado")
    tipo_word = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def sin_mirar(nombre: str, datos: bytes, tipo: str) -> str:
        adjunto = exigir(subir_adjunto(eva, pid, nombre, datos, tipo), 201)["id"]
        exigir(eva.post(f"/pursuits/adjuntos/{adjunto}/revision", json={}), 202)
        _trabajar()
        hecha = _documento(eva, pid, oid, adjunto)
        assert hecha["estado"] == "hecha"
        return "\n".join(hecha["sin_mirar"])

    del_zip = sin_mirar("Sobre B.zip", buffer.getvalue(), "application/zip")
    assert "Precio.pdf" in del_zip
    assert "Memoria.pdf" not in del_zip
    assert "cada documento suelto" in del_zip
    assert "las cabeceras" in sin_mirar("Memoria.docx", binario("pliego.docx"), tipo_word)


def test_cu64_la_ficha_que_llega_tarde_y_la_que_nadie_encolo(client, api_db, monkeypatch):
    """CU-64 — con criterios nuevos se pide revisar otra vez; sin trabajo vivo, se puede repetir."""
    import services.jobs as jobs
    from services import revision_oferta

    sembrar_licitacion("EXP-REVISOR-TARDE", "Soporte")
    pliego_id = _sembrar_pliego("EXP-REVISOR-TARDE")
    leo = abrir_sesion("leo.revisor@example.com", client)
    oid = leo.organization_id
    pid = abrir_oportunidad(leo, "EXP-REVISOR-TARDE")["id"]
    memoria = _pdf([["Memoria para el Ayuntamiento de Soria", "1. Plan de transición"]])
    subida = subir_adjunto(leo, pid, "Memoria.pdf", memoria, "application/pdf")
    adjunto = exigir(subida, 201)["id"]
    uno = f"/pursuits/adjuntos/{adjunto}/revision"
    exigir(leo.post(uno, json={}), 202)
    _trabajar()
    hecha = _documento(leo, pid, oid, adjunto)
    assert (hecha["estado"], hecha["criterios"], hecha["revisar"]) == ("hecha", [], False)
    _sembrar_criterios("EXP-REVISOR-TARDE", pliego_id)
    assert _documento(leo, pid, oid, adjunto)["revisar"] is True

    # El proceso muere entre guardar «pendiente» y encolar: no queda ningún trabajo.
    class Muerto(BaseException):
        pass

    def morir(*_args: Any, **_kwargs: Any) -> int:
        raise Muerto

    with monkeypatch.context() as parche:
        parche.setattr(jobs, "enqueue", morir)
        with pytest.raises(Muerto):
            leo.post(uno, json={})
    assert _documento(leo, pid, oid, adjunto)["estado"] == "pendiente"
    monkeypatch.setattr(revision_oferta, "_MARGEN_DE_ENCOLADO", timedelta(0))
    assert _documento(leo, pid, oid, adjunto)["estado"] == "error"
    exigir(leo.post(uno, json={}), 202)
    assert _documento(leo, pid, oid, adjunto)["estado"] == "pendiente"
    _trabajar()
    assert _documento(leo, pid, oid, adjunto)["estado"] == "hecha"


def _guardada(attachment_id: int) -> object:
    from db.database import connect_read

    with connect_read() as c:
        fila = c.execute(
            "SELECT revision_json FROM pursuit_attachments WHERE id = %s", (attachment_id,)
        ).fetchone()
    return fila[0]
