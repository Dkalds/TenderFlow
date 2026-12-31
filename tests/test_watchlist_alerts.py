"""``pending_digests`` contra Postgres: lo que encola el despachador y lo que envía el resumen."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.database import connect
from db.email_supresion import registrar_incidencia
from db.events import append_domain_event, entregas_registradas, envios_por_correo
from scheduler import pipeline_pasos_impl
from scheduler.jobs.event_dispatch import (
    ResultadoDespacho,
    _digest_de_watchlist,
    dispatch_pending,
)
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from scheduler.watchlist_alerts import send_pending_digests
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture
def envio() -> Iterator[MagicMock]:
    """El correo de producto, que sale siempre. ``notify`` es el de operación: no se usa."""
    with (
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as enviar,
        patch("scheduler.watchlist_alerts.notify") as operacion,
    ):
        yield enviar
    operacion.assert_not_called()


def _entrada(email: str = "dest@example.com", cpv: str = "48", *, frequency: str = "daily") -> int:
    return insertar(
        "watchlist_cpv",
        user_key="uk",
        cpv_prefix=cpv,
        email=email,
        frequency=frequency,
        created_at="2024-01-01",
    )


def _encolar(correo: str, *, dias: int | None = None, **campos: Any) -> None:
    """Una coincidencia de hace ``dias``; sin ellos, de 2024."""
    hace = datetime.now(UTC) - timedelta(days=dias or 0)
    fila = {
        "entry_id": 1,
        "licitacion_id": f"LIC-{correo}",
        "frequency": "daily",
        "matched_at": hace.isoformat() if dias else "2024-01-01",
        **campos,
    }
    insertar("pending_digests", user_key="uk", recipient_email=correo, **fila)


def test_el_despachador_encola_con_el_correo_de_la_entrada_y_repetir_no_duplica() -> None:
    entrada = {"entry_id": _entrada("u@example.com"), "cpv_prefix": "48", "matches": ["LIC-1"]}
    evento = {"id": 1, "payload": {"total_matches": 1, "entries": [entrada]}}

    resultado = ResultadoDespacho()
    _digest_de_watchlist(evento, resultado)
    assert resultado.digest == 1
    _digest_de_watchlist(evento, resultado)

    with connect() as c:
        filas = c.execute(
            "SELECT recipient_email, frequency, licitacion_id FROM pending_digests"
        ).fetchall()
    assert [tuple(f) for f in filas] == [("u@example.com", "daily", "LIC-1")]


def test_un_aviso_inmediato_que_falla_se_reintenta_sin_repetir_los_que_salieron() -> None:
    """A una dirección suprimida no se le insiste: este evento no caduca nunca."""
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["s@x.com"])
    uno, dos, rebotada = (
        _entrada(correo, frequency="immediate") for correo in ("a@x.com", "b@x.com", "s@x.com")
    )
    entradas = [
        {"entry_id": i, "cpv_prefix": "48", "matches": ["LIC-1"]} for i in (uno, dos, rebotada)
    ]
    datos = {"total_matches": 3, "entries": entradas}
    evento = append_domain_event("watchlist_match", uno, "watchlist_cpv", datos)

    with patch("scheduler.watchlist_alerts.notify", side_effect=["enviada", "fallida"]) as correo:
        primera = dispatch_pending()
        correo.side_effect = ["enviada"]
        segunda = dispatch_pending()

    assert (primera.correos, primera.correos_fallidos, primera.fallidos) == (1, 1, 1)
    assert (segunda.correos, segunda.correos_fallidos, segunda.procesados) == (1, 0, 1)
    assert [c.kwargs["to_addr"] for c in correo.call_args_list] == ["a@x.com", "b@x.com", "b@x.com"]
    # La clave es la entrada: ni la dirección, ni algo que la ficha de una persona lea como suyo.
    assert entregas_registradas(evento, "digest") == {str(uno), str(dos)}
    assert envios_por_correo(uno, limit=5) == []


@pytest.mark.parametrize(
    ("frequency", "otra"), [("daily", "weekly"), ("weekly", "daily"), ("immediate", "daily")]
)
def test_send_pending_digests_sends_and_marks_sent(
    envio: MagicMock, frequency: str, otra: str
) -> None:
    """También las «inmediatas»: encolaban filas que ninguna frecuencia drenaba.

    Lo que espera a otra frecuencia ni sale ni manda un correo vacío.
    """
    _encolar("otra@example.com", frequency=otra)
    assert send_pending_digests(frequency) == 0
    envio.assert_not_called()
    _encolar("dest@example.com", entry_id=_entrada(), frequency=frequency)

    assert send_pending_digests(frequency) == 1

    envio.assert_called_once()
    correo = envio.call_args.kwargs
    assert correo["to_addr"] == "dest@example.com"
    assert "Outvey" in correo["subject"]
    assert "[INFO]" not in correo["subject"]
    assert "LIC-dest@example.com" in correo["texto"]
    with connect() as c:
        filas = c.execute("SELECT frequency, sent FROM pending_digests").fetchall()
    assert {tuple(f) for f in filas} == {(frequency, 1), (otra, 0)}


def test_lo_que_cierra_pronto_se_ve_aunque_su_regla_sea_la_ultima(envio: MagicMock) -> None:
    """El cupo del correo se reparte por regla: el asunto no anuncia lo que tapa."""
    for regla, cuantas, dias in ((1, 10, 40), (2, 10, 40), (3, 10, 40), (4, 1, 2)):
        entry_id = _entrada(cpv=f"4{regla}")
        limite = (hoy_peninsular() + timedelta(days=dias)).isoformat()
        for i in range(cuantas):
            lic = f"LIC-R{regla}-{i:02d}"
            sembrar_licitacion(lic, f"Servicio {lic}", estado="PUB", fecha_limite=limite)
            _encolar("dest@example.com", entry_id=entry_id, licitacion_id=lic)

    send_pending_digests("daily")

    assert "1 cierra esta semana" in envio.call_args.kwargs["subject"]
    assert "LIC-R4-00" in envio.call_args.kwargs["texto"]


@pytest.mark.parametrize("fallo", [False, RuntimeError("mensaje imposible")])
def test_un_resumen_que_falla_se_reintenta_y_los_demas_no_se_repiten(
    envio: MagicMock, fallo: bool | Exception
) -> None:
    """El que falla vuelve a la pasada siguiente solo, por la cola de las
    inmediatas: reabrir la ventana semanal daría otro resumen a los demás."""
    # Una coincidencia semanal puede llevar días esperando su primer intento.
    for correo in ("a@x.com", "b@x.com", "c@x.com"):
        _encolar(correo, frequency="weekly", dias=6)
    envio.side_effect = [True, fallo, True, True]

    assert send_pending_digests("weekly") == 2
    assert send_pending_digests("weekly") == 0
    assert send_pending_digests("immediate") == 1
    assert send_pending_digests("immediate") == 0

    intentados = [c.kwargs["to_addr"] for c in envio.call_args_list]
    assert intentados == ["a@x.com", "b@x.com", "c@x.com", "b@x.com"]


def test_si_el_proceso_muere_a_mitad_los_ya_enviados_no_se_repiten(envio: MagicMock) -> None:
    """La marca va justo tras cada envío, no al final de la pasada."""
    _encolar("a@x.com")
    _encolar("b@x.com")
    envio.side_effect = [True, KeyboardInterrupt, True]

    with pytest.raises(KeyboardInterrupt):
        send_pending_digests("daily")

    assert send_pending_digests("daily") == 1
    assert envio.call_args.kwargs["to_addr"] == "b@x.com"


def test_a_una_direccion_suprimida_no_se_le_reintenta_el_resumen(envio: MagicMock) -> None:
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["s@x.com"])
    _encolar("s@x.com")

    assert send_pending_digests("daily") == 0
    assert send_pending_digests("immediate") == 0
    envio.assert_not_called()


def test_un_resumen_que_no_sale_se_da_por_perdido_a_los_tres_dias(envio: MagicMock) -> None:
    """Un buzón imposible, o un entorno sin correo, no acumula filas para siempre."""
    _encolar("viejo@x.com", frequency="immediate", dias=4)
    _encolar("nuevo@x.com", frequency="immediate", dias=2)
    envio.return_value = False

    with pytest.raises(EnvioDeCorreoFallido, match="fallaron los 2"):
        send_pending_digests("immediate")
    assert envio.call_count == 2
    with pytest.raises(EnvioDeCorreoFallido):
        send_pending_digests("immediate")

    assert envio.call_count == 3
    assert envio.call_args.kwargs["to_addr"] == "nuevo@x.com"


def _cierre(*, hora_de_entrega: bool = True) -> dict[str, str]:
    """El paso ``digests`` del cierre, sin las fichas de pliego que pide de camino."""
    with (
        patch.object(pipeline_pasos_impl, "_es_ventana_de_entrega", return_value=hora_de_entrega),
        patch.object(pipeline_pasos_impl, "_pedir_fichas_del_resumen", return_value=[]),
        patch.object(pipeline_pasos_impl, "_pedir_fichas_del_radar"),
        patch.object(pipeline_pasos_impl, "_esperar_fichas_del_resumen"),
    ):
        return pipeline_pasos_impl._run_digests()


def test_si_no_sale_ningun_resumen_el_paso_falla_y_reintentar_no_repite_a_nadie(
    envio: MagicMock,
) -> None:
    """El diario roto no reabre su ventana: lo encolado después espera a mañana."""
    _encolar("a@x.com", dias=1)
    _encolar("b@x.com", dias=1, frequency="weekly")
    envio.return_value = False

    with pytest.raises(EnvioDeCorreoFallido, match="fallaron los 2"):
        _cierre()

    _encolar("a@x.com", dias=1, licitacion_id="LIC-DE-LUEGO")
    envio.reset_mock()
    envio.return_value = True
    assert _cierre()["daily"] == "skipped"
    assert _cierre()["immediate"] == "ok"

    assert sorted(c.kwargs["to_addr"] for c in envio.call_args_list) == ["a@x.com", "b@x.com"]
    assert not any("LIC-DE-LUEGO" in c.kwargs["texto"] for c in envio.call_args_list)


def test_un_resumen_que_no_se_compone_no_se_achaca_al_correo(envio: MagicMock) -> None:
    _encolar("a@x.com", dias=1, frequency="immediate")
    _encolar("b@x.com", dias=1)

    with (
        patch("services.email_digest.render_digest", side_effect=ValueError("bloque roto")),
        pytest.raises(EnvioDeCorreoFallido, match="2 al prepararse, sin llegar a enviarse"),
    ):
        _cierre()
    envio.assert_not_called()


def test_con_un_resumen_que_sale_el_paso_termina_bien(envio: MagicMock) -> None:
    _encolar("a@x.com", dias=1, frequency="immediate")
    _encolar("b@x.com", dias=1)
    envio.side_effect = [False, True]

    assert _cierre()["daily"] == "ok"
