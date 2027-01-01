"""``scripts/eval_ficha.py``: el eval de la ficha con el modelo real.

Aquí nunca hay modelo: el extractor es un doble. Se fija lo que rodea a la
medición y puede hacerla mentir —un caso que falla y desaparece de la cuenta, un
``--check`` que pasa porque no había nada que comprobar— y que el script no abre
la base de datos aunque el entorno apunte a producción.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import scripts.eval_ficha as eval_ficha
from services.rag.fact_sheet import EXTRACTION_VERSION, ExtraccionHechos
from services.rag.ficha_eval import CLAVES_DE_MINIMOS, MetricasFamilia, agregar
from services.rag.ficha_golden import escribir_pendientes, leer_caso, leer_pendientes
from shared.tender_facts import TenderFactSheet
from tests.eval_comun import (
    CALIDAD,
    MEJORAS,
    PRECIO,
    crear_caso,
    fijar_database_url,
    prohibir_conexiones,
)

_CEROS = dict.fromkeys(CLAVES_DE_MINIMOS, 0.0)


def _extractor(
    por_caso: dict[str, list[dict[str, Any]]] | None = None,
    *,
    falla_en: str | None = None,
    llamadas: list[str] | None = None,
) -> Callable[..., ExtraccionHechos]:
    """Doble de ``extraer_hechos``: devuelve los criterios que se le digan."""

    def extraer(
        paginas: list[dict[str, Any]], *, licitacion_id: str, model: str
    ) -> ExtraccionHechos:
        if llamadas is not None:
            llamadas.append(licitacion_id)
        if licitacion_id == falla_en:
            raise ValueError("El modelo devolvió una respuesta vacía")
        criterios = (por_caso or {}).get(licitacion_id, [PRECIO, CALIDAD])
        return ExtraccionHechos(
            facts=TenderFactSheet.model_validate({"award_criteria": criterios}),
            invalidos=0,
            inverificables=0,
            seleccionadas=paginas,
        )

    return extraer


@pytest.fixture(autouse=True)
def _sin_efectos_fuera_del_test(monkeypatch: pytest.MonkeyPatch) -> None:
    fijar_database_url(monkeypatch, "")


@pytest.fixture()
def ejecutar(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., int]:
    """``main()`` sobre los casos de ``tmp_path`` con el extractor doblado."""

    def _ejecutar(*args: str, extraer: Callable[..., ExtraccionHechos] | None = None) -> int:
        monkeypatch.setattr(eval_ficha, "extraer_hechos", extraer or _extractor())
        return eval_ficha.main(["--raiz", str(tmp_path), *args])

    return _ejecutar


def _escribir_minimos(raiz: Path, minimos: dict[str, float]) -> Path:
    ruta = raiz / "minimos.json"
    ruta.write_text(json.dumps({"minimos": minimos}), encoding="utf-8")
    return ruta


def test_no_abre_conexiones_aunque_el_entorno_apunte_a_produccion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import db.connection as conexion

    fijar_database_url(monkeypatch)
    intentos = prohibir_conexiones(monkeypatch)
    urls: list[str] = []

    def _llm_falso(**_: object) -> Iterator[str]:
        urls.append(conexion._database_url())
        yield json.dumps({"award_criteria": [PRECIO]})

    monkeypatch.setattr("services.rag.fact_sheet.stream_llm_response", _llm_falso)
    crear_caso(tmp_path, "caso-a")

    assert eval_ficha.main(["--raiz", str(tmp_path)]) == 0

    assert intentos == []
    # La URL de producción no llega a la extracción: el script la vació antes.
    assert set(urls) == {""}


# ── evaluar() ────────────────────────────────────────────────────────────────


def test_un_caso_con_veredictos_pendientes_se_salta_y_se_avisa(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    crear_caso(tmp_path, "revisado")
    crear_caso(tmp_path, "a-medias", veredicto=None)
    llamadas: list[str] = []

    _informe, resultados, _selector = eval_ficha.evaluar(
        tmp_path, model="m", extraer=_extractor(llamadas=llamadas)
    )

    assert [r.nombre for r in resultados] == ["revisado"]
    assert llamadas == ["revisado"]
    assert "a-medias" in capsys.readouterr().err


def test_si_la_extraccion_de_un_caso_lanza_los_demas_se_evaluan(tmp_path: Path) -> None:
    crear_caso(tmp_path, "caso-a")
    crear_caso(tmp_path, "caso-b")

    informe, resultados, selector = eval_ficha.evaluar(
        tmp_path, model="m", extraer=_extractor(falla_en="caso-b")
    )

    assert len(resultados) == 2
    assert informe.casos_fallidos == 1
    assert resultados[1].fallo == "El modelo devolvió una respuesta vacía"
    # Dos casos con dos positivos cada uno; el fallido no aporta ningún acierto.
    assert informe.totales["cobertura_completos"] == 0.5
    # La cobertura del selector sí cuenta el caso cuya extracción falló.
    assert selector == {"award_criteria": (4, 4)}


def test_evaluar_un_solo_caso(tmp_path: Path) -> None:
    crear_caso(tmp_path, "caso-a")
    crear_caso(tmp_path, "caso-b")

    _informe, resultados, _selector = eval_ficha.evaluar(
        tmp_path, model="m", solo="caso-b", extraer=_extractor()
    )

    assert [r.nombre for r in resultados] == ["caso-b"]


def test_sin_casos_evaluables_devuelve_2(ejecutar, capsys: pytest.CaptureFixture[str]) -> None:
    assert ejecutar() == 2
    assert "capturar_ficha_golden" in capsys.readouterr().err


# ── --check ──────────────────────────────────────────────────────────────────


def test_check_pasa_cuando_se_cumplen_los_minimos(ejecutar, tmp_path: Path) -> None:
    crear_caso(tmp_path, "caso-a")
    crear_caso(tmp_path, "caso-b", completo=False)
    _escribir_minimos(tmp_path, dict.fromkeys(CLAVES_DE_MINIMOS, 1.0))

    assert ejecutar("--check") == 0


@pytest.mark.parametrize(
    ("completos", "minimos", "aviso"),
    [
        # Dos aciertos y un hecho que no está en el golden: precisión 2/3.
        ([True], {**_CEROS, "precision_completos": 0.9}, "precision_completos"),
        # Solo un caso parcial: no hay precisión estricta que medir.
        ([False], {**_CEROS, "precision_completos": 0.5}, "precision_completos"),
        ([True], None, "minimos.json"),
        # Una clave que falta no se comprueba: `--check` decía «se cumplen» con `{}`.
        ([True, False], {}, "selector_cobertura"),
        ([True, False], {"precision_completos": 0.5}, "selector_cobertura"),
    ],
    ids=["por-debajo", "sin-poblacion", "sin-fichero", "vacio", "falta-una-clave"],
)
def test_check_devuelve_1(
    ejecutar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    completos: list[bool],
    minimos: dict[str, float] | None,
    aviso: str,
) -> None:
    for i, completo in enumerate(completos):
        crear_caso(tmp_path, f"caso-{i}", completo=completo)
    if minimos is not None:
        _escribir_minimos(tmp_path, minimos)

    assert ejecutar("--check", extraer=_extractor({"caso-0": [PRECIO, CALIDAD, MEJORAS]})) == 1
    assert aviso in capsys.readouterr().out


# ── El informe ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("metricas", "dice", "calla"),
    [
        (
            MetricasFamilia(extraidos=2, positivos=2, aciertos=2, falsos_positivos=0),
            "sin datos suficientes",
            "%",
        ),
        (
            MetricasFamilia(extraidos=12, positivos=12, aciertos=9, falsos_positivos=3),
            "75,0 %",
            "sin datos suficientes",
        ),
    ],
    ids=["menos-de-diez-positivos", "poblacion-suficiente"],
)
def test_formatear_solo_da_porcentajes_con_poblacion_suficiente(
    metricas: MetricasFamilia, dice: str, calla: str
) -> None:
    informe = agregar([])
    informe.completos["award_criteria"] = metricas

    texto = eval_ficha.formatear(informe, {})

    (fila,) = [linea for linea in texto.splitlines() if linea.startswith("award_criteria")]
    assert dice in fila and calla not in fila
    assert "lots" not in texto


def test_el_informe_cuenta_duplicados_y_extracciones_vacias(tmp_path: Path) -> None:
    crear_caso(tmp_path, "con-duplicado")
    crear_caso(tmp_path, "vacio")
    extraer = _extractor({"con-duplicado": [PRECIO, PRECIO, CALIDAD], "vacio": []})

    informe, _resultados, selector = eval_ficha.evaluar(tmp_path, model="m", extraer=extraer)
    texto = eval_ficha.formatear(informe, selector)

    assert informe.completos["award_criteria"].duplicados == 1
    assert "vacías: 1" in texto
    cabecera = next(linea for linea in texto.splitlines() if linea.startswith("familia"))
    assert "dupl" in cabecera


def test_salida_escribe_el_resultado_en_json(ejecutar, tmp_path: Path) -> None:
    crear_caso(tmp_path, "caso-a")
    salida = tmp_path / "resultado.json"

    assert ejecutar("--salida", str(salida)) == 0

    escrito = json.loads(salida.read_text(encoding="utf-8"))
    assert escrito["totales"]["precision_completos"] == 1.0
    assert escrito["totales"]["selector_cobertura"] == 1.0
    assert escrito["casos"][0]["nombre"] == "caso-a"
    assert escrito["completos"]["award_criteria"]["aciertos"] == 2
    assert b"\r" not in salida.read_bytes()


# ── --pendientes ─────────────────────────────────────────────────────────────


def test_pendientes_escribe_los_sin_juzgar_de_un_caso_parcial(ejecutar, tmp_path: Path) -> None:
    parcial = crear_caso(tmp_path, "parcial", completo=False)
    completo = crear_caso(tmp_path, "completo")
    extra = {"parcial": [PRECIO, MEJORAS], "completo": [PRECIO, MEJORAS]}

    assert ejecutar("--pendientes", extraer=_extractor(extra)) == 0

    ((familia, hecho),) = leer_pendientes(parcial)
    assert (familia, hecho["name"]) == ("award_criteria", "Mejoras")
    # En un caso completo lo que no casa es un falso positivo, no un pendiente.
    assert leer_pendientes(completo) == []
    # Y el golden no se toca: sigue sin veredictos en null.
    veredictos = [h.veredicto for h in leer_caso(parcial).golden.hechos["award_criteria"]]
    assert veredictos == ["correcto", "correcto"]


def test_pendientes_no_borra_los_de_un_caso_cuya_extraccion_fallo(ejecutar, tmp_path: Path) -> None:
    parcial = crear_caso(tmp_path, "parcial", completo=False)
    escribir_pendientes(parcial, [("award_criteria", MEJORAS)])

    assert ejecutar("--pendientes", extraer=_extractor(falla_en="parcial")) == 0

    assert len(leer_pendientes(parcial)) == 1


# ── --fijar-minimos ──────────────────────────────────────────────────────────


def test_fijar_minimos_escribe_la_base_con_tres_ejecuciones(ejecutar, tmp_path: Path) -> None:
    crear_caso(tmp_path, "caso-a")
    crear_caso(tmp_path, "caso-b", completo=False)
    llamadas: list[str] = []

    assert (
        ejecutar("--fijar-minimos", "--model", "modelo-y", extraer=_extractor(llamadas=llamadas))
        == 0
    )

    assert len(llamadas) == 3 * 2
    crudo = (tmp_path / "minimos.json").read_bytes()
    assert b"\r" not in crudo
    assert json.loads(crudo) == {
        "medido_el": date.today().isoformat(),
        "model": "modelo-y",
        "extraction_version": EXTRACTION_VERSION,
        "ejecuciones": 3,
        "minimos": {
            "precision_completos": 0.98,
            "cobertura_completos": 0.98,
            "conservados_parciales": 0.98,
            "selector_cobertura": 1.0,
        },
    }


def test_fijar_minimos_no_baja_un_minimo_existente(
    ejecutar, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    crear_caso(tmp_path, "caso-a")
    crear_caso(tmp_path, "caso-b", completo=False)
    ruta = _escribir_minimos(tmp_path, {**_CEROS, "precision_completos": 0.99})
    antes = ruta.read_bytes()

    assert ejecutar("--fijar-minimos") == 1

    assert ruta.read_bytes() == antes
    assert "precision_completos" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("caso_a", "a_medias", "falla_en", "aviso"),
    [
        (False, False, None, "casos completos"),
        # Una caída del proveedor dejaría el mínimo a la altura de la caída.
        (True, False, "caso-b", "caso-b"),
        (True, True, None, "a-medias"),
    ],
    ids=["sin-casos-completos", "extraccion-fallida", "caso-sin-revisar"],
)
def test_fijar_minimos_se_niega_con_una_medicion_incompleta(
    ejecutar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caso_a: bool,
    a_medias: bool,
    falla_en: str | None,
    aviso: str,
) -> None:
    crear_caso(tmp_path, "caso-b", completo=False)
    if caso_a:
        crear_caso(tmp_path, "caso-a")
    if a_medias:
        crear_caso(tmp_path, "a-medias", completo=False, veredicto=None)

    assert ejecutar("--fijar-minimos", extraer=_extractor(falla_en=falla_en)) == 1

    assert not (tmp_path / "minimos.json").exists()
    assert aviso in capsys.readouterr().out
