"""La auditoría de verdad del dato: qué miden sus consultas y cuándo dispara ``evaluar``."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

import pytest
import structlog

import scripts.audit_domain_truth as auditoria
from db.domain_truth_audit import (
    fecha_limite_gap_by_source,
    fechas_no_iso,
    follows_huerfanos,
    importe_sin_base_declarada,
    ute_candidate_stats,
)
from db.sql_fragments import UNIVERSO_NEGATIVOS_SEMBRADOS
from scripts.audit_domain_truth import (
    MAX_FECHAS_NO_ISO,
    MIN_LICITACIONES_PARA_EVALUAR,
    UMBRAL_BAJAS_EXCLUIDAS,
    UMBRAL_FOLLOWS_HUERFANOS,
    UMBRAL_UTE,
    evaluar,
)
from services.verdad_dominio import _medir_baja
from tests.escenarios import sembrar_licitacion


def _insertar_adjudicacion(conn: Any, licitacion_id: str, nif: str, importe: float) -> None:
    conn.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
        "fecha_adjudicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
        (licitacion_id, f"Empresa {nif}", nif, importe, "2026-05-01", "2026-06-01T00:00:00+00:00"),
    )


def test_fecha_limite_gap_distingue_las_fuentes(db) -> None:
    for i in range(3):
        sembrar_licitacion(f"CON-{i}", "x", fuente="con_plazo")
    for i in range(2):
        sembrar_licitacion(f"SIN-{i}", "x", fuente="sin_plazo", fecha_limite=None)

    por_fuente = {
        fila["fuente"]: (fila["sin_fecha_limite"], float(fila["pct_sin_fecha_limite"]))
        for fila in fecha_limite_gap_by_source()
    }
    assert por_fuente == {"con_plazo": (0, 0.0), "sin_plazo": (2, 100.0)}


def test_ute_candidatas_cuenta_filas_y_proporcion(db) -> None:
    sembrar_licitacion("LIC-UTE", "x")
    sembrar_licitacion("LIC-NORMAL", "x")
    with db.connect() as conn:
        # Misma licitación, fecha e importe con dos NIF: una UTE expandida.
        _insertar_adjudicacion(conn, "LIC-UTE", "A11111111", 50000.0)
        _insertar_adjudicacion(conn, "LIC-UTE", "B22222222", 50000.0)
        _insertar_adjudicacion(conn, "LIC-NORMAL", "C33333333", 70000.0)

    stats = ute_candidate_stats()

    assert stats["grupos_candidatos"] == 1
    assert stats["filas_afectadas"] == 2
    assert stats["total_filas"] == 3
    assert stats["pct_filas_afectadas"] == round(200.0 / 3, 2)
    assert stats["muestra"][0]["licitacion_id"] == "LIC-UTE"


def test_un_acuerdo_marco_no_cuenta_como_ute(db) -> None:
    """El mismo importe para cada admitida es como se publica un marco, no una UTE repartida."""
    for id_externo, sistema, empresas in (
        # Lo dice la fuente.
        ("MARCO", "marco", 2),
        ("BASADO", "basado_marco", 2),
        # No lo dice, y son demasiadas empresas para una UTE.
        ("MUCHAS", None, 4),
        # Dice que no lo es: ni con cuatro.
        ("UTE-GRANDE", "ninguno", 4),
    ):
        sembrar_licitacion(id_externo, "x", sistema_contratacion=sistema)
        with db.connect() as conn:
            for i in range(empresas):
                _insertar_adjudicacion(conn, id_externo, f"A1111111{i}", 50000.0)

    stats = ute_candidate_stats()

    # Un basado se adjudica como cualquier contrato: su repetición sí es sospechosa.
    assert {g["licitacion_id"] for g in stats["muestra"]} == {"BASADO", "UTE-GRANDE"}
    assert (stats["filas_afectadas"], stats["filas_de_marco"]) == (6, 6)


def test_se_vigila_cuantas_adjudicaciones_deja_fuera_la_baja(db) -> None:
    assert _medir_baja()["pct_excluidas"] is None

    sembrar_licitacion("LIC-LOTES", "x", importe=100000.0)
    # Diez veces su presupuesto: no hay par del que decir nada.
    sembrar_licitacion("IMPOSIBLE", "x", importe=8000.0)
    for n in range(6):
        sembrar_licitacion(f"ENTERA-{n}", "x", importe=100000.0)
    with db.connect() as conn:
        _insertar_adjudicacion(conn, "LIC-LOTES", "A11111111", 45000.0)
        _insertar_adjudicacion(conn, "LIC-LOTES", "B22222222", 46000.0)
        for lic in ("IMPOSIBLE", *(f"ENTERA-{n}" for n in range(6))):
            _insertar_adjudicacion(conn, lic, "C33333333", 80000.0)

    stats = _medir_baja()

    # Las dos parciales (54 y 55 % contra el total) no son la baja de nadie.
    assert float(stats["baja_media_pct"]) == 20
    assert (stats["n_excluidas"], stats["n_pares"], stats["n_adjudicaciones"]) == (2, 8, 9)
    [aviso] = evaluar({"baja": stats})
    assert aviso.startswith("baja: 25.0% de las adjudicaciones con presupuesto")

    # Si una fuente deja de decir el presupuesto, no queda ninguna: también avisa.
    with db.connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = NULL")
    assert _medir_baja()["pct_excluidas"] == 100.0


def test_los_negativos_sembrados_no_son_importes_sin_tipo(db) -> None:
    for id_externo, universo in (
        ("SEMBRADA", UNIVERSO_NEGATIVOS_SEMBRADOS),
        ("REAL", "technology_observed"),
        ("SIN-UNIVERSO", None),
    ):
        sembrar_licitacion(id_externo, "x", analysis_universe=universo)

    assert importe_sin_base_declarada(desde="2026-01-01")["sin_tipo"] == 2


def test_fechas_no_iso_ve_lo_que_el_CHECK_de_v59_no_protege(db) -> None:
    """``primera_extraccion`` no tiene CHECK: es la única puerta por la que hoy puede
    entrar una fecha malformada. Un NULL no lo es; eso lo mide la sección (a)."""
    sembrar_licitacion("ISO-OK", "x", primera_extraccion="2026-07-01T00:00:00+00:00")
    sembrar_licitacion("ISO-MAL", "x", primera_extraccion="01/07/2026", fecha_limite=None)

    resultado = fechas_no_iso()
    no_iso = {(f["tabla"], f["columna"]): f["no_iso"] for f in resultado["por_columna"]}
    assert no_iso[("licitaciones", "primera_extraccion")] == 1
    assert no_iso[("licitaciones", "fecha_publicacion")] == 0
    assert no_iso[("licitaciones", "fecha_limite")] == 0
    assert resultado["total_no_iso"] == 1


def test_follows_huerfanos_cuenta_por_tipo_y_no_inventa_los_sin_maestro(db) -> None:
    """Un CPV no tiene tabla maestra: sale «sin comprobar» (``None``), no cero."""
    sembrar_licitacion("LIC-SEGUIDA", "x")
    with db.connect() as conn:
        empresa_id = conn.execute(
            "INSERT INTO empresas (nif_canonico, nombre_canonico) "
            "VALUES ('B00000001', 'EMPRESA SEGUIDA') RETURNING empresa_id"
        ).fetchone()[0]
        for target_type, target_id in (
            ("licitacion", "LIC-SEGUIDA"),
            ("licitacion", "LIC-PURGADA"),
            ("empresa", str(empresa_id)),
            ("empresa", str(empresa_id + 1000)),
            ("empresa", "no-es-un-numero"),
            ("cpv", "72000000"),
        ):
            conn.execute(
                "INSERT INTO follows (user_key, target_type, target_id) VALUES (%s, %s, %s)",
                ("clave-test", target_type, target_id),
            )

    resultado = follows_huerfanos()

    por_tipo = {f["target_type"]: f for f in resultado["por_tipo"]}
    assert por_tipo["licitacion"] == {"target_type": "licitacion", "total": 2, "huerfanos": 1}
    assert por_tipo["empresa"] == {"target_type": "empresa", "total": 3, "huerfanos": 2}
    assert por_tipo["cpv"] == {"target_type": "cpv", "total": 1, "huerfanos": None}
    assert resultado["total_huerfanos"] == 3


def _datos(**secciones: Any) -> dict[str, Any]:
    return {
        "fecha_limite": {"por_fuente": []},
        "multi_lote": {"disponible": False, "motivo": "Sin ZIP cacheados en /data"},
        "ute": {"pct_filas_afectadas": 0.0, "filas_afectadas": 0, "total_filas": 0},
        "baja": {"pct_excluidas": 0.0},
        **secciones,
    }


def _plazo(fuente: str, total: int, pct: float) -> dict[str, Any]:
    fila = {"fuente": fuente, "total": total, "sin_fecha_limite": 40, "pct_sin_fecha_limite": pct}
    return {"fecha_limite": {"por_fuente": [fila]}}


def _fechas(no_iso: dict[str, int]) -> dict[str, Any]:
    """*no_iso* va por ``tabla.columna``."""
    columnas = []
    for nombre, n in no_iso.items():
        tabla, columna = nombre.split(".")
        columnas.append({"tabla": tabla, "columna": columna, "no_iso": n})
    return {"fechas_iso": {"por_columna": columnas, "total_no_iso": sum(no_iso.values())}}


def _follows(huerfanos: int) -> dict[str, Any]:
    por_tipo = [
        {"target_type": "empresa", "total": 5, "huerfanos": huerfanos},
        {"target_type": "cpv", "total": 2, "huerfanos": None},
    ]
    return {"follows_huerfanos": {"por_tipo": por_tipo, "total_huerfanos": huerfanos}}


@pytest.mark.parametrize(
    "secciones",
    [
        # Sin ZIP en disco (lo normal en un runner efímero) tampoco hay alerta.
        {},
        # Con pocas licitaciones, el 100 % no es señal.
        _plazo("regional_rss", MIN_LICITACIONES_PARA_EVALUAR - 1, 100.0),
        _fechas({"licitaciones.fecha_publicacion": 0}),
        _follows(0),
    ],
    ids=["en_rango", "poco_volumen", "fechas_iso", "sin_huerfanos"],
)
def test_evaluar_no_dispara(secciones: dict[str, Any]) -> None:
    assert evaluar(_datos(**secciones)) == []


@pytest.mark.parametrize(
    ("secciones", "esperadas"),
    [
        # `ted` está calibrada en 65,9 %. Las calibradas cerca de 100 tienen el
        # límite topado: con una de esas este caso no podría fallar.
        (_plazo("ted", MIN_LICITACIONES_PARA_EVALUAR + 1, 80.0), [["ted"]]),
        (
            {
                "ute": {
                    "pct_filas_afectadas": UMBRAL_UTE.limite + 1,
                    "filas_afectadas": 100,
                    "total_filas": 500,
                },
                "baja": {"pct_excluidas": UMBRAL_BAJAS_EXCLUIDAS.limite + 1},
            },
            [["UTE"], ["baja:"]],
        ),
        # Un error de medición es una violación: callarlo dejaría el gate verde
        # justo cuando la auditoría dejó de funcionar.
        ({"ute": {"error": "relation does not exist"}}, [["no pudo medirse"]]),
        (
            _fechas({"licitaciones.fecha_limite": 1}),
            [["fechas_iso", "licitaciones.fecha_limite=1", f"umbral {MAX_FECHAS_NO_ISO}"]],
        ),
    ],
    ids=["fuente_sin_plazo", "ute_y_baja", "seccion_con_error", "una_fecha_no_iso"],
)
def test_evaluar_dispara(secciones: dict[str, Any], esperadas: list[list[str]]) -> None:
    violaciones = evaluar(_datos(**secciones))
    assert len(violaciones) == len(esperadas)
    for violacion, fragmentos in zip(violaciones, esperadas, strict=True):
        assert [f for f in fragmentos if f not in violacion] == []


def test_evaluar_nombra_las_tres_peores_columnas() -> None:
    no_iso = {
        "licitaciones.fecha_publicacion": 5,
        "licitaciones.fecha_limite": 90,
        "licitaciones.fecha_inicio": 40,
        "adjudicaciones.fecha_adjudicacion": 70,
    }
    [mensaje] = evaluar(_datos(**_fechas(no_iso)))
    assert "205 fechas" in mensaje
    assert (
        "(licitaciones.fecha_limite=90, adjudicaciones.fecha_adjudicacion=70, "
        "licitaciones.fecha_inicio=40)"
    ) in mensaje
    assert "fecha_publicacion" not in mensaje


def test_evaluar_detecta_un_solo_follow_huerfano_con_su_desglose() -> None:
    assert UMBRAL_FOLLOWS_HUERFANOS.limite == 0
    assert evaluar(_datos(**_follows(1))) == [
        "follows: 1 seguimientos apuntan a algo que no existe "
        "(empresa 1 de 5 · cpv sin comprobar (2)); umbral 0. "
        "O un borrado no arrastra sus seguimientos, o se siguió un objetivo "
        f"que nunca existió. {UMBRAL_FOLLOWS_HUERFANOS.consecuencia.frase}"
    ]


def test_json_con_alerta_deja_en_stdout_solo_el_json(monkeypatch, capsys) -> None:
    """El workflow mide una vez: ``--json --check --alert > fichero`` tiene que dar JSON válido.

    La medición real loguea y structlog sin configurar escribe en stdout: el falso
    ``medir_todo`` loguea igual para que el test lo vea.
    """

    def _medir_logueando(_max_zips: int) -> dict[str, Any]:
        structlog.get_logger("test").warning("verdad_dominio_seccion_fallida")
        return _datos()

    # main() configura el logging global: se restaura al salir.
    config_previa = structlog.get_config()
    raiz = logging.getLogger()
    handlers_previos, nivel_previo = raiz.handlers[:], raiz.level
    structlog.reset_defaults()
    monkeypatch.setattr(auditoria, "medir_todo", _medir_logueando)
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(sys, "argv", ["audit_domain_truth.py", "--json", "--check", "--alert"])
    try:
        assert auditoria.main() == 0
    finally:
        structlog.configure(**config_previa)
        raiz.handlers[:] = handlers_previos
        raiz.setLevel(nivel_previo)

    salida = capsys.readouterr()
    assert json.loads(salida.out) == _datos()
    assert "verdad_dominio_seccion_fallida" in salida.err
