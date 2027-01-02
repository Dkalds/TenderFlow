"""La ficha de la oportunidad lee las puntuaciones del acta y la fila propia se confirma por PATCH.

La confirmación llega al ledger con su actor, se lee de vuelta en la ficha, y un
PATCH que solo la lleva no toca la oportunidad (ni su versión).
"""

from __future__ import annotations

from typing import Any, NamedTuple, cast

import pytest

from db.database import connect
from db.repositories.documentos import TIPO_ACTA
from db.repositories.puntuaciones_acta import PuntuacionesActaRepository, PuntuacionNueva
from services.normalization import normalize_company
from services.puntuaciones_acta import EXTRACTION_VERSION
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    exigir,
    mover,
    sembrar_adjudicacion,
    sembrar_documento,
    sembrar_lote,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_LIC = "EXP-ESC-ACTA"
_ASAP = "ASAP GLOBAL SOLUTION S.L."
_ADELANTE = "ADELANTE SERVICIOS INFORMÁTICOS S.L."
_ASAP_N = normalize_company(_ASAP)
_ADELANTE_N = normalize_company(_ADELANTE)
_REF = {"lote_numero": "1", "licitador_normalizado": _ADELANTE_N}
_PUNTOS_MAX = {"Oferta económica": 65.0, "Informe técnico": 30.0}


class Oportunidad(NamedTuple):
    sesion: Sesion
    id: int

    def ver(self) -> Any:
        return exigir(self.sesion.get(f"/pursuits/{self.id}"))

    def mover(self, codigo: int = 200, **cambios: Any) -> Any:
        return mover(self.sesion, self.id, codigo, **cambios)


def _fila(documento_id: int, licitador: str, criterio: str | None, puntos: float) -> Any:
    return {
        "lote_numero": "1",
        "licitador_nombre": licitador,
        "licitador_normalizado": normalize_company(licitador),
        "criterio": criterio,
        "puntos": puntos,
        "puntos_max": criterio and _PUNTOS_MAX[criterio],
        "es_precio": criterio and criterio == "Oferta económica",
        "oferta": None,
        "excluida": False,
        "documento_id": documento_id,
        "pagina": 2,
        "cita": f"{licitador} {criterio or 'total'}",
    }


def _leer_acta(licitacion_id: str, documento_id: int) -> None:
    """La lectura del acta: un lote y dos licitadores."""
    filas = [
        _fila(documento_id, _ASAP, "Informe técnico", 30),
        _fila(documento_id, _ASAP, "Oferta económica", 65),
        _fila(documento_id, _ASAP, None, 100),
        _fila(documento_id, _ADELANTE, "Informe técnico", 28),
        _fila(documento_id, _ADELANTE, "Oferta económica", 44.54),
        _fila(documento_id, _ADELANTE, None, 72.54),
    ]
    PuntuacionesActaRepository().guardar(
        licitacion_id,
        status="ok",
        extraction_version=EXTRACTION_VERSION,
        model="modelo-de-prueba",
        documentos_leidos=1,
        error_detail=None,
        filas=cast("list[PuntuacionNueva]", filas),
    )


@pytest.fixture
def sesion(client) -> Sesion:
    return abrir_sesion("fila-acta@example.com", client)


def _abrir(sesion: Sesion, licitacion_id: str = _LIC) -> Oportunidad:
    sembrar_licitacion(licitacion_id, "Soporte y mantenimiento")
    return Oportunidad(sesion, abrir_oportunidad(sesion, licitacion_id)["id"])


@pytest.fixture
def pursuit(sesion: Sesion) -> Oportunidad:
    """Una oportunidad con el acta de su expediente ya leída."""
    abierta = _abrir(sesion)
    sembrar_adjudicacion(_LIC, _ASAP, importe_adjudicado=100_000.0)
    _leer_acta(_LIC, sembrar_documento(_LIC, tipo=TIPO_ACTA))
    return abierta


def _lote_1(detalle: dict[str, Any]) -> Any:
    puntuaciones = detalle["adjudicacion"]["puntuaciones"]
    assert puntuaciones["estado"] == "ok"
    return puntuaciones["lotes"][0]


def _licitador(lote: dict[str, Any], indice: int | None) -> str:
    assert indice is not None
    return str(lote["filas"][indice]["licitador_normalizado"])


def test_patch_fila_acta_anota_el_ledger_y_se_lee_confirmada(pursuit):
    # Antes de confirmar: el adjudicatario publicado es la ganadora y no hay propuesta
    # (el nombre de la organización no casa con ningún licitador).
    antes = _lote_1(pursuit.ver())
    assert _licitador(antes, antes["fila_ganadora"]) == _ASAP_N
    assert antes["ganadora_es_mayor_puntuacion"] is False
    assert antes["fila_propia"] is None
    assert antes["fila_propia_confirmada"] is False
    assert antes["diferencia"] == []

    lote = _lote_1(pursuit.mover(fila_acta=_REF))
    assert lote["fila_propia_confirmada"] is True
    assert _licitador(lote, lote["fila_propia"]) == _ADELANTE_N
    # Se perdió casi todo en la oferta económica (-20,46 de 65) y poco en lo técnico (-2).
    assert lote["motivo_sugerido"] == "precio"
    por_criterio = {d["criterio"]: d for d in lote["diferencia"]}
    assert por_criterio["Oferta económica"]["diferencia"] == -20.46
    assert por_criterio[None]["diferencia"] == -27.46

    # Queda en el ledger con quien la confirmó, y se lee igual en un GET posterior.
    detalle = pursuit.ver()
    [evento] = [e for e in detalle["events"] if e["event_type"] == "fila_acta_confirmada"]
    assert evento["payload"] == _REF
    assert evento["actor_user_id"] == pursuit.sesion.user_id
    assert _lote_1(detalle)["fila_propia_confirmada"] is True

    # Una confirmación posterior del mismo lote manda sobre la anterior.
    lote = _lote_1(pursuit.mover(fila_acta={**_REF, "licitador_normalizado": _ASAP_N}))
    assert _licitador(lote, lote["fila_propia"]) == _ASAP_N
    assert lote["diferencia"] == []
    assert lote["motivo_sugerido"] is None


@pytest.mark.parametrize(
    "cambio", [{"licitador_normalizado": "NADIE S.L."}, {"lote_numero": "7"}], ids=str
)
def test_patch_fila_acta_inexistente_es_422(pursuit, cambio):
    antes = pursuit.ver()

    error = pursuit.mover(422, fila_acta={**_REF, **cambio}, next_action="Llamar al órgano")
    assert "acta" in error["detail"]

    # Y no se aplicó nada, tampoco lo otro que iba en el mismo PATCH.
    despues = pursuit.ver()
    assert despues["version"] == antes["version"]
    assert despues["next_action"] is None
    assert despues["events"] == antes["events"]


def test_patch_solo_fila_acta_no_sube_la_version(pursuit):
    version = pursuit.ver()["version"]

    solo_la_fila = pursuit.mover(fila_acta=_REF)
    assert solo_la_fila["version"] == version
    tipos = [e["event_type"] for e in solo_la_fila["events"]]
    assert "pursuit.updated" not in tipos
    assert tipos.count("fila_acta_confirmada") == 1

    # Con otro cambio en el mismo PATCH sí hay actualización, y la fila no pasa por las columnas.
    con_cambio = pursuit.mover(fila_acta=_REF, next_action="Pedir vista del expediente")
    assert con_cambio["version"] == version + 1
    assert con_cambio["next_action"] == "Pedir vista del expediente"
    assert _lote_1(con_cambio)["fila_propia_confirmada"] is True


def test_repetir_el_patch_con_la_misma_clave_no_anota_otra_fila(pursuit):
    # Solo la fila, y la fila con otro cambio: en los dos caminos un reintento no duplica.
    for clave, cuerpo in (
        ("reintento-solo-fila", {"fila_acta": _REF}),
        ("reintento-con-cambio", {"fila_acta": _REF, "next_action": "Pedir vista"}),
    ):
        for _ in range(2):
            exigir(
                pursuit.sesion.client.patch(
                    f"/api/v1/pursuits/{pursuit.id}",
                    json=cuerpo,
                    headers={**pursuit.sesion.cab, "X-Idempotency-Key": clave},
                )
            )

    tipos = [e["event_type"] for e in pursuit.ver()["events"]]
    assert tipos.count("fila_acta_confirmada") == 2
    assert tipos.count("pursuit.updated") == 1


def test_con_lote_la_fecha_publicada_es_la_de_ese_lote(sesion):
    pursuit = _abrir(sesion)
    for numero, fecha in (("1", "2026-03-01"), ("2", "2026-06-15")):
        lote_id = sembrar_lote(_LIC, numero)
        sembrar_adjudicacion(_LIC, _ASAP, lote_id=lote_id, fecha_adjudicacion=fecha)

    # Del expediente entero, la última; de un lote, la suya.
    assert pursuit.ver()["adjudicacion"]["fecha_adjudicacion"] == "2026-06-15"
    with connect() as c:
        c.execute("UPDATE pursuits SET lote_numero = '1' WHERE id = %s", (pursuit.id,))
    assert pursuit.ver()["adjudicacion"]["fecha_adjudicacion"] == "2026-03-01"


def test_la_ficha_distingue_acta_sin_leer_de_expediente_sin_acta(sesion):
    pendiente = _abrir(sesion, "EXP-ESC-ACTA-PENDIENTE")
    sin_acta = _abrir(sesion, "EXP-ESC-SIN-ACTA")
    sembrar_documento("EXP-ESC-ACTA-PENDIENTE", tipo=TIPO_ACTA)
    for licitacion_id in ("EXP-ESC-ACTA-PENDIENTE", "EXP-ESC-SIN-ACTA"):
        sembrar_adjudicacion(licitacion_id, _ASAP)

    con_acta = pendiente.ver()["adjudicacion"]["puntuaciones"]
    assert con_acta == {"estado": "pendiente", "lotes": []}
    assert sin_acta.ver()["adjudicacion"]["puntuaciones"] is None
