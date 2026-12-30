"""SQL de predecesor y similares (``db/repositories/similares.py``) contra Postgres.

``services/similares.py`` ordena y decide, y sus tests doblan este módulo; aquí,
qué candidatos llegan.
"""

from __future__ import annotations

from typing import Any

from db.database import connect
from db.repositories.similares import candidatos_a_predecesor, candidatos_a_similar, objetivo
from db.sql_fragments import cpv4_rango_sql
from tests.dedupe_comun import marcar
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion


def _licitacion(id_externo: str, publicada: str | None = "2025-01-10", **campos: Any) -> None:
    base = {"organo_contratacion": "Ayuntamiento de Ávila", "cpv": "72260000"}
    sembrar_licitacion(id_externo, "Soporte SAP", fecha_publicacion=publicada, **{**base, **campos})


def _predecesores(**cambios: Any) -> list[Any]:
    args: dict[str, Any] = {
        "id_externo": "OBJ",
        "organo_id": None,
        "organo_contratacion": "Ayuntamiento de Ávila",
        "cpv4": "7226",
        "antes_de": "2026-01-01",
    }
    return candidatos_a_predecesor(**{**args, **cambios})


def _ids(filas: list[Any]) -> list[str]:
    return [f["id_externo"] for f in filas]


def test_objetivo_devuelve_el_expediente_con_su_descripcion(db) -> None:
    _licitacion("OBJ", descripcion="Mantenimiento")

    fila = objetivo("OBJ")

    assert fila is not None
    assert (fila["id_externo"], fila["descripcion"]) == ("OBJ", "Mantenimiento")
    assert objetivo("NO-EXISTE") is None


def test_sin_cpv4_u_organo_no_hay_candidatos() -> None:
    assert _predecesores(cpv4=None) == []
    assert _predecesores(organo_contratacion="  ") == []
    assert candidatos_a_similar(id_externo="OBJ", cpv4=None) == []


def test_el_predecesor_es_adjudicado_anterior_y_del_mismo_organo_y_cpv4(db) -> None:
    _licitacion("OBJ", "2026-02-01")
    _licitacion("PREVIO", organo_contratacion="AYUNTAMIENTO DE AVILA")
    _licitacion("SIN-ADJUDICAR")
    _licitacion("OTRO-ORGANO", organo_contratacion="Diputación de Soria")
    _licitacion("OTRO-CPV", cpv="48000000")
    _licitacion("POSTERIOR", "2026-03-01")
    for lic in ("OBJ", "PREVIO", "OTRO-ORGANO", "OTRO-CPV", "POSTERIOR"):
        sembrar_adjudicacion(lic, "ALFA SA", nif="b-12.345.678", importe_adjudicado=80.0)

    (fila,) = _predecesores()

    nif = "B12345678"  # pragma: allowlist secret
    assert (fila["id_externo"], fila["adjudicatario"], fila["adjudicatario_clave"]) == (
        "PREVIO",
        "ALFA SA",
        nif,
    )
    # El órgano se compara plegado.
    assert _ids(_predecesores(organo_contratacion="ayuntamiento de ávila ")) == ["PREVIO"]
    assert set(_ids(_predecesores(antes_de=None))) == {"PREVIO", "POSTERIOR"}


def test_con_organo_id_manda_el_maestro_y_no_el_nombre(db) -> None:
    """Dos compradores que publican con el mismo nombre no comparten predecesor."""
    ahora = "2026-10-01T00:00:00+00:00"
    for organo_id, lic in ((71, "DEL-PEDIDO"), (72, "DEL-HOMONIMO")):
        with connect() as c:
            c.execute(
                "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
                "created_at, updated_at) VALUES (%s, 'Ayuntamiento de Ávila', %s, %s, %s)",
                (organo_id, f"ayuntamiento de avila {organo_id}", ahora, ahora),
            )
        _licitacion(lic, organo_id=organo_id)
        sembrar_adjudicacion(lic, "ALFA SA", importe_adjudicado=80.0)

    assert _ids(_predecesores(organo_id=71)) == ["DEL-PEDIDO"]


def test_los_similares_son_de_cualquier_organo_mas_recientes_primero(db) -> None:
    _licitacion("OBJ")
    _licitacion("VIEJO", "2024-05-01", organo_contratacion="Diputación de Soria")
    _licitacion("ANTES", "2026-09-01")
    _licitacion("SIN-FECHA", None, fecha_extraccion="2026-10-01T00:00:00+00:00")
    _licitacion("DESPUES", "2026-11-01")
    _licitacion("OTRO-CPV", cpv="48000000")
    _licitacion("REPUBLICADA", "2026-12-01")
    marcar("REPUBLICADA", "DESPUES", "pending")

    # Sin publicación ordena por la extracción, y el corte es del conjunto, no de cada rama.
    esperados = ["DESPUES", "SIN-FECHA", "ANTES", "VIEJO"]
    assert _ids(candidatos_a_similar(id_externo="OBJ", cpv4="7226", limit=10)) == esperados
    assert _ids(candidatos_a_similar(id_externo="OBJ", cpv4="7226", limit=2)) == esperados[:2]


def test_el_rango_del_cpv4_da_las_filas_del_prefijo(db) -> None:
    cpvs = [
        "72259999",
        "72260000",
        "72260000-5",
        "72269999-9",
        "72270000",
        "7226",
        "722",
        "99991000",
    ]
    for cpv in cpvs:
        _licitacion(cpv, cpv=cpv)

    with connect() as c:
        for prefijo in ("7226", "9999"):
            rango, params = cpv4_rango_sql(prefijo)
            en_rango = c.execute(
                f"SELECT l.cpv FROM licitaciones l WHERE {rango}",  # noqa: S608 -- fragmento fijo
                params,
            ).fetchall()
            por_prefijo = [cpv for cpv in cpvs if cpv[:4] == prefijo]
            assert sorted(fila[0] for fila in en_rango) == sorted(por_prefijo)
