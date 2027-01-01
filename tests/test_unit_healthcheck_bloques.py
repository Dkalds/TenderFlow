"""Qué hace el informe del healthcheck con lo que mide cada bloque, sin BD.

Las consultas se prueban contra Postgres en ``test_healthcheck.py`` (errores de
frontend, sombra de fecha), ``test_documentos_repository.py`` (pliegos sin
trocear) y ``test_documentos_plataforma.py`` (TED esperando PLACSP).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scheduler import healthcheck

_CONSULTAS = {
    "errores_de_frontend": "scheduler.healthcheck.errores_activos",
    "ted_esperando_placsp": "db.repositories.dedupe.ted_esperando_placsp",
    "pliegos_sin_trocear": "db.repositories.documentos.DocumentosRepository.abiertos_sin_trocear",
    "sombra_fecha": "db.healthcheck.licitaciones_sin_sombra_fecha",
}


def _incorporar(
    bloque: str, medido: Any, conexion: MagicMock | None = None
) -> tuple[list[str], bool, dict[str, object], MagicMock]:
    """``(avisos, check en verde, info, consulta)`` de un bloque que mide ``medido``."""
    checks: list[dict[str, Any]] = []
    avisos: list[str] = []
    info: dict[str, object] = {}
    previos = (conexion or MagicMock(),) if bloque == "sombra_fecha" else ()
    ajustes = {"horas": 24, "min_ocurrencias": 2} if bloque == "errores_de_frontend" else {}
    efecto = "side_effect" if isinstance(medido, Exception) else "return_value"
    with patch(_CONSULTAS[bloque], **{efecto: medido}) as consulta:
        getattr(healthcheck, f"_incorporar_{bloque}")(*previos, checks, avisos, info, **ajustes)
    (check,) = checks
    assert (
        check["name"]
        == {
            "errores_de_frontend": "client_errors_sin_actividad",
            "ted_esperando_placsp": "ted_con_expediente_placsp",
            "pliegos_sin_trocear": "pliegos_abiertos_buscables",
            "sombra_fecha": "sombra_fecha_extraccion",
        }[bloque]
    )
    return avisos, check["ok"], info, consulta


@pytest.mark.parametrize(
    ("bloque", "medido", "info"),
    [
        (
            "errores_de_frontend",
            (0, []),
            {"client_errors": {"ventana_horas": 24, "activos": 0, "top": []}},
        ),
        ("ted_esperando_placsp", [], {}),
        ("pliegos_sin_trocear", 0, {}),
        ("sombra_fecha", (0, None), {}),
    ],
)
def test_sin_nada_que_avisar_el_check_pasa(
    bloque: str, medido: Any, info: dict[str, object]
) -> None:
    assert _incorporar(bloque, medido)[:3] == ([], True, info)


@pytest.mark.parametrize(
    ("bloque", "aviso", "clave"),
    [
        ("errores_de_frontend", "client_errors_no_medido", "client_errors_error"),
        ("ted_esperando_placsp", "ted_esperando_placsp_no_medido", "ted_esperando_placsp_error"),
        ("pliegos_sin_trocear", "pliegos_sin_trocear_no_medido", "pliegos_sin_trocear_error"),
        ("sombra_fecha", "sombra_fecha_no_medida", "sombra_fecha_error"),
    ],
)
def test_no_poder_medirlo_avisa_y_no_tumba_el_informe(bloque: str, aviso: str, clave: str) -> None:
    """«No lo pude medir» es un aviso, no un check fallido ni una caída."""
    conexion = MagicMock()
    avisos, ok, info, _ = _incorporar(bloque, RuntimeError("BD caída"), conexion)

    assert (avisos, ok) == ([aviso], True)
    assert "BD caída" in str(info[clave])
    if bloque == "sombra_fecha":  # comparte transacción con lo que viene detrás
        conexion.rollback.assert_called_once()


@pytest.mark.parametrize(
    ("ruta", "pantalla"),
    [
        ("/mi-empresa/equipo", "/mi-empresa/equipo"),
        ("/detalle/PLACSP-123", "/detalle/…"),
        # Un admin copia el informe y lo pega: ni un segmento raro ni media orden.
        ("/a/##[error]x/b", "/a/…/b"),
        ("", "?"),
    ],
)
def test_un_error_de_frontend_que_se_repite_degrada_y_dice_en_que_pantalla(
    ruta: str, pantalla: str
) -> None:
    error = {"mensaje": "TypeError: lo escribe el navegador", "ruta": ruta, "ocurrencias": 12}
    avisos, ok, info, consulta = _incorporar("errores_de_frontend", (3, [error]))

    assert (avisos, ok) == (["client_errors_activos:3"], False)
    assert consulta.call_args.kwargs["min_ocurrencias"] == 2
    assert info == {
        "client_errors": {
            "ventana_horas": 24,
            "activos": 3,
            "top": [{"ruta": pantalla, "ocurrencias": 12}],
        },
        # Plano: el correo de alerta descarta los valores que no lo son.
        "client_errors_top": f"{pantalla} · 12 veces",
    }


def test_los_pliegos_abiertos_sin_trocear_degradan() -> None:
    assert _incorporar("pliegos_sin_trocear", 1777)[:2] == (["pliegos_sin_trocear:1777"], False)


def test_las_licitaciones_sin_sombra_de_fecha_degradan_con_un_ejemplo() -> None:
    avisos, ok, info, _ = _incorporar("sombra_fecha", (701, "placsp:1"))

    assert (avisos, ok) == (["licitaciones_sin_sombra_fecha:701"], False)
    assert info["licitaciones_sin_sombra_fecha_ejemplo"] == "placsp:1"


def _ted(id_externo: str, fecha: str, *, en_bd: bool = False) -> dict[str, Any]:
    return {"id_externo": id_externo, "fecha_publicacion": fecha, "en_bd": en_bd}


def test_un_ted_sin_su_expediente_en_bd_degrada_y_da_el_reproceso_a_lanzar() -> None:
    hasta = datetime.now(UTC).strftime("%Y-%m")
    avisos, ok, info, _ = _incorporar(
        "ted_esperando_placsp",
        [_ted("ted:760321-2026", "2026-11-02"), _ted("ted:759105-2026", "2026-10-30")],
    )

    assert (avisos, ok) == (["ted_esperando_placsp:2"], False)
    assert info["ted_esperando_placsp"] == "ted:760321-2026, ted:759105-2026"
    # Desde el mes anterior al aviso más antiguo: PLACSP publica antes que TED.
    assert info["ted_esperando_placsp_reproceso"] == (
        f"python -m scraper.reproceso_ted --desde 2026-09 --hasta {hasta} --aplicar"
    )


def test_un_ted_de_enero_pide_desde_diciembre_del_ano_anterior() -> None:
    _, _, info, _ = _incorporar("ted_esperando_placsp", [_ted("ted:1-2027", "2027-01-15")])
    assert "--desde 2026-12 " in str(info["ted_esperando_placsp_reproceso"])


def test_un_ted_con_el_expediente_en_bd_sin_emparejar_no_manda_al_reproceso() -> None:
    """El reproceso se lo saltaría: ya está en la BD."""
    avisos, ok, info, _ = _incorporar(
        "ted_esperando_placsp", [_ted("ted:1-2026", "2026-11-02", en_bd=True)]
    )
    assert (avisos, ok) == (["ted_placsp_sin_emparejar:1"], False)
    assert info == {"ted_placsp_sin_emparejar": "ted:1-2026"}


@pytest.mark.parametrize(
    ("bloque", "nada", "horas"),
    [("errores_de_frontend", (0, []), 24), ("ted_esperando_placsp", [], 72)],
)
def test_la_ventana_se_pide_en_utc_y_hacia_atras(bloque: str, nada: Any, horas: int) -> None:
    llamada = _incorporar(bloque, nada)[3].call_args
    corte = llamada.kwargs["desde"] if llamada.kwargs else llamada.args[0]

    esperado = datetime.now(UTC) - timedelta(hours=horas)
    assert abs((datetime.fromisoformat(corte) - esperado).total_seconds()) < 60
    # El mismo formato que las columnas con las que se compara, que son texto.
    assert corte.endswith("+00:00")
