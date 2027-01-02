"""La tabla de relicitación que comparten los tests de Cartera, Agenda y Renovaciones."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from db.database import connect
from services.relicitacion import Margen, TablaRelicitacion
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

#: Cuántos contratos siembra :func:`sembrar_contratos_que_volvieron_a_salir`.
CASOS = 40

#: Lo que publica un contrato de dos años al que le cabe una prórroga.
UNA_PRORROGA: dict[str, Any] = {
    "duracion_valor": 2,
    "duracion_unidad": "ANN",
    "importe_base_sin_iva": 100_000.0,
    "valor_estimado": 200_000.0,
}


def tabla_de_ejemplo(**campos: Any) -> TablaRelicitacion:
    """Los márgenes medidos en servicios informáticos, y una familia (48) que va por libre."""
    return TablaRelicitacion(
        **{
            "margenes": {
                "": {
                    "una": Margen(n=91, p25=5.0, p50=10.6, p75=14.1),
                    "varias": Margen(n=63, p25=0.0, p50=13.5, p75=24.8),
                    "sin_dato": Margen(n=120, p25=-3.0, p50=1.0, p75=6.0),
                },
                "48": {"una": Margen(n=40, p25=1.0, p50=2.0, p75=3.0), "varias": None},
            },
            "publicados": {},
            "casos": 274,
            "error_tabla_meses": 7.7,
            "error_regla_meses": 12.2,
            **campos,
        }
    )


def sembrar_organos(*ids: int) -> None:
    with connect() as conn:
        conn.executemany(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (%s, %s, %s, '2026-01-01', '2026-01-01')",
            [(i, f"Órgano {i}", f"organo {i}") for i in ids],
        )


def sembrar_expediente(id_externo: str, organo_id: int, publicacion: date, **campos: Any) -> None:
    """Un expediente ya cerrado del mismo objeto, para que no asome en el Radar."""
    sembrar_licitacion(
        id_externo,
        "Soporte de la sede electrónica",
        **{
            "organo_id": organo_id,
            "estado": "RES",
            "fecha_publicacion": publicacion.isoformat(),
            **UNA_PRORROGA,
            **campos,
        },
    )


def sembrar_contratos_que_volvieron_a_salir() -> date:
    """Contratos ``A-i`` con una prórroga prevista y su concurso siguiente, ``B-i``.

    Acabaron el día que se devuelve y volvieron a salir entre 10 y 12,5 meses después,
    hace pocas semanas.
    """
    sembrar_organos(*range(1, CASOS + 1))
    fin = (date.today() - timedelta(days=420)).replace(day=1)
    inicio = fin.replace(year=fin.year - 2)
    for i in range(CASOS):
        sembrar_expediente(
            f"A-{i}", i + 1, inicio - timedelta(days=120), fecha_inicio=inicio.isoformat()
        )
        insertar(
            "adjudicaciones",
            licitacion_id=f"A-{i}",
            nombre="Empresa",
            fecha_adjudicacion=(inicio - timedelta(days=30)).isoformat(),
            fecha_extraccion=f"{inicio.isoformat()}T08:00:00+00:00",
        )
        sembrar_expediente(f"B-{i}", i + 1, fin + timedelta(days=304 + 2 * i), estado="EV")
    return fin
