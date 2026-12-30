"""Memoria de la organización (ADR-040): la lógica que no necesita base de datos.

Lo que aquí se fija es lo que decide **qué** se indexa y **qué** se cita; que el
SQL no cruce organizaciones lo prueban ``tests/test_rls_tenant_scope_integration.py``
y el escenario de ``tests/test_escenario_adjuntos.py``.
"""

from __future__ import annotations

import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest

import db.connection as conexion
import scheduler.worker as worker
import services.embeddings as emb
import services.memoria_organizacion as memoria
import services.pursuit_attachments as adjuntos
from api.routes.ask import _fuentes_organizacion
from api.scopes import organizacion_para_citas
from db.repositories.pursuit_attachments import TopeDeIndexablesAlcanzado
from scraper._document_extractors import (
    PdfSinTextoError,
    UnsupportedDocumentError,
    supported_content_types,
)
from services import jobs
from services.rag.citas import MAX_CITA_CHARS
from services.rag.guion_oferta import (
    GuionCriterio,
    GuionOferta,
    PuntoGuion,
    con_citas_de_organizacion,
)


class _Repo:
    """Lo justo de ``PursuitAttachmentsRepository`` que usan los dos servicios."""

    def __init__(self, fila: dict[str, Any] | None = None, *, indexables: int = 0) -> None:
        self.fila = fila
        self.indexables = indexables
        self.guardado: dict[str, Any] | None = None
        self.sin_texto: list[tuple[str, str]] = []
        self.busquedas: list[str] = []
        self.permiso_al_guardar = True
        #: ``(indexable, actor, motivo)`` de cada cambio de permiso pedido.
        self.permisos: list[tuple[bool, int | None, str]] = []
        self.retirados: list[tuple[int, int | None]] = []

    def get(self, attachment_id: int, *, organization_id: int) -> dict[str, Any] | None:
        return self.fila

    def contar_indexables(self, organization_id: int) -> int:
        return self.indexables

    def set_indexable(
        self,
        attachment_id: int,
        *,
        organization_id: int,
        indexable: bool,
        actor_user_id: int | None = None,
        motivo: str = "permiso",
        max_indexables: int | None = None,
    ) -> dict[str, Any] | None:
        if self.fila is None:
            return None
        estrena = indexable and not self.fila.get("indexable")
        if estrena and max_indexables is not None and self.indexables >= max_indexables:
            raise TopeDeIndexablesAlcanzado(self.indexables)
        self.permisos.append((indexable, actor_user_id, motivo))
        estado = "pending" if indexable else None
        self.fila = {**self.fila, "indexable": indexable, "index_status": estado}
        return self.fila

    def delete(
        self, attachment_id: int, *, organization_id: int, actor_user_id: int | None = None
    ) -> str | None:
        self.retirados.append((attachment_id, actor_user_id))
        return None if self.fila is None else str(self.fila["blob_key"])

    def reemplazar_fragmentos(self, attachment_id: int, **kwargs: Any) -> int | None:
        if not self.permiso_al_guardar:
            return None
        self.guardado = kwargs
        return len(kwargs["fragmentos"])

    def marcar_sin_texto(
        self,
        attachment_id: int,
        *,
        organization_id: int,
        estado: str,
        error: str,
        solo_si_pendiente: bool = False,
    ) -> bool:
        fila = self.fila or {}
        pendiente = fila.get("indexable") and fila.get("index_status") == "pending"
        if solo_si_pendiente and not pendiente:
            return False
        self.sin_texto.append((estado, error))
        return True

    def buscar_por_palabras_lote(self, organization_id: int, terminos: list[Any]) -> list[Any]:
        self.busquedas.append("palabras")
        return [[] for _ in terminos]

    def buscar_por_significado_lote(
        self, organization_id: int, embeddings: list[Any], **_: object
    ) -> list[Any]:
        self.busquedas.append("significado")
        return [[] for _ in embeddings]


def _adjunto(**campos: Any) -> dict[str, Any]:
    return {
        "id": 11,
        "pursuit_id": 42,
        "organization_id": 7,
        # Compuesta y no literal: una cadena con pinta de clave la marca gitleaks.
        "blob_key": "/".join(("adjuntos", "7", "42", "abc")),
        "filename": "Propuesta.pdf",
        "content_type": "application/pdf",
        "size_bytes": 1024,
        "indexable": True,
        "index_status": "pending",
        **campos,
    }


SIN_PERMISO = {"indexable": False, "index_status": None}


@pytest.fixture(autouse=True)
def _aislado(monkeypatch: pytest.MonkeyPatch) -> None:
    """`citas` agrupa sus lecturas en una conexión, y los topes se leen del entorno."""
    monkeypatch.setattr(conexion, "lecturas_agrupadas", nullcontext)
    for variable in (
        "MEMORIA_ORG_MAX_DOCUMENTOS",
        "MEMORIA_ORG_MAX_BYTES_POR_DOCUMENTO",
        "PURSUIT_ATTACHMENT_MAX_BYTES_POR_ORGANIZACION",
    ):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def sin_motor_masivo(monkeypatch: pytest.MonkeyPatch) -> None:
    """El proceso de la API: sin motor para embeber un documento entero."""
    monkeypatch.setattr(emb, "embeddings_masivos_disponibles", lambda: False)
    monkeypatch.setattr(emb, "embeddings_available", lambda: False)


def _no_se_lee(contenido: bytes, tipo: str) -> list[str]:
    pytest.fail("este adjunto no debe extraerse")


def _con_repo(repo: _Repo) -> Any:
    return patch.object(memoria, "_repo", return_value=repo)


def _indexar(repo: _Repo, extraer: Any, *, binario: bytes | None = b"x", **kwargs: Any) -> Any:
    almacen = SimpleNamespace(enabled=True, get=lambda key: binario)
    with _con_repo(repo), patch("shared.object_store.get_object_store", return_value=almacen):
        return memoria.indexar(11, 7, extraer=extraer, **kwargs)


# Qué se puede indexar


def test_solo_es_indexable_lo_que_se_adjunta_y_se_sabe_leer() -> None:
    assert set(adjuntos.TIPOS_PERMITIDOS) >= memoria.TIPOS_INDEXABLES
    assert supported_content_types() >= memoria.TIPOS_INDEXABLES


def test_el_worker_de_la_api_extrae_un_docx_sin_python_docx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La imagen de la API no trae python-docx, y es ella quien extrae el adjunto."""
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert docx in memoria.TIPOS_INDEXABLES
    monkeypatch.setitem(sys.modules, "docx", None)
    fixture = Path(__file__).parent / "fixtures" / "documentos" / "pliego.docx"
    paginas = worker._paginas_de_adjunto(fixture.read_bytes(), docx)
    assert "CLAUSULAS ADMINISTRATIVAS" in "\n".join(paginas)


def test_los_topes_salen_del_entorno_y_cero_apaga(monkeypatch: pytest.MonkeyPatch) -> None:
    por_defecto = memoria.politica_indexado()
    assert (por_defecto.max_documentos, por_defecto.max_bytes) == (5, 5 * 1024 * 1024)
    assert por_defecto.disponible
    assert adjuntos.max_bytes_por_organizacion() == 2 * 1024**3

    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "0")
    monkeypatch.setenv("MEMORIA_ORG_MAX_BYTES_POR_DOCUMENTO", "2048")
    monkeypatch.setenv("PURSUIT_ATTACHMENT_MAX_BYTES_POR_ORGANIZACION", "1000")
    apagado = memoria.politica_indexado()
    assert (apagado.max_documentos, apagado.max_bytes) == (0, 2048)
    assert not apagado.disponible
    assert adjuntos.max_bytes_por_organizacion() == 1000


# Fragmentos y páginas


def test_cada_fragmento_hereda_la_pagina_en_la_que_empieza() -> None:
    fragmentos, numeros = memoria.fragmentar(["uno " * 500, "dos " * 500, "tres " * 20])

    assert len(fragmentos) == len(numeros) > 2
    assert numeros[0] == 1
    assert numeros == sorted(n for n in numeros if n is not None)
    # La segunda palabra: el solape puede empezar un fragmento a media palabra.
    palabras = [texto.split()[1] for texto in fragmentos]
    assert palabras == [{1: "uno", 2: "dos", 3: "tres"}[n] for n in numeros]


def test_un_documento_sin_texto_no_da_fragmentos() -> None:
    assert memoria.fragmentar(["", "  \n "]) == ([], [])


# Indexado


def test_indexar_guarda_fragmentos_sin_vectores_si_no_hay_motor(sin_motor_masivo: None) -> None:
    repo = _Repo(_adjunto())

    resultado = _indexar(repo, lambda c, t: ["Primera página.", "Segunda página."])

    assert resultado["estado"] == "indexed"
    assert resultado["con_embeddings"] is False
    assert repo.guardado is not None
    assert repo.guardado["embeddings"] is None
    assert repo.guardado["organization_id"] == 7
    assert repo.guardado["paginas"] == [1]


def test_indexar_embebe_cuando_el_proceso_tiene_motor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_masivos_disponibles", lambda: True)
    monkeypatch.setattr(emb, "encode_texts", lambda textos: [[0.1] * 3 for _ in textos])
    repo = _Repo(_adjunto())

    resultado = _indexar(repo, lambda c, t: ["Texto de la propuesta."])

    assert resultado["con_embeddings"] is True
    assert repo.guardado is not None
    assert len(repo.guardado["embeddings"]) == len(repo.guardado["fragmentos"])


@pytest.mark.parametrize("fila", [None, _adjunto(indexable=False)], ids=["borrado", "sin_permiso"])
def test_sin_permiso_no_se_lee_el_binario(fila: dict[str, Any] | None) -> None:
    repo = _Repo(fila)
    assert _indexar(repo, _no_se_lee)["estado"] == "sin_permiso"
    assert repo.guardado is None


def test_un_adjunto_ya_indexado_no_se_repite() -> None:
    resultado = _indexar(_Repo(_adjunto(index_status="indexed")), _no_se_lee)
    assert resultado == {"attachment_id": 11, "estado": "indexed", "repetido": True}


def test_un_job_que_llega_con_el_indexado_apagado_no_guarda_texto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "0")
    repo = _Repo(_adjunto())
    assert _indexar(repo, _no_se_lee)["estado"] == "apagado"
    assert repo.guardado is None
    assert [estado for estado, _ in repo.sin_texto] == ["error"]


def test_si_el_permiso_se_retira_mientras_tanto_no_queda_indexado(sin_motor_masivo: None) -> None:
    repo = _Repo(_adjunto())
    repo.permiso_al_guardar = False
    assert _indexar(repo, lambda c, t: ["Texto."])["estado"] == "sin_permiso"


@pytest.mark.parametrize("estado", ["unsupported", "sin_texto", "error"])
def test_lo_que_no_se_puede_leer_queda_con_su_estado_y_no_falla_el_job(estado: Any) -> None:
    repo = _Repo(_adjunto())
    extraer = Mock(side_effect=memoria.TextoNoExtraible(estado, "motivo legible"))
    assert _indexar(repo, extraer)["estado"] == estado
    assert repo.sin_texto == [(estado, "motivo legible")]


def test_un_documento_vacio_queda_sin_texto(sin_motor_masivo: None) -> None:
    repo = _Repo(_adjunto())
    assert _indexar(repo, lambda c, t: ["   "])["estado"] == "sin_texto"
    assert repo.guardado is None


def test_sin_binario_en_el_almacen_queda_en_error() -> None:
    resultado = _indexar(_Repo(_adjunto()), lambda c, t: ["Texto."], binario=None)
    assert resultado["estado"] == "error"


def test_un_fallo_reintentable_se_propaga_y_solo_el_ultimo_intento_marca_error() -> None:
    repo = _Repo(_adjunto())
    extraer = Mock(side_effect=ConnectionError("el almacén no responde"))
    with pytest.raises(ConnectionError):
        _indexar(repo, extraer)
    assert repo.sin_texto == []

    with pytest.raises(ConnectionError):
        _indexar(repo, extraer, ultimo_intento=True)
    assert [estado for estado, _ in repo.sin_texto] == ["error"]


@pytest.mark.parametrize(
    ("excepcion", "estado"),
    [
        (PdfSinTextoError("escaneado"), "sin_texto"),
        (UnsupportedDocumentError("xlsx", content_type="application/x"), "unsupported"),
    ],
)
def test_el_handler_del_worker_traduce_los_fallos_del_extractor(
    excepcion: Exception, estado: str
) -> None:
    """`services/` no importa de `scraper/`: el worker le pasa el extractor hecho."""
    with (
        patch("scraper.document_fetcher.extraer_paginas", side_effect=excepcion),
        pytest.raises(memoria.TextoNoExtraible) as recogida,
    ):
        worker._paginas_de_adjunto(b"x", "application/pdf")
    assert recogida.value.estado == estado


def test_el_handler_no_indexa_un_job_sin_organizacion() -> None:
    job = SimpleNamespace(organization_id=None, payload={"attachment_id": 11}, intentos=1)
    with pytest.raises(jobs.JobSinReintento):
        worker.ejecutar_indexado_adjunto(job)


def _agotar(repo: _Repo, *, otro_job: Any = None) -> bool:
    with _con_repo(repo), patch.object(jobs, "job_activo", return_value=otro_job) as activo:
        marcado = memoria.marcar_agotado(11, 7)
    activo.assert_called_once_with(jobs.TIPO_INDEXADO_ADJUNTO, campo="attachment_id", valor="11")
    return marcado


def test_un_indexado_agotado_deja_el_adjunto_en_error() -> None:
    repo = _Repo(_adjunto())
    assert _agotar(repo) is True
    ((estado, motivo),) = repo.sin_texto
    assert estado == "error" and "vuelve a activarlo" in motivo


@pytest.mark.parametrize(
    ("fila", "otro_job"),
    [
        pytest.param(_adjunto(index_status="indexed"), None, id="ya_indexado"),
        pytest.param(_adjunto(**SIN_PERMISO), None, id="sin_permiso"),
        pytest.param(None, None, id="borrado"),
        # Quitar y volver a dar el permiso encola otro job: ese es el que manda.
        pytest.param(_adjunto(), object(), id="otro_indexado_en_marcha"),
    ],
)
def test_agotar_no_toca_un_adjunto_que_ya_no_depende_de_este_job(
    fila: dict[str, Any] | None, otro_job: Any
) -> None:
    repo = _Repo(fila)
    assert _agotar(repo, otro_job=otro_job) is False
    assert repo.sin_texto == []


def _barrer(*caducados: tuple[int, str, str], **marcar: Any) -> tuple[Any, Mock]:
    """La barrida de locks sobre ``(id, estado, tipo)``; el job 4 no tiene organización."""
    fila_job = {
        "tipo": jobs.TIPO_INDEXADO_ADJUNTO,
        "payload_json": '{"attachment_id": 11}',
        "estado": "failed",
        "intentos": 3,
        "error_detail": "lock caducado",
        **dict.fromkeys(("run_after", "locked_by", "locked_at", "resultado_json")),
        **dict.fromkeys(("created_at", "updated_at")),
    }
    cola = SimpleNamespace(
        reclamar_caducados=lambda **_: [
            {"id": i, "estado": estado, "tipo": tipo} for i, estado, tipo in caducados
        ],
        obtener=lambda i: {**fila_job, "id": i, "organization_id": None if i == 4 else 7},
    )
    with (
        patch.object(jobs, "_repo", cola),
        patch.object(memoria, "marcar_agotado", **marcar) as agotar,
    ):
        return jobs.reclamar_caducados(ttl_segundos=0, max_intentos=3), agotar


def test_la_barrida_marca_el_adjunto_solo_de_los_indexados_agotados() -> None:
    resultado, agotar = _barrer(
        (1, "failed", jobs.TIPO_INDEXADO_ADJUNTO),
        (2, "pending", jobs.TIPO_INDEXADO_ADJUNTO),
        (3, "failed", jobs.TIPO_FICHA_PLIEGO),
        (4, "failed", jobs.TIPO_INDEXADO_ADJUNTO),
    )
    assert resultado == ([2], [1, 3, 4])
    # El reintento (2) no, la ficha (3) no, y sin organización (4) no se puede acotar.
    agotar.assert_called_once_with(11, 7)


def test_si_marcar_el_adjunto_falla_la_barrida_sigue() -> None:
    resultado, agotar = _barrer(
        (1, "failed", jobs.TIPO_INDEXADO_ADJUNTO), side_effect=RuntimeError("bd caída")
    )
    assert resultado == ([], [1])
    agotar.assert_called_once()


def test_el_tipo_de_job_esta_declarado_con_cuota_y_sin_dedupe() -> None:
    declarado = jobs.TIPOS_A_DEMANDA[jobs.TIPO_INDEXADO_ADJUNTO]
    # Sin deduplicar: quitar y volver a dar el permiso mientras un job corre
    # tiene que encolar otro, o el adjunto se queda «pendiente» sin trabajo.
    assert declarado.clave_dedupe is None
    assert declarado.handler == "scheduler.worker:ejecutar_indexado_adjunto"
    assert jobs.TIPO_INDEXADO_ADJUNTO in jobs.TIPOS_CON_CUOTA


# Qué se cita


def _fila_cita(attachment_id: int = 11, **campos: Any) -> dict[str, Any]:
    return {
        "attachment_id": attachment_id,
        "chunk_index": 0,
        "page_number": 3,
        "texto": "Migramos el ERP de la Diputación a SAP S/4HANA en nueve meses.",
        "filename": "Propuesta.pdf",
        "pursuit_id": 42,
        "licitacion_id": "EXP-1",
        "licitacion_titulo": "Implantación de SAP",
        "score": 0.0,
        "n_terminos": 0,
        "cobertura": 0,
        "extracto": None,
        **campos,
    }


def _citados(por_significado: list[Any], por_palabras: list[Any]) -> list[int]:
    return [c.attachment_id for c in memoria.seleccionar(por_significado, por_palabras)]


def test_los_terminos_son_palabras_de_tres_letras_sin_repetir() -> None:
    terminos = memoria.terminos_de("¿Qué experiencia en SAP y en sap S/4HANA?")
    assert terminos == ["qué", "experiencia", "sap", "4hana"]


def test_por_significado_solo_se_cita_lo_que_pasa_el_umbral() -> None:
    cerca = _fila_cita(11, score=memoria.UMBRAL_SIGNIFICADO + 0.1)
    lejos = _fila_cita(12, score=memoria.UMBRAL_SIGNIFICADO - 0.1)
    assert _citados([cerca, lejos], []) == [11]


@pytest.mark.parametrize(
    ("cobertura", "n_terminos", "se_cita"),
    [(1, 3, False), (2, 3, True), (1, 1, True), (0, 0, False)],
    ids=["una_de_tres", "dos_de_tres", "la_unica", "sin_terminos"],
)
def test_por_palabras_hace_falta_cobertura(cobertura: int, n_terminos: int, se_cita: bool) -> None:
    fila = _fila_cita(cobertura=cobertura, n_terminos=n_terminos)
    assert _citados([], [fila]) == ([11] if se_cita else [])


def test_la_cita_es_un_extracto_literal_con_su_origen() -> None:
    fila = _fila_cita(cobertura=2, n_terminos=2, extracto="el ERP de la Diputación a SAP")

    (cita,) = memoria.seleccionar([], [fila])

    assert cita.cita == "el ERP de la Diputación a SAP"
    assert cita.cita in fila["texto"]
    assert (cita.filename, cita.page_number) == ("Propuesta.pdf", 3)
    assert (cita.pursuit_id, cita.licitacion_id) == (42, "EXP-1")
    assert cita.licitacion_titulo == "Implantación de SAP"
    assert not {"organization_id", "blob_key"} & set(cita.model_dump())


def test_una_cita_por_pagina_y_un_tope_por_pregunta() -> None:
    misma_pagina = [_fila_cita(chunk_index=i, score=0.9) for i in range(3)]
    otras = [_fila_cita(20 + i, score=0.8) for i in range(5)]
    citados = _citados(misma_pagina + otras, [])
    assert citados == [11, 20, 21] and len(citados) == memoria.MAX_CITAS


def test_un_fragmento_largo_se_recorta_sin_partir_palabras() -> None:
    (cita,) = memoria.seleccionar([_fila_cita(texto="palabra " * 200, score=0.9)], [])
    assert len(cita.cita) <= MAX_CITA_CHARS + 1
    assert cita.cita.endswith("palabra…")


def test_sin_documentos_indexables_no_se_busca_ni_se_codifica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(memoria, "_vectores", lambda consultas: pytest.fail("no debe codificar"))
    repo = _Repo(indexables=0)
    with _con_repo(repo):
        assert memoria.citas(7, ["¿experiencia en SAP?", "plan de trabajo"]) == [[], []]
    assert repo.busquedas == []


def test_con_el_indexado_apagado_no_se_consulta_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "0")
    with patch.object(memoria, "_repo", side_effect=AssertionError("no debe abrir el repo")):
        assert memoria.citas(7, ["¿experiencia en SAP?"]) == [[]]


def test_sin_motor_se_busca_solo_por_palabras(sin_motor_masivo: None) -> None:
    repo = _Repo(indexables=1)
    with _con_repo(repo):
        memoria.citas(7, ["¿experiencia en SAP?"])
    assert repo.busquedas == ["palabras"]


# El permiso por fichero


def _con_repo_de_adjuntos(repo: _Repo) -> Any:
    alcance = nullcontext((7, "owner"))
    return patch.multiple(
        adjuntos,
        alcance_resuelto=lambda *a, **k: alcance,
        PursuitAttachmentsRepository=lambda: repo,
    )


def _marcar(repo: _Repo, *, indexable: bool, encolar: Any = None) -> Any:
    with (
        _con_repo_de_adjuntos(repo),
        patch.object(adjuntos, "_encolar_indexado", encolar or Mock()),
    ):
        return adjuntos.marcar_indexable(1, 11, indexable=indexable)


def test_activar_deja_pendiente_encola_y_pide_el_rastro_con_su_autor() -> None:
    """El evento lo escribe el repositorio en su transacción (ADR-039 §3); lo comprueba CU-37."""
    repo, encolar = _Repo(_adjunto(**SIN_PERMISO)), Mock()

    fila = _marcar(repo, indexable=True, encolar=encolar)

    assert fila["index_status"] == "pending"
    encolar.assert_called_once_with(11, 7)
    assert repo.permisos == [(True, 1, "permiso")]


def test_repetir_el_mismo_valor_no_vuelve_a_encolar() -> None:
    encolar = Mock()
    _marcar(_Repo(_adjunto(index_status="indexed")), indexable=True, encolar=encolar)
    encolar.assert_not_called()


def test_desactivar_pide_el_rastro_y_no_encola() -> None:
    repo, encolar = _Repo(_adjunto(index_status="indexed")), Mock()
    assert _marcar(repo, indexable=False, encolar=encolar)["indexable"] is False
    assert repo.permisos == [(False, 1, "permiso")]
    encolar.assert_not_called()


@pytest.mark.parametrize(
    ("campos", "indexables", "mensaje"),
    [
        ({"content_type": "image/png"}, 0, "no se puede extraer texto"),
        ({"size_bytes": 6 * 1024 * 1024}, 0, "supera el tope"),
        ({}, 5, "su tope"),
    ],
)
def test_no_se_activa_lo_que_no_cabe_en_la_politica(
    campos: dict[str, Any], indexables: int, mensaje: str
) -> None:
    repo = _Repo(_adjunto(**SIN_PERMISO, **campos), indexables=indexables)
    with pytest.raises(adjuntos.IndexadoRechazado, match=mensaje):
        _marcar(repo, indexable=True)
    assert repo.permisos == []


def test_con_el_indexado_apagado_no_se_activa_pero_si_se_desactiva(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "0")
    with pytest.raises(adjuntos.IndexadoRechazado, match="no está activado"):
        _marcar(_Repo(_adjunto(indexable=False)), indexable=True)
    assert _marcar(_Repo(_adjunto()), indexable=False)["indexable"] is False


def test_si_la_cola_no_acepta_el_permiso_se_deshace_y_es_un_fallo_del_servicio() -> None:
    repo = _Repo(_adjunto(**SIN_PERMISO))
    with pytest.raises(adjuntos.IndexadoNoDisponible, match="cola de indexado"):
        _marcar(repo, indexable=True, encolar=Mock(side_effect=RuntimeError("no responde")))
    assert repo.fila is not None and repo.fila["indexable"] is False
    # Las dos vueltas quedan en el rastro, y la segunda dice por qué.
    assert repo.permisos == [(True, 1, "permiso"), (False, 1, "cola_no_disponible")]


def test_si_la_organizacion_agoto_su_cupo_de_jobs_se_dice_con_su_mensaje() -> None:
    sin_cupo = jobs.CuotaDeJobsExcedida("Tu organización ya tiene 20 trabajos de este tipo.")
    repo = _Repo(_adjunto(**SIN_PERMISO))
    with pytest.raises(adjuntos.IndexadoRechazado, match="20 trabajos"):
        _marcar(repo, indexable=True, encolar=Mock(side_effect=sin_cupo))
    assert repo.fila is not None and repo.fila["indexable"] is False


def test_el_indexado_se_encola_sin_deduplicar() -> None:
    with patch("services.jobs.enqueue", return_value=1) as enqueue:
        adjuntos._encolar_indexado(11, 7)
    enqueue.assert_called_once_with(
        "indexado_adjunto", {"attachment_id": 11}, organization_id=7, deduplicar=False
    )


def test_retirar_un_adjunto_le_dice_al_repositorio_quien_fue() -> None:
    repo = _Repo(_adjunto(index_status="indexed"))
    with _con_repo_de_adjuntos(repo):
        assert adjuntos.borrar(1, 11) is True
    assert repo.retirados == [(11, 1)]


# Dónde se enseñan


def _cita() -> memoria.CitaOrganizacion:
    return memoria.CitaOrganizacion(
        attachment_id=11,
        filename="Propuesta.pdf",
        page_number=3,
        cita="Migramos el ERP en nueve meses.",
        pursuit_id=42,
        licitacion_id="EXP-1",
    )


def test_el_guion_recibe_las_citas_en_una_copia_y_el_cacheado_no_cambia() -> None:
    """El guion de la caché es de todas las organizaciones: no puede llevarse las de una."""
    cacheado = GuionOferta(
        licitacion_id="EXP-1",
        criterios=[
            GuionCriterio(criterio="Plan de trabajo", puntos=[PuntoGuion(texto="Cronograma.")]),
            GuionCriterio(criterio="Equipo", puntos=[PuntoGuion(texto="Perfiles.")]),
        ],
    )

    with patch.object(memoria, "citas", return_value=[[_cita()], []]) as citas:
        propio = con_citas_de_organizacion(cacheado, 7)

    ((organizacion, consultas), _) = citas.call_args
    assert (organizacion, list(consultas)) == (7, ["Plan de trabajo", "Equipo"])
    assert [len(c.citas_organizacion) for c in propio.criterios] == [1, 0]
    assert all(c.citas_organizacion == [] for c in cacheado.criterios)
    # Los puntos, que sí salen del modelo, no cambian: D33.
    assert [c.puntos for c in propio.criterios] == [c.puntos for c in cacheado.criterios]


def test_si_la_busqueda_falla_el_guion_sale_sin_citas_propias_y_lo_dice() -> None:
    guion = GuionOferta(licitacion_id="EXP-1", criterios=[GuionCriterio(criterio="Equipo")])

    with patch.object(memoria, "citas", side_effect=RuntimeError("bd caída")):
        resultado = con_citas_de_organizacion(guion, 7)

    assert resultado.criterios == guion.criterios
    assert resultado.citas_organizacion_fallidas is True
    assert guion.citas_organizacion_fallidas is False


@pytest.mark.parametrize(
    ("principal", "esperada"),
    [
        ({"organization_id": 7, "auth_method": "session"}, 7),
        ({"organization_id": 7, "auth_method": "api_key", "scopes": "ask:read"}, None),
        ({"organization_id": 7, "auth_method": "api_key", "scopes": "ask:read,pursuits:read"}, 7),
        ({"organization_id": 7, "auth_method": "api_key", "scopes": ["*"]}, 7),
        ({"auth_method": "session"}, None),
    ],
)
def test_que_principal_puede_recibir_citas_de_documentos_propios(
    principal: dict[str, Any], esperada: int | None
) -> None:
    assert organizacion_para_citas(principal) == esperada


def test_las_citas_propias_de_ask_no_rompen_la_pregunta_si_fallan_y_se_distinguen() -> None:
    with patch.object(memoria, "citas", side_effect=RuntimeError("bd caída")):
        # `None`, no una lista vacía: no pudo consultar, que no es «no hay nada».
        assert _fuentes_organizacion("¿experiencia en SAP?", 7) is None

    with patch.object(memoria, "citas", return_value=[[_cita()]]):
        (fuente,) = _fuentes_organizacion("¿experiencia en SAP?", 7)
    assert fuente["filename"] == "Propuesta.pdf"
    assert fuente["licitacion_id"] == "EXP-1"
