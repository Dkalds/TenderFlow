"""Retención: censura de ventanas abiertas y una predicción por empresa.

Con la ventana de sucesión ``[fin - 6, fin + 18]`` meses abierta en el último dato
cargado, la sucesora elegida es la más cercana *de las que ya existen* y la etiqueta
es provisional: esos pares no entrenan ni cuentan en las tasas del baseline, pero sí
dan un vencimiento por resuelto.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

import services.ml.retencion_labels as rl
from tests.retencion_comun import adjudicacion, construir, por_fecha


def _adj(lic_id: str, empresa_id: int, fecha: str, fin: str | None = None, **campos: Any) -> Any:
    """La sucesora repite el título de su contrato y de ningún otro."""
    titulo = f"Servicio {lic_id.removesuffix('-SIG')}"
    return adjudicacion(lic_id, empresa_id, fecha, fin, titulo=titulo, **campos)


def _historico() -> list[dict[str, Any]]:
    """Dos vencimientos con sucesora; el último dato es de 2025-06-01.

    - ``VIEJO`` vence el 2023-01-01: su ventana acabó en 2024-06, cerrada.
    - ``RECIENTE`` vence el 2025-03-01: su ventana llega a 2026-08, abierta.
    """
    return [
        _adj("VIEJO", 1, "2021-01-01", "2023-01-01"),
        _adj("VIEJO-SIG", 1, "2023-02-01"),
        _adj("RECIENTE", 2, "2023-03-01", "2025-03-01"),
        _adj("RECIENTE-SIG", 3, "2025-06-01"),
    ]


def test_una_fecha_futura_no_cierra_las_ventanas():
    """En producción había 6 filas de la PSCP con fecha futura, hasta 2033."""
    historico = [*_historico(), _adj("ERRATA", 9, "2099-03-21")]
    assert rl._corte_de_datos(historico).strftime("%Y-%m-%d") == "2025-06-01"


def test_un_desenlace_se_decide_cuando_ninguna_sucesora_puede_quedar_mas_cerca():
    """RECIENTE venció el 2025-03-01 y su sucesora llegó 92 días después.

    El mismo 2025-06-01 ya es definitiva, con la ventana abierta hasta 2026.
    ADELANTADA se adjudicó 60 días **antes** de su fin: hasta 60 días después
    puede aparecer una más cercana.
    """
    historico = por_fecha(
        [
            *_historico(),
            _adj("ADELANTADA", 4, "2023-04-01", "2025-05-15", cpv="48000000"),
            _adj("ADELANTADA-SIG", 4, "2025-03-16", cpv="48000000"),
        ]
    )

    def decididos(filas: list[dict[str, Any]]) -> dict[str, int]:
        return {d.licitacion_id: d.label for d in rl.etiquetas_por_segmento(filas).desenlaces}

    assert decididos(historico) == {"VIEJO": 1, "RECIENTE": 0}
    con_mas_datos = [*historico, _adj("OTRO", 9, "2025-07-14")]
    assert decididos(con_mas_datos) == {"VIEJO": 1, "RECIENTE": 0, "ADELANTADA": 1}


def test_los_pares_van_por_vencimiento_y_no_por_sucesora():
    historico = [
        _adj("TARDIA", 1, "2020-01-01", "2022-01-01"),
        _adj("RAPIDA", 1, "2020-01-01", "2022-02-01", cpv="48000000"),
        _adj("RAPIDA-SIG", 1, "2022-02-10", cpv="48000000"),
        _adj("TARDIA-SIG", 1, "2023-05-01"),
        _adj("OTRO", 9, "2025-06-01"),
    ]
    assert [p.licitacion_id for p in construir(historico)] == ["TARDIA", "RAPIDA"]


@pytest.mark.parametrize(
    ("ultimo_dato", "entrenan"),
    [
        ([], ["VIEJO"]),
        ([_adj("ERRATA", 9, "2099-03-21")], ["VIEJO"]),
        ([_adj("OTRO", 9, "2026-09-01")], ["RECIENTE", "VIEJO"]),
    ],
    ids=["ventana abierta", "fecha futura", "los datos cubren la ventana"],
)
def test_un_par_entrena_cuando_se_cierra_su_ventana(ultimo_dato, entrenan):
    pares = construir([*_historico(), *ultimo_dato])
    assert sorted(p.licitacion_id for p in pares) == entrenan


def test_las_tasas_solo_cuentan_pares_cerrados_pero_los_resueltos_si_ven_los_abiertos():
    etiquetas = rl.etiquetas_por_segmento(_historico())
    assert sum(n for _, n in etiquetas.conteos.values()) == 1
    assert etiquetas.con_sucesora == frozenset({"VIEJO", "RECIENTE"})


def test_la_poblacion_de_scoring_tiene_una_fila_por_empresa():
    historico = [
        _adj("MULTI", 1, "2024-01-01", "2026-12-01"),
        _adj("MULTI", 2, "2024-01-01", "2026-12-01"),
        # Mismo expediente y empresa en otro lote: no duplica.
        _adj("MULTI", 1, "2024-01-01", "2026-12-01"),
    ]
    filas = rl.vencimientos_proximos(historico, months_ahead=12, hoy="2026-06-01")
    assert sorted((f.licitacion_id, f.empresa_id) for f in filas) == [("MULTI", 1), ("MULTI", 2)]


def test_cada_adjudicatario_ve_su_propio_riesgo(db):
    """Contra Postgres: la clave de v175 y la lectura de Renovaciones."""
    from db.repositories.predicciones import PrediccionesRepository
    from services.competitive.renovaciones import proximas_renovaciones

    fin = (date.today() + timedelta(days=60)).isoformat()
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, cpv, ccaa, "
            " importe, fecha_fin, fuente, fecha_publicacion, fecha_extraccion) "
            "VALUES ('MULTI', 'Servicio', 'Organo', '72000000', 'Madrid', 100000, %s, "
            " 'placsp', '2024-01-01', CURRENT_TIMESTAMP)",
            (fin,),
        )
        alfa, beta = (
            c.execute(
                "WITH e AS (INSERT INTO empresas (nombre_canonico) VALUES (%s) "
                " RETURNING empresa_id) "
                "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
                " fecha_adjudicacion, empresa_id, fecha_extraccion) "
                "SELECT 'MULTI', 'x', 50000, '2024-01-01', empresa_id, CURRENT_TIMESTAMP FROM e "
                "RETURNING empresa_id",
                (nombre,),
            ).fetchone()[0]
            for nombre in ("Alfa SL", "Beta SA")
        )

    repo = PrediccionesRepository()
    filas = [("MULTI", alfa, 0.8, 0.2, None, "t1"), ("MULTI", beta, 0.3, 0.7, None, "t1")]
    repo.guardar_retencion(filas, computed_at="t1")
    repo.guardar_retencion(filas, computed_at="t1")  # idempotente con la clave nueva

    riesgos = {
        r["empresa_id"]: r["riesgo_cambio"]
        for r in proximas_renovaciones(months_ahead=6)
        if r["licitacion_id"] == "MULTI"
    }
    assert riesgos == {alfa: pytest.approx(0.2), beta: pytest.approx(0.7)}
