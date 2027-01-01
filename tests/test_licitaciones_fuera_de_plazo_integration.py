"""``GET /licitaciones/fuera-de-plazo`` y ``GET /licitaciones/ids``: lo que no está en plazo, entero."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from scheduler.kpi_precompute import run_kpi_precompute
from services import licitaciones_fuera_de_plazo
from services.licitaciones_fuera_de_plazo import FueraDePlazo, olvidar_fuera_de_plazo
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import hecho, insertar, sembrar_adjudicacion, sembrar_ficha
from tests.semilla_ficha import duplicado

pytestmark = pytest.mark.usefixtures("kdf_barato")

RUTA = "/licitaciones/fuera-de-plazo"


def _dia(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


@pytest.fixture()
def sesion(client: Any, api_db: Any) -> Sesion:
    for id_externo, campos in {
        "AYER": {"fecha_limite": f"{_dia(-1)}T12:00:00+00:00"},
        "HOY": {"fecha_limite": f"{_dia(0)}T12:00:00+00:00"},
        "MANANA": {"fecha_limite": f"{_dia(1)}T12:00:00+00:00"},
        "ABIERTA": {"fecha_limite": f"{_dia(2)}T12:00:00+00:00"},
        # Cerrada aunque su fecha no haya llegado: ya se adjudicó.
        "ADJUDICADA": {"fecha_limite": f"{_dia(10)}T12:00:00+00:00", "estado": "ADJ"},
        # Ni plazo ni estado: no se sabe que esté abierta, y tampoco es un aviso agregado.
        "SIN-PLAZO": {"fecha_limite": None, "estado": None},
        "AGREGADA": {"fecha_limite": None, "estado": "AGR"},
        "REPUBLICADA": {"fecha_limite": None},
    }.items():
        sembrar_licitacion(id_externo, "Mantenimiento SAP", **{"tecnologia": "SAP", **campos})
    duplicado("REPUBLICADA", "AYER", "confirmed")
    # Fuera del universo del producto, como en el listado.
    sembrar_licitacion("OBRA", "Reforma", fecha_limite=None, analysis_universe="pscp_observed")
    return abrir_sesion("fuera-de-plazo@example.com", client)


def _cuerpo(sesion: Sesion) -> dict[str, Any]:
    respuesta = sesion.get(RUTA)
    assert respuesta.status_code == 200, respuesta.text
    cuerpo: dict[str, Any] = respuesta.json()
    # La ruta sirve los bytes ya hechos: FastAPI no los contrasta con el contrato.
    FueraDePlazo.model_validate(cuerpo)
    return cuerpo


def _fila(cuerpo: dict[str, Any], id_externo: str) -> dict[str, Any]:
    """La licitación, deshaciendo las columnas como hace la web."""
    i = cuerpo["id_externo"].index(id_externo)
    fila: dict[str, Any] = {}
    for nombre, columna in cuerpo.items():
        if nombre == "grupos_cpv":
            continue
        if isinstance(columna, list):
            fila[nombre] = columna[i]
            continue
        valor = columna["filas"][i]
        fila[nombre] = (
            [columna["valores"][v] for v in valor]
            if isinstance(valor, list)
            else None
            if valor is None
            else columna["valores"][valor]
        )
    return fila


def test_trae_lo_que_no_esta_en_plazo_y_lo_que_deja_de_estarlo_manana(sesion: Sesion) -> None:
    ids = _cuerpo(sesion)["id_externo"]
    assert sorted(ids) == ["ADJUDICADA", "AYER", "HOY", "MANANA", "SIN-PLAZO"]


def test_con_lo_que_esta_en_plazo_suma_el_listado_entero(sesion: Sesion) -> None:
    en_plazo = {i["id_externo"] for i in sesion.get("/licitaciones/en-plazo").json()["items"]}
    todo = set(sesion.get("/licitaciones/ids").json()["ids"])
    assert en_plazo | set(_cuerpo(sesion)["id_externo"]) == todo - {"AGREGADA"}


def test_las_columnas_comunes_valen_lo_mismo_que_en_la_lista_de_lo_que_esta_en_plazo(
    sesion: Sesion,
) -> None:
    documento = insertar(
        "documentos", licitacion_id="HOY", tipo="legal", uri="https://ejemplo.test/pcap.pdf"
    )
    sembrar_ficha(
        "HOY",
        certifications=[hecho(documento, "ISO 27001", name="ISO 27001", scope="company")],
    )
    en_plazo = sesion.get("/licitaciones/en-plazo").json()
    abierta = next(i for i in en_plazo["items"] if i["id_externo"] == "HOY")
    cuerpo = _cuerpo(sesion)
    fila = _fila(cuerpo, "HOY")
    assert (fila["pliegos"], fila["certificaciones"]) == ("leidos", ["ISO 27001"])
    fechas = {c for c in fila if c.startswith("fecha_")} | {"primera_extraccion"}
    comunes = (fila.keys() & abierta.keys()) - fechas - {"expediente"}
    assert len(comunes) > 20
    assert {c: fila[c] for c in comunes} == {c: abierta[c] for c in comunes}
    assert fila["fecha_limite"] == abierta["fecha_limite"][:10]
    # Lo que es igual que el id no se repite.
    assert (fila["expediente"], abierta["expediente"]) == (None, "HOY")
    assert cuerpo["grupos_cpv"] == {g["codigo"]: g["nombre"] for g in en_plazo["grupos_cpv"]}


def test_el_dia_es_el_de_madrid_aunque_en_utc_fuese_aun_el_anterior(sesion: Sesion) -> None:
    sembrar_licitacion("MEDIANOCHE", "Soporte", fecha_limite="2026-06-30T22:00:00+00:00")
    assert _fila(_cuerpo(sesion), "MEDIANOCHE")["fecha_limite"] == "2026-07-01"


def test_una_adjudicacion_con_fecha_futura_es_una_errata(sesion: Sesion) -> None:
    sembrar_adjudicacion("ADJUDICADA", "Una", fecha_adjudicacion="2026-03-01")
    sembrar_adjudicacion("ADJUDICADA", "Otra", fecha_adjudicacion="2062-03-01")
    fila = _fila(_cuerpo(sesion), "ADJUDICADA")
    assert (fila["fecha_adjudicacion"], fila["adjudicatarios"]) == ("2026-03-01", ["Otra", "Una"])


def test_la_adjudicacion_junta_los_lotes_y_no_cuenta_dos_veces_la_de_una_ute(
    sesion: Sesion,
) -> None:
    lotes = [
        insertar(
            "lotes",
            licitacion_id="ADJUDICADA",
            numero=numero,
            importe=100_000,
            importe_tipo="sin_iva",
            fecha_extraccion="2026-12-01T08:00",
        )
        for numero in ("1", "2")
    ]
    for lote, nombre, importe, ofertas, fecha in (
        (lotes[0], "Una", 80_000, 3, "2026-11-01"),
        (lotes[1], "Otra", 70_000, 5, "2026-12-01"),
    ):
        sembrar_adjudicacion(
            "ADJUDICADA",
            nombre,
            lote_id=lote,
            importe_adjudicado=importe,
            n_ofertas_recibidas=ofertas,
            fecha_adjudicacion=fecha,
            es_pyme=0 if nombre == "Una" else 1,
        )
    for socio in ("Socio A", "Socio B"):
        sembrar_adjudicacion("AYER", socio, importe_adjudicado=200_000, n_ofertas_recibidas=0)
    cuerpo = _cuerpo(sesion)
    adjudicada = _fila(cuerpo, "ADJUDICADA")
    assert {c: adjudicada[c] for c in _DE_LA_ADJUDICACION} == {
        "adjudicatarios": ["Otra", "Una"],
        "fecha_adjudicacion": "2026-12-01",
        "importe_adjudicado": 150_000.0,
        "baja_real_pct": 25.0,
        "n_ofertas": 5,
        "pyme": True,
    }
    ute = _fila(cuerpo, "AYER")
    assert ute["adjudicatarios"] == ["Socio A", "Socio B"]
    assert ute["importe_adjudicado"] == 200_000.0
    # Cero ofertas en algo adjudicado es que no se publicaron.
    assert (ute["n_ofertas"], ute["fecha_adjudicacion"], ute["pyme"]) == (None, None, None)
    assert {_fila(cuerpo, "SIN-PLAZO")[c] for c in _DE_LA_ADJUDICACION} == {None}


_DE_LA_ADJUDICACION = (
    "adjudicatarios",
    "fecha_adjudicacion",
    "importe_adjudicado",
    "baja_real_pct",
    "n_ofertas",
    "pyme",
)


def test_lo_deja_hecho_la_ingesta_y_sin_cambios_no_se_vuelve_a_bajar(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    en_vivo = _cuerpo(sesion)
    run_kpi_precompute()
    olvidar_fuera_de_plazo()

    def _falla(*_a: object, **_k: object) -> None:
        raise AssertionError("no hay que volver a calcularlo")

    monkeypatch.setattr(licitaciones_fuera_de_plazo, "_filas", _falla)
    respuesta = sesion.get(RUTA)
    assert respuesta.json() == en_vivo
    assert respuesta.headers["content-encoding"] == "gzip"
    assert "no-cache" in respuesta.headers["cache-control"]
    repetida = sesion.get(RUTA, headers={"If-None-Match": respuesta.headers["etag"]})
    assert (repetida.status_code, repetida.content) == (304, b"")


def test_a_quien_no_acepta_gzip_se_le_da_sin_comprimir(sesion: Sesion) -> None:
    respuesta = sesion.get(RUTA, headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in respuesta.headers
    assert respuesta.json() == _cuerpo(sesion)


def test_por_tramos_sale_lo_mismo(sesion: Sesion, monkeypatch: pytest.MonkeyPatch) -> None:
    def _todas() -> dict[str, dict[str, Any]]:
        cuerpo = _cuerpo(sesion)
        return {id_externo: _fila(cuerpo, id_externo) for id_externo in cuerpo["id_externo"]}

    de_una = _todas()
    olvidar_fuera_de_plazo()
    monkeypatch.setattr(licitaciones_fuera_de_plazo, "_TRAMO", 2)
    assert _todas() == de_una


def test_los_ids_son_los_del_listado_con_los_mismos_filtros(sesion: Sesion) -> None:
    sembrar_licitacion("OTRA", "Soporte de Oracle", fecha_limite=None, tecnologia="ORACLE")
    for filtros in ({"q": "oracle"}, {"solo_abiertas": "true", "cierre_desde": _dia(0)}):
        pagina = sesion.get("/licitaciones/cursor", params=filtros).json()
        ids = sesion.get("/licitaciones/ids", params=filtros).json()["ids"]
        assert ids
        assert sorted(ids) == sorted(i["id_externo"] for i in pagina["items"])
