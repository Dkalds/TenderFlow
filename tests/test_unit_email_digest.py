"""El digest de watchlist es un correo de producto, no una alerta de operación."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from html import unescape
from unittest.mock import patch

import pytest

from services.email_digest import (
    BloqueDigest,
    asunto_digest,
    cierra_pronto,
    enlace_ficha,
    enlaces_de_triaje,
    etiqueta_de_regla,
    marca_de_correo,
    primero_lo_que_cierra,
    render_digest,
    render_evento,
    token_de_baja,
    url_de_baja_alertas,
    verificar_token_de_baja,
)
from shared.dates import hoy_peninsular

_SITIO = "https://app.example"
_FICHA = f"{_SITIO}/detalle?lic=PA-S%202026%2F000058"
_CLAVE = "clave-de-prueba-a"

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


@pytest.mark.parametrize(
    ("nombre", "etiqueta"),
    [("SAP Madrid", "SAP Madrid"), (None, "«sap» · CPV 72 · ≥ 100.000 € · Madrid")],
)
def test_la_etiqueta_es_el_nombre_de_la_regla_o_sus_criterios(
    nombre: str | None, etiqueta: str
) -> None:
    assert (
        etiqueta_de_regla(nombre=nombre, keyword="sap", cpv="72", min_importe=100000, ccaa="Madrid")
        == etiqueta
    )


def test_asunto_sin_prefijo_de_severidad() -> None:
    asunto = asunto_digest("daily", 3)
    assert asunto.startswith("Outvey")
    assert "[INFO]" not in asunto
    assert "3 licitaciones nuevas de hoy" in asunto
    assert "1 licitación nueva" in asunto_digest("immediate", 1)


def _en(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _que_cierra_en(dias: int) -> dict[str, object]:
    return {**_LIC, "id_externo": f"D{dias}", "fecha_limite": _en(dias)}


@pytest.mark.parametrize(
    ("dias", "coletilla", "en_html"),
    [
        (-1, "(ya cerrada)", "Cerró el "),
        (0, "(cierra hoy)", "Cierra hoy<"),
        (1, "(cierra en 1 día)", "Cierra en 1 día, el "),
        (7, "(cierra en 7 días)", "Cierra en 7 días, el "),
        (8, "| Madrid", "Cierra el "),
    ],
)
def test_el_correo_dice_cuanto_queda(dias: int, coletilla: str, en_html: str) -> None:
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="r", licitaciones=[_que_cierra_en(dias)])],
        frecuencia="daily",
        base_url=None,
        baja_url=None,
    )
    assert f"fecha límite {_en(dias)} {coletilla}" in texto
    assert f">{en_html}" in html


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
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="r", licitaciones=orden)],
        frecuencia="daily",
        base_url=None,
        baja_url=None,
    )
    assert "2026-07-15 a las 01:30 (hora peninsular) (ya cerrada)" in texto
    assert "2026-07-15 a las 02:00 (hora peninsular) (cierra hoy)" in texto
    assert ">Cerró el 15 de julio a las 01:30<" in html
    assert ">Cierra hoy a las 02:00<" in html
    assert "Las horas son peninsulares." in html


def test_enlace_ficha_apunta_a_la_consola_cuando_hay_sitio() -> None:
    assert enlace_ficha(_LIC, _SITIO) == _FICHA
    assert enlace_ficha(_LIC, None) == "https://contrataciondelestado.es/x"


def test_render_incluye_datos_y_escapa_html() -> None:
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="SAP Madrid", licitaciones=[_LIC])],
        frecuencia="daily",
        base_url=_SITIO,
        baja_url=f"{_SITIO}/api/v1/watchlist/rules/baja?k=abc&t=kid.sig",
    )
    assert "Implantación de SAP S/4HANA <corporativo>" in texto
    assert "Ayuntamiento de Prueba" in texto
    # Sin `importe_tipo` la base no se sabe (ADR-032): no se enseña la cifra.
    assert "base desconocida" in texto
    assert "250.000 €" not in texto
    assert "2026-10-15" in texto
    assert _FICHA in texto
    assert "Dejar de recibir estos correos" in texto
    assert "&lt;corporativo&gt;" in html
    assert "<corporativo>" not in html
    assert f'href="{_FICHA}"' in html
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
    token = token_de_baja(_CLAVE)
    assert token is not None
    assert verificar_token_de_baja(_CLAVE, token)
    assert not verificar_token_de_baja("clave-de-prueba-b", token)
    assert not verificar_token_de_baja(_CLAVE, token + "x")


def test_entradas_vacias_no_firman_ni_verifican() -> None:
    assert token_de_baja("") is None
    assert verificar_token_de_baja("", "k1.firma") is False
    assert verificar_token_de_baja(_CLAVE, "") is False


def test_sin_claves_de_firma_no_hay_token_ni_enlace_pero_no_se_lanza() -> None:
    with patch("shared.signing.sign", side_effect=RuntimeError("sin SIGNING_KEY")):
        assert token_de_baja(_CLAVE) is None
        assert url_de_baja_alertas(_CLAVE, _SITIO) is None


def test_un_fallo_del_verificador_cuenta_como_firma_invalida() -> None:
    with patch("shared.signing.verify", side_effect=RuntimeError("kid desconocido")):
        assert verificar_token_de_baja(_CLAVE, "k1.firma") is False


def test_url_de_baja_lleva_user_key_y_firma() -> None:
    url = url_de_baja_alertas(_CLAVE, _SITIO)
    assert url is not None
    assert url.startswith(f"{_SITIO}/api/v1/watchlist/rules/baja?")
    assert f"k={_CLAVE}" in url
    assert "t=" in url
    assert url_de_baja_alertas(_CLAVE, None) is None


def test_triaje_abre_la_ficha_con_la_intencion_y_no_actua_solo() -> None:
    """La consola pide confirmar: un escáner de correo que visite la URL no cambia nada."""
    assert enlaces_de_triaje(_LIC, _SITIO) == (
        f"{_FICHA}&desde=resumen&intencion=interesa",
        f"{_FICHA}&desde=resumen&intencion=descartar",
    )
    assert enlaces_de_triaje(_LIC, None) is None
    assert enlaces_de_triaje({"titulo": "sin id"}, _SITIO) is None


def test_cada_enlace_a_la_consola_lleva_la_marca_y_la_baja_no() -> None:
    aviso = BloqueDigest(
        etiqueta="Vencen",
        es_aviso=True,
        licitaciones=[{**_LIC, "id_externo": ""}],  # sin expediente: va al anuncio oficial
        url_baja=f"{_SITIO}/baja-aviso?t=1",
        url_listado=f"{_SITIO}/mi-pipeline?vista=renovaciones",
    )
    marca = marca_de_correo("resumen", "daily", datetime(2026, 12, 30, 7, 5, tzinfo=UTC))
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="SAP", licitaciones=[_LIC]), aviso],
        frecuencia="daily",
        base_url=_SITIO,
        baja_url=f"{_SITIO}/baja?t=2",
        marca=marca,
    )
    m = "correo=resumen.2026123007-daily"
    enlaces = {
        f"{_FICHA}&{m}.ficha",
        f"{_FICHA}&desde=resumen&intencion=interesa&{m}.interesa",
        f"{_FICHA}&desde=resumen&intencion=descartar&{m}.descartar",
        f"{_SITIO}/radar?alertas=1&{m}.radar",
        f"{_SITIO}/mi-watchlist?{m}.reglas",
        f"{_SITIO}/ajustes?vista=notificaciones&{m}.ajustes",
        f"{_SITIO}/mi-pipeline?vista=renovaciones&{m}.segmento",
        "https://contrataciondelestado.es/x",
        f"{_SITIO}/baja-aviso?t=1",
        f"{_SITIO}/baja?t=2",
    }
    assert set(re.findall(r"https://\S+", texto)) == enlaces
    assert {unescape(h) for h in re.findall(r'href="([^"]+)"', html)} == enlaces


def test_el_correo_de_un_aviso_marca_su_enlace_y_el_de_ajustes() -> None:
    marca = marca_de_correo("aviso", "42", datetime(2026, 12, 30, 7, 5, tzinfo=UTC))
    for licitacion_id, enlace in (
        ("L-1", f"{_SITIO}/detalle?lic=L-1&correo=aviso.2026123007-42.ficha"),
        (None, f"{_SITIO}/mercado?correo=aviso.2026123007-42.segmento"),
    ):
        texto, html = render_evento(
            titulo="Título",
            cuerpo="Cuerpo",
            licitacion_id=licitacion_id,
            base_url=_SITIO,
            url_baja=f"{_SITIO}/baja?t=1",
            ruta="/mercado",
            marca=marca,
        )
        assert f"\n{enlace}\n" in texto
        assert enlace in unescape(html)
        assert "/ajustes?vista=notificaciones&correo=aviso.2026123007-42.ajustes" in texto
        assert f"{_SITIO}/baja?t=1\n" in texto


def test_los_avisos_no_llevan_triaje() -> None:
    """Un aviso es sobre algo que la persona ya sigue: no hay nada que triar."""
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="Plazo ampliado", es_aviso=True, licitaciones=[_LIC])],
        frecuencia="daily",
        base_url=_SITIO,
        baja_url=None,
    )
    assert "Abrir oportunidad" not in texto and "Descartar" not in texto
    assert "Abrir oportunidad" not in html
    # Sin licitaciones de una regla no hay nada que revisar en el Radar.
    assert "/radar" not in texto and "/radar" not in html
    assert "Ver ficha" in html
