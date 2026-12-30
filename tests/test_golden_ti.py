"""El golden set real de «¿es TI?» y familias (plan de tres niveles, F2).

Sale de la revisión humana (`ml_feedback`, `source='revision_ti'`), lleva fuente
y fecha, y su holdout es el 50 % más reciente, fijo.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from services.ml import golden_ti
from services.ml.golden_ti import (
    PREFIJO_CORTE_HOLDOUT,
    EjemploGoldenTi,
    a_linea,
    asignar_splits,
    cargar_golden_ti,
    corte_mediano,
    ejemplo_desde_fila,
    leer_corte_holdout,
    repartir,
)

_EJEMPLO = EjemploGoldenTi(
    id_externo="E1",
    fuente="pscp",
    fecha="2026-09-01",
    titulo="t",
    descripcion="",
    cpv=None,
    es_ti=True,
    familias=(),
    fabricantes=(),
    etiquetado_por="humano",
    etiquetado_at="2026-09-28T00:00:00+00:00",
    split="tune",
)


def _fila(expediente: str, fecha_publicacion: str | None, **campos: object) -> dict[str, object]:
    return {
        "expediente": expediente,
        "fuente": "placsp",
        "fecha_publicacion": fecha_publicacion,
        "titulo": "t",
        "descripcion": "",
        "cpv": None,
        "relevante": 1,
        "tecnologia": None,
        "tecnologias_secundarias": None,
        "created_at": "2026-09-28T10:00:00+00:00",
        **campos,
    }


@pytest.fixture
def filas() -> list[dict[str, object]]:
    """Cuatro expedientes, uno al mes; su mediana es 2026-03-01."""
    return [_fila(f"EXP-{i}", f"2026-0{i}-01") for i in range(1, 5)]


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(golden_ti, "log", doble)
    return doble


def test_la_primera_exportacion_fija_el_corte_en_la_mediana(tmp_path: Path) -> None:
    """Con seis fechas distintas, las tres últimas van a holdout."""
    ejemplos = [replace(_EJEMPLO, id_externo=f"E{i}", fecha=f"2026-0{i}-15") for i in range(1, 7)]

    repartidos, corte = repartir(ejemplos, tmp_path / "golden.jsonl")

    assert corte == corte_mediano(ejemplos) == "2026-04-15"
    assert [e.split for e in repartidos] == ["tune"] * 3 + ["holdout"] * 3


def test_sin_fecha_de_publicacion_va_a_tune_con_aviso(
    log: MagicMock, filas: list[dict[str, object]]
) -> None:
    """Como la cadena "None" ordenaría detrás de cualquier fecha y caería en holdout."""
    sin_fecha = ejemplo_desde_fila(_fila("EXP-SIN-FECHA", None))
    assert sin_fecha.fecha == ""

    repartidos = asignar_splits([*(ejemplo_desde_fila(f) for f in filas), sin_fecha])

    assert {e.id_externo: e.split for e in repartidos} == {
        "EXP-SIN-FECHA": "tune",
        "EXP-1": "tune",
        "EXP-2": "tune",
        "EXP-3": "holdout",
        "EXP-4": "holdout",
    }
    log.warning.assert_called_once_with("golden_ti.sin_fecha", id_externo="EXP-SIN-FECHA")


@pytest.fixture
def exportador(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, filas: list[dict[str, object]]
) -> ModuleType:
    """El script con la BD sustituida por ``filas`` y el golden del repo en ``tmp_path``."""
    import scripts.exportar_golden_ti as modulo

    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        "db.repositories.feedback.FeedbackRepository.filas_revision_ti", lambda _self: list(filas)
    )
    monkeypatch.setattr(golden_ti, "RUTA_GOLDEN_TI", tmp_path / "golden.jsonl")
    return modulo


def _exportar(exportador: ModuleType, salida: Path) -> dict[str, str]:
    assert exportador.main(["--salida", str(salida)]) == 0
    return {e.id_externo: e.split for e in cargar_golden_ti(salida)}


def test_el_exportador_congela_el_corte_entre_exportaciones(
    tmp_path: Path, exportador: ModuleType, filas: list[dict[str, object]]
) -> None:
    """Recalcular la mediana con un expediente antiguo revisado después pasaría
    EXP-2 de tune a holdout."""
    ruta = tmp_path / "golden.jsonl"
    primera = _exportar(exportador, ruta)
    filas.append(_fila("EXP-0", "2025-12-01"))
    segunda = _exportar(exportador, ruta)

    assert leer_corte_holdout(ruta) == "2026-03-01"
    assert primera == {"EXP-1": "tune", "EXP-2": "tune", "EXP-3": "holdout", "EXP-4": "holdout"}
    assert segunda == {**primera, "EXP-0": "tune"}


def test_una_salida_nueva_reutiliza_el_corte_del_golden_del_repo(
    tmp_path: Path, exportador: ModuleType
) -> None:
    """Con una mediana propia, copiar esa salida encima del golden movería el
    corte sin que nada lo avisara."""
    (tmp_path / "golden.jsonl").write_text(
        f"# cabecera\n{PREFIJO_CORTE_HOLDOUT}2026-02-01\n", encoding="utf-8"
    )
    salida = tmp_path / "otra" / "golden.jsonl"

    assert _exportar(exportador, salida) == {
        "EXP-1": "tune",
        "EXP-2": "holdout",
        "EXP-3": "holdout",
        "EXP-4": "holdout",
    }
    assert leer_corte_holdout(salida) == "2026-02-01"


def test_una_fila_de_revision_separa_familias_de_fabricantes() -> None:
    ejemplo = ejemplo_desde_fila(
        _fila(
            "EXP-1",
            "2026-09-01",
            descripcion=None,
            tecnologia="ERP",
            tecnologias_secundarias='["SAP"]',
        )
    )
    assert ejemplo.es_ti is True
    assert (ejemplo.familias, ejemplo.fabricantes) == (("ERP",), ("SAP",))
    assert ejemplo.descripcion == ""


def test_una_tecnologia_desconocida_se_descarta_con_aviso(log: MagicMock) -> None:
    """Un label retirado o un dato corrupto no se cuela como negativo silencioso."""
    ejemplo = ejemplo_desde_fila(
        _fila("EXP-9", "2026-09-01", tecnologia="NO_EXISTE", tecnologias_secundarias='["SAP"]')
    )

    assert (ejemplo.familias, ejemplo.fabricantes) == ((), ("SAP",))  # la conocida se conserva
    assert log.warning.call_args.args[0] == "golden_ti.tecnologia_desconocida"
    assert log.warning.call_args.kwargs["expediente"] == "EXP-9"
    assert log.warning.call_args.kwargs["tecnologia"] == "NO_EXISTE"


def test_ida_y_vuelta_por_el_fichero_con_el_corte_en_la_cabecera(tmp_path: Path) -> None:
    ruta = tmp_path / "golden.jsonl"
    ejemplo = replace(_EJEMPLO, familias=("ERP",), split="holdout")
    ruta.write_text(
        f"# cabecera\n{PREFIJO_CORTE_HOLDOUT}2026-05-01\n\n{a_linea(ejemplo)}\n", encoding="utf-8"
    )

    assert cargar_golden_ti(ruta) == [ejemplo]
    assert leer_corte_holdout(ruta) == "2026-05-01"
    assert leer_corte_holdout(tmp_path / "no_existe.jsonl") is None
    ruta.write_text("# cabecera\n", encoding="utf-8")
    assert leer_corte_holdout(ruta) is None


def test_un_campo_obligatorio_ausente_es_un_error_claro(tmp_path: Path) -> None:
    ruta = tmp_path / "golden.jsonl"
    incompleto = json.loads(a_linea(_EJEMPLO))
    del incompleto["titulo"]
    ruta.write_text(json.dumps(incompleto), encoding="utf-8")
    with pytest.raises(ValueError, match="titulo"):
        cargar_golden_ti(ruta)


def test_una_etiqueta_fuera_del_vocabulario_es_un_error(tmp_path: Path) -> None:
    ruta = tmp_path / "golden.jsonl"
    ruta.write_text(a_linea(replace(_EJEMPLO, familias=("NO_EXISTE",))), encoding="utf-8")
    with pytest.raises(ValueError, match="NO_EXISTE"):
        cargar_golden_ti(ruta)


def test_el_fichero_del_repo_carga() -> None:
    """Vacío es válido, roto no: con ejemplos, están repartidos contra su corte."""
    ejemplos = cargar_golden_ti()
    if not ejemplos:
        return
    corte = leer_corte_holdout()
    assert corte is not None
    en_el_fichero = sorted(ejemplos, key=lambda e: (e.fecha, e.id_externo))
    assert asignar_splits(ejemplos, corte) == en_el_fichero
