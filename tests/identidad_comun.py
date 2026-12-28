"""Una licitación de PLACSP re-keyada: la fila vigente y el alias de su id anterior."""

from __future__ import annotations

from db.database import connect
from shared.identidad_placsp import clave_placsp
from tests.escenarios import sembrar_licitacion

ORGANO = "31055010149261"
VIEJO = "2026/LIC/0049"
NUEVO = clave_placsp("placsp", ORGANO, VIEJO)


def sembrar_con_alias() -> None:
    sembrar_licitacion(
        NUEVO,
        "Servicio de mantenimiento de sistemas",
        estado="PUB",
        ccaa="Comunidad de Madrid",
        url="https://contrataciondelestado.es/x",
        organo_ref_fuente=ORGANO,
    )
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_id_anterior (id_anterior, id_externo, motivo, creado_en) "
            "VALUES (%s, %s, 'rekey_placsp_organo', '2026-10-26T00:00:00+00:00')",
            (VIEJO, NUEVO),
        )
