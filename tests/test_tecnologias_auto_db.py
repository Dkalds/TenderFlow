"""Términos automáticos del diccionario contra el schema real (v211).

Los anuncios y los productos son inventados: «zetadesk» y «quorix» no existen.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

import services.tecnologias_auto as mod
from api.app import app
from api.routes.dual_auth import require_admin
from db.database import connect
from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository
from scraper.lineage import current_filter_version
from scraper.puerta_tecnologica import senal_tecnologica
from services import tecnologias_diccionario as dicc
from services.tech_signal import score_documents
from tests.escenarios import sembrar_licitacion

_RUTA = "/api/v1/tecnologias/keywords"


@pytest.fixture(autouse=True)
def _bd(tmp_db: Any) -> Any:
    """Con anuncios que comparten las palabras corrientes y no son de TI."""
    dicc.invalidar()
    for i in range(40):
        _leido(f"ruido-{i}", f"Renovación papel número {i}", f"Órgano de ruido {i}", [])
    yield
    dicc.invalidar()


def _leido(id_: str, titulo: str, organo: str, familias: list[str]) -> None:
    """Un anuncio reciente, sin tecnología por reglas, con su lectura del LLM."""
    sembrar_licitacion(
        id_,
        titulo,
        organo_contratacion=organo,
        fecha_publicacion=datetime.now(UTC).date().isoformat(),
    )
    TecnologiaPliegoRepository().upsert_signals(
        id_,
        method="llm_metadata",
        signal_version="v/m",
        scores={
            ES_TI_SENTINEL: TechSignal(score=0.0),
            **{f: TechSignal(score=0.9) for f in familias},
        },
    )


def _sembrar(aciertos: int, fallos: int = 0, *, organos: int = 100) -> None:
    for i in range(aciertos + fallos):
        _leido(
            f"zetadesk-{i}",
            f"Renovación zetadesk número {i}",
            f"Órgano {i % organos}",
            ["CIBERSEGURIDAD"] if i < aciertos else [],
        )


def _filas() -> dict[str, dict[str, Any]]:
    return {f["keyword"]: f for f in TecnologiasKeywordsRepository().decisiones()}


def _medida() -> dict[str, Any]:
    with connect() as c:
        fila = c.execute(
            "SELECT medida FROM tecnologias_keywords WHERE keyword = 'zetadesk'"
        ).fetchone()
    assert fila is not None
    medida: dict[str, Any] = fila[0] if isinstance(fila[0], dict) else json.loads(fila[0])
    return medida


def _tecnologias(titulo: str, cpv: str | None = "72000000") -> tuple[str, ...]:
    return senal_tecnologica(titulo, cpv).tecnologias


def test_un_termino_que_reproduce_la_lectura_entra_y_etiqueta() -> None:
    _sembrar(20)
    assert _tecnologias("Licencias Zetadesk") == ()

    resumen = mod.ejecutar()

    assert resumen["altas"] == ["CIBERSEGURIDAD:zetadesk"]
    # «renovación zetadesk» casa lo mismo que «zetadesk»: entra solo el corto.
    assert set(_filas()) == {"zetadesk"}
    medida = _medida()
    assert medida["decision"] == "aplicado"
    assert (medida["organos"], medida["organos_acierto"]) == (20, 20)
    assert medida["volumen_90d"] == 20
    assert _tecnologias("Licencias Zetadesk") == ("CIBERSEGURIDAD",)
    # La semilla sigue entera: el término se suma, no la sustituye.
    assert "SAP" in _tecnologias("Mantenimiento de SAP S/4HANA")
    with connect() as c:
        auditado = c.execute(
            "SELECT count(*) FROM audit_log WHERE action = 'tecnologias_keyword.added'"
        ).fetchone()
    assert auditado is not None and auditado[0] == 1


def test_no_mete_lo_que_el_cpv_contradice_ni_etiqueta_por_el_pliego() -> None:
    _sembrar(20)
    mod.ejecutar()

    assert not senal_tecnologica("Suministro Zetadesk de oficina", "45000000").admitida
    # Con CPV del universo de ingesta sigue entrando sin etiqueta, como antes.
    assert senal_tecnologica("Equipos Zetadesk", "32000000").admitida
    paginas: list[Any] = [{"texto": "formato Zetadesk, informe Zetadesk", "tipo": "technical"}] * 5
    assert "CIBERSEGURIDAD" not in score_documents(paginas)


@pytest.mark.parametrize(
    ("aciertos", "organos"),
    [
        (12, 100),  # pleno, pero pocos órganos
        (40, 4),  # 40 títulos de cuatro organismos que repiten plantilla
    ],
)
def test_sin_soporte_no_entra(aciertos: int, organos: int) -> None:
    _sembrar(aciertos, organos=organos)
    assert mod.ejecutar()["altas"] == []
    assert _tecnologias("Licencias Zetadesk") == ()


def test_sin_precision_no_entra_y_queda_escrito_con_su_medida() -> None:
    _sembrar(17, 5)  # 77 %: la cota no llega
    resumen = mod.ejecutar()
    assert (resumen["altas"], resumen["descartados"]) == ([], 1)
    assert _tecnologias("Licencias Zetadesk") == ()
    medida = _medida()
    assert medida["decision"] == "descartado"
    assert medida["regla"] == "auto:precision_insuficiente"
    assert medida["organos"] == 22
    assert _filas()["zetadesk"]["activa"] is False


def test_un_volumen_excesivo_se_descarta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "MAX_VOLUMEN", 10)
    _sembrar(20)
    assert mod.ejecutar()["altas"] == []
    assert _medida()["regla"] == "auto:volumen_excesivo"


def test_se_retira_solo_cuando_su_precision_cae() -> None:
    _sembrar(20)
    mod.ejecutar()
    for i in range(20):
        _leido(f"mal-{i}", f"Papelería Zetadesk {i}", f"Otro órgano {i}", [])

    assert mod.ejecutar()["retirados"] == ["CIBERSEGURIDAD:zetadesk"]
    assert _medida()["regla"] == "auto:precision_baja"
    assert _tecnologias("Licencias Zetadesk") == ()


def test_la_revision_humana_manda_sobre_la_lectura_del_llm() -> None:
    _sembrar(20)
    with connect() as c:
        c.executemany(
            "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
            "VALUES (%s, 0, %s, CURRENT_TIMESTAMP)",
            [(f"zetadesk-{i}", FUENTE_REVISION_TI) for i in range(10)],
        )
    assert mod.ejecutar()["altas"] == []


class TestLoPuestoAMano:
    def test_un_termino_automatico_que_retira_una_persona_no_vuelve(self) -> None:
        _sembrar(20)
        mod.ejecutar()
        repo = TecnologiasKeywordsRepository()
        assert repo.desactivar(tecnologia="CIBERSEGURIDAD", keyword="zetadesk")
        dicc.invalidar()
        assert mod.ejecutar()["altas"] == []
        fila = _filas()["zetadesk"]
        assert (fila["activa"], fila["origen"]) == (False, "manual")

    def test_un_termino_puesto_a_mano_no_se_retira(self) -> None:
        _sembrar(0, 40)
        repo = TecnologiasKeywordsRepository()
        repo.upsert(tecnologia="CIBERSEGURIDAD", keyword="zetadesk", origen="manual")
        dicc.invalidar()
        assert mod.ejecutar()["retirados"] == []
        assert not repo.guardar_auto(
            tecnologia="CIBERSEGURIDAD", keyword="ZETADESK", activa=False, medida={}
        )
        assert _filas()["zetadesk"]["activa"] is True

    def test_confirmarlo_a_mano_lo_hace_de_la_persona(self) -> None:
        _con_automatico("CIBERSEGURIDAD", "zetadesk")
        repo = TecnologiasKeywordsRepository()
        assert repo.terminos_automaticos() != {}
        repo.upsert(tecnologia="CIBERSEGURIDAD", keyword="zetadesk", origen="manual")
        assert _filas()["zetadesk"]["origen"] == "manual"
        assert repo.terminos_automaticos() == {}

    def test_sembrar_recupera_una_propuesta_que_ya_trae_la_semilla(self) -> None:
        repo = TecnologiasKeywordsRepository()
        repo.guardar_auto(tecnologia="T", keyword="quorix", activa=False, medida={"a": 1})
        repo.upsert(tecnologia="T", keyword="otra", origen="manual")
        repo.desactivar(tecnologia="T", keyword="otra")
        repo.sembrar({"T": ["Quorix", "otra"]})
        filas = _filas()
        assert (filas["quorix"]["origen"], filas["quorix"]["activa"]) == ("semilla", True)
        assert (filas["otra"]["origen"], filas["otra"]["activa"]) == ("manual", False)


def _con_automatico(tecnologia: str, keyword: str) -> None:
    TecnologiasKeywordsRepository().guardar_auto(
        tecnologia=tecnologia, keyword=keyword, activa=True, medida={}
    )
    dicc.invalidar()


class TestUnAutomaticoSoloSuma:
    @pytest.mark.parametrize("cpv", [None, "30200000", "72000000"])
    def test_no_tira_una_etiqueta_puesta_a_mano_que_es_ambigua(self, cpv: str | None) -> None:
        """«sap» a secas es ambigua: cualquier término firme al lado la tiraba."""
        titulo = "Soporte de SAP y Zetadesk"
        antes = senal_tecnologica(titulo, cpv)
        _con_automatico("MICROSOFT", "zetadesk")
        despues = senal_tecnologica(titulo, cpv)
        assert despues.admitida == antes.admitida
        assert set(despues.tecnologias) >= set(antes.tecnologias)
        if antes.admitida:
            assert despues.tecnologias == ("MICROSOFT", "SAP")

    def test_no_cambia_ni_la_version_ni_la_puntuacion_de_los_pliegos(self) -> None:
        """Con la versión entera, cada alta volvía a puntuar miles de pliegos para nada."""
        paginas: list[Any] = [
            {"texto": "Microsoft Azure y Zetadesk. " * 3, "tipo": "technical"},
        ]
        pliegos = current_filter_version(automaticos=False)
        titulos = current_filter_version()
        puntuado = score_documents(paginas)
        assert pliegos == titulos and puntuado

        _con_automatico("MICROSOFT", "zetadesk")
        assert current_filter_version() != titulos
        assert current_filter_version(automaticos=False) == pliegos
        assert score_documents(paginas) == puntuado


def test_recuperar_a_mano_uno_retirado_no_deja_el_diccionario_en_esa_palabra(
    client: Any, auth: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.dependency_overrides, require_admin, lambda: {"user_id": None})
    termino = {"tecnologia": "MICROSOFT", "keyword": "zetadesk"}
    _con_automatico(**termino)
    completo = client.get(_RUTA, headers=auth).json()
    assert completo["fuente"] == "semilla"
    assert [(i["keyword"], i["origen"]) for i in completo["items"]] == [("zetadesk", "auto")]

    retirado = client.delete(_RUTA, params=termino, headers=auth).json()
    assert retirado["keywords"] == completo["keywords"] - 1
    con_inactivas = client.get(_RUTA, params={"incluir_inactivas": True}, headers=auth).json()
    assert con_inactivas["fuente"] == "semilla"

    repuesto = client.put(_RUTA, json=termino, headers=auth).json()
    assert repuesto["fuente"] == "tabla"
    assert repuesto["tecnologias"] == completo["tecnologias"]
    assert repuesto["keywords"] == completo["keywords"]
    assert _tecnologias("Licencias Oracle Database", None) != ()


def test_un_automatico_que_la_semilla_ya_trae_cuenta_como_puesto_a_mano() -> None:
    propio = dicc.semilla()["SAP"][0]
    _con_automatico("SAP", propio.upper())
    assert dicc.sin_automaticos({"SAP": [propio]}) == {"SAP": [propio]}
