"""El HTML de los correos: marca, contraste WCAG, estructura, tamaño y plurales."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Any
from unittest.mock import patch

import pytest

from observability.mailer import texto_desde_html
from scheduler import competitor_alerts
from services import email_html, email_verification, organizations, password_reset
from services.email_digest import BloqueDigest, render_digest, render_evento
from services.email_html import (
    AMBAR,
    BLANCO,
    FONDO,
    PAPEL,
    PINO,
    RAIL,
    ROJO,
    SECUNDARIO,
    TINTA,
    TINTE_AMBAR,
    TINTE_NEUTRO,
    TINTE_ROJO,
    VERDE,
    boton,
    chip,
    contar,
    documento,
    fecha_legible,
    nombre_en_correo,
)
from services.informes import InformeSemanal, Vencimiento, render_html
from services.solicitudes_acceso import _cuerpo_acceso, avisar_operador_de_solicitud

_VERDE_CLARO = "#52CB97"
_BASE = "https://app.example"


def _luminancia(hex_color: str) -> float:
    canales = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lineales = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canales]
    return 0.2126 * lineales[0] + 0.7152 * lineales[1] + 0.0722 * lineales[2]


def _contraste(a: str, b: str) -> float:
    claro, oscuro = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (claro + 0.05) / (oscuro + 0.05)


@pytest.mark.parametrize(
    ("texto", "fondo"),
    [
        *((color, BLANCO) for color in (TINTA, PINO, SECUNDARIO, ROJO, AMBAR, VERDE)),
        (BLANCO, PINO),
        (PAPEL, RAIL),
        (SECUNDARIO, FONDO),
        (ROJO, TINTE_ROJO),
        (AMBAR, TINTE_AMBAR),
        (SECUNDARIO, TINTE_NEUTRO),
    ],
)
def test_todo_texto_cumple_aa(texto: str, fondo: str) -> None:
    assert _contraste(texto, fondo) >= 4.5


def test_el_verde_claro_no_sirve_para_texto() -> None:
    """Por eso no está en la paleta del correo."""
    assert _contraste(_VERDE_CLARO, BLANCO) < 4.5
    paleta = {v.upper() for k, v in vars(email_html).items() if k.isupper() and isinstance(v, str)}
    assert _VERDE_CLARO not in paleta


def test_contar_concuerda() -> None:
    assert contar(1, "solicitud", "solicitudes") == "1 solicitud"
    assert contar(3, "solicitud", "solicitudes") == "3 solicitudes"
    assert contar(0, "licitación nueva", "licitaciones nuevas") == "0 licitaciones nuevas"


def test_la_fecha_dice_el_año_solo_si_se_puede_confundir() -> None:
    hoy = date(2026, 12, 31)
    assert fecha_legible(date(2027, 1, 3), hoy) == "3 de enero"
    assert fecha_legible(date(2027, 12, 3), hoy) == "3 de diciembre de 2027"
    assert fecha_legible(date(2026, 1, 15), hoy) == "15 de enero de 2026"


@pytest.mark.parametrize(
    ("escrito", "sale"),
    [
        *((n, n) for n in ("Cliente S.L.", "Obras S.Coop. y Cía.", "Grupo 2.0, S.A.U.")),
        *((n, n) for n in ("Obras S.Coop.Mad.", "Dr.Schär", "Inetum.España, S.A.")),
        ("ana.lopez@empresa.example", "ana.lopez@empresa.example"),
        ("Equipo ejemplo.рф", ""),
        ("Obras S.COOP.MAD.", "Obras S.COOP.MAD."),
        ("Equipo ejemplo.coop", ""),
        ("Equipo S.Coop.test", ""),
        ("Equipo S.Coop.Mad.test", ""),
        (" Equipo\u2028Norte\u200b ", "Equipo Norte"),
        ("Equipo https://ejemplo", ""),
        ("Equipo www.ejemplo.test", ""),
        ("Equipo ejemplo.test", ""),
        ("Equipo ejemplo\u200b.test", ""),
        ("Equipo e.test/a", ""),
        ("Equipo de ana@ejemplo.test", ""),
        *((n, n) for n in ("Obras S.Coop.Galega", "J.López", "U.T.E.Norte", "Año 2.000", "N.º 3")),
        ("Equipo ejemplo\uff0etest", ""),
        ("Equipo ejemplo。test", ""),
        *((f"Equipo e.test{resto}", "") for resto in ("?a=1", "#a", ":8080/a")),
        ("www.ejemplo.test@a", ""),
    ],
)
def test_un_nombre_sale_en_una_linea_o_no_sale_si_lleva_una_direccion(
    escrito: str, sale: str
) -> None:
    assert nombre_en_correo(escrito) == sale


@pytest.mark.parametrize(
    ("dias", "color"),
    [(0, ROJO), (3, ROJO), (4, AMBAR), (7, AMBAR), (8, SECUNDARIO), (None, SECUNDARIO)],
)
def test_el_color_del_plazo_es_el_de_la_consola(dias: int | None, color: str) -> None:
    assert f"color:{color}" in chip("Plazo", dias)


def test_el_marco_declara_idioma_esquema_claro_y_titulo() -> None:
    html = documento("Uno & <dos>", intro="Hola <b>", pie="")
    assert html.startswith('<!DOCTYPE html><html lang="es" dir="ltr">')
    assert '<meta name="color-scheme" content="light">' in html
    assert '<meta name="supported-color-schemes" content="light">' in html
    assert "<title>Uno &amp; &lt;dos&gt;</title>" in html
    assert "Hola &lt;b&gt;" in html


_COLORES_FUERA_DE_MARCA = ("#1d4ed8", "#1a5276", "#0e7490", "#1f2733", "#55606e", "#8a93a0")


def _comprobar_html(html: str) -> None:
    assert html.startswith('<!DOCTYPE html><html lang="es" dir="ltr">')
    assert '<meta name="color-scheme" content="light">' in html
    assert html.endswith("</body></html>")
    prohibidos = (*_COLORES_FUERA_DE_MARCA, "#e5e8ec", "#777", "#555", _VERDE_CLARO.lower())
    assert [c for c in prohibidos if c in html.lower()] == []
    # Cuerpo a 14 px y datos a 13 px como mínimo; 12 px queda para los plazos y el pie.
    tamanos = {int(t) for t in re.findall(r"font-size:(\d+)px", html)}
    assert tamanos <= {0, 12, 13, 14, 16, 20, 22, 26}
    # Un titular y los demás encabezados sin saltarse ningún nivel.
    niveles = [int(n) for n in re.findall(r"<h(\d)", html)]
    assert niveles[0] == 1 and niveles.count(1) == 1
    assert all(b - a <= 1 for a, b in pairwise(niveles))
    # Las tablas son maqueta: un lector de pantalla no las anuncia como datos.
    assert html.count("<table") == html.count('<table role="presentation"')
    # Un solo botón sólido, y ninguna imagen: no se mide quién abre el correo.
    assert html.count("mso-padding-alt") - html.count(email_html.BORDE_BOTON) <= 1
    assert "<img" not in html and "url(" not in html


@pytest.mark.parametrize(
    ("n", "frecuencia", "cabecera", "entradilla"),
    [
        (1, "daily", "1 licitación nueva de hoy", "Encaja con tus reglas"),
        (2, "daily", "2 licitaciones nuevas de hoy", "Encajan con tus reglas"),
        (1, "immediate", "1 licitación nueva ahora", "Encaja con tus reglas"),
    ],
)
def test_digest_con_marca_y_plural_concordado(
    n: int, frecuencia: str, cabecera: str, entradilla: str
) -> None:
    lics = [
        {
            "id_externo": f"L-{i}",
            "titulo": f"Licitación <{i}>",
            "organo_contratacion": "Ayuntamiento",
            "importe": 1000.0,
            "fecha_limite": "2026-10-15",
        }
        for i in range(1, n + 1)
    ]
    texto, html = render_digest(
        bloques=[BloqueDigest(etiqueta="SAP", licitaciones=lics)],
        frecuencia=frecuencia,
        base_url=_BASE,
        baja_url=f"{_BASE}/baja?k=a&t=b",
    )
    _comprobar_html(html)
    assert texto.startswith(cabecera)
    assert f">{cabecera}</h1>" in html
    assert f">{entradilla} de seguimiento.</p>" in html
    assert "(es)" not in texto and "(s)" not in texto
    assert f"color:{PINO}" in html
    assert "&lt;1&gt;" in html and "<1>" not in html


def test_el_resumen_mas_largo_cabe_en_gmail() -> None:
    """Gmail corta a los 102 KB, y con el corte se va el enlace de baja del pie."""
    requisito = {
        "familia": "Solvencia económica",
        "texto": "Volumen anual de negocios en el mejor ejercicio de los tres últimos años. " * 3,
        "veredicto": "no_cumple",
    }
    lics: list[dict[str, Any]] = [
        {
            "id_externo": f"placsp:10000140020261:2025/SP03032003/{i:08d}E",
            "titulo": "Contratación del servicio de administración electrónica " * 20,
            "organo_contratacion": "Dirección General de Sistemas de Información Económica " * 4,
            "importe_base_sin_iva": 1_240_000.0,
            "fecha_limite": "2030-01-15T14:00:00+00:00",
            "ccaa": "Castilla-La Mancha",
            "tecnologia": "SAP",
            "pliego": {
                "requisitos": [requisito] * 3,
                "checklist": {
                    "veredicto": "no_cumple",
                    "cumple": 0,
                    "no_cumple": 3,
                    "desconocido": 0,
                },
            },
        }
        for i in range(12)
    ]
    # Más reglas y avisos de los que caben: cada bloque pinta su cabecera y su resto.
    reglas = [BloqueDigest(etiqueta=f"Regla {i}", licitaciones=lics) for i in range(8)]
    baja = f"{_BASE}/api/v1/notifications/baja?u=1234&tipo=licitacion.cambiada&t=k1.{'c' * 64}"
    avisos = [
        BloqueDigest(etiqueta=f"Aviso {i}", licitaciones=lics, es_aviso=True, url_baja=baja)
        for i in range(6)
    ]
    texto, html = render_digest(
        bloques=reglas + avisos,
        frecuencia="daily",
        base_url=_BASE,
        baja_url=f"{_BASE}/api/v1/watchlist/rules/baja?k={'a' * 64}&t=k1.{'b' * 64}",
        marca="resumen.2026123007-daily",
    )
    assert html.count("<h3") == 30
    assert len(html.encode()) < 102_000
    # Lo recortado en el HTML va entero en el texto.
    assert lics[0]["titulo"] in texto and lics[0]["titulo"] not in html


def test_evento_con_marca() -> None:
    _, html = render_evento(
        titulo="Te han asignado <x>", cuerpo="Cuerpo", licitacion_id="L-1", base_url="https://a"
    )
    _comprobar_html(html)
    assert "&lt;x&gt;" in html
    assert boton("Ver ficha", "https://a/detalle?lic=L-1") in html


def test_informe_tutea_y_nombra_las_fases_en_castellano() -> None:
    informe = InformeSemanal(
        organization_id=1,
        organizacion="ACME <SA>",
        generado_en=datetime(2026, 9, 14, 7, 30, tzinfo=UTC),
        desde=date(2026, 8, 31),
        hasta=date(2026, 9, 6),
        abiertas_por_estado={"qualifying": 2, "preparing": 5, "en_estudio": 1},
        ganadas=1,
        importe_ganado=485_000.0,
        vencimientos=[
            Vencimiento("L-1", "Título <b>", "2026-09-16", 2),
            Vencimiento("L-2", "Otro", "2026-09-14", 0, "ana@empresa.example"),
        ],
    )
    html = render_html(informe, url_baja="https://x.test/baja?a=1&b=2", base_url=_BASE)
    _comprobar_html(html)
    assert "ACME &lt;SA&gt; · del 31 de agosto al 6 de septiembre" in html
    assert "si abres este correo ni en qué haces clic" in html
    assert "abrís" not in html and "hacéis" not in html
    assert "Título &lt;b&gt;" in html
    assert f'href="{_BASE}/detalle?lic=L-1"' in html
    assert "a=1&amp;b=2" in html

    texto = texto_desde_html(html)
    assert "2 días Título <b>" in texto and "16 de septiembre · sin asignar · L-1" in texto
    assert "Hoy Otro" in texto and "14 de septiembre · ana@empresa.example · L-2" in texto
    assert "Ganadas 1 · 485.000 € adjudicados" in texto
    fases = ("Preparando oferta", "En cualificación", "en_estudio")
    assert [texto.index(f) for f in fases] == sorted(texto.index(f) for f in fases)
    assert "preparing" not in texto and "qualifying" not in texto


def test_correo_de_acceso_con_boton_de_marca() -> None:
    texto, html = _cuerpo_acceso("https://x.example/login", "ana@empresa.example")
    _comprobar_html(html)
    assert f'bgcolor="{PINO}"' in html
    assert "https://x.example/login" in texto


def _cuenta(caso: str) -> None:
    correo = "ana@empresa.example"
    match caso:
        case "restablecer":
            password_reset.send_password_reset_email(correo, "tok")
        case "cambiada":
            password_reset.send_password_changed_email(correo)
        case "dos-pasos":
            password_reset.avisar_segundo_factor_quitado(correo)
        case "activar":
            email_verification.send_verification_email(correo, "tok")
        case "ya-tienes":
            email_verification.send_existing_account_email(correo, "tok")
        case "invitacion":
            organizations._send_invitation_email(correo, "ACME <SA>", "tok")


@pytest.mark.parametrize(
    ("caso", "rotulo", "ruta"),
    [
        ("restablecer", "Restablecer contraseña", "/restablecer-contrasena#token=tok"),
        ("cambiada", "Elegir otra contraseña", "/restablecer-contrasena"),
        ("dos-pasos", "Cambiar contraseña", "/restablecer-contrasena"),
        ("activar", "Activar mi cuenta", "/verificar-correo#token=tok"),
        ("ya-tienes", "Elegir contraseña", "/restablecer-contrasena#token=tok"),
        ("invitacion", "Aceptar la invitación", "/login?invitacion=tok"),
    ],
)
def test_los_correos_de_cuenta_llevan_un_boton_a_su_pantalla(
    monkeypatch: pytest.MonkeyPatch, caso: str, rotulo: str, ruta: str
) -> None:
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", _BASE)
    enviados: list[dict[str, Any]] = []

    def _apuntar(**kw: Any) -> bool:
        enviados.append(kw)
        return True

    for modulo in (
        "observability.alerts",
        "services.password_reset",
        "services.email_verification",
    ):
        monkeypatch.setattr(f"{modulo}.enviar_email_transaccional", _apuntar)

    _cuenta(caso)

    (enviado,) = enviados
    _comprobar_html(enviado["html"])
    assert boton(rotulo, f"{_BASE}{ruta}") in enviado["html"]
    assert f"{_BASE}{ruta}" in enviado["texto"]
    assert "<SA>" not in enviado["html"]


@pytest.mark.parametrize("caso", ["cambiada", "dos-pasos"])
def test_los_avisos_de_seguridad_dicen_donde_estan_los_dos_pasos(caso: str) -> None:
    with patch.object(password_reset, "enviar_email_transaccional") as enviar:
        _cuenta(caso)

    for cuerpo in (enviar.call_args.kwargs["texto"], enviar.call_args.kwargs["html"]):
        assert "en Mi cuenta, dentro de Mi perfil." in cuerpo


def _enviar_vigiladas(monkeypatch: pytest.MonkeyPatch, *secciones: Any) -> str:
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", _BASE)
    monkeypatch.setattr(competitor_alerts, "hoy_peninsular", lambda: date(2026, 12, 31))
    with patch.object(competitor_alerts, "enviar_email_transaccional") as enviar:
        competitor_alerts._enviar("ana@empresa.example", 7, list(secciones))
    return str(enviar.call_args.kwargs["html"])


def test_el_correo_de_empresas_vigiladas_dice_que_pasa_y_por_que_te_toca(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adjudicacion = {
        "licitacion_id": "A/1",
        "titulo": "Oficina <TIC>",
        "organo_contratacion": "Consejería",
        "importe_adjudicado": 720_000.0,
        "fecha_adjudicacion": "2026-12-29",
        "ccaa": "Aragón",
        "ccaa_nueva": True,
        "cpv_nuevo": True,
        "_motivo_segmento": {"motivo": "cuenta", "referencia": "Consejería"},
    }
    sin_datos = {**adjudicacion, "importe_adjudicado": None, "fecha_adjudicacion": None}
    contrato = {
        "licitacion_id": "B-1",
        "titulo": "Soporte",
        "fecha_fin_efectiva": "2027-03-01",
        "dias_restantes": 60,
        "importe_adjudicado": 390_000.0,
    }

    html = _enviar_vigiladas(
        monkeypatch, ("Rival <SL>", [adjudicacion, sin_datos], []), ("Otra SA", [], [contrato] * 12)
    )

    _comprobar_html(html)
    assert "Rival &lt;SL&gt;" in html and "Oficina &lt;TIC&gt;" in html
    assert f'href="{_BASE}/detalle?lic=A%2F1"' in html
    texto = texto_desde_html(html)
    assert "Novedades en 2 empresas que vigilas" in texto
    assert "2 adjudicaciones nuevas y 12 contratos que vencen en 90 días." in texto
    assert "720.000 € adjudicados el 29 de diciembre" in texto
    assert "Adjudicado en fecha no publicada, importe no publicado" in texto
    assert "Comunidad nueva para esta empresa: Aragón" in texto
    assert "CPV nuevo para esta empresa" in texto
    assert "Te toca: en Consejería, que sigues" in texto
    assert texto.count("Vence el 1 de marzo, en 60 días") == 10
    assert "… y 2 más." in texto


@pytest.mark.parametrize(("pendientes", "esperado"), [(1, "1 solicitud "), (4, "4 solicitudes ")])
def test_aviso_al_operador_concuerda(pendientes: int, esperado: str) -> None:
    with (
        patch("services.solicitudes_acceso._dentro_de_la_ventana_de_aviso", return_value=True),
        patch("services.solicitudes_acceso.notify") as notify,
    ):
        assert avisar_operador_de_solicitud(
            solicitud_id=1, empresa=None, origen=None, pendientes=pendientes
        )
    mensaje = notify.call_args.args[2]
    assert esperado in mensaje
    assert "(es)" not in mensaje
