"""La tabla ``certificados_ens`` y el paso semanal que la llena (``scraper.registro_ens``)."""

from __future__ import annotations

from datetime import date

import pytest
import requests

from config import USER_AGENT
from db.database import connect
from db.repositories.certificados_ens import (
    CertificadoEns,
    LecturaIncompletaError,
    reemplazar,
    vigentes,
)
from scheduler.pipeline_pasos_impl import _run_registro_ens
from scraper import registro_ens
from tests.test_unit_registro_ens import NIF, fila, pagina

HOY = date(2027, 1, 2)


def certificado(n: int = 0, **cambios: object) -> CertificadoEns:
    datos = {
        "certificado_id": f"00000000-0000-0000-0000-{n:012d}",
        "nif": NIF,
        "nombre": "ACME, S.L.",
        "domicilio": "CALLE SOL, 1",
        "localidad": "GRANADA",
        "web": None,
        "categoria": "MEDIA",
        "concedido_en": date(2026, 1, 1),
        "caduca_en": date(2028, 1, 1),
    } | cambios
    return CertificadoEns(**datos)  # type: ignore[arg-type]  # datos de prueba


def guardados() -> set[str]:
    with connect() as c:
        filas = c.execute("SELECT certificado_id FROM certificados_ens").fetchall()
    return {f[0][-2:] for f in filas}


def test_repetir_la_lectura_no_duplica_y_lo_que_ya_no_esta_se_va(tmp_db):
    assert reemplazar([certificado(1), certificado(2)]) == 2
    assert reemplazar([certificado(2, categoria="ALTA"), certificado(3)]) == 2
    assert guardados() == {"02", "03"}
    assert {c.categoria for c in vigentes(NIF, HOY)} == {"ALTA", "MEDIA"}


def test_con_menos_de_la_mitad_no_toca_nada(tmp_db):
    reemplazar([certificado(n) for n in range(10)])
    with pytest.raises(LecturaIncompletaError, match=r"4 .* 10"):
        reemplazar([certificado(n) for n in range(20, 24)])
    assert len(guardados()) == 10
    assert reemplazar([certificado(n) for n in range(20, 25)]) == 5
    assert len(guardados()) == 5


def test_una_lectura_vacia_no_entra_ni_la_primera_vez(tmp_db):
    with pytest.raises(LecturaIncompletaError):
        reemplazar([])


def test_vigentes_no_trae_los_caducados_y_empieza_por_el_que_mas_dura(tmp_db):
    reemplazar(
        [
            certificado(1, caduca_en=date(2027, 1, 1)),
            certificado(2, caduca_en=HOY),
            certificado(3, caduca_en=date(2028, 5, 1)),
            certificado(4, nif="A12345674"),  # pragma: allowlist secret
        ]
    )
    assert [c.caduca_en for c in vigentes(NIF, HOY)] == [date(2028, 5, 1), HOY]
    assert vigentes(NIF, HOY)[1] == certificado(2, caduca_en=HOY)


def test_actualizar_pide_el_registro_y_guarda_lo_que_trae(tmp_db, monkeypatch):
    pedidas = []

    def get(url, **opciones):
        pedidas.append((url, opciones["headers"], opciones["timeout"]))
        respuesta = requests.Response()
        respuesta.status_code = 200
        # Sin «charset» en la cabecera, `requests` lo leería en latin-1 y «BÁSICA» no casaría.
        respuesta.headers["Content-Type"] = "text/html"
        respuesta._content = pagina(fila(systemCategory="BÁSICA")).encode()
        return respuesta

    monkeypatch.setattr(registro_ens.requests, "get", get)
    assert registro_ens.actualizar() == 1
    ((url, cabeceras, espera),) = pedidas
    assert url.startswith("https://gobernanza.ccn-cert.cni.es/")
    assert cabeceras == {"User-Agent": USER_AGENT}
    assert espera
    (uno,) = vigentes(NIF, HOY)
    assert uno.categoria == "BASICA"


def test_el_paso_corre_una_vez_por_semana_y_si_falla_lo_reintenta(tmp_db, monkeypatch):
    pasadas = []

    def actualizar():
        pasadas.append(1)
        if len(pasadas) == 1:
            raise LecturaIncompletaError("a medias")
        return 1

    monkeypatch.setattr(registro_ens, "actualizar", actualizar)
    with pytest.raises(LecturaIncompletaError):
        _run_registro_ens()
    assert [_run_registro_ens(), _run_registro_ens()] == ["ok", "skipped"]
    assert len(pasadas) == 2
