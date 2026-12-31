"""Identidad PLACSP, fase A: la clave acotada por órgano y lo que la lee.

RFC ``docs/rfc/2026-10-24-rfc-identidad-placsp-organo-expediente.md``: la forma de
la clave (``shared/identidad_placsp.py``), sus gemelos Python/SQL, el dedupe con
TED con las dos formas de clave y la resolución de un id anterior a la re-key.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from db.database import connect
from db.upsert import Licitacion, upsert_licitaciones
from scraper.codice_parser import identificador_organo, parse_entry_unfiltered
from services.dedupe import (
    ReferenciaCruzada,
    detect_duplicados_por_referencia,
    natural_expediente,
)
from shared.identidad_placsp import (
    ClavePlacsp,
    clave_placsp,
    codificar_organo,
    decodificar_organo,
    descomponer_clave_placsp,
    expediente_comparable,
    expediente_comparable_sql,
    expediente_natural,
    expediente_natural_sql,
    expediente_sin_codigo_entidad,
    expediente_sin_codigo_entidad_sql,
    tramos_expediente,
)
from tests.codice_comun import entry, entry_real
from tests.dedupe_comun import marcas, sembrar
from tests.identidad_comun import NUEVO, VIEJO, sembrar_con_alias

_ORGANO_A = "31055010149261"
_ORGANO_B = "11778670221627"
_EXPEDIENTE = "2026/LIC/0049"


def test_clave_placsp_escapa_el_organo_y_deja_el_expediente_tal_cual() -> None:
    assert clave_placsp("placsp", _ORGANO_A, _EXPEDIENTE) == f"placsp:{_ORGANO_A}:{_EXPEDIENTE}"

    partes = ("placsp_agregadas", "A:B%", "RSC: 2019-00078")
    clave = clave_placsp(*partes)
    assert clave == "placsp_agregadas:A%3AB%25:RSC: 2019-00078"
    assert descomponer_clave_placsp(clave) == ClavePlacsp(*partes)


@pytest.mark.parametrize("organo", ["12345678901234", "A:B", "100%", "%3A", "a:b:%:c"])
def test_codificar_organo_es_reversible_y_el_porcentaje_va_primero(organo: str) -> None:
    assert decodificar_organo(codificar_organo(organo)) == organo
    assert ":" not in codificar_organo(organo)


@pytest.mark.parametrize(
    ("prefijo", "organo", "expediente"),
    [
        ("placsp_menores", _ORGANO_A, _EXPEDIENTE),  # fuera de la familia a propósito
        ("ted", _ORGANO_A, _EXPEDIENTE),
        ("placsp", "", _EXPEDIENTE),
        ("placsp", _ORGANO_A, ""),
    ],
)
def test_clave_placsp_rechaza_lo_que_pisaria(prefijo: str, organo: str, expediente: str) -> None:
    with pytest.raises(ValueError):
        clave_placsp(prefijo, organo, expediente)


@pytest.mark.parametrize(
    "id_externo",
    [
        _EXPEDIENTE,  # PLACSP con la clave vieja
        "placsp_menores:123:EXP",
        "pscp:38d06b2c-6449-44f1-b47f-60ef10cc0ff6:2026/18",
        "ted:533989-2026",
        "placsp:sin-segundo-separador",
    ],
)
def test_descomponer_devuelve_none_para_las_demas_formas(id_externo: str) -> None:
    assert descomponer_clave_placsp(id_externo) is None


#: La tabla de §2 del RFC: ``id_externo`` → expediente natural.
_NATURAL = {
    f"placsp:{_ORGANO_A}:{_EXPEDIENTE}": _EXPEDIENTE,
    f"placsp_agregadas:935078:{_EXPEDIENTE}": _EXPEDIENTE,
    f"placsp_watched_company_awards:{_ORGANO_A}:{_EXPEDIENTE}": _EXPEDIENTE,
    # El expediente con ':' se recupera entero con la clave nueva y con la vieja no.
    f"placsp:{_ORGANO_A}:RSC: 2019-00078": "RSC: 2019-00078",
    "RSC: 2019-00078": " 2019-00078",
    f"placsp_menores:{_ORGANO_A}:{_EXPEDIENTE}": f"{_ORGANO_A}:{_EXPEDIENTE}",
    "pscp:38d06b2c-6449-44f1-b47f-60ef10cc0ff6:2026/18": "2026/18",
    "pscp:38d06b2c-6449-44f1-b47f-60ef10cc0ff6": "38d06b2c-6449-44f1-b47f-60ef10cc0ff6",
    "pscp:CTTI-2026-1": "CTTI-2026-1",
    _EXPEDIENTE: _EXPEDIENTE,
    "ted:533989-2026": "533989-2026",
}
_COMPARABLE = {
    " p.a. 23/2026 ": "P.A.23/2026",
    "P.A.23/2026": "P.A.23/2026",
    "2026-0443-ING": "2026-0443-ING",
    "EXP \t 1 /2026": "EXP1/2026",
}
_SIN_CODIGO_DE_ENTIDAD = {
    "8379_0005-CP01-2026-000095": "0005-CP01-2026-000095",
    "2003_MA26_0004": "MA26_0004",
    "EXP_2026_1": "EXP_2026_1",
    "2026/0443": "2026/0443",
    "_1": "_1",
}


@pytest.mark.parametrize(
    ("funcion", "valor", "esperado"),
    [
        (funcion, valor, esperado)
        for funcion, casos in (
            (expediente_natural, _NATURAL),
            (natural_expediente, _NATURAL),
            (expediente_comparable, _COMPARABLE),
            (expediente_sin_codigo_entidad, _SIN_CODIGO_DE_ENTIDAD),
        )
        for valor, esperado in casos.items()
    ],
)
def test_forma_del_expediente(funcion: Callable[[str], str], valor: str, esperado: str) -> None:
    assert funcion(valor) == esperado


def test_los_tramos_no_dependen_de_separadores_ni_de_ceros() -> None:
    assert tramos_expediente("CONTR 2026 0000028355") == ("CONTR", "2026", "28355")
    assert tramos_expediente("contr/2026/28355") == ("CONTR", "2026", "28355")
    assert tramos_expediente("L-000") == ("L", "0")


@pytest.mark.parametrize(
    ("en_sql", "casos"),
    [
        (expediente_natural_sql, _NATURAL),
        (expediente_comparable_sql, _COMPARABLE),
        (expediente_sin_codigo_entidad_sql, _SIN_CODIGO_DE_ENTIDAD),
    ],
)
def test_integration_el_gemelo_en_sql_da_lo_mismo(
    tmp_db: object, en_sql: Callable[[str], str], casos: dict[str, str]
) -> None:
    """Si no, el prefiltro del repositorio escondería pares que Python sí casa."""
    sql = f"SELECT {en_sql('t.v')} FROM unnest(%s::text[]) AS t(v)"  # noqa: S608
    with connect() as c:
        filas = c.execute(sql, (list(casos),)).fetchall()
    assert [f[0] for f in filas] == list(casos.values())


def test_el_parser_codice_guarda_el_id_plataforma_como_organo_ref_fuente() -> None:
    """El fixture trae NIF e ID_PLATAFORMA; manda el de la Plataforma."""
    lic = parse_entry_unfiltered(entry_real("03_sin_fecha_limite.xml"))
    assert lic is not None
    assert lic.organo_ref_fuente == _ORGANO_A
    # La clave la acota el conector, no el parser.
    assert descomponer_clave_placsp(lic.id_externo) is None


@pytest.mark.parametrize(
    ("ids", "esperado"),
    [
        ([("NIF", "Q1"), ("ID_PLATAFORMA", "77")], "77"),
        ([("DIR3", "L01"), ("NIF", "Q1")], "Q1"),
        ([("DIR3", "L01")], "L01"),
        ([], None),
    ],
)
def test_identificador_organo_cae_a_nif_y_dir3_por_ese_orden(
    ids: list[tuple[str, str]], esperado: str | None
) -> None:
    partes = "".join(
        f'<cac:PartyIdentification><cbc:ID schemeName="{esquema}">{valor}</cbc:ID>'
        "</cac:PartyIdentification>"
        for esquema, valor in ids
    )
    organo = f"<cac:Party>{partes}</cac:Party>"
    nodo = entry(f"<cacext:LocatedContractingParty>{organo}</cacext:LocatedContractingParty>")
    assert identificador_organo(nodo) == esperado


def test_integration_el_upsert_no_pisa_el_organo_con_null_y_cuenta_la_colision(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    contador = MagicMock()
    monkeypatch.setattr("db.upsert.placsp_colision_expediente_total", contador)

    def _escribir(organo_ref: str | None, organo: str) -> tuple[Any, ...]:
        upsert_licitaciones(
            [
                Licitacion(
                    id_externo=_EXPEDIENTE,
                    titulo="Servicio de desarrollo de software",
                    organo_contratacion=organo,
                    fuente="placsp",
                    organo_ref_fuente=organo_ref,
                )
            ]
        )
        with connect() as c:
            return tuple(
                c.execute(
                    "SELECT organo_contratacion, organo_ref_fuente FROM licitaciones"
                ).fetchone()
            )

    _escribir(_ORGANO_A, "Carlet")
    # Un camino que no conoce el órgano (TED, la DLQ) no lo borra.
    assert _escribir(None, "Carlet") == ("Carlet", _ORGANO_A)
    contador.labels.assert_not_called()

    # Con la clave vieja la última gana, pero no en silencio.
    assert _escribir(_ORGANO_B, "Sanlúcar") == ("Sanlúcar", _ORGANO_B)
    contador.labels.assert_called_once_with(fuente="placsp")
    contador.labels.return_value.inc.assert_called_once_with()

    # El mismo órgano refrescando su expediente no es una colisión.
    contador.reset_mock()
    _escribir(_ORGANO_B, "Sanlúcar")
    contador.labels.assert_not_called()


@pytest.mark.parametrize(
    ("organos", "canonica"),
    [
        pytest.param(
            {
                f"placsp:{_ORGANO_A}:{_EXPEDIENTE}": "Mutua Intercomarcal",
                f"placsp:{_ORGANO_B}:{_EXPEDIENTE}": "EGARSAT",
            },
            f"placsp:{_ORGANO_B}:{_EXPEDIENTE}",
            id="clave-nueva",
        ),
        # Durante la transición las filas sin prefijo no pierden pareja.
        pytest.param({_EXPEDIENTE: "EGARSAT"}, _EXPEDIENTE, id="clave-vieja"),
    ],
)
def test_integration_ted_sigue_casando_por_expediente_con_las_dos_claves(
    tmp_db: object, organos: dict[str, str], canonica: str
) -> None:
    """BT-22 del aviso TED es el ``ContractFolderID``; el órgano decide cuál de las dos."""
    ted = "ted:533989-2026"
    sembrar(
        *(
            {
                "id_externo": id_externo,
                "titulo": "Suministro de licencias de software de gestión documental",
                "organo_contratacion": organo,
                "fuente": "ted" if id_externo == ted else "placsp",
            }
            for id_externo, organo in {**organos, ted: "EGARSAT"}.items()
        )
    )

    resultado = detect_duplicados_por_referencia(
        fuente="ted", referencias={ted: ReferenciaCruzada(expediente=_EXPEDIENTE)}
    )

    assert resultado.confirmados == 1
    assert {d: marca[:2] for d, marca in marcas().items()} == {ted: (canonica, "confirmed")}


def test_integration_un_id_anterior_resuelve_y_la_api_avisa_con_deprecation(
    client: TestClient, auth: dict[str, str]
) -> None:
    from db.repositories.identidad import resolver_id_licitacion
    from services.expediente import expediente_completo

    sembrar_con_alias()

    assert resolver_id_licitacion(NUEVO) == (NUEVO, False)
    assert resolver_id_licitacion(VIEJO) == (NUEVO, True)
    assert resolver_id_licitacion("no-existe") is None

    r = client.get(f"/api/v1/licitaciones/{NUEVO}", headers=auth)
    assert r.status_code == 200
    assert "Deprecation" not in r.headers
    assert r.json()["expediente"] == VIEJO

    r = client.get(f"/api/v1/licitaciones/{VIEJO}", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["id_externo"] == NUEVO
    assert r.headers["Deprecation"] == "true"
    assert "Sunset" in r.headers
    assert f"/api/v1/licitaciones/{NUEVO}" in r.headers["Link"]

    assert client.get("/api/v1/licitaciones/no-existe", headers=auth).status_code == 404

    # El MCP (`expediente_completo`) resuelve igual.
    expediente = expediente_completo(VIEJO)
    assert expediente is not None
    assert expediente["licitacion"]["id_externo"] == NUEVO

    # Borrar la fila se lleva el alias (ON DELETE CASCADE).
    with connect() as c:
        c.execute("DELETE FROM licitaciones WHERE id_externo = %s", (NUEVO,))
    assert resolver_id_licitacion(VIEJO) is None


def test_integration_comparar_lee_la_ficha_del_id_vigente(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La columna conserva el id pedido: es la clave con la que el cliente pinta."""
    sembrar_con_alias()
    ficha = MagicMock(return_value=None)
    monkeypatch.setattr("services.rag.fact_sheet.get_fact_sheet", ficha)

    r = client.post("/api/v1/licitaciones/comparar", headers=auth, json={"ids": [VIEJO, "otro"]})

    assert r.status_code == 200, r.text
    assert [llamada.args for llamada in ficha.call_args_list] == [(NUEVO,), ("otro",)]
    assert r.json()["sin_ficha"] == [VIEJO, "otro"]
    assert r.headers["Deprecation"] == "true"
