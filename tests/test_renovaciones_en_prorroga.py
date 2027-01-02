"""Renovaciones enseña los contratos en prórroga y cuándo se espera su concurso siguiente."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from dateutil.relativedelta import relativedelta

from db.database import connect, connect_read
from db.repositories.adjudicaciones import AdjudicacionRepository
from db.repositories.relicitacion import DatosProrroga
from db.sql_fragments import DATOS_PRORROGA_SQL, en_prorroga_sql
from services.competitive import renovaciones
from services.competitive.renovaciones import (
    FiltrosRenovaciones,
    Orden,
    Renovacion,
    listado_renovaciones,
    proximas_renovaciones,
    totales_renovaciones,
)
from services.relicitacion import ConcursoPublicado, grupo_de
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_ficha
from tests.relicitacion_comun import UNA_PRORROGA, tabla_de_ejemplo

HOY = date.today()


def _contrato(id_externo: str, *, acabo_hace: int, **campos: Any) -> None:
    """Un contrato de dos años al que le cabe una prórroga igual, adjudicado."""
    fin = HOY - timedelta(days=acabo_hace)
    fila = {
        **UNA_PRORROGA,
        "estado": "ADJ",
        "fecha_inicio": (fin - timedelta(days=730)).isoformat(),
        "fecha_fin": fin.isoformat(),
        "titulo": "Soporte de la sede electrónica",
        **campos,
    }
    sembrar_licitacion(id_externo, **fila)
    insertar(
        "adjudicaciones",
        licitacion_id=id_externo,
        nombre="Incumbente SA",
        importe_adjudicado=100_000,
        fecha_adjudicacion=(fin - timedelta(days=760)).isoformat(),
        fecha_extraccion="2026-09-01",
    )


def _en_prorroga() -> dict[str, bool]:
    with connect_read() as c:
        filas = c.execute(
            f"SELECT l.id_externo, {en_prorroga_sql()} FROM licitaciones l "  # noqa: S608 -- fragmento fijo de db/
            "JOIN adjudicaciones a ON a.licitacion_id = l.id_externo"
        ).fetchall()
    return {str(id_): bool(valor) for id_, valor in filas}


def test_la_prorroga_dura_lo_que_dice_el_valor_estimado(tmp_db) -> None:
    for dias in (-1, 0, 1, 700, 760):
        _contrato(f"D{dias}", acabo_hace=dias)
    assert _en_prorroga() == {"D-1": False, "D0": False, "D1": True, "D700": True, "D760": False}


#: Lo que se publica de un contrato que acabó hace diez días.
_PUBLICADO: dict[str, dict[str, Any]] = {
    "una": {},
    "varias": {"valor_estimado": 300_000.0},
    "parcial": {"valor_estimado": 120_000.0},
    "nada-que-contar": {"valor_estimado": 114_000.0},
    "igual-a-la-base": {"valor_estimado": 100_000.0},
    "sin-valor": {"valor_estimado": None},
    "base-cero": {"importe_base_sin_iva": 0.0},
    "mal-puesto": {"valor_estimado": 700_000.0},
    "corto": {"duracion_valor": 3, "duracion_unidad": "MON"},
    "largo": {"duracion_valor": 8},
    # Se alargó dos años sobre lo que dura: su única prórroga ya está gastada.
    "ya-prorrogado": {"fecha_inicio": (HOY - timedelta(days=10 + 4 * 365)).isoformat()},
    "sin-inicio": {"fecha_inicio": None},
    "sin-duracion": {"duracion_valor": None, "duracion_unidad": None},
    "marco": {"sistema_contratacion": "marco"},
    "basado": {"sistema_contratacion": "basado_sda"},
    "sin-sistema": {"sistema_contratacion": "ninguno"},
    "titulo-marco": {"titulo": "ACUERDO MARCO de soporte"},
    "titulo-sda": {"titulo": "Soporte en el SISTEMA DINÁMICO de adquisición"},
    "titulo-sda-catalan": {"titulo": "Suport del SISTEMA DINÀMICO de adquisición"},
    # Empezó un año más tarde de lo que dice su duración, y el importe no cuenta prórroga.
    "acaba-antes": {
        "valor_estimado": 100_000.0,
        "fecha_inicio": (HOY - timedelta(days=10 + 365)).isoformat(),
    },
    "titulo-basado": {"titulo": "Contrato basado en el lote 2"},
}


def test_el_sql_y_la_estimacion_entienden_lo_mismo_por_prorroga(tmp_db) -> None:
    """``en_prorroga_sql`` y ``grupo_de`` llevan los mismos topes escritos dos veces."""
    for id_externo, campos in _PUBLICADO.items():
        _contrato(id_externo, acabo_hace=10, **campos)
    with connect_read() as c:
        cursor = c.execute(
            "SELECT l.id_externo AS licitacion_id, l.titulo, l.cpv, l.fecha_inicio, "  # noqa: S608 -- ídem
            f"{DATOS_PRORROGA_SQL} FROM licitaciones l"
        )
        columnas = [d[0] for d in cursor.description]
        filas = [dict(zip(columnas, fila, strict=True)) for fila in cursor.fetchall()]
    grupos = {
        f["licitacion_id"]: grupo_de(DatosProrroga(**f), HOY - timedelta(days=10)) for f in filas
    }
    assert _en_prorroga() == {
        id_: grupo in ("parcial", "una", "varias") for id_, grupo in grupos.items()
    }
    assert {id_ for id_, vale in _en_prorroga().items() if vale} == {
        "una",
        "varias",
        "parcial",
        "sin-inicio",
        "sin-duracion",
        "sin-sistema",
    }


def _listar(**filtros: Any) -> list[Renovacion]:
    return listado_renovaciones(FiltrosRenovaciones(**filtros)).items


def test_los_que_estan_en_prorroga_se_piden_y_no_cambian_las_cifras(tmp_db) -> None:
    _contrato("VENCE", acabo_hace=-30)
    _contrato("EN-PRORROGA", acabo_hace=90)
    _contrato("ACABADO", acabo_hace=90, valor_estimado=None)

    assert [f["licitacion_id"] for f in proximas_renovaciones()] == ["VENCE"]
    assert [(f.licitacion_id, f.dias_restantes) for f in _listar(order_by="fecha")] == [
        ("EN-PRORROGA", -90),
        ("VENCE", 30),
    ]
    assert [f.licitacion_id for f in _listar(en_prorroga=False)] == ["VENCE"]
    assert totales_renovaciones()["contratos_venciendo"] == 1


def test_por_concurso_manda_la_fecha_esperada_sobre_toda_la_ventana(tmp_db, monkeypatch) -> None:
    """Cortar antes de ordenar dejaría fuera lo que sale antes y acaba después."""
    _contrato("ACABA-ANTES", acabo_hace=-10)  # una prórroga por delante: sale tras el fin
    _contrato("SIN-PRORROGA", acabo_hace=-60, cpv="48000000", valor_estimado=100_000.0)
    _contrato("SIN-FECHA", acabo_hace=-5, valor_estimado=None)
    _contrato("YA-TOCA", acabo_hace=330)
    _contrato("PUBLICADO", acabo_hace=-100)
    _contrato("CERRADO", acabo_hace=-1)
    en_plazo, cerrado = HOY + timedelta(days=12), HOY - timedelta(days=1)
    tabla = tabla_de_ejemplo(
        publicados={
            "PUBLICADO": ConcursoPublicado(licitacion_id="NUEVO", limite=en_plazo),
            "CERRADO": ConcursoPublicado(licitacion_id="OTRO", limite=cerrado),
        }
    )
    tabla.margenes["48"]["ninguna"] = tabla.margenes[""]["sin_dato"]
    tabla.margenes[""]["sin_dato"] = None
    monkeypatch.setattr(renovaciones, "tabla_vigente", lambda: tabla)

    def ids(**pagina: int) -> list[str]:
        return [f.licitacion_id for f in _listar(order_by="concurso", **pagina)]

    # Los que no dan fecha quedan detrás, por cuándo acaban.
    orden = ["PUBLICADO", "YA-TOCA", "SIN-PRORROGA", "ACABA-ANTES", "CERRADO", "SIN-FECHA"]
    assert ids() == orden
    assert ids(limit=2) == orden[:2]
    assert ids(limit=2, offset=2) == orden[2:4]


def test_cada_fila_lleva_su_estimacion_aunque_la_lista_este_guardada(tmp_db, monkeypatch) -> None:
    """Se estima al servir: la pasada que guarda la lista aún no ha guardado la tabla."""
    from db.kpi_precompute import compute_and_persist_snapshots
    from services.precalculo import filas_precalculadas

    _contrato("VENCE", acabo_hace=-30)
    _contrato("SIN-PLIEGO", acabo_hace=-60)
    sembrar_ficha(
        "VENCE", extensions=[{"description": "Prórroga de 12 meses adicionales", "evidence": []}]
    )
    compute_and_persist_snapshots(filas_precalculadas([renovaciones.RENOVACIONES]))
    with connect() as c:
        c.execute("DELETE FROM adjudicaciones")
    monkeypatch.setattr(renovaciones, "tabla_vigente", tabla_de_ejemplo)

    filas = {f.licitacion_id: f for f in _listar()}

    fila = filas["VENCE"]
    assert (fila.relicitacion_grupo, fila.relicitacion_n) == ("una", 91)
    assert fila.relicitacion_desde is not None
    assert fila.relicitacion_desde > HOY + timedelta(days=30)
    fin = HOY + timedelta(days=30)
    assert (fila.prorroga_meses, fila.fecha_fin_con_prorroga) == (
        12,
        (fin + relativedelta(years=1)).isoformat(),
    )
    # Sin la cláusula leída no se inventan meses, aunque el valor estimado los cuente.
    sin_pliego = filas["SIN-PLIEGO"]
    assert (sin_pliego.prorroga_meses, sin_pliego.fecha_fin_con_prorroga) == (None, None)


@pytest.mark.parametrize("orden", ["score", "concurso"])
def test_sin_tabla_la_lista_sale_sin_estimar(tmp_db, orden: Orden) -> None:
    _contrato("VENCE", acabo_hace=-30)
    (fila,) = _listar(order_by=orden)
    assert (fila.relicitacion_desde, fila.relicitacion_licitacion_id) == (None, None)


def test_el_historico_del_riesgo_sabe_cuales_estan_en_prorroga(tmp_db) -> None:
    """Sin riesgo valen cero en el orden por oportunidad y no saldrían en la lista."""
    _contrato("VENCE", acabo_hace=-30)
    _contrato("EN-PRORROGA", acabo_hace=90)
    _contrato("SIN-VALOR", acabo_hace=90, valor_estimado=None)

    filas = AdjudicacionRepository().load_para_retencion()

    assert {f["licitacion_id"]: f["en_prorroga"] for f in filas} == {
        "VENCE": False,
        "EN-PRORROGA": True,
        "SIN-VALOR": False,
    }
