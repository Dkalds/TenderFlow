"""El score de oportunidad ordena en el servidor y coincide con el del cliente.

La fórmula vive dos veces: el SQL ordena con ella (``order_by="score"``) y
``web/src/lib/opportunity-score.ts`` pinta la columna «Oportunidad». Aquí se fija
que el port Python da lo mismo que el TS, que el TS no ha cambiado, que Postgres
ordena de verdad por score y la forma de la sentencia.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.marcos import expediente
from db.repositories.renovaciones import (
    DIAS_POR_MES,
    proximas_renovaciones,
    score_oportunidad,
    urgencia_oportunidad,
)
from tests.test_competitive import _date, insert_contract, resolve

_TS_MODULE = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "opportunity-score.ts"

HORIZONTE = 6 * DIAS_POR_MES  # 180 días, el horizonte por defecto de la vista


@pytest.mark.parametrize(
    ("riesgo", "importe", "dias", "esperado"),
    [
        # Sin riesgo, importe o días no se prioriza: 0, por grande que sea el contrato.
        pytest.param(None, 1_000_000.0, 10, 0.0, id="sin_riesgo"),
        pytest.param(0.9, None, 10, 0.0, id="sin_importe"),
        pytest.param(0.9, 0.0, 10, 0.0, id="importe_cero"),
        pytest.param(0.9, -5.0, 10, 0.0, id="importe_negativo"),
        pytest.param(0.9, 1_000_000.0, None, 0.0, id="sin_dias"),
        pytest.param(0.5, 200_000.0, 0, 100_000.0, id="vence_hoy"),
        pytest.param(0.5, 200_000.0, 90, 50_000.0, id="mitad"),
        pytest.param(0.5, 200_000.0, 180, 0.0, id="fin_horizonte"),
        # La urgencia satura en [0, 1]: negativa pondría los lejanos por delante.
        pytest.param(0.5, 200_000.0, -10, 100_000.0, id="ya_vencido"),
        pytest.param(0.5, 200_000.0, 400, 0.0, id="mas_alla"),
        pytest.param(0.9, 100_000.0, 5, 87_500.0, id="caliente_pequeno"),
        # Gana al anterior aunque venza el último: truncar por fecha lo dejaba fuera.
        pytest.param(0.8, 4_000_000.0, 150, 533_333.33, id="grande_arriesgado"),
    ],
)
def test_score_python_coincide_con_el_de_typescript(
    riesgo: float | None, importe: float | None, dias: int | None, esperado: float
) -> None:
    score = score_oportunidad(
        riesgo_cambio=riesgo, importe=importe, dias_restantes=dias, horizonte_dias=HORIZONTE
    )
    assert score == pytest.approx(esperado)


def test_urgencia_con_horizonte_no_positivo() -> None:
    """Rama degenerada del TS; el SQL no la traduce porque ``months_ahead`` es >= 1."""
    assert urgencia_oportunidad(0, 0) == 1.0
    assert urgencia_oportunidad(-3, 0) == 1.0
    assert urgencia_oportunidad(5, 0) == 0.0


def test_el_modulo_typescript_sigue_diciendo_lo_mismo() -> None:
    """Los casos de arriba son un espejo a mano de ese fichero: si cambia, esto lo para."""
    fuente = _TS_MODULE.read_text(encoding="utf-8")
    assert "const u = 1 - diasRestantes / horizonteDias;" in fuente
    assert "return Math.min(1, Math.max(0, u));" in fuente
    assert "if (riesgoCambio == null || importe == null || importe <= 0) return 0;" in fuente
    assert (
        "return riesgoCambio * importe * urgency(input.diasRestantes, input.horizonteDias);"
        in fuente
    )


# (id, días, importe, riesgo), por fecha de fin. Del primero no hay predicción: sin riesgo
# no se prioriza, aunque valga mucho y venza ya.
_CONTRATOS = [
    ("SIN-RIESGO", 2, 5_000_000.0, None),
    ("PEQUENO-YA", 5, 50_000.0, 0.9),
    ("SEGURO-PRONTO", 20, 900_000.0, 0.05),
    ("MEDIO", 100, 300_000.0, 0.5),
    ("GRANDE-ARRIESGADO", 150, 4_000_000.0, 0.8),
]


def test_top_por_score_no_es_el_top_por_fecha(db) -> None:
    for lic_id, dias, importe, _ in _CONTRATOS:
        insert_contract(
            db, lic_id, f"Empresa {lic_id} SL", fecha_fin=_date(dias), adjudicado=importe
        )
    resolve(db)
    with db.connect() as c:
        for lic_id, _, _, riesgo in _CONTRATOS:
            if riesgo is not None:
                c.execute(
                    "INSERT INTO predicciones_retencion "
                    "(licitacion_id, empresa_id, prob_retencion, riesgo_cambio) "
                    "SELECT a.licitacion_id, a.empresa_id, %s, %s FROM adjudicaciones a "
                    "WHERE a.licitacion_id = %s",
                    (1.0 - riesgo, riesgo, lic_id),
                )

    def ids(**filtros: Any) -> list[str]:
        return [f["licitacion_id"] for f in proximas_renovaciones(months_ahead=6, **filtros)]

    assert ids() == [lic_id for lic_id, *_ in _CONTRATOS]
    # 4M x 0,8 x urgencia(150/180) domina aunque venza el último.
    assert ids(order_by="score") == [
        "GRANDE-ARRIESGADO",
        "MEDIO",
        "PEQUENO-YA",
        "SEGURO-PRONTO",
        "SIN-RIESGO",
    ]
    assert ids(order_by="score", limit=1) == ["GRANDE-ARRIESGADO"]
    # Los más grandes, venzan cuando venzan y se sepa o no su riesgo.
    assert ids(order_by="importe", limit=2) == ["SIN-RIESGO", "GRANDE-ARRIESGADO"]


@pytest.mark.parametrize(
    "ilegible",
    [
        pytest.param({"fecha_fin": "2027-02-31"}, id="fin"),
        pytest.param({"fecha_inicio": "2026-02-31", "fecha_adjudicacion": None}, id="inicio"),
        pytest.param({"fecha_adjudicacion": "2026-02-31"}, id="adjudicacion"),
        pytest.param({"duracion_valor": 99_999_999_999.0}, id="duracion-fuera-de-entero"),
        pytest.param({"duracion_valor": 400_000.0}, id="duracion-fuera-de-calendario"),
        pytest.param({"duracion_valor": float("nan")}, id="duracion-sin-numero"),
    ],
)
def test_un_contrato_con_la_vigencia_ilegible_se_queda_sin_fecha_y_los_demas_salen(
    db, ilegible: dict[str, Any]
) -> None:
    if "fecha_fin" not in ilegible:
        ilegible = {"duracion_valor": 1.0, "duracion_unidad": "ANN", **ilegible}
    insert_contract(db, "ILEGIBLE", "Empresa A SL", **ilegible)
    insert_contract(db, "SANO", "Empresa B SL", fecha_fin=_date(30))
    resolve(db)

    for orden in ("fecha", "score"):
        (fila,) = proximas_renovaciones(months_ahead=6, order_by=orden)
        assert (fila["licitacion_id"], fila["dias_restantes"]) == ("SANO", 30)
    (organo,) = AggregateRepository().organos_lista(LicitacionesFilters(), meses_vencimiento=6)
    assert (organo["licitaciones"], organo["vencen"]) == (2, 1)
    ficha = expediente("ILEGIBLE")
    assert ficha is not None
    assert (ficha["fecha_fin"], ficha["fecha_fin_origen"]) == (None, "desconocida")


def test_una_fecha_ilegible_deja_paso_a_la_siguiente_y_el_origen_lo_dice(db) -> None:
    un_mes = {"duracion_valor": 1.0, "duracion_unidad": "MON"}
    insert_contract(
        db, "SIN-FIN", "A SL", fecha_fin="2027-02-31", fecha_inicio="2026-01-15", **un_mes
    )
    insert_contract(
        db,
        "SIN-INICIO",
        "B SL",
        fecha_inicio="2026-02-31",
        fecha_adjudicacion="2026-03-15",
        **un_mes,
    )

    fichas = [expediente("SIN-FIN"), expediente("SIN-INICIO")]

    assert [(f["fecha_fin"], f["fecha_fin_origen"]) for f in fichas if f] == [
        ("2026-02-15", "estimada_inicio"),
        ("2026-04-15", "estimada_adjudicacion"),
    ]


def _sentencia(monkeypatch: pytest.MonkeyPatch, **filtros: Any) -> tuple[str, list[Any]]:
    """``(sql, params)`` de ``proximas_renovaciones``, sin tocar Postgres."""
    conn = MagicMock()
    conn.execute.return_value.description = (("licitacion_id",),)
    conn.execute.return_value.fetchall.return_value = []

    @contextmanager
    def _connect_read():
        yield conn

    monkeypatch.setattr("db.repositories.renovaciones.connect_read", _connect_read)
    proximas_renovaciones(**filtros)
    sql, params = conn.execute.call_args_list[0].args
    # Un `%s` de más o de menos es un error de bind que solo saldría en producción.
    assert sql.count("%s") == len(params)
    return sql, list(params)


def test_order_by_score_ordena_descendente_en_sql(monkeypatch) -> None:
    sql, params = _sentencia(monkeypatch, months_ahead=6, order_by="score", limit=200)

    orden = sql[sql.index("ORDER BY") :]
    assert "pr.riesgo_cambio * a.importe_adjudicado" in orden
    assert ") DESC," in orden
    assert "fecha_fin_efectiva ASC" in orden
    # El horizonte va como parámetro entre los filtros y el LIMIT/OFFSET.
    assert params[-3:] == [6 * DIAS_POR_MES, 200, 0]


def test_order_by_fecha_es_el_orden_por_defecto(monkeypatch) -> None:
    sql, params = _sentencia(monkeypatch, months_ahead=6)

    # Con desempate: sin él, una fila podía salir en dos páginas o en ninguna.
    assert sql.rstrip().endswith("ORDER BY fecha_fin_efectiva ASC, a.id ASC LIMIT %s OFFSET %s")
    assert "riesgo_cambio * a.importe_adjudicado" not in sql
    assert params == [6, 200, 0]


def test_los_filtros_no_desalinean_el_parametro_del_horizonte(monkeypatch) -> None:
    _, params = _sentencia(
        monkeypatch,
        months_ahead=12,
        empresa_id=7,
        ccaa="Madrid",
        tecnologias=["SAP", "Cloud"],
        min_importe=1000.0,
        order_by="score",
        limit=50,
        offset=100,
    )

    assert params == [12, 7, "Madrid", "SAP", "Cloud", 1000.0, 12 * DIAS_POR_MES, 50, 100]


def test_el_horizonte_del_score_usa_los_meses_ya_acotados(monkeypatch) -> None:
    """Acotar a 60 después de derivar el horizonte daría urgencia ~1 a todo el mundo."""
    _, params = _sentencia(monkeypatch, months_ahead=999, order_by="score")

    assert params[0] == 60
    assert params[-3] == 60 * DIAS_POR_MES
