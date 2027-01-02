"""El registro público de certificados ENS del CCN: de ahí salen el ENS y el domicilio del alta.

Es una página con los datos en una variable de JavaScript, ``var rowData = [ … ];``,
que es JSON válido. Trae un certificado por sistema, de empresas y de administraciones.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime
from typing import Literal

import requests

from config import USER_AGENT, settings
from db.repositories.certificados_ens import CertificadoEns, reemplazar
from observability.logging import get_logger
from scraper.resilience import pedir_con_reintentos
from shared.normalization import clasificar_nif, nif_identificador

log = get_logger(__name__)

URL = (
    "https://gobernanza.ccn-cert.cni.es/amparo/API/public/certificaciones/empresas/"
    "sistemascertificados"
)

_DATOS = "var rowData = "
_ID_RE = re.compile(r"/certificaciones/([0-9a-f-]{36})/download$")
_CATEGORIAS: dict[str | None, Literal["BASICA", "MEDIA", "ALTA"]] = {
    "BÁSICA": "BASICA",
    "MEDIA": "MEDIA",
    "ALTA": "ALTA",
}
#: Comunidades de bienes y de propietarios, y entidades públicas: no licitan como empresa.
_LETRAS_FUERA = ("E", "H", "P", "Q", "S")


def actualizar() -> int:
    """Descarga el registro y sustituye lo guardado. Devuelve cuántos certificados quedan."""
    respuesta = pedir_con_reintentos(
        lambda: requests.get(
            URL, headers={"User-Agent": USER_AGENT}, timeout=settings.REQUEST_TIMEOUT
        )
    )
    # Con su codificación a la vista: sin ella en la cabecera, `requests` supone latin-1.
    return reemplazar(leer(respuesta.content.decode("utf-8")))


def leer(pagina: str) -> list[CertificadoEns]:
    """Los certificados de empresas con NIF de persona jurídica. Pura.

    Lanza ``ValueError`` si la página no es el registro: una de mantenimiento con un
    200 no puede leerse como «ya no hay certificados».
    """
    try:
        filas, _ = json.JSONDecoder().raw_decode(pagina, pagina.index(_DATOS) + len(_DATOS))
    except ValueError as exc:
        raise ValueError("La página no es el registro de certificados ENS") from exc
    if not isinstance(filas, list):
        raise ValueError("Los datos del registro de certificados ENS no son una lista")

    certificados = []
    ilegibles = 0
    for fila in filas:
        try:
            certificado = _certificado(fila)
        except (KeyError, TypeError, ValueError):
            ilegibles += 1
            continue
        if certificado is not None:
            certificados.append(certificado)
    log.info(
        "registro_ens_leido",
        filas=len(filas),
        certificados=len(certificados),
        ilegibles=ilegibles,
    )
    return certificados


def _certificado(fila: dict[str, str | None]) -> CertificadoEns | None:
    """El certificado de una fila; ``None`` si no es de una empresa que nos sirva."""
    nif = nif_identificador(fila["extraDataCifNif"])
    if (
        fila["extraDataEntityType"] != "Empresas certificadas"
        or clasificar_nif(nif) != "cif"
        or nif is None
        or nif.startswith(_LETRAS_FUERA)
    ):
        return None
    identificador = _ID_RE.search(fila["downloadFilePath"] or "")
    # La razón social: el otro nombre es a menudo la marca, o el grupo entero.
    nombre = _texto(fila["extraDataCompanyName"]) or _texto(fila["extraDataEntityName"])
    if identificador is None or nombre is None:
        raise ValueError("fila sin identificador o sin nombre")
    caduca = _fecha(fila["dueDate"])
    if fila["extensionDate"]:
        caduca = max(caduca, _fecha(fila["extensionDate"]))
    return CertificadoEns(
        certificado_id=identificador[1],
        nif=nif,
        nombre=nombre,
        domicilio=_texto(fila["extraDataDirection"]),
        localidad=_texto(fila["extraDataLocality"]),
        web=_texto(fila["extraDataSiteURL"]),
        categoria=_CATEGORIAS[fila["systemCategory"]],
        concedido_en=_fecha(fila["grantDate"]),
        caduca_en=caduca,
    )


def _texto(crudo: str | None) -> str | None:
    # Postgres no admite el carácter nulo: uno solo tumbaría la lectura entera.
    return " ".join(html.unescape(crudo or "").replace("\x00", "").split()) or None


def _fecha(crudo: str | None) -> date:
    return datetime.strptime(crudo or "", "%d/%m/%Y").date()
