"""Job que lee las puntuaciones del acta (``services/puntuaciones_acta``), sin BD ni red.

El acta es real (``tests/actas_comun.py``); el modelo es un doble que devuelve lo que leería.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, call, patch

import pytest

from config.settings import settings
from llm.budget import IAApagada
from llm.client import MAX_INTERNAL_QUESTION_LEN, _validate_request
from scheduler.worker import ejecutar_puntuaciones_acta
from services.jobs import TIPO_PUNTUACIONES_ACTA, TIPOS_A_DEMANDA, Job, JobSinReintento
from services.normalization import normalize_company
from services.puntuaciones_acta import (
    _MAX_ACTAS,
    _PREGUNTA_ACTA,
    EXTRACTION_VERSION,
    encolar_pendientes,
    extraer_puntuaciones,
)
from services.puntuaciones_acta_reglas import prioridad_de_acta
from services.rag.fact_sheet import _llamar_modelo
from tests.actas_comun import CITA_ASAP, adelante_y_asap, paginas

_LIC = "EXP-1611"
_MODELO = "modelo-de-prueba"
_CRITERIOS_PLIEGO = [
    {"lote_numero": "1", "descripcion": "Oferta económica", "es_precio": True},
    {"lote_numero": "1", "descripcion": "Informe técnico", "es_precio": False},
]
_ENSURE_OK = {"attempted": 1, "extracted": 1, "error": 0, "sin_texto": 0}


def _respuesta(**cita_de: str) -> str:
    """El JSON del lote 1; ``cita_de`` cambia la cita de los licitadores que empiezan por la clave."""
    filas = adelante_y_asap()
    for fila in filas:
        fila["cita"] = cita_de.get(str(fila["licitador"]).split()[0], fila["cita"])
    return json.dumps({"lotes": [{"lote": "LOTE 1", "filas": filas}]})


@dataclass
class _Entorno:
    repo: MagicMock
    docs: MagicMock
    ensure: MagicMock
    llamar: MagicMock

    def guardado(self) -> dict[str, Any]:
        """Los argumentos de la única llamada a ``guardar``."""
        self.repo.guardar.assert_called_once()
        (licitacion,), kwargs = self.repo.guardar.call_args
        assert licitacion == _LIC
        return dict(kwargs)


@pytest.fixture
def entorno() -> Iterator[_Entorno]:
    with (
        patch("services.puntuaciones_acta.PuntuacionesActaRepository") as repo_cls,
        patch("services.puntuaciones_acta.DocumentosRepository") as docs_cls,
        patch("services.puntuaciones_acta.CondicionesOficialesRepository") as condiciones_cls,
        patch("services.rag.fact_sheet.ensure_documents_ready", return_value=_ENSURE_OK) as ensure,
        patch("services.rag.fact_sheet._llamar_modelo", return_value=_respuesta()) as llamar,
        # `_MODELO` no está en el catálogo: sin esto se relevaría si hay alguna key.
        patch("llm.disponibilidad.modelo_servido", side_effect=lambda model: model),
    ):
        docs_cls.return_value.list_pages_by_licitacion.return_value = paginas()
        docs_cls.return_value.list_by_licitacion.return_value = []
        condiciones_cls.return_value.get.return_value = {"criterios": _CRITERIOS_PLIEGO}
        repo_cls.return_value.get_extraccion.return_value = None  # sin lectura previa
        yield _Entorno(repo_cls.return_value, docs_cls.return_value, ensure, llamar)


def _extraer() -> str:
    return extraer_puntuaciones(_LIC, model=_MODELO)


def test_encolar_con_acta_deja_un_job_y_sin_ella_lo_escribe(entorno: _Entorno) -> None:
    entorno.repo.expedientes_pendientes.return_value = [
        {"licitacion_id": "A", "tiene_acta": True},
        {"licitacion_id": "B", "tiene_acta": False},
        {"licitacion_id": "C", "tiene_acta": True},
    ]

    with patch("services.puntuaciones_acta.enqueue") as enqueue:
        assert encolar_pendientes(limit=3) == 3

    entorno.repo.expedientes_pendientes.assert_called_once_with(
        extraction_version=EXTRACTION_VERSION, limit=3
    )
    assert enqueue.call_args_list == [
        call(
            TIPO_PUNTUACIONES_ACTA,
            {"licitacion_id": licitacion_id, "model": settings.PLIEGO_FACTS_MODEL},
            organization_id=None,
        )
        for licitacion_id in ("A", "C")
    ]
    entorno.repo.guardar.assert_called_once_with(
        "B",
        status="sin_acta",
        extraction_version=EXTRACTION_VERSION,
        model=None,
        documentos_leidos=0,
        error_detail=None,
        filas=[],
    )


def test_extraer_usa_y_guarda_el_modelo_de_relevo(entorno: _Entorno) -> None:
    with patch("llm.disponibilidad.modelo_servido", return_value="modelo-de-relevo"):
        assert _extraer() == "ok"

    assert entorno.llamar.call_args.kwargs["model"] == "modelo-de-relevo"
    assert entorno.guardado()["model"] == "modelo-de-relevo"


def test_extraer_ok_guarda_filas_con_cita(entorno: _Entorno) -> None:
    assert _extraer() == "ok"

    guardado = entorno.guardado()
    filas = guardado.pop("filas")
    assert guardado == {
        "status": "ok",
        "extraction_version": EXTRACTION_VERSION,
        "model": _MODELO,
        "documentos_leidos": 1,
        "error_detail": None,
    }
    # Dos licitadores x (3 criterios + el total).
    assert len(filas) == 8
    assert {(f["lote_numero"], f["pagina"], f["documento_id"]) for f in filas} == {("1", 2, 1)}
    asap = {f["criterio"]: f for f in filas if f["licitador_normalizado"] == "ASAP GLOBAL SOLUTION"}
    assert asap["Oferta económica"]["puntos"] == 65.0
    assert asap["Oferta económica"]["es_precio"] is True  # el criterio viene del pliego
    assert (asap[None]["puntos"], asap[None]["cita"]) == (100.0, CITA_ASAP)


def test_extraer_descarga_solo_las_actas_y_pide_al_modelo_las_paginas_con_tabla(
    entorno: _Entorno,
) -> None:
    _extraer()

    actas = frozenset({"acta"})
    entorno.ensure.assert_called_once_with(
        _LIC, tipos=actas, max_documentos=_MAX_ACTAS, orden=prioridad_de_acta
    )
    entorno.docs.list_pages_by_licitacion.assert_called_once_with(_LIC, tipos=actas)
    entorno.llamar.assert_called_once()
    (pregunta, seleccionadas), kwargs = entorno.llamar.call_args
    assert pregunta == _PREGUNTA_ACTA
    # La página 4 («No habiendo más asuntos…») no tiene ninguna señal y no viaja.
    assert [p["page_number"] for p in seleccionadas] == [2, 3]
    assert isinstance(kwargs.pop("stop"), threading.Event)
    assert kwargs == {
        "licitacion_id": _LIC,
        "model": _MODELO,
        "keywords": ("puntuación", "total"),
        "max_tokens": 8000,
    }


def test_extraer_un_licitador_que_no_consta_tira_solo_su_fila(entorno: _Entorno) -> None:
    entorno.llamar.return_value = _respuesta().replace("ASAP GLOBAL SOLUTION", "XXXX SOLUCIONES")

    assert _extraer() == "ok"
    assert {f["licitador_normalizado"] for f in entorno.guardado()["filas"]} == {
        "ADELANTE SERVICIOS INFORMATICOS"
    }


def test_extraer_entiende_una_coma_decimal_sin_comillas(entorno: _Entorno) -> None:
    """«"total": 77,54» no es JSON, y el modelo lo escribe así al copiar la cifra del acta."""
    entorno.llamar.return_value = _respuesta().replace('"77,54"', "77,54")

    assert _extraer() == "ok"
    assert 77.54 in {f["puntos"] for f in entorno.guardado()["filas"]}


_NADIE_CONSTA = _respuesta().replace("ASAP", "XXXX").replace("ADELANTE", "YYYY")


@pytest.mark.parametrize(
    ("respuesta", "detalle"),
    [
        pytest.param(_NADIE_CONSTA, "cita", id="sin_citas"),
        pytest.param('```json\n{"lotes": []}\n```', "no encontró quién", id="sin_lotes"),
    ],
)
def test_extraer_sin_ninguna_fila_que_valga_es_sin_tabla(
    entorno: _Entorno, respuesta: str, detalle: str
) -> None:
    entorno.llamar.return_value = respuesta

    assert _extraer() == "sin_tabla"

    guardado = entorno.guardado()
    assert (guardado["status"], guardado["filas"]) == ("sin_tabla", [])
    assert (guardado["model"], guardado["documentos_leidos"]) == (_MODELO, 1)
    assert detalle in guardado["error_detail"]


def test_extraer_sin_paginas_con_senales_no_llama_al_llm(entorno: _Entorno) -> None:
    entorno.docs.list_pages_by_licitacion.return_value = [
        {"documento_id": 1, "page_number": 1, "texto": "Se abre la sesión a las diez."}
    ]

    assert _extraer() == "sin_tabla"

    entorno.llamar.assert_not_called()
    guardado = entorno.guardado()
    assert (guardado["status"], guardado["filas"]) == ("sin_tabla", [])
    assert (guardado["model"], guardado["documentos_leidos"]) == (None, 1)
    assert "señales" in guardado["error_detail"]


def _previa(**cambios: Any) -> dict[str, Any]:
    """La fila de ``acta_extracciones`` de una lectura anterior que acabó en ``sin_tabla``."""
    return {
        "status": "sin_tabla",
        "extraction_version": EXTRACTION_VERSION,
        "model": "modelo-de-la-pasada-anterior",
        "documentos_leidos": 1,  # el fixture trae las páginas de un solo documento
        "error_detail": "El modelo no encontró una tabla de puntuaciones por licitador en el acta",
        **cambios,
    }


def test_extraer_relectura_sin_actas_nuevas_no_llama_al_llm(entorno: _Entorno) -> None:
    """Un ``sin_tabla`` reencolado por actas aún pendientes no repite la misma pregunta."""
    entorno.repo.get_extraccion.return_value = _previa()

    assert _extraer() == "sin_tabla"

    entorno.llamar.assert_not_called()
    # Conserva lo de la lectura que sí llegó al modelo, no el modelo de esta pasada.
    assert entorno.guardado() == {**_previa(), "filas": []}


@pytest.mark.parametrize(
    "cambios",
    [
        # Se leyó un acta que la lectura anterior no tenía.
        {"documentos_leidos": 0},
        # La pregunta o las reglas cambiaron: lo leído antes ya no vale.
        {"extraction_version": "acta-puntuaciones-v0"},
        # Solo un sin_tabla es definitivo hasta que haya algo nuevo.
        {"status": "error"},
        {"status": "ok"},
        # Aquel sin_tabla fue «sin señales»: no llegó al modelo, y ahora sí las hay.
        {"model": None},
    ],
    ids=str,
)
def test_extraer_relectura_con_algo_nuevo_vuelve_a_llamar_al_llm(
    entorno: _Entorno, cambios: dict[str, Any]
) -> None:
    entorno.repo.get_extraccion.return_value = _previa(**cambios)

    assert _extraer() == "ok"

    entorno.llamar.assert_called_once()
    assert entorno.guardado()["model"] == _MODELO


# ── Con los nombres ya publicados por el portal ──────────────────────────────

_FICHA_DEL_PORTAL = 99


def _del_portal(*nombres: str) -> list[dict[str, Any]]:
    """Lo que ``scraper.actas_plataforma`` guarda de una ficha vasca: nombre y lote, sin cifras."""
    return [
        {
            "lote_numero": "652036",
            "licitador_nombre": nombre,
            "licitador_normalizado": normalize_company(nombre),
            "criterio": None,
            "puntos": None,
            "oferta": None,
            "documento_id": _FICHA_DEL_PORTAL,
            "cita": f"LOTE 1 · {nombre}",
        }
        for nombre in nombres
    ]


_DOS = ("ADELANTE SERVICIOS INFORMATICOS SL", "ASAP GLOBAL SOLUTION SL")


@pytest.mark.parametrize(
    ("publicados", "modelo", "guarda_el"),
    [
        (_DOS, _MODELO, "modelo"),
        # El acta se deja a uno que el portal publicó: lo del portal no se pierde.
        ((*_DOS, "TERCERA SL"), "euskadi", "portal"),
        # El acta trae tantos como el portal, pero no son los mismos.
        ((_DOS[0], "TERCERA SL"), "euskadi", "portal"),
    ],
)
def test_lo_que_publica_el_portal_solo_se_cambia_por_algo_mejor(
    entorno: _Entorno, publicados: tuple[str, ...], modelo: str, guarda_el: str
) -> None:
    filas = _del_portal(*publicados)
    entorno.repo.get_extraccion.return_value = _previa(status="ok", model="euskadi")
    entorno.repo.list_puntuaciones.return_value = filas
    # La ficha del portal es también un documento ``acta``, y no se le pregunta al modelo.
    ficha = {**paginas()[0], "documento_id": _FICHA_DEL_PORTAL, "texto": "FICHA DEL PORTAL"}
    entorno.docs.list_pages_by_licitacion.return_value = [ficha, *paginas()]

    assert _extraer() == "ok"

    enviadas = entorno.llamar.call_args.args[1]
    assert _FICHA_DEL_PORTAL not in {pagina["documento_id"] for pagina in enviadas}
    guardado = entorno.guardado()
    assert (guardado["status"], guardado["model"]) == ("ok", modelo)
    # La ficha más el acta: ya no vuelve a la cola de noche.
    assert guardado["documentos_leidos"] == 2
    if guarda_el == "portal":
        assert guardado["filas"] == filas
    else:
        # El «LOTE 1» del acta es el 652036 de la base.
        assert {f["lote_numero"] for f in guardado["filas"]} == {"652036"}
        assert any(f["puntos"] == 100.0 for f in guardado["filas"])


@pytest.mark.parametrize("numero", ["1", "652036"], ids=["sin_portal", "con_el_lote_del_portal"])
@pytest.mark.parametrize(
    ("ofertas", "adjudicado", "esperadas"),
    [
        ((100_000, 110_000), 100_000.0, [100_000.0, 110_000.0]),
        # Está en la cita, pero es la columna con IVA.
        ((121_000, 133_100), 100_000.0, [None, None]),
        ((100_000, 110_000), None, [None, None]),
    ],
    ids=["cuadra", "con_iva", "sin_importe_adjudicado"],
)
def test_la_oferta_que_lee_el_modelo_se_contrasta_con_lo_adjudicado(
    entorno: _Entorno,
    numero: str,
    ofertas: tuple[int, int],
    adjudicado: float | None,
    esperadas: list[float | None],
) -> None:
    citas = (
        "ALFA SISTEMAS S.L. 100.000,00 € 121.000,00 € 90,00 puntos",
        "BETA DATOS S.L. 110.000,00 € 133.100,00 € 80,00 puntos",
    )
    texto = "LOTE 1 Puntuación total sobre 100 puntos\n" + "\n".join(citas)
    entorno.docs.list_pages_by_licitacion.return_value = [{**paginas()[0], "texto": texto}]
    filas = [
        {
            "licitador": cita.split(" S.L.")[0],
            "total": total,
            "oferta": oferta,
            "cita": cita,
            "pagina": paginas()[0]["page_number"],
            "documento_id": 1,
        }
        for cita, total, oferta in zip(citas, (90, 80), ofertas, strict=True)
    ]
    entorno.llamar.return_value = json.dumps({"lotes": [{"lote": "LOTE 1", "filas": filas}]})
    entorno.repo.lotes_del_expediente.return_value = [
        {"numero": numero, "titulo": None, "adjudicado": adjudicado}
    ]
    if numero != "1":
        entorno.repo.get_extraccion.return_value = _previa(status="ok", model="euskadi")
        entorno.repo.list_puntuaciones.return_value = _del_portal("ALFA SISTEMAS", "BETA DATOS")

    assert _extraer() == "ok"

    guardadas = entorno.guardado()["filas"]
    assert [(f["lote_numero"], f["puntos"], f["oferta"]) for f in guardadas] == [
        (numero, total, oferta) for total, oferta in zip((90.0, 80.0), esperadas, strict=True)
    ]


def _acta(status: str, *, sin_publicar: bool = False, tipo: str = "acta") -> dict[str, Any]:
    """Un documento tal como lo devuelve ``DocumentosRepository.list_by_licitacion``."""
    return {"id": 1, "tipo": tipo, "status": status, "sin_publicar": sin_publicar}


_NADA = {"attempted": 0, "extracted": 0, "error": 0, "sin_texto": 0}
_ESCANEADA = "El acta no tiene texto extraíble (escaneada); falta OCR"
_FORMATO = "El acta está en un formato no soportado; no se puede leer"


@pytest.mark.parametrize(
    ("documentos", "recuento", "detalle"),
    [
        # La pasada que descarga el PDF escaneado y las siguientes, con el recuento a cero.
        ([_acta("sin_texto")], {"attempted": 1, "sin_texto": 1}, _ESCANEADA),
        ([_acta("sin_texto")], {}, _ESCANEADA),
        ([_acta("unsupported")], {"attempted": 1, "unsupported": 1}, _FORMATO),
        ([_acta("unsupported"), _acta("sin_texto")], {}, _ESCANEADA),
        # Un acta anunciada y sin publicar no decide.
        ([_acta("sin_texto"), _acta("pending", sin_publicar=True)], {}, _ESCANEADA),
    ],
)
def test_extraer_un_acta_que_nadie_podra_leer_es_sin_tabla(
    entorno: _Entorno, documentos: list[dict[str, Any]], recuento: dict[str, int], detalle: str
) -> None:
    entorno.ensure.return_value = _NADA | recuento
    entorno.docs.list_pages_by_licitacion.return_value = []
    entorno.docs.list_by_licitacion.return_value = documentos

    assert _extraer() == "sin_tabla"

    entorno.llamar.assert_not_called()
    guardado = entorno.guardado()
    assert (guardado["status"], guardado["error_detail"]) == ("sin_tabla", detalle)
    assert (guardado["model"], guardado["documentos_leidos"]) == (None, 0)


@pytest.mark.parametrize(
    "documentos",
    [
        pytest.param([], id="descarga_fallida"),
        # Una escaneada y otra que aún puede leerse: no se da el expediente por vacío.
        *(
            pytest.param([_acta("sin_texto"), _acta(estado)], id=estado)
            for estado in ("pending", "downloaded", "error")
        ),
        # Ni un pliego escaneado ni un acta sin publicar deciden por la lectura del acta.
        pytest.param(
            [_acta("sin_texto", tipo="legal"), _acta("pending", sin_publicar=True)], id="ajenos"
        ),
    ],
)
def test_extraer_sin_texto_todavia_lanza_y_deja_error(
    entorno: _Entorno, documentos: list[dict[str, Any]]
) -> None:
    entorno.ensure.return_value = _NADA
    entorno.docs.list_pages_by_licitacion.return_value = []
    entorno.docs.list_by_licitacion.return_value = documentos

    with pytest.raises(RuntimeError, match="descargar"):
        _extraer()

    entorno.llamar.assert_not_called()
    guardado = entorno.guardado()
    assert (guardado["status"], guardado["filas"]) == ("error", [])
    assert (guardado["model"], guardado["extraction_version"]) == (_MODELO, EXTRACTION_VERSION)
    assert "descargar" in guardado["error_detail"]


@pytest.mark.parametrize(
    ("recuento", "acta"),
    [
        # El circuito estaba abierto: no se llegó a pedir y la fila sigue ``pending``.
        ({"skipped": 1}, _acta("pending")),
        # Se pidió y el cortafuegos la rechazó.
        ({"error": 1}, {**_acta("error"), "rechazado": True}),
    ],
    ids=["circuito_abierto", "rechazada"],
)
def test_extraer_plataforma_que_no_sirve_el_acta_no_gasta_el_tope_ni_se_repite(
    entorno: _Entorno, recuento: dict[str, int], acta: dict[str, Any]
) -> None:
    """Solo este job baja las actas: si se rindiera, no se leerían cuando PLACSP las sirva."""
    entorno.ensure.return_value = _NADA | {"attempted": 1} | recuento
    entorno.docs.list_pages_by_licitacion.return_value = []
    entorno.docs.list_by_licitacion.return_value = [acta]

    with pytest.raises(JobSinReintento, match="no deja descargar"):
        extraer_puntuaciones(_LIC, model=_MODELO, ultimo_intento=True)

    guardado = entorno.guardado()
    assert (guardado["status"], guardado["cuenta_intento"]) == ("error", False)


@pytest.mark.parametrize(
    ("modelo", "error", "motivo"),
    [
        ({"side_effect": ValueError("respuesta vacía")}, ValueError, "respuesta vacía"),
        ({"return_value": "No encuentro ninguna tabla."}, ValueError, "objeto JSON"),
        # El detalle se guarda truncado.
        ({"side_effect": RuntimeError("x" * 900)}, RuntimeError, "x{500}"),
    ],
    ids=["vacia", "ilegible", "larga"],
)
def test_extraer_un_fallo_del_modelo_lanza_y_deja_error(
    entorno: _Entorno, modelo: dict[str, Any], error: type[Exception], motivo: str
) -> None:
    entorno.llamar.configure_mock(**modelo)

    with pytest.raises(error, match=motivo) as lanzada:
        _extraer()

    guardado = entorno.guardado()
    assert (guardado["status"], guardado["filas"]) == ("error", [])
    assert guardado["error_detail"] == str(lanzada.value)[:500]


def _vacio() -> str:
    # `stream_llm_response` termina sin tokens con `stop` activo y `_llamar_modelo` lo
    # convierte en «respuesta vacía».
    raise ValueError("respuesta vacía")


@pytest.mark.parametrize("al_parar", [_respuesta, _vacio])
def test_extraer_tope_de_tiempo(entorno: _Entorno, al_parar: Callable[[], str]) -> None:
    """Al vencer el tope, ``stop`` se activa: el job falla por tiempo, no por el texto."""

    def _modelo_lento(*_: object, stop: threading.Event, **__: object) -> str:
        assert stop.wait(5), "el tope no activó la señal de parada"
        return al_parar()

    entorno.llamar.side_effect = _modelo_lento

    with (
        patch("services.puntuaciones_acta._TOPE_LLM_SEGUNDOS", 0.05),
        pytest.raises(TimeoutError),
    ):
        _extraer()

    guardado = entorno.guardado()
    assert (guardado["status"], guardado["filas"]) == ("error", [])


@pytest.mark.parametrize("fallo", [None, RuntimeError("proveedor caído")], ids=["ok", "falla"])
def test_el_temporizador_del_tope_se_cancela_siempre(
    entorno: _Entorno, fallo: Exception | None
) -> None:
    entorno.llamar.side_effect = fallo
    with (
        patch("services.puntuaciones_acta.threading.Timer") as timer,
        pytest.raises(RuntimeError) if fallo else nullcontext(),
    ):
        _extraer()

    timer.assert_called_once()
    assert timer.call_args.args[0] == 300
    assert timer.return_value.daemon is True  # no debe retener el apagado del proceso
    timer.return_value.start.assert_called_once()
    timer.return_value.cancel.assert_called_once()


def test_la_pregunta_cabe_en_el_cliente_y_pide_lo_acordado() -> None:
    assert len(_PREGUNTA_ACTA) <= MAX_INTERNAL_QUESTION_LEN
    _validate_request(_PREGUNTA_ACTA, [], settings.PLIEGO_FACTS_MODEL, mode="extraction")
    pedido = ["excluida", "cita", "literal", "400", "SIN IVA", "pagina", "documento_id"]
    assert [p for p in pedido if p not in _PREGUNTA_ACTA] == []


@pytest.mark.parametrize("propia", [None, threading.Event()], ids=["sin_stop", "con_stop"])
def test_llamar_modelo_pasa_stop_al_cliente_y_sin_el_usa_la_del_tope(
    propia: threading.Event | None,
) -> None:
    pagina: Any = [{"documento_id": 1, "page_number": 2, "texto": "t"}]
    with patch("services.rag.fact_sheet.stream_llm_response", return_value=iter(["{}"])) as stream:
        _llamar_modelo(
            "p",
            pagina,
            licitacion_id=_LIC,
            model=_MODELO,
            keywords=("a",),
            max_tokens=1,
            **({"stop": propia} if propia else {}),
        )
    recibida = stream.call_args.kwargs["stop"]
    assert isinstance(recibida, threading.Event) and not recibida.is_set()
    assert propia is None or recibida is propia


def _job(intentos: int = 1) -> Job:
    ahora = datetime.now(UTC)
    return Job(
        id=1,
        tipo=TIPO_PUNTUACIONES_ACTA,
        payload={"licitacion_id": _LIC, "model": _MODELO},
        organization_id=None,
        estado="running",
        intentos=intentos,
        run_after=ahora,
        locked_by="test",
        locked_at=ahora,
        resultado=None,
        error_detail=None,
        created_at=ahora,
        updated_at=ahora,
    )


def test_el_tipo_esta_declarado_a_demanda_y_deduplicado_por_expediente() -> None:
    declarado = TIPOS_A_DEMANDA[TIPO_PUNTUACIONES_ACTA]
    assert declarado.handler == "scheduler.worker:ejecutar_puntuaciones_acta"
    assert declarado.clave_dedupe == "licitacion_id"


def test_worker_devuelve_el_estado(entorno: _Entorno) -> None:
    assert ejecutar_puntuaciones_acta(_job()) == {"licitacion_id": _LIC, "status": "ok"}
    assert entorno.guardado()["model"] == _MODELO


@pytest.mark.parametrize(("intentos", "cuenta"), [(1, False), (2, False), (3, True)])
def test_worker_relanza_el_error_y_solo_cuenta_el_del_ultimo_intento(
    entorno: _Entorno, intentos: int, cuenta: bool
) -> None:
    """La cola reintenta solo lo que lanza, y sus reintentos no agotan el tope de reencolado."""
    entorno.llamar.side_effect = ValueError("respuesta vacía")

    with (
        patch("config.settings.jobs_max_intentos", return_value=3),
        pytest.raises(ValueError, match="respuesta vacía"),
    ):
        ejecutar_puntuaciones_acta(_job(intentos))

    guardado = entorno.guardado()
    assert (guardado["status"], guardado["cuenta_intento"]) == ("error", cuenta)


def test_worker_con_la_ia_apagada_ni_falla_ni_toca_el_expediente(entorno: _Entorno) -> None:
    entorno.llamar.side_effect = IAApagada()
    assert ejecutar_puntuaciones_acta(_job(3)) == {"licitacion_id": _LIC, "status": "omitida"}
    entorno.repo.guardar.assert_not_called()
