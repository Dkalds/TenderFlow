"""Muestra para etiquetar «¿es TI?» a mano (`scripts/muestra_etiquetado_ti.py`).

La muestra sale sin etiquetas, estratificada y reproducible; la vuelta solo manda
lo etiquetado, valida todo antes de mandar nada y no convierte una fila sin
etiqueta en un negativo.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from db.repositories import muestra_etiquetado as repo
from scripts import muestra_etiquetado_ti as script
from services.ml.muestra_estratificada import repartir_cuotas

_ETIQUETAS = ["SAP", "MICROSOFT", "CLOUD_INFRA"]


def _registro(id_externo: str = "EXP-1", **etiqueta: Any) -> dict[str, Any]:
    fila = {
        "id_externo": id_externo,
        "estrato": "placsp|72|kw|2025",
        "fuente": "placsp",
        "fecha_publicacion": "2025-03-01",
        "titulo": "Mantenimiento del ERP",
        "descripcion": "Soporte",
        "cpv": "72267000",
        "organo_contratacion": "Ayuntamiento",
        "url": "https://contrataciondelestado.es/x",
    }
    return script.registro_sin_etiqueta(fila) | etiqueta


def test_el_registro_sale_sin_etiqueta_y_no_se_manda() -> None:
    registro = _registro()
    assert registro["es_ti"] is None
    assert registro["tecnologia"] is None
    assert registro["tecnologias_secundarias"] == []
    assert {"nota", "etiquetado_por"} <= set(registro)
    # Ni la etiqueta de las reglas ni la probabilidad del modelo: se etiqueta leyendo.
    assert "tecnologia_reglas" not in registro and "ml_proba" not in registro
    assert script.cuerpo_feedback(registro, _ETIQUETAS) is None


def test_escribir_y_leer_ida_y_vuelta(tmp_path: Path) -> None:
    salida = tmp_path / "m.jsonl"
    assert script.escribir_muestra([_registro("A"), _registro("B")], salida, meta="total=2") == 2
    assert salida.read_text(encoding="utf-8").startswith("# Muestra estratificada")
    assert [r["id_externo"] for r in script.leer_jsonl(salida)] == ["A", "B"]


def test_cuerpo_de_una_fila_etiquetada() -> None:
    registro = _registro(
        es_ti=True,
        tecnologia="sap",
        tecnologias_secundarias=["microsoft"],
        etiquetado_por="ana",
        nota="ERP",
    )
    assert script.cuerpo_feedback(registro, _ETIQUETAS) == {
        "expediente": "EXP-1",
        "relevante": True,
        "nota": "[muestra_etiquetado_ti · ana] ERP",
        "tecnologia": "SAP",
        "tecnologias_secundarias": ["MICROSOFT"],
    }


@pytest.mark.parametrize(
    "etiqueta",
    [
        {"es_ti": "si"},
        {"es_ti": True, "tecnologia": "NO_EXISTE"},
        {"es_ti": False, "tecnologia": "SAP"},
    ],
)
def test_una_etiqueta_mal_formada_se_rechaza_antes_de_mandar_nada(etiqueta: dict) -> None:
    enviados: list[dict[str, Any]] = []
    registros = [_registro("A", es_ti=True), _registro("B", **etiqueta)]
    with pytest.raises(script.EtiquetaInvalida):
        script.importar(registros, _ETIQUETAS, lambda c, _k: enviados.append(c) or 201, semilla="s")
    assert enviados == []


def test_importar_cuenta_enviadas_sin_etiqueta_y_fallidas() -> None:
    claves: list[str] = []

    def enviar(cuerpo: dict[str, Any], clave: str) -> int:
        claves.append(clave)
        return 201 if cuerpo["expediente"] != "C" else 500

    registros = [
        _registro("A", es_ti=True, tecnologia="SAP"),
        _registro("B"),
        _registro("C", es_ti=False),
    ]
    resumen = script.importar(registros, _ETIQUETAS, enviar, semilla="s")
    assert resumen == {"enviadas": 1, "sin_etiqueta": 1, "fallidas": 1}
    assert len(set(claves)) == 2


def test_estratos_y_seleccion_reproducible(db: Any) -> None:
    p72 = ("placsp", "72267000", "SAP", "2025-02-01")
    filas = [(f"P72-{i}", *p72) for i in range(6)] + [
        ("TED-48", "ted", "48000000", None, "2024-05-01"),
        ("BULK-OLD", "bulk_202001", None, None, "2019-05-01"),
        ("PSCP-SF", "pscp", "72000000", None, None),
        ("DUP", *p72),
    ]
    with db.connect() as c:
        for fila in filas:
            c.execute(
                "INSERT INTO licitaciones (id_externo, fuente, cpv, tecnologia, "
                "fecha_publicacion, titulo, descripcion, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s, 'Contrato', 'texto', CURRENT_TIMESTAMP)",
                fila,
            )
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, status) "
            "VALUES ('DUP', 'P72-0', 'confirmed')"
        )

    tamanos = repo.tamanos_estratos(anio_desde=2023)
    assert tamanos == {
        "placsp|72|kw|2025": 6,
        "ted|48|sin_kw|2024": 1,
        "placsp|otros|sin_kw|antes": 1,
        "pscp|72|sin_kw|sin_fecha": 1,
    }

    cuotas = repartir_cuotas(tamanos, 6)
    primera = repo.seleccionar(cuotas=cuotas, semilla="s1", anio_desde=2023)
    segunda = repo.seleccionar(cuotas=cuotas, semilla="s1", anio_desde=2023)
    otra = repo.seleccionar(cuotas=cuotas, semilla="s2", anio_desde=2023)

    ids = [f["id_externo"] for f in primera]
    assert len(ids) == 6 and "DUP" not in ids
    assert ids == [f["id_externo"] for f in segunda]
    assert {"TED-48", "BULK-OLD", "PSCP-SF"} <= set(ids)
    assert {f["estrato"] for f in primera} == set(tamanos)
    assert len(otra) == 6
