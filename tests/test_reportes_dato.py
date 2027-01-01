"""«Este dato está mal» (F6.2): la ruta que lo recoge y quién lo cuenta después.

Todo reporte se guarda en ``ml_feedback`` con ``source = 'reporte:<tipo>'``; la
``cola`` es solo la etiqueta del acuse. El prefijo lo escribe el servicio, lo
agrupa la vista de Calidad y lo excluye la cola de active learning: si uno llevara
una copia que divergiera, nada fallaría, así que se comprueba el viaje completo.
"""

from __future__ import annotations

from typing import get_args
from urllib.parse import quote

import pytest

from db.repositories.feedback import FeedbackRepository, TopeDeReportesAlcanzado
from db.repositories.licitaciones import PREFIJO_REPORTE, LicitacionRepository
from services.analytics.quality import get_quality
from services.reportes_dato import (
    COLA_POR_TIPO,
    PREFIJO_SOURCE,
    TipoReporte,
    cerrar,
    registrar_reporte,
)
from tests.claves import clave_de_prueba
from tests.empresas_comun import filas
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario

#: Escrito a mano a propósito: derivarlo de `TipoReporte` o de `COLA_POR_TIPO`
#: aceptaría cualquier tipo nuevo o cualquier reasignación.
_COLA_ESPERADA = {
    "tecnologia": "ml_feedback",
    "ccaa": "ml_feedback",
    "importe": "ml_feedback",
    "otro": "ml_feedback",
    "duplicado": "dedupe",
    "adjudicatario": "empresas",
}


@pytest.fixture()
def autor(api_db) -> tuple[int, dict[str, str]]:
    """``(user_id, cabeceras)`` de un usuario real con su API key."""
    user_id = crear_usuario("reportes-ruta@example.test")
    return user_id, {"X-API-Key": clave_de_prueba("reportes", scopes="*", user_id=user_id)}


def _url(id_externo: str) -> str:
    return f"/api/v1/licitaciones/{quote(id_externo, safe='/')}/reportes"


def _feedback(columnas: str = "expediente, source, nota, user_id") -> list[tuple[object, ...]]:
    return filas(f"SELECT {columnas} FROM ml_feedback ORDER BY id")  # noqa: S608 -- columnas fijadas por el test


def _reportar(id_externo: str, tipo: TipoReporte, comentario: str | None = None) -> None:
    registrar_reporte(id_externo=id_externo, tipo=tipo, comentario=comentario, user_id=None)


def test_el_catalogo_sus_colas_y_el_prefijo_estan_decididos() -> None:
    """Un tipo sin cola respondería 500 con el reporte ya escrito, y las filas
    guardadas ya llevan ``reporte:``: cambiar el literal las dejaría fuera."""
    assert set(get_args(TipoReporte)) == set(_COLA_ESPERADA)
    assert COLA_POR_TIPO == _COLA_ESPERADA
    assert PREFIJO_SOURCE == PREFIJO_REPORTE == "reporte:"


# La ruta


def test_sin_credenciales_no_se_acepta_ni_se_guarda(client):
    assert client.post(_url("REP-ANONIMO"), json={"tipo": "ccaa"}).status_code == 401
    assert _feedback() == []


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"tipo": "modulo_sap"},
        {"tipo": "CCAA"},
        {"comentario": "falta el tipo"},
        {"tipo": None},
        {"tipo": "otro", "comentario": "x" * 2001},
    ],
    ids=["fuera_de_catalogo", "mayusculas", "sin_tipo", "tipo_nulo", "comentario_largo"],
)
def test_un_cuerpo_invalido_es_422_y_no_deja_rastro(client, autor, cuerpo):
    assert client.post(_url("REP-TIPO"), json=cuerpo, headers=autor[1]).status_code == 422
    assert _feedback() == []


@pytest.mark.parametrize(("tipo", "cola"), _COLA_ESPERADA.items())
def test_el_acuse_nombra_la_cola_y_el_reporte_queda_guardado(client, autor, tipo, cola):
    """El expediente lleva ``/``, como los de PLACSP, y **no existe**: la corrección
    más valiosa es la de una fila que no debería estar en el corpus."""
    user_id, cabeceras = autor
    id_externo = "PA-S 2026/000058"

    respuesta = client.post(
        _url(id_externo), json={"tipo": tipo, "comentario": "  revisadlo  "}, headers=cabeceras
    )

    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert (cuerpo["id_externo"], cuerpo["tipo"], cuerpo["cola"]) == (id_externo, tipo, cola)
    assert _feedback("expediente, relevante, nota, tecnologia, source, user_id, created_at") == [
        # Señal negativa y sin tecnología, para que nadie la lea como etiqueta.
        (id_externo, 0, "revisadlo", None, f"reporte:{tipo}", user_id, cuerpo["created_at"])
    ]


def test_repetir_un_reporte_abierto_devuelve_el_que_ya_habia(client, autor):
    """Quien pulsa dos veces recibe su acuse, y lo que añade la segunda no se pierde."""
    _, cabeceras = autor

    def reportar(**cuerpo: str) -> str:
        respuesta = client.post(_url("REP-DOS"), json={"tipo": "ccaa", **cuerpo}, headers=cabeceras)
        assert respuesta.status_code == 201
        return respuesta.json()["created_at"]

    primero = reportar(comentario="es Aragón")
    assert reportar() == reportar(comentario="es Aragón") == primero
    assert reportar(comentario="provincia de Teruel") == primero
    assert _feedback("nota") == [("es Aragón\nprovincia de Teruel",)]

    # Otro tipo es otro reporte, y uno ya cerrado se puede volver a enviar.
    client.post(_url("REP-DOS"), json={"tipo": "importe"}, headers=cabeceras)
    ((reporte_id,),) = filas("SELECT id FROM ml_feedback WHERE source = 'reporte:ccaa'")
    assert cerrar(int(reporte_id), estado="corregido", resuelto_por="auto:x")
    assert reportar() != primero
    assert len(_feedback()) == 3


def test_los_reportes_abiertos_de_una_persona_tienen_tope(client, autor, monkeypatch):
    monkeypatch.setattr("db.repositories.feedback.MAX_REPORTES_ABIERTOS", 2)
    user_id, cabeceras = autor
    otra = crear_usuario("reportes-otra@example.test")
    registrar_reporte(id_externo="REP-A", tipo="ccaa", comentario=None, user_id=otra)

    altas = [
        client.post(_url(f"REP-{n}"), json={"tipo": "ccaa"}, headers=cabeceras) for n in range(3)
    ]

    assert [alta.status_code for alta in altas] == [201, 201, 409]
    assert "2 reportes" in altas[2].json()["detail"]
    assert _feedback("user_id") == [(otra,), (user_id,), (user_id,)]


def test_los_reportes_sin_persona_comparten_tope_y_no_se_juntan(tmp_db, monkeypatch):
    monkeypatch.setattr("db.repositories.feedback.MAX_REPORTES_ABIERTOS", 2)
    _reportar("REP-A", "ccaa", "uno")
    _reportar("REP-A", "ccaa", "dos")

    with pytest.raises(TopeDeReportesAlcanzado):
        _reportar("REP-B", "ccaa")
    assert _feedback("nota") == [("uno",), ("dos",)]


def test_un_id_mas_largo_que_cualquier_expediente_no_se_guarda(client, autor):
    respuesta = client.post(_url("X" * 121), json={"tipo": "ccaa"}, headers=autor[1])
    assert respuesta.status_code == 422
    assert _feedback() == []


def test_lo_reportado_aparece_en_la_vista_de_calidad(client, autor):
    _, cabeceras = autor
    sembrar_licitacion("REP-V-1", "Expediente reportado")
    for id_externo, tipo in (
        ("REP-V-1", "duplicado"),
        ("REP-V-2", "duplicado"),
        ("REP-V-3", "ccaa"),
    ):
        respuesta = client.post(_url(id_externo), json={"tipo": tipo}, headers=cabeceras)
        assert respuesta.status_code == 201

    calidad = client.get("/api/v1/analytics/quality", headers=cabeceras)

    assert calidad.status_code == 200
    assert calidad.json()["total_records"] == 1
    assert calidad.json()["reportes_por_tipo"] == {"duplicado": 2, "ccaa": 1}


# El servicio y los consumidores del prefijo


def test_sin_comentario_la_nota_queda_vacia_y_uno_largo_se_corta(tmp_db):
    """``nota`` es NOT NULL, y al servicio lo llaman también procesos internos."""
    _reportar("REP-SIN-NOTA", "otro")
    _reportar("REP-LARGO", "otro", "x" * 2500)

    assert _feedback("nota") == [("",), ("x" * 2000,)]


@pytest.mark.parametrize("filas_en_corpus", [0, 1], ids=["corpus_vacio", "corpus_con_filas"])
def test_la_vista_de_calidad_cuenta_los_reportes_por_tipo_y_nada_mas(tmp_db, filas_en_corpus):
    """Ni las etiquetas humanas ni las del LLM. ``get_quality`` tiene una rama por caso."""
    for n in range(filas_en_corpus):
        sembrar_licitacion(f"REP-Q-CORPUS-{n}", "Expediente")
    for tipo in ("ccaa", "ccaa", "duplicado", "adjudicatario"):
        _reportar(f"REP-Q-{tipo}", tipo)
    FeedbackRepository().insert(expediente="REP-Q-HUMANA", relevante=True, nota="ok")
    FeedbackRepository().insert(
        expediente="REP-Q-LLM", relevante=True, nota="auto", source="llm_batch"
    )

    calidad = get_quality()

    assert calidad.total_records == filas_en_corpus
    assert calidad.reportes_por_tipo == {"ccaa": 2, "duplicado": 1, "adjudicatario": 1}


def test_reportar_un_expediente_no_lo_saca_de_la_cola_de_etiquetado(tmp_db):
    """La etiqueta humana sí: demuestra que cada anti-join está vivo."""
    sembrar_licitacion("REP-COLA", "Expediente")
    repo = LicitacionRepository()

    def en_las_colas() -> tuple[bool, bool]:
        candidatas, azar = repo.get_unlabelled_candidates(50), repo.get_unlabelled_random(50)
        return (
            "REP-COLA" in {c["id_externo"] for c in candidatas},
            "REP-COLA" in {c["id_externo"] for c in azar},
        )

    _reportar("REP-COLA", "tecnologia")
    assert en_las_colas() == (True, True)

    FeedbackRepository().insert(expediente="REP-COLA", relevante=True, nota="humana")
    assert en_las_colas() == (False, False)
