"""Acuerdos marco y sistemas dinámicos en los conectores de TED y PSCP (v178).

Los avisos de ``tests/fixtures/ted/marcos_reales.json`` son respuestas reales de
la API de búsqueda. El parser de PLACSP está en
``tests/test_codice_parser_sistema_contratacion.py``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import requests

from db.upsert import upsert_licitaciones
from scraper.connectors.base import RawNotice
from scraper.connectors.ted import _FIELDS, TedConnector, _adjudicatarios, _sistema_y_marco
from tests.conectores_comun import parsear_pscp, respuesta

_AVISOS: dict[str, dict[str, Any]] = {
    aviso["publication-number"]: aviso
    for aviso in json.loads(
        (Path(__file__).parent / "fixtures" / "ted" / "marcos_reales.json").read_text("utf-8")
    )
}


def _parsear(numero: str) -> Any:
    parsed = TedConnector().parse(RawNotice(natural_id=numero, payload=_AVISOS[numero]))
    assert parsed is not None
    return parsed


@pytest.mark.parametrize(
    ("numero", "sistema", "marco_ref"),
    [
        # Convocatoria que establece un acuerdo marco (fa-mix, seis participantes).
        ("686159-2026", "marco", None),
        # Adjudicación del marco: BT-765 sin BT-768.
        ("649072-2024", "marco", None),
        # Contrato basado, con el aviso de su marco como número de publicación.
        ("684052-2026", "basado_marco", "ted:649072-2024"),
        # Contrato basado cuyo marco va como UUID del aviso: sin resolverlo, sin enlace.
        ("689453-2026", "basado_marco", None),
        # Convocatorias que establecen un sistema dinámico; en la segunda, un lote no lo usa.
        ("724362-2025", "sda", None),
        ("730393-2025", "sda", None),
        # Adjudicaciones con BT-766: no hay campo que diga si son el sistema o un específico.
        ("772754-2025", None, None),
        ("48014-2026", None, None),
    ],
)
def test_avisos_reales(numero: str, sistema: str | None, marco_ref: str | None) -> None:
    lic = _parsear(numero).licitacion

    assert (lic.sistema_contratacion, lic.marco_ref) == (sistema, marco_ref)


@pytest.mark.parametrize(("procedimiento", "sistema"), [("restricted", "sda"), ("open", None)])
def test_un_abierto_que_usa_un_sda_no_lo_establece(procedimiento: str, sistema: str | None) -> None:
    """549939-2026 y 797644-2026 son contratos específicos con ``dps-nlist`` y procedimiento abierto."""
    aviso = {"dps-usage-lot": ["dps-nlist"], "procedure-type": procedimiento}

    assert _sistema_y_marco(aviso, "cn-standard") == (sistema, None)


def test_la_adjudicacion_de_un_marco_guarda_a_todos_sus_admitidos() -> None:
    parsed = _parsear("649072-2024")

    nombres = [a.nombre for a in parsed.adjudicaciones]
    assert len(nombres) == len(set(nombres)) == 19
    assert "EVOLUTIO CLOUD ENABLER, SAU" in nombres
    # El importe del aviso es de todos los contratos: no se reparte ni se repite.
    assert {a.importe_adjudicado for a in parsed.adjudicaciones} == {None}


def test_un_solo_adjudicatario_conserva_su_identificador() -> None:
    (adjudicacion,) = _parsear("684052-2026").adjudicaciones

    assert adjudicacion.nombre == "EVOLUTIO CLOUD ENABLER, S.A.U."
    assert adjudicacion.nif == "A80448194"


def test_identificadores_sin_alinear_no_se_cruzan_con_otra_empresa() -> None:
    aviso = {"winner-name": {"spa": ["A SL", "B SA", "A SL"]}, "winner-identifier": ["B1", "A2"]}

    assert _adjudicatarios(aviso) == [("A SL", None), ("B SA", None)]


def test_el_nombre_del_adjudicatario_se_guarda_sin_caracteres_de_control() -> None:
    assert _adjudicatarios({"winner-name": {"spa": ["A\x0bSL"]}}) == [("A SL", None)]


@pytest.mark.parametrize(
    ("numero", "vigencia"),
    [
        pytest.param("686159-2026", (4.0, "ANN", None, None), id="marco"),
        pytest.param("724362-2025", (None, None, "2025-11-28", "2027-11-29"), id="sda"),
        # Su propia duración y su inicio, no los del marco.
        pytest.param("684052-2026", (12.0, "MON", "2026-10-01", None), id="basado-en-un-marco"),
        # BT-765 «none».
        pytest.param("48014-2026", (3.0, "ANN", None, None), id="sin-marco"),
    ],
)
def test_la_vigencia_llega_a_las_columnas_de_renovaciones(
    numero: str, vigencia: tuple[float | None, str | None, str | None, str | None]
) -> None:
    lic = _parsear(numero).licitacion

    assert (lic.duracion_valor, lic.duracion_unidad, lic.fecha_inicio, lic.fecha_fin) == vigencia


def test_integration_releer_el_aviso_deja_una_fila_con_su_vigencia(db: ModuleType) -> None:
    """Parser, upsert y columna de punta a punta."""
    for _ in range(2):
        upsert_licitaciones([_parsear("48014-2026").licitacion])

    with db.connect_read() as c:
        filas = c.execute(
            "SELECT duracion_valor, duracion_unidad FROM licitaciones "
            "WHERE id_externo = 'ted:48014-2026'"
        ).fetchall()
    assert [tuple(f) for f in filas] == [(3.0, "ANN")]


#: El UUID con el que 689453-2026 cita a su marco, y un número de publicación
#: ficticio para él: lo que contesta la API falsa de abajo.
_UUID_MARCO = "9ddd55cd-9841-43b8-9e66-1def6be7b930"
_NUMERO_MARCO = "1-2024"
_CITA_POR_UUID = _AVISOS["689453-2026"]


@pytest.mark.parametrize("tipo", ["cn-standard", "can-standard"])
@pytest.mark.parametrize(
    ("aviso", "resueltos", "esperado"),
    [
        pytest.param(
            {"framework-agreement-lot": ["none"], "dps-usage-lot": ["none"]},
            None,
            ("ninguno", None),
            id="la-fuente-dice-ninguno",
        ),
        # Sin los campos, la fuente no dice nada: no es «ninguno».
        pytest.param({}, None, (None, None), id="sin-campos"),
        pytest.param({"framework-agreement-lot": ["none"]}, None, (None, None), id="solo-uno"),
        pytest.param(
            {"contract-framework-agreement": [True]}, None, ("basado_marco", None), id="basado"
        ),
        # El XML de eForms rellena el número a ocho cifras; ``id_externo`` no.
        pytest.param(
            {"framework-notice-id": ["00649072-2024"]},
            None,
            ("basado_marco", "ted:649072-2024"),
            id="ceros-a-la-izquierda",
        ),
        pytest.param(
            {"framework-notice-id": ["649072-2024", "175163-2024"]},
            None,
            ("basado_marco", None),
            id="dos-marcos-distintos",
        ),
        pytest.param(
            _CITA_POR_UUID,
            {_UUID_MARCO: _NUMERO_MARCO},
            ("basado_marco", f"ted:{_NUMERO_MARCO}"),
            id="uuid-resuelto",
        ),
        pytest.param(
            _CITA_POR_UUID, {"otro": "2-2024"}, ("basado_marco", None), id="uuid-sin-resolver"
        ),
    ],
)
def test_sistema_y_marco(
    aviso: dict[str, Any],
    resueltos: dict[str, str] | None,
    esperado: tuple[str | None, str | None],
    tipo: str,
) -> None:
    assert _sistema_y_marco(aviso, tipo, resueltos) == esperado


class _SesionTed:
    """Sirve *paginas* a la búsqueda y resuelve ``notice-identifier IN (…)`` con *numeros*."""

    def __init__(
        self, *paginas: list[dict[str, Any]], numeros: dict[str, str], falla: bool = False
    ) -> None:
        self.paginas = paginas
        self.numeros = numeros
        self.falla = falla
        self.resoluciones: list[list[str]] = []

    def post(self, _url: str, *, json: dict[str, Any], timeout: float) -> requests.Response:
        if not json["query"].startswith("notice-identifier IN"):
            total = sum(len(p) for p in self.paginas)
            notices = self.paginas[json["page"] - 1]
            return respuesta({"notices": notices, "totalNoticeCount": total})
        uuids = re.findall(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", json["query"])
        self.resoluciones.append(uuids)
        if self.falla:
            raise ConnectionError("sin red")
        avisos = [
            {"notice-identifier": u, "publication-number": self.numeros[u]}
            for u in uuids
            if u in self.numeros
        ]
        return respuesta({"notices": avisos})


def _ingerir(sesion: _SesionTed) -> dict[str, Any]:
    """``id_externo → marco_ref`` de los avisos que la pasada parsea, como en ``run_connector``."""
    conector = TedConnector(session=sesion)  # type: ignore[arg-type]
    marcos: dict[str, Any] = {}
    for raw in conector.fetch(None):
        parsed = conector.parse(raw)
        assert parsed is not None
        marcos[parsed.licitacion.id_externo] = parsed.licitacion.marco_ref
    return marcos


def _basado_con_uuid(numero: str, uuid: str) -> dict[str, Any]:
    """Una copia de 689453-2026 con otro número y otro marco citado por UUID."""
    return {**_CITA_POR_UUID, "publication-number": numero, "framework-notice-id": [f"{uuid}-01"]}


def test_fetch_resuelve_los_uuid_de_marco_una_vez_por_pagina(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("scraper.connectors.ted._PAGE_PAUSE_S", 0)
    otro_uuid = "0a0a0a0a-1b1b-2c2c-3d3d-4e4e4e4e4e4e"
    sesion = _SesionTed(
        [_CITA_POR_UUID, _AVISOS["684052-2026"]],
        [_basado_con_uuid("900001-2026", otro_uuid)],
        # El mismo marco que en la primera página: ya resuelto, no se pide otra vez.
        [_basado_con_uuid("900002-2026", _UUID_MARCO)],
        numeros={_UUID_MARCO: _NUMERO_MARCO, otro_uuid: "3-2024"},
    )

    marcos = _ingerir(sesion)

    assert sesion.resoluciones == [[_UUID_MARCO], [otro_uuid]]
    assert marcos == {
        "ted:689453-2026": f"ted:{_NUMERO_MARCO}",
        "ted:684052-2026": "ted:649072-2024",
        "ted:900001-2026": "ted:3-2024",
        "ted:900002-2026": f"ted:{_NUMERO_MARCO}",
    }


def test_fetch_no_pide_nada_si_ningun_marco_va_por_uuid() -> None:
    sesion = _SesionTed([_AVISOS["684052-2026"], _AVISOS["686159-2026"]], numeros={})

    marcos = _ingerir(sesion)

    assert sesion.resoluciones == []
    assert marcos["ted:684052-2026"] == "ted:649072-2024"


def test_fetch_sigue_si_la_api_no_resuelve_los_uuid() -> None:
    sesion = _SesionTed([_CITA_POR_UUID], numeros={}, falla=True)

    marcos = _ingerir(sesion)

    assert sesion.resoluciones == [[_UUID_MARCO]]
    assert marcos == {"ted:689453-2026": None}


def test_el_conector_pide_los_campos_a_la_api() -> None:
    """Un nombre que la API no conoce devuelve 400 a toda la pasada: son los comprobados."""
    assert {
        "framework-agreement-lot",
        "dps-usage-lot",
        "contract-framework-agreement",
        "framework-notice-id",
        "winner-identifier",
        "duration-period-value-lot",
        "duration-period-unit-lot",
        "contract-duration-start-date-lot",
        "contract-duration-end-date-lot",
    } <= set(_FIELDS)


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("Acord Marc", "marco"),
        ("Sistema Dinàmic d'adquisició", "sda"),
        ("Contracte basat en acord marc", "basado_marco"),
        ("Específic de Sistema Dinàmic d'adquisició", "basado_sda"),
        # Tres de cada cuatro filas no traen la columna: sin dato, no «ninguno».
        (None, None),
        ("Un valor que el dataset no tenía", None),
    ],
)
def test_pscp_lee_la_racionalizacion(valor: str | None, esperado: str | None) -> None:
    lic = parsear_pscp(racionalitzacio_contractacio=valor).licitacion

    assert lic.sistema_contratacion == esperado
    # El enlace al marco va en el JSON de cada fase, que el conector no lee.
    assert lic.marco_ref is None
