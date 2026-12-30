"""La reingesta normal corrige los cuatro defectos que mide el verificador.

Se siembra una fila PLACSP como la dejó el parser antiguo y se reingiere por el camino
de escritura real, el de ``run_connector``, con lo que el parser de hoy produce para el
mismo expediente: ningún COALESCE del upsert deja el valor viejo
(``docs/runbooks/reingesta-unica-placsp.md`` §«Qué pisa una reingesta»).
"""

from __future__ import annotations

from typing import Any

from db.repositories.verificacion_reingesta import (
    ceros_en_hijas,
    licitaciones_placsp,
    solvencia_economica,
)
from db.upsert import (
    Adjudicacion,
    CondicionesCodice,
    GarantiaExigida,
    Licitacion,
    RequisitoSolvencia,
    replace_adjudicaciones_batch,
    upsert_licitaciones_with_history,
)


def _lic(**over: Any) -> Licitacion:
    base: dict[str, Any] = {
        "id_externo": "REING-1",
        "titulo": "Servicio de soporte SAP",
        "organo_contratacion": "Ayuntamiento de Ejemplo",
        "importe": 100000.0,
        "estado": "ADJ",
    }
    return Licitacion(**base | over)


def _ingerir(
    *otras: Licitacion, fuente: str, cero: float | None, umbral: float | None, **campos: Any
) -> None:
    """``cero`` es lo que el parser pone en la adjudicación y la garantía sin importe."""
    condiciones = CondicionesCodice(
        garantias=[GarantiaExigida(orden=1, porcentaje=cero)],
        solvencia=[RequisitoSolvencia(orden=1, clase="economica", umbral_importe=umbral)],
    )
    upsert_licitaciones_with_history(
        [_lic(fuente=fuente, condiciones=condiciones, **campos), *otras], source=fuente
    )
    adjudicacion = Adjudicacion(licitacion_id="REING-1", nombre="Empresa", importe_adjudicado=cero)
    replace_adjudicaciones_batch({"REING-1": [adjudicacion]})


def test_la_reingesta_normal_corrige_los_cuatro(tmp_db):
    _ingerir(
        # Otra fuente: no cuenta en ninguna cifra PLACSP.
        _lic(id_externo="ted:1", fuente="ted", provincia="España"),
        fuente="bulk_202503",
        cero=0.0,
        umbral=None,
        importe_tipo="desconocido",
        provincia="España",
        fecha_publicacion="2025-03-04T10:11:12.155+01:00",
    )

    lic = licitaciones_placsp()
    assert lic["filas"] == 1
    assert lic["importe_tipo_desconocido"] == 1
    assert lic["provincia_espana"] == 1
    assert lic["fecha_publicacion_con_hora"] == 1
    sol = solvencia_economica()
    assert (sol["requisitos"], sol["con_umbral"]) == (1, 0)
    (feed,) = ceros_en_hijas()
    assert feed["grupo"] == "placsp"
    assert (feed["adjudicaciones_con_cero"], feed["garantias_con_cero"]) == (1, 1)
    # `desde` separa lo que la reingesta no tocó.
    assert licitaciones_placsp(desde="2999-01-01")["filas"] == 0
    assert licitaciones_placsp(desde="2000-01-01")["filas"] == 1
    assert ceros_en_hijas(desde="2999-01-01") == []

    _ingerir(
        fuente="bulk_202504",
        cero=None,
        umbral=150000.0,
        importe_tipo="sin_iva",
        importe_base_sin_iva=100000.0,
        importe_con_iva=121000.0,
        provincia=None,
        fecha_publicacion="2025-04-01",
    )

    lic = licitaciones_placsp()
    assert lic["importe_tipo_desconocido"] == 0
    assert lic["importe_sin_iva"] == 1
    assert lic["con_base_sin_iva"] == 1
    assert lic["provincia_espana"] == 0
    assert lic["fecha_publicacion_con_hora"] == 0
    sol = solvencia_economica()
    assert (sol["con_umbral"], sol["licitaciones_con_umbral"]) == (1, 1)
    (feed,) = ceros_en_hijas()
    assert (feed["adjudicaciones_con_cero"], feed["garantias_con_cero"]) == (0, 0)
