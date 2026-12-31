"""El healthcheck se guarda y la consola lo lee: ``/admin/avisos`` y ``/admin/base-datos``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from db import registros_mantenimiento as registros
from db.database import connect
from observability import alerts, notify, ops_events
from scheduler import healthcheck
from tests.usuarios import autenticado_como, principal_de_sesion

AVISOS = "/api/v1/admin/avisos"
BASE_DATOS = "/api/v1/admin/base-datos"


@pytest.fixture()
def admin(client):
    with autenticado_como(principal_de_sesion(1, is_admin=True)):
        yield client


def _resultado(hora: str, *avisos: str, errores: tuple[str, ...] = (), **info: Any) -> dict:
    return {
        "status": "critical" if errores else "degraded" if avisos else "healthy",
        "checked_at": f"2026-12-30T{hora}:00+00:00",
        "warnings": list(avisos),
        "errors": list(errores),
        "info": info,
    }


@pytest.mark.parametrize("ruta", [AVISOS, BASE_DATOS])
def test_solo_la_ve_un_administrador(client, ruta):
    with autenticado_como(principal_de_sesion(2)):
        assert client.get(ruta).status_code == 403


def test_sin_ningun_chequeo_no_se_dice_que_todo_va_bien(admin):
    assert admin.get(AVISOS).json() == {"chequeo": None, "enviados": [], "ventana_dias": 7}


def test_un_aviso_que_sigue_conserva_su_fecha_y_lo_arreglado_desaparece(admin):
    healthcheck.guardar(
        _resultado("06:00", "dlq_above_threshold:53", "writers_high:1", errores=("schema_behind",))
    )
    healthcheck.guardar(
        _resultado(
            "12:00",
            "fuente_atrasada:ted",
            "dlq_above_threshold:57",
            errores=("last_run_failed:a1b2c3d4e5f6",),
            medicion_error="UndefinedColumn",
        )
    )
    healthcheck.guardar(
        _resultado(
            "18:00",
            "fuente_atrasada:ted",
            "dlq_above_threshold:60",
            errores=("last_run_failed:0f0f0f0f0f0f",),
        )
    )

    chequeo = admin.get(AVISOS).json()["chequeo"]

    assert (chequeo["estado"], chequeo["viejo"], chequeo["parcial"]) == ("critical", False, False)
    assert [(a["codigo"], a["gravedad"], a["desde"][11:16]) for a in chequeo["avisos"]] == [
        ("last_run_failed", "critica", "12:00"),
        ("dlq_above_threshold", "importante", "06:00"),
        ("fuente_atrasada", "importante", "12:00"),
    ]
    dlq = chequeo["avisos"][1]
    assert dlq["titulo"].endswith(": 60")
    assert dlq["enlace"] == "/ops?vista=ejecuciones"


def test_dice_si_el_chequeo_quedo_a_medias_y_si_es_viejo(admin):
    healthcheck.guardar(
        _resultado("06:00", errores=("schema_behind",), medicion_error="UndefinedColumn")
    )
    with connect() as c:
        c.execute(
            "UPDATE registros_mantenimiento SET registrado_at = %s WHERE tipo = %s",
            (datetime.now(UTC) - timedelta(hours=11), registros.CHEQUEO),
        )

    chequeo = admin.get(AVISOS).json()["chequeo"]

    assert (chequeo["parcial"], chequeo["viejo"]) == (True, True)


def test_no_guarda_nada_del_detalle_del_informe(admin):
    healthcheck.guardar(_resultado("06:00", "jobs_atascados:2", jobs_atascados="ficha de Ana"))
    registro = registros.leer(registros.CHEQUEO, registros.ULTIMA)
    assert registro is not None
    assert registro.datos == {
        "estado": "degraded",
        "parcial": False,
        "avisos": [
            {
                "clave": "jobs_atascados",
                "cifra": "2",
                "desde": "2026-12-30T06:00:00+00:00",
                "critico": False,
            }
        ],
        "desde": {"jobs_atascados": "2026-12-30T06:00:00+00:00"},
    }


@pytest.mark.parametrize(
    ("a_medias", "sigue_desde"),
    [
        ({"avisos": ("fuentes_frescura_no_medida",)}, "06:00"),
        ({"medicion_error": "UndefinedColumn"}, "06:00"),
        # Medido y ausente: se arregló, y si vuelve es otro fallo.
        ({}, "18:00"),
    ],
    ids=["una-sin-medir", "chequeo-parcial", "arreglado"],
)
def test_un_chequeo_que_no_pudo_medirlo_no_reinicia_el_desde(admin, a_medias, sigue_desde):
    healthcheck.guardar(_resultado("06:00", "fuente_atrasada:ted"))
    healthcheck.guardar(_resultado("12:00", *a_medias.pop("avisos", ()), **a_medias))
    healthcheck.guardar(_resultado("18:00", "fuente_atrasada:ted"))

    [aviso] = admin.get(AVISOS).json()["chequeo"]["avisos"]

    assert aviso["desde"][11:16] == sigue_desde


def test_una_fuente_que_ademas_se_atrasa_no_olvida_desde_cuando_no_trae_nada(admin):
    """De una fuente atrasada no se mide si su dato es viejo: no mirarlo no es arreglarlo."""
    healthcheck.guardar(_resultado("06:00", "fuente_sin_datos_nuevos:placsp"))
    healthcheck.guardar(_resultado("12:00", "fuente_atrasada:placsp"))
    healthcheck.guardar(_resultado("18:00", "fuente_sin_datos_nuevos:placsp"))

    [aviso] = admin.get(AVISOS).json()["chequeo"]["avisos"]

    assert aviso["desde"][11:16] == "06:00"


def test_lo_que_el_correo_ya_calla_sigue_saliendo_mientras_falle(admin):
    healthcheck.guardar(
        _resultado(
            "06:00",
            fuentes_frescura={
                "atrasadas_ya_avisadas": ["ted"],
                "lotes_interrumpidos_ya_avisados": ["bulk_202611"],
            },
        )
    )

    avisos = admin.get(AVISOS).json()["chequeo"]["avisos"]

    assert {a["codigo"] for a in avisos} == {"fuente_atrasada", "lote_interrumpido"}


def test_si_no_se_puede_guardar_el_vigilante_sigue(tmp_db, monkeypatch):
    latidos: list[str] = []
    log = MagicMock()
    monkeypatch.setattr(healthcheck, "run_check", lambda: _resultado("06:00"))
    monkeypatch.setattr(healthcheck, "enviar_latido", lambda r: latidos.append(r["status"]))
    monkeypatch.setattr(healthcheck, "log", log)
    monkeypatch.setattr(
        registros, "registrar", MagicMock(side_effect=RuntimeError("no existe la tabla"))
    )

    healthcheck.comprobar_y_alertar()

    assert latidos == ["healthy"]
    assert [c.kwargs["que"] for c in log.warning.call_args_list] == ["chequeo", "tamano"]


def test_lo_avisado_por_correo_sale_sin_su_cuerpo(admin, monkeypatch):
    monkeypatch.setattr(alerts, "_send_smtp", lambda *_a, **_k: True)
    notify("error", "Falló la carga", "detalle que no debe salir")
    ops_events.flush_events()

    respuesta = admin.get(AVISOS)

    assert "detalle que no debe salir" not in respuesta.text
    [aviso] = respuesta.json()["enviados"]
    assert (aviso["titulo"], aviso["nivel"], aviso["veces"], aviso["correo"]) == (
        "Falló la carga",
        "error",
        1,
        "enviado",
    )


def test_el_tamano_de_la_base_se_compara_con_la_foto_que_guarda_el_chequeo(admin):
    healthcheck.guardar(_resultado("06:00"))
    hoy = datetime.now(UTC).date()
    foto = registros.leer(registros.TAMANO_BASE, hoy.isoformat())
    assert foto is not None
    datos: dict[str, Any] = foto.datos
    registros.registrar(
        registros.TAMANO_BASE,
        (hoy - timedelta(days=8)).isoformat(),
        ok=True,
        datos={"total": 1, "tablas": {nombre: 0 for nombre in datos["tablas"]}},
    )

    base = admin.get(BASE_DATOS).json()

    assert base["foto_7d"] == (hoy - timedelta(days=8)).isoformat()
    assert base["crece_7d"] == base["total"] - 1
    assert (base["foto_30d"], base["crece_30d"]) == (None, None)
    tamanos = [t["bytes"] for t in base["tablas"]]
    assert len(tamanos) == 12
    assert tamanos == sorted(tamanos, reverse=True)
