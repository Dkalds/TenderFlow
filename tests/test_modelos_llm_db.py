"""La tabla ``llm_modelos`` y los casos con los que se prueba a cada modelo."""

from __future__ import annotations

from types import ModuleType

import pytest

from db.repositories import modelos_llm as repo
from db.repositories.modelos_llm import Evaluacion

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


def _pliego(bd: ModuleType, id_externo: str, tipo: str, texto: str = "Objeto") -> None:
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
    pesos = {"bueno": [60.0, 40.0], "cojo": [60.0], "corto": [30.0, 20.0]}
    for id_externo, lista in pesos.items():
        _expediente(bd, id_externo, cpv="72000000")
        _pliego(bd, id_externo, "legal")
        with bd.connect() as c:
            for orden, peso in enumerate(lista):
                c.execute(
                    "INSERT INTO licitacion_criterios_adjudicacion "
                    "(licitacion_id, orden, descripcion, peso, peso_pct, fecha_extraccion) "
                    "VALUES (%s, %s, 'Criterio', %s, %s, '2026-12-30')",
                    (id_externo, orden, peso, peso),
                )
    assert repo.casos_fichas(limite=10) == [("bueno", [60.0, 40.0])]
