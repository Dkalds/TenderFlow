"""El digest de watchlist es un correo de producto, no una alerta de operación.

Funciones puras de ``services/email_digest.py``: sin SMTP ni base de datos.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from services.email_digest import (
    BloqueDigest,
    asunto_digest,
    cierra_pronto,
    enlace_ficha,
    enlaces_de_triaje,
    etiqueta_de_regla,
    primero_lo_que_cierra,
    render_digest,
    token_de_baja,
    url_de_baja_alertas,
    verificar_token_de_baja,
)
from shared.dates import hoy_peninsular

_LIC = {
    "id_externo": "PA-S 2026/000058",
    "titulo": "Implantación de SAP S/4HANA <corporativo>",
    "organo_contratacion": "Ayuntamiento de Prueba",
    "importe": 250000.0,
    "fecha_limite": "2026-10-15T12:00:00+00:00",
    "ccaa": "Madrid",
    "tecnologia": "SAP",
    "url": "https://contrataciondelestado.es/x",
}


def test_etiqueta_prefiere_el_nombre_de_la_regla() -> None:
    assert (
        etiqueta_de_regla(nombre="SAP Madrid", keyword="sap", cpv=None, min_importe=None, ccaa=None)
        == "SAP Madrid"
    )


def test_etiqueta_sin_nombre_describe_los_criterios() -> None:
    etiqueta = etiqueta_de_regla(
        nombre=None, keyword="sap", cpv="72", min_importe=100000, ccaa="Madrid"
    )
    assert "«sap»" in etiqueta
    assert "CPV 72" in etiqueta
    assert "100.000 €" in etiqueta
    assert "Madrid" in etiqueta


def test_asunto_sin_prefijo_de_severidad() -> None:
    asunto = asunto_digest("daily", 3)
    assert asunto.startswith("TenderFlow")
    assert "[INFO]" not in asunto
    assert "3 licitaciones nuevas de hoy" in asunto
    assert "1 licitación nueva" in asunto_digest("immediate", 1)


def _que_cierra_en(dias: int) -> dict[str, object]:
    return {**_LIC, "id_externo": f"D{dias}", "fecha_limite": _en(dias)}


def _en(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


@pytest.mark.parametrize(
    ("dias", "coletilla"),
    [
        (-1, "(ya cerrada)"),
        (0, "(cierra hoy)"),
        (1, "(cierra en 1 día)"),
        (7, "(cierra en 7 días)"),
    ],
)
def test_el_correo_dice_cuanto_queda(dias: int, coletilla: str) -> None:
    texto, _ = render_digest(
        bloques=[BloqueDigest(etiqueta="r", licitaciones=[_que_cierra_en(dias)])],
        frecuencia="daily",
        base_url=None,
        baja_url=None,
    )
    assert f"fecha límite {_en(dias)} {coletilla}" in texto


def test_lo_que_cierra_pronto_va_delante_y_en_el_asunto() -> None:
    sin_fecha = {**_LIC, "id_externo": "S", "fecha_limite": None}
    lics = [_que_cierra_en(30), sin_fecha, _que_cierra_en(5), _que_cierra_en(-2), _que_cierra_en(0)]
    orden = [lic["id_externo"] for lic in primero_lo_que_cierra(lics)]
    assert orden == ["D0", "D5", "D30", "S", "D-2"]
    assert asunto_digest("daily", 5, urgentes=2).endswith("de hoy · 2 cierran esta semana")
    assert asunto_digest("daily", 5, urgentes=1).endswith("· 1 cierra esta semana")


def test_cierre_intradia_del_correo_y_la_alerta(monkeypatch: pytest.MonkeyPatch) -> None:
    class Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 7, 14, 23, 30, tzinfo=UTC)

    monkeypatch.setattr("shared.dates.datetime", Reloj)
    cerrada = {**_LIC, "fecha_limite": "2026-07-14T23:30:00Z"}
    abierta = {**_LIC, "fecha_limite": "2026-07-15T00:00:00Z"}
    assert not cierra_pronto(cerrada)
    assert cierra_pronto(abierta)
    orden = primero_lo_que_cierra([cerrada, abierta])
    assert orden == [abierta, cerrada]
    for cuerpo in render_digest(
        bloques=[BloqueDigest(etiqueta="r", licitaciones=orden)],
        frecuencia="daily",
        base_url=None,
        baja_url=None,
    ):
        assert "2026-07-15 a las 01:30 (hora peninsular) (ya cerrada)" in cuerpo
        assert "2026-07-15 a las 02:00 (hora peninsular) (cierra hoy)" in cuerpo


def test_enlace_ficha_apunta_a_la_consola_cuando_hay_sitio() -> None:
    assert (
        enlace_ficha(_LIC, "https://app.example")
        == "https://app.example/detalle?lic=PA-S%202026%2F000058"
    )
    assert enlace_ficha(_LIC, None) == "https://contrataciondelestado.es/x"


def test_render_incluye_datos_y_escapa_html() -> None:
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="SAP Madrid", licitaciones=[_LIC])],
        frecuencia="daily",
        base_url="https://app.example",
        baja_url="https://app.example/api/v1/watchlist/rules/baja?k=abc&t=kid.sig",
    )
    assert "Implantación de SAP S/4HANA <corporativo>" in texto
    assert "Ayuntamiento de Prueba" in texto
    # Sin `importe_tipo` la base no se sabe (ADR-032): no se enseña la cifra.
    assert "base desconocida" in texto
    assert "250.000 €" not in texto
    assert "2026-10-15" in texto
    assert "https://app.example/detalle?lic=PA-S%202026%2F000058" in texto
    assert "Dejar de recibir estos correos" in texto
    # El título con `<corporativo>` no puede llegar al HTML sin escapar.
    assert "&lt;corporativo&gt;" in html
    assert "<corporativo>" not in html
    assert 'href="https://app.example/detalle?lic=PA-S%202026%2F000058"' in html
    assert "k=abc&amp;t=kid.sig" in html


def test_render_recorta_por_bloque_y_declara_el_resto() -> None:
    lics = [{**_LIC, "id_externo": f"L-{i}", "titulo": f"Licitación {i}"} for i in range(12)]
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="Todo", licitaciones=lics)],
        frecuencia="weekly",
        base_url=None,
        baja_url=None,
    )
    assert "Licitación 9" in texto
    assert "Licitación 10" not in texto
    assert "y 2 más" in texto
    assert "y 2 más" in html


def test_token_de_baja_verifica_y_rechaza_manipulaciones() -> None:
    token = token_de_baja("clave-de-prueba-a")
    assert token is not None
    assert verificar_token_de_baja("clave-de-prueba-a", token)
    assert not verificar_token_de_baja("clave-de-prueba-b", token)
    assert not verificar_token_de_baja("clave-de-prueba-a", token + "x")
    assert token_de_baja("") is None


def test_url_de_baja_lleva_user_key_y_firma() -> None:
    url = url_de_baja_alertas("clave-de-prueba-a", "https://app.example")
    assert url is not None
    assert url.startswith("https://app.example/api/v1/watchlist/rules/baja?")
    assert "k=clave-de-prueba-a" in url
    assert "t=" in url
    assert url_de_baja_alertas("clave-de-prueba-a", None) is None


def test_triaje_abre_la_ficha_con_la_intencion_y_no_actua_solo() -> None:
    """Los dos enlaces van a la ficha de la consola, que pide confirmar: un
    escáner de correo que visite la URL no crea ni descarta nada."""
    enlaces = enlaces_de_triaje(_LIC, "https://app.example")
    assert enlaces == (
        "https://app.example/detalle?lic=PA-S%202026%2F000058&desde=resumen&intencion=interesa",
        "https://app.example/detalle?lic=PA-S%202026%2F000058&desde=resumen&intencion=descartar",
    )
    assert enlaces_de_triaje(_LIC, None) is None
    assert enlaces_de_triaje({"titulo": "sin id"}, "https://app.example") is None


def test_los_avisos_no_llevan_triaje() -> None:
    """Un aviso es sobre algo que la persona ya sigue: no hay nada que triar."""
    texto, html = render_digest(
        bloques=[
            BloqueDigest(etiqueta="Plazo ampliado", es_aviso=True, licitaciones=[_LIC]),
        ],
        frecuencia="daily",
        base_url="https://app.example",
        baja_url=None,
    )
    assert "Abrir oportunidad" not in texto and "Descartar" not in texto
    assert "Abrir oportunidad" not in html
    # Sin licitaciones de una regla no hay nada que revisar en el Radar.
    assert "/radar" not in texto and "/radar" not in html
    assert "Abrir la ficha" in html
