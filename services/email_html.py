"""Piezas comunes de los correos: el marco, los botones, las filas, los plurales y los nombres.

Cada correo decide en su módulo qué cuenta (no hay motor de plantillas), pero
cómo se ve no puede divergir entre ellos: vive aquí. Las piezas escapan el
texto que reciben; ``cuerpo``, ``pie`` y lo que devuelven otras piezas ya es HTML.

Es HTML de correo, no de navegador: tablas para maquetar, estilos en línea y
``bgcolor`` junto a ``background``, porque Outlook pinta con el motor de Word.
**Sin imágenes**, ni siquiera el logo: muchos clientes las bloquean y el producto
promete que no registra quién abre un correo.

``PINO``, ``TINTA`` y ``PAPEL`` replican ``web/src/lib/marca.ts`` (``MARCA_HEX``)
y el resto son los tokens del tema claro de ``web/src/app/globals.css`` en hex. Si
cambian allí, cambian aquí. Todo texto cumple 4,5:1 sobre su fondo (WCAG AA); lo
comprueba ``tests/test_unit_email_html.py``. El verde claro de la marca
(``acento``, ``#52CB97``) no está a propósito: sobre blanco no llega a 2,5:1.
"""

from __future__ import annotations

import re
from datetime import date
from html import escape
from unicodedata import normalize

#: Texto principal.
TINTA = "#0B1312"
#: ``MARCA_HEX.brand`` (el ``--primary`` del tema claro): enlaces y botones.
PINO = "#09674E"
#: Símbolo y nombre sobre ``RAIL``.
PAPEL = "#EBF0EC"
#: ``--muted-foreground``: texto secundario.
SECUNDARIO = "#4D5B58"
BLANCO = "#FFFFFF"
#: ``--rail``: la franja de la marca.
RAIL = "#0C2C25"
#: ``--background``: lo que rodea al panel blanco.
FONDO = "#F0F4F1"
#: ``--border`` ya mezclado con blanco: el correo no puede usar transparencias.
LINEA = "#D9E1DB"
BORDE_BOTON = "#B9C6BF"
#: ``--destructive``, ``--warning`` y ``--success``, y los tintes de los plazos.
ROJO = "#BA1C26"
AMBAR = "#7D5003"
VERDE = "#11693D"
TINTE_ROJO = "#FBEBEC"
TINTE_AMBAR = "#F6EFE2"
TINTE_NEUTRO = "#E8EDE9"

_FUENTE = "'Segoe UI',-apple-system,BlinkMacSystemFont,Roboto,Helvetica,Arial,sans-serif"
TABLA = '<table role="presentation" cellpadding="0" cellspacing="0" border="0"'

_MESES = (
    *("enero", "febrero", "marzo", "abril", "mayo", "junio"),
    *("julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"),
)

#: Lo que un cliente de correo vuelve pulsable: un esquema, un dominio o la ruta de uno
#: de una letra. «S.L.», «S.Coop.Mad.» y lo que acaba en letra latina con tilde no lo son.
#: De las cooperativas, solo las terminaciones que no existen como dominio.
_DIRECCION_WEB = re.compile(
    r"://|[\w-]{2,}\.(?!(?i:(?<=\bS\.Coop\.)(?:Mad|And|Galega))\b)(?!\w*[À-ɏ])[^\W\d_]{2,}"
    r"|\w\.[^\W\d_]{2,}[/:?#]"
)
_UN_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def contar(n: int, singular: str, plural: str) -> str:
    """``"1 solicitud"`` / ``"3 solicitudes"``: el número con su palabra concordada."""
    return f"{n} {singular if n == 1 else plural}"


def nombre_en_correo(nombre: str) -> str:
    """El nombre que escribió alguien, en una línea y sin controles; vacío si lleva una web.

    Para el asunto y el texto de un correo que sale con nuestro remitente a gente de
    fuera. Un nombre que es un correo sí vale: la organización personal de quien no dio
    el suyo se llama así.
    """
    visible = "".join(c for c in nombre if c.isprintable() or c.isspace())
    limpio = " ".join(visible.split())
    # Un punto de ancho completo o ideográfico también separa un dominio.
    leido = normalize("NFKC", limpio).replace("。", ".")
    if _DIRECCION_WEB.search(leido) and not _UN_CORREO.fullmatch(leido):
        return ""
    return limpio


def fecha_legible(fecha: date, hoy: date) -> str:
    """«3 de enero»; con el año si cae a más de medio año y podría ser otro."""
    texto = f"{fecha.day} de {_MESES[fecha.month - 1]}"
    return texto if abs((fecha - hoy).days) <= 180 else f"{texto} de {fecha.year}"


def _logo() -> str:
    """El símbolo —una O en dos mitades, la derecha más alta— y el nombre."""

    def mitad(radio: str, margen: str) -> str:
        return (
            f'<td style="padding:{margen}"><div style="width:10px;height:20px;'
            f'border-radius:{radio};background:{PAPEL};font-size:0;line-height:0">&nbsp;</div></td>'
        )

    return (
        f"{TABLA}><tr>{mitad('20px 0 0 20px', '2px 1px 0 0')}{mitad('0 20px 20px 0', '0 0 2px')}"
        f'<td style="padding-left:10px;font-size:16px;font-weight:600;color:{PAPEL}">Outvey</td>'
        "</tr></table>"
    )


def documento(titulo: str, *, intro: str = "", cuerpo: str = "", pie: str = "") -> str:
    """El correo entero: franja de la marca, panel blanco con su ``<h1>`` y pie.

    ``color-scheme: light`` le dice al cliente que el correo está pensado para
    fondo claro: sin eso, algunos invierten los colores en modo oscuro y el pino
    sobre negro deja de leerse. ``lang`` va también en la tabla porque los
    clientes web descartan el ``<html>`` y el ``<body>`` del mensaje.
    """
    entrada = f'<p style="margin:0 0 18px;color:{SECUNDARIO}">{escape(intro)}</p>' if intro else ""
    return (
        '<!DOCTYPE html><html lang="es" dir="ltr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width">'
        '<meta name="color-scheme" content="light">'
        '<meta name="supported-color-schemes" content="light">'
        f"<title>{escape(titulo)}</title>"
        f"<style>table{{font-family:{_FUENTE}}}"
        "@media(max-width:480px){h1{font-size:22px!important}}</style></head>"
        f'<body style="margin:0;padding:0;background:{FONDO}">'
        f'{TABLA} width="100%" bgcolor="{FONDO}" lang="es" dir="ltr" '
        f'style="background:{FONDO};font-family:{_FUENTE};font-size:14px;line-height:1.5;'
        f'color:{TINTA}"><tr><td align="center" style="padding:24px 12px">'
        f'{TABLA} width="100%" style="max-width:600px;text-align:left">'
        f'<tr><td bgcolor="{RAIL}" style="background:{RAIL};border-radius:14px 14px 0 0;'
        f'padding:16px 24px">{_logo()}</td></tr>'
        f'<tr><td bgcolor="{BLANCO}" style="background:{BLANCO};border-radius:0 0 14px 14px;'
        'padding:28px 24px 24px">'
        '<h1 style="margin:0 0 6px;font-size:26px;line-height:1.15;letter-spacing:-.02em;'
        f'font-weight:600">{escape(titulo)}</h1>{entrada}{cuerpo}</td></tr>'
        f'<tr><td style="padding:18px 24px;font-size:12px;line-height:1.7;color:{SECUNDARIO}">'
        f"{f'{pie}<br>' if pie else ''}Outvey · inteligencia de licitaciones públicas de "
        "tecnología</td></tr></table></td></tr></table></body></html>"
    )


def seccion(titulo: str, n: int | None = None) -> str:
    """Un ``<h2>``, con su recuento en gris si lo tiene."""
    recuento = (
        f'&nbsp;<span style="font-weight:400;color:{SECUNDARIO}">{n}</span>'
        if n is not None
        else ""
    )
    return (
        '<h2 style="margin:30px 0 4px;font-size:20px;line-height:1.2;letter-spacing:-.015em;'
        f'font-weight:600">{escape(titulo)}{recuento}</h2>'
    )


def subseccion(titulo: str) -> str:
    """Un ``<h3>`` que agrupa filas; sus filas van con ``nivel=4``."""
    return (
        f'<h3 style="margin:16px 0 2px;font-size:14px;font-weight:600;color:{SECUNDARIO}">'
        f"{escape(titulo)}</h3>"
    )


def parrafo(texto: str, *, secundario: bool = False) -> str:
    """Un párrafo; los saltos de línea del texto se respetan."""
    color = f";color:{SECUNDARIO}" if secundario else ""
    return f'<p style="margin:14px 0 0{color}">{escape(texto).replace(chr(10), "<br>")}</p>'


def boton(texto: str, url: str, *, solido: bool = True) -> str:
    """Un botón. Uno sólido por correo como mucho; los demás, de contorno.

    El relleno va en el ``<a>`` para que se pueda pulsar entero, y repetido en
    ``mso-padding-alt`` porque Outlook ignora el de un enlace.
    """
    celda, color = (
        (f'bgcolor="{PINO}" style="background:{PINO};border:1px solid {PINO}', BLANCO)
        if solido
        else (f'style="border:1px solid {BORDE_BOTON}', PINO)
    )
    return (
        f'{TABLA} style="display:inline-table;vertical-align:middle;margin-right:16px"><tr>'
        f'<td {celda};border-radius:8px;mso-padding-alt:9px 16px"><a href="{escape(url)}" '
        f'style="display:inline-block;padding:9px 16px;font-weight:600;color:{color};'
        f'text-decoration:none">{escape(texto)}</a></td></tr></table>'
    )


def enlace_accion(texto: str, url: str, *, color: str = PINO) -> str:
    """Una acción secundaria, con el mismo alto que un botón para pulsarla con el dedo."""
    return (
        f'<a href="{escape(url)}" style="display:inline-block;padding:10px 16px 10px 0;'
        f'vertical-align:middle;color:{color}">{escape(texto)}</a>'
    )


def enlace_pie(texto: str, url: str) -> str:
    return f'<a href="{escape(url)}" style="color:{SECUNDARIO}">{escape(texto)}</a>'


def acciones(*piezas: str, arriba: int = 18) -> str:
    """Botones y enlaces en una línea."""
    return f'<div style="margin-top:{arriba}px">{"".join(piezas)}</div>'


def documento_de_cuenta(
    titulo: str,
    parrafos: list[str],
    *,
    accion: tuple[str, str] | None,
    alternativa: tuple[str, str] | None = None,
    despues: str = "",
    nota: str = "",
) -> str:
    """Un correo de cuenta: qué pasa, un botón y qué hacer si no eres tú.

    ``accion`` y ``alternativa`` son ``(rótulo, url)``. ``accion`` falta cuando no se
    conoce el sitio: sale el mismo mensaje sin un botón a ninguna parte.
    """
    intro, *resto = parrafos
    cuerpo = "".join(parrafo(p) for p in resto)
    if accion:
        segunda = enlace_accion(*alternativa) if alternativa else ""
        cuerpo += acciones(boton(*accion), segunda)
    if despues:
        cuerpo += parrafo(despues)
    if nota:
        cuerpo += parrafo(nota, secundario=True)
    return documento(titulo, intro=intro, cuerpo=cuerpo)


def chip(texto: str, dias: int | None = None) -> str:
    """Una etiqueta de plazo: roja a 3 días o menos, ámbar a 7, neutra después.

    Los umbrales son los de ``tonoPlazo`` en la consola.
    """
    if dias is not None and 0 <= dias <= 3:
        color, fondo = ROJO, TINTE_ROJO
    elif dias is not None and 0 <= dias <= 7:
        color, fondo = AMBAR, TINTE_AMBAR
    else:
        color, fondo = SECUNDARIO, TINTE_NEUTRO
    return (
        f'<span style="display:inline-block;background:{fondo};color:{color};border-radius:8px;'
        f'padding:2px 8px;font-size:12px;line-height:18px;font-weight:600">{escape(texto)}</span>'
    )


def fila_expediente(
    titulo: str,
    *,
    url: str | None = None,
    subtitulo: str = "",
    avisos: tuple[str, ...] = (),
    detalle: str = "",
    primera: bool = False,
    nivel: int = 3,
) -> str:
    """Un expediente de una :func:`lista`, separado del anterior por una línea.

    ``detalle`` es HTML: importe, plazo, requisitos y acciones. ``nivel`` es el del
    encabezado: 4 cuando la lista cuelga ya de un ``<h3>``.
    """
    rotulo = escape(titulo)
    if url:
        rotulo = f'<a href="{escape(url)}" style="color:{TINTA};text-decoration:none">{rotulo}</a>'
    borde = "" if primera else f"border-top:1px solid {LINEA};"
    arriba = 6 if primera and nivel > 3 else 16
    return (
        f'<tr><td style="{borde}padding:{arriba}px 0 16px">'
        f'<h{nivel} style="margin:0;font-size:16px;line-height:1.35;font-weight:600">{rotulo}'
        f"</h{nivel}>"
        + (f'<div style="color:{SECUNDARIO}">{escape(subtitulo)}</div>' if subtitulo else "")
        + "".join(f'<div style="margin-top:6px;font-weight:600">{escape(a)}</div>' for a in avisos)
        + f"{detalle}</td></tr>"
    )


def lista(filas: list[str]) -> str:
    """Las filas (``<tr>``) en una tabla a todo el ancho; vacío si no hay ninguna."""
    return f'{TABLA} width="100%">{"".join(filas)}</table>' if filas else ""


def linea_importe(cifra: str, nota: str = "", *, extra: str = "") -> str:
    """La cifra en grande, qué base lleva en pequeño, y ``extra`` (HTML) al lado."""
    numero = f'<span style="font-size:16px;font-weight:600">{escape(cifra)}</span>' if cifra else ""
    base = f'<span style="font-size:13px;color:{SECUNDARIO}">{escape(nota)}</span>' if nota else ""
    return f'<div style="margin-top:6px">{" ".join(p for p in (numero, base, extra) if p)}</div>'
