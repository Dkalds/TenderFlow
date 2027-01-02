"""La tabla ``llm_modelos`` y los casos con los que se prueba a cada modelo."""

from __future__ import annotations

import json
from collections.abc import Iterator
from types import ModuleType

import pytest

from db.repositories import modelos_llm as repo
from db.repositories.modelos_llm import Evaluacion
from services.bateria_modelos import casos_de, evaluar

_A, _B = "nvidia/nemotron-a", "qwen/qwen-b"


@pytest.fixture()
def bd(tmp_db) -> ModuleType:
    return tmp_db[0]


def _evaluacion(modelo: str, medida: float | None = 0.9, **campos: object) -> Evaluacion:
    base = {"tarea": "etiquetado", "estado": "apto", "casos": 40, "latencia_s": 2.0, "motivo": None}
    return Evaluacion(modelo=modelo, medida=medida, **{**base, **campos})  # type: ignore[arg-type]  # campos del test


def _expediente(bd: ModuleType, id_externo: str, *, cpv: str, titulo: str = "Contrato") -> None:
    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, cpv, fuente, estado, fecha_extraccion) "
            "VALUES (%s, %s, %s, 'placsp', 'PUB', '2026-12-30T00:00:00+00:00')",
            (id_externo, titulo, cpv),
        )


def _criterios(bd: ModuleType, id_externo: str, pesos: list[float]) -> None:
    with bd.connect() as c:
        for orden, peso in enumerate(pesos):
            c.execute(
                "INSERT INTO licitacion_criterios_adjudicacion "
                "(licitacion_id, orden, descripcion, peso, peso_pct, fecha_extraccion) "
                "VALUES (%s, %s, 'Criterio', %s, %s, '2026-12-30')",
                (id_externo, orden, peso, peso),
            )


def _pliego(bd: ModuleType, id_externo: str, tipo: str, texto: str = "Objeto") -> int:
    with bd.connect() as c:
        fila = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
            "VALUES (%s, %s, %s, 'extracted') RETURNING id",
            (id_externo, tipo, f"https://example.com/{id_externo}/{tipo}.pdf"),
        ).fetchone()
        c.execute(
            "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
            "end_offset) VALUES (%s, 1, %s, 0, %s)",
            (fila[0], texto, len(texto)),
        )
    return int(fila[0])


def test_repetir_la_evaluacion_actualiza_sin_quitar_al_titular(bd: ModuleType) -> None:
    repo.guardar(_evaluacion(_A))
    repo.poner_titular("etiquetado", _A, referencia=0.9)
    repo.guardar(_evaluacion(_A, 0.8, latencia_s=5.0))
    [fila] = repo.listar()
    assert (fila.medida, fila.latencia_s, fila.referencia) == (0.8, 5.0, 0.9)
    assert fila.titular_desde is not None


def test_hay_un_titular_por_tarea(bd: ModuleType) -> None:
    for modelo in (_A, _B):
        for tarea in ("etiquetado", "fichas"):
            repo.guardar(_evaluacion(modelo, tarea=tarea))
    repo.poner_titular("etiquetado", _A, referencia=0.9)
    repo.poner_titular("fichas", _A, referencia=0.9)
    repo.poner_titular("etiquetado", _B, referencia=0.95)
    titulares = {(f.tarea, f.modelo, f.referencia) for f in repo.listar() if f.titular_desde}
    assert titulares == {("etiquetado", _B, 0.95), ("fichas", _A, 0.9)}


def test_el_informe_mensual_dice_quien_hace_cada_tarea(bd: ModuleType) -> None:
    from scheduler.jobs.informe_mensual import _modelos_ia

    (medida,) = _modelos_ia()
    assert (medida.valor, medida.cumple) == (0, False)
    assert "sin dos familias" in medida.nota

    repo.guardar(_evaluacion(_A, 0.86))
    repo.guardar(_evaluacion(_B, estado="lento"))
    repo.guardar(_evaluacion(_A, 0.6, tarea="fichas"))
    repo.poner_titular("etiquetado", _A, referencia=0.95)
    repo.poner_titular("fichas", _A, referencia=0.6)
    (medida,) = _modelos_ia()
    assert (medida.valor, medida.cumple) == (2, True)
    assert f"etiquetado: {_A} (0.86), acierta menos que el anterior; fichas" in medida.nota
    assert "sin dos familias" not in medida.nota


def test_los_casos_de_lectura_salen_del_cpv_y_exigen_pliego_tecnico(bd: ModuleType) -> None:
    for id_externo, cpv, titulo in [
        ("equipos", "30213000-5||48000000", "Portátiles"),
        ("obra", "45233140-2", "Asfaltado de la calle Mayor"),
        ("mixto", "45233140-2||72000000-5", "Obra y software"),
        ("cpd", "45000000", "Reforma del centro de proceso de datos"),
        ("cpd-catalan", "45000000", "Subministrament d'equip informàtic i xarxes"),
        ("servicios-ti", "72000000", "Desarrollo web"),
        ("sin-pliego", "45000000", "Rotonda"),
    ]:
        _expediente(bd, id_externo, cpv=cpv, titulo=titulo)
        if id_externo != "sin-pliego":
            _pliego(bd, id_externo, "technical")
    assert repo.casos_lectura(es_ti=True, limite=10) == ["equipos"]
    assert repo.casos_lectura(es_ti=False, limite=10) == ["obra"]


def test_los_casos_de_ficha_tienen_pesos_oficiales_que_suman_cien(bd: ModuleType) -> None:
    pesos = {"bueno": [60.0, 40.0], "cojo": [60.0], "corto": [30.0, 20.0], "lotes": [60.0, 40.0]}
    for id_externo, lista in pesos.items():
        _expediente(bd, id_externo, cpv="72000000")
        _pliego(bd, id_externo, "legal")
        _criterios(bd, id_externo, lista)
    with bd.connect() as c:
        c.execute(
            "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
            "VALUES ('lotes', '1', 'Norte', '2026-12-30')"
        )
    assert repo.casos_fichas(limite=10) == [("bueno", [60.0, 40.0])]


# ── el examen entero: de la base a la nota, con un modelo de mentira ────────


def test_examen_de_etiquetado(bd: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    equipos = "1. Objeto. Suministro de ordenadores portátiles (CPV 30213100-6) para las aulas."
    obra = "1. Objeto. Asfaltado de la calle Mayor (CPV 45233140-2) y de sus aceras."
    for i in range(12):
        for clase, cpv, texto in [("ti", "30213100-6", equipos), ("obra", "45233140-2", obra)]:
            if (clase, i) == ("ti", 0):
                assert casos_de("etiquetado") == [], "sin bastantes de las dos no hay examen"
            _expediente(bd, f"{clase}-{i}", cpv=cpv)
            _pliego(bd, f"{clase}-{i}", "technical", texto)
    preguntas: list[str] = []

    def _lee(**kwargs: object) -> Iterator[str]:
        preguntas.append(str(kwargs["docs"]))
        es_ti = "portátiles" in preguntas[-1]
        cita = "Suministro de ordenadores portátiles" if es_ti else "Asfaltado de la calle Mayor"
        yield json.dumps({"es_ti": es_ti, "cita": cita})

    monkeypatch.setattr("services.lectura_pliego.stream_llm_response", _lee)
    e = evaluar(_A, "etiquetado", casos_de("etiquetado"), seguir=lambda: True)
    assert e is not None
    assert (e.estado, e.medida, e.casos) == ("apto", 1.0, 24)
    assert not any("30213100" in p or "45233140" in p for p in preguntas), "lleva la respuesta"


@pytest.mark.parametrize(
    ("leido", "resultado"), [(None, ("apto", 0.5, 6)), (10, ("descartado", 0.0, 4))]
)
def test_examen_de_fichas(
    bd: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    leido: int | None,
    resultado: tuple[str, float, int],
) -> None:
    precio, calidad = "El precio se valora con 60 puntos", "la calidad técnica con 40 puntos"
    documentos: dict[str, int] = {}
    for i in range(6):
        assert casos_de("fichas") == [], "con menos de seis no hay examen"
        _expediente(bd, f"exp-{i}", cpv="72000000")
        documentos[f"exp-{i}"] = _pliego(
            bd, f"exp-{i}", "legal", f"Criterios de adjudicación. {precio}, {calidad}."
        )
        _criterios(bd, f"exp-{i}", [60.0, 40.0])
    _expediente(bd, "no-los-escribe", cpv="72000000")
    _pliego(bd, "no-los-escribe", "legal", "Criterios de adjudicación: ver el anexo.")
    _criterios(bd, "no-los-escribe", [70.0, 30.0])

    def _extrae(**kwargs: object) -> Iterator[str]:
        """Acierta el peso del precio; el otro, de 40, lo calla o se lo inventa."""
        documento = next(d for e, d in documentos.items() if e in str(kwargs["docs"]))
        yield json.dumps(
            {
                "award_criteria": [
                    {
                        "name": nombre,
                        "description": nombre,
                        "weight_pct": peso,
                        "confidence": 0.9,
                        "evidence": [{"documento_id": documento, "page_number": 1, "quote": cita}],
                    }
                    for nombre, peso, cita in [("Precio", 60, precio), ("Calidad", leido, calidad)]
                ]
            }
        )

    monkeypatch.setattr("services.rag.fact_sheet.stream_llm_response", _extrae)
    e = evaluar(_A, "fichas", casos_de("fichas"), seguir=lambda: True)
    assert e is not None
    assert (e.estado, e.medida, e.casos) == resultado
