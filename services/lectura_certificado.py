"""Qué certificado es un PDF y hasta cuándo vale, leído de su propio texto.

Solo reglas: el certificado de una empresa no sale a un modelo de lenguaje, y
estos documentos dicen lo mismo con pocas fórmulas. Lo que no se encuentra se
deja en blanco: la fecha la confirma siempre una persona antes de guardarla.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from itertools import islice

from pydantic import BaseModel, ConfigDict

from services.normas import ENS, NIVELES_ENS, niveles_ens, norma_de
from services.plazos_pliego import fechas_escritas
from services.renovaciones_prorroga import sumar_meses
from shared.dates import a_fecha
from shared.dto import OrganizationDocumentType
from shared.normalization import fold_text
from shared.texto_pdf import primeras_paginas


class LecturaCertificado(BaseModel):
    """Lo leído de un PDF, para que alguien lo confirme. Nada se ha guardado."""

    model_config = ConfigDict(extra="forbid")

    #: ``None``: no se reconoce. Con las dos cosas en ``None``, no hay lectura.
    tipo: OrganizationDocumentType | None = None
    nombre: str | None = None
    vigente_hasta: date | None = None
    #: La frase del documento de la que sale la fecha.
    cita: str | None = None


#: Lo que rodea a una fecha de caducidad. Sin tildes: se busca en el texto plegado.
_HASTA_RE = re.compile(
    r"valid[oae]z? hasta|vigen(?:te|cia) hasta|fecha (?:de )?(?:caducidad|expiracion|vencimiento)"
    r"|(?:caduca|expira|vence) el|valid until|expiry date|expiration date|date of expiry"
)
#: Un periodo escribe sus dos fechas. Con una sola, es la de inicio.
_PERIODO_RE = re.compile(r"valid[oa] (?:desde|del)\b|periodo de validez|valid from")
#: Los rótulos vecinos en la cabecera de una tabla, con las fechas debajo.
_CABECERA_RE = re.compile(r"\bfecha\b|\bdate\b|emision|expedicion|inicial|\bproxim[ao] |\bnext ")
#: Cada columna de esa cabecera: la de caducidad, aunque la nombre en dos idiomas, u otra.
_COLUMNA_RE = re.compile(
    r"(?P<caduca>(?:(?:caducidad|expiracion|vencimiento|expiry|expiration"
    r"|\b(?:valid|vigen)[a-z]{0,6} (?:hasta|until))"
    r"(?:[\s/()]|\b(?:fecha|de|date|of)\b)*)+)"
    r"|(?:emision|expedicion|certificacion)(?: inicial)?(?:\s*/[^/]*?\bissued?\b)?"
    r"|initial|inici(?:al|o)|\b(?:desde|from)\b|issued?\b|renovacion|modificacion|revision"
    r"|auditoria|audit\b|seguimiento"
)
#: Donde empieza otra fecha del certificado, o se dice que esta no la hay.
_OTRA_FECHA_RE = re.compile(
    r"(?<!la )\bfecha\b|\bdate\b|\bemision\b|\bexpedicion\b"
    r"|\b(?:emitid|expedid|firmad)[oa]\b(?! por)|\bissued?\b(?! by)|\bproxim[ao]\b|\bnext\b"
    r"|\banterior\b|\bultimo ciclo\b|\bprevi(?:ous|o|a)\b|\blast\b|\bdesde\b|\brenovacion\b"
    r"|\baprobacion\b|\bauditorias?\s*:|\bver\b|\bindefinid[oa]\b|\.\s"
)
#: La línea de abajo sigue la frase del rótulo solo si empieza por su fecha.
_SIGUE_RE = re.compile(r"\s*(?:(?:el|dia|del?)\s+)*(?:\d|[a-z]+ (?:del? )?(?:19|20)\d\d)")
_AL_CORRIENTE_RE = re.compile(r"\bal corriente\b|\bno tiene pendientes?\b")
_NO_AL_CORRIENTE_RE = re.compile(
    r"\bno\b[^.]{0,30}\bal corriente\b|\b(?:car[aá]cter|sentido|certificado) negativo\b"
)
_DURACION_RE = re.compile(
    r"(?:validez|vigencia|valido)[^.]{0,60}?\b"
    r"(\d{1,2}|un|tres|seis|doce|dos)\b(?:\s*\(\d+\))?\s+(mes|ano)(?:es|s)?\b"
)
_EMISION_RE = re.compile(
    r"fecha (?:de )?(?:expedicion|emision|firma)|expedid[oa]|emitid[oa]|a fecha de|firmad[oa]"
)
_NUMERO = {"un": 1, "dos": 2, "tres": 3, "seis": 6, "doce": 12}
#: Lo que cabe entre el rótulo y su fecha, contando el rótulo de la columna vecina.
_TRAMO = 110
#: Líneas bajo una cabecera en las que buscar sus fechas.
_FILAS = 8
#: Un certificado no nombra más veces su caducidad; un PDF que sí, no se recorre entero.
_ROTULOS = 20


def _que_es(texto: str) -> tuple[OrganizationDocumentType | None, str | None]:
    if "registro oficial de licitadores" in texto or "rolece" in texto:
        return "rolece", "Inscripción en el ROLECE"
    seguridad_social = "tesoreria general de la seguridad social" in texto
    if seguridad_social or "administracion tributaria" in texto or "agencia tributaria" in texto:
        # Las dos emiten también certificados de deudas, y muchos otros papeles.
        if _NO_AL_CORRIENTE_RE.search(texto) or not _AL_CORRIENTE_RE.search(texto):
            return None, None
        if seguridad_social:
            return "corriente_seguridad_social", "Al corriente con la Seguridad Social"
        return "corriente_aeat", "Al corriente con Hacienda"
    # Un certificado ISO nombra otras normas de pasada: manda la que más repite.
    normas = Counter(
        norma.clave
        for frase in re.findall(
            r"\biso(?:\s*[/-]\s*iec|\s+iec)?[\s-]*\d{4,5}|\besquema nacional de seguridad\b", texto
        )
        if (norma := norma_de(frase))
    )
    if not normas:
        return None, None
    clave = normas.most_common(1)[0][0]
    if clave == ENS and (niveles := niveles_ens(texto)):
        return "certificacion_tecnica", f"ENS, categoría {NIVELES_ENS[niveles[0]]}"
    return "certificacion_tecnica", clave


def _cita(texto: str, desde: int, hasta: int) -> str:
    return " ".join(texto[desde:hasta].split())


def _fechas_de_la_tabla(original: str, texto: str, rotulo: re.Match[str]) -> list[date] | None:
    """La fecha de su columna, si el rótulo es de una cabecera; si no lo es, ``None``.

    Una cabecera trae otro rótulo al lado («Emisión  Expiración») o encima y debajo,
    uno por línea. Si debajo no hay una fecha por columna, no se sabe cuál es la suya.
    """
    lineas, originales = texto.split("\n"), original.split("\n")
    suya = texto.count("\n", 0, rotulo.start())

    def es_rotulo(n: int) -> bool:
        return (
            0 <= n < len(lineas)
            and _CABECERA_RE.search(lineas[n]) is not None
            and not fechas_escritas(originales[n])
        )

    primera = ultima = suya
    while es_rotulo(primera - 1):
        primera -= 1
    while es_rotulo(ultima + 1):
        ultima += 1
    vecinos = lineas[suya].replace(rotulo[0], "")
    al_lado = _CABECERA_RE.search(vecinos) or _COLUMNA_RE.search(vecinos)
    if fechas_escritas(originales[suya]) or (primera == ultima and not al_lado):
        return None
    fechas: list[date] = []
    debajo = [linea for linea in originales[ultima + 1 :] if linea.strip()]
    for linea in debajo[:_FILAS]:
        de_la_linea = fechas_escritas(linea)
        if not fechas and not de_la_linea:
            continue  # el número del certificado, el formato de la fecha
        # Una fila de la tabla empieza por su fecha o, la primera, trae varias.
        fila = linea.strip()[0].isdigit() or (not fechas and len(de_la_linea) > 1)
        if not de_la_linea or not fila:
            break
        fechas += de_la_linea
    cabecera = lineas[suya] if al_lado else "\n".join(lineas[primera : ultima + 1])
    columnas = [columna["caduca"] is not None for columna in _COLUMNA_RE.finditer(cabecera)]
    if columnas.count(True) != 1 or len(fechas) != len(columnas):
        return []
    return [fechas[columnas.index(True)]]


def _tramo(texto: str, rotulo: re.Match[str]) -> slice:
    """Lo que va detrás de un rótulo, hasta el de otra fecha. Los paréntesis no cortan."""
    detras = texto[rotulo.end() : rotulo.end() + _TRAMO]
    detras = re.sub(r"\([^()]*\)", lambda aparte: " " * len(aparte[0]), detras)
    otra = _OTRA_FECHA_RE.search(detras)
    return slice(rotulo.start(), rotulo.end() + (otra.start() if otra else len(detras)))


def _la_suya(original: str, texto: str, rotulo: re.Match[str]) -> list[date]:
    """La fecha de un rótulo fuera de una tabla: en su línea o al empezar la siguiente.

    Con dos detrás no se sabe cuál es la suya.
    """
    tramo = _tramo(texto, rotulo)
    linea = texto.find("\n", rotulo.end(), tramo.stop)
    if linea >= 0 and not _SIGUE_RE.match(texto, linea):
        tramo = slice(tramo.start, linea)
    fechas = fechas_escritas(original[tramo])
    return fechas if len(fechas) == 1 else []


def _hasta_cuando(original: str, texto: str) -> tuple[date | None, str | None]:
    """La fecha escrita junto a su rótulo; si no, la de emisión más la validez."""
    for rotulo in islice(_HASTA_RE.finditer(texto), _ROTULOS):
        fin = rotulo.end() + _TRAMO
        fechas = _fechas_de_la_tabla(original, texto, rotulo)
        if fechas is None:
            fechas = _la_suya(original, texto, rotulo)
        if fechas:
            return fechas[0], _cita(original, rotulo.start(), fin)
    for rotulo in _PERIODO_RE.finditer(texto):
        fin = rotulo.end() + _TRAMO
        fechas = fechas_escritas(original[_tramo(texto, rotulo)])
        if len(fechas) > 1:
            return max(fechas[:2]), _cita(original, rotulo.start(), fin)
    duracion = _DURACION_RE.search(texto)
    if duracion is None:
        return None, None
    meses = (_NUMERO.get(duracion[1]) or int(duracion[1])) * (12 if duracion[2] == "ano" else 1)
    emitido = {
        fecha
        for rotulo in _EMISION_RE.finditer(texto)
        for fecha in fechas_escritas(original[rotulo.start() : rotulo.end() + _TRAMO])[:1]
    }
    if len(emitido) != 1:
        # Con dos («informe emitido el…, certificado expedido el…») no se sabe cuál cuenta.
        return None, None
    hasta = a_fecha(sumar_meses(emitido.pop().isoformat(), meses))
    return hasta, _cita(original, duracion.start(), duracion.end())


def leer_certificado(paginas: list[str]) -> LecturaCertificado:
    """La lectura de un texto ya extraído. Pura."""
    original = "\n".join(paginas)
    texto = fold_text(original)
    if len(texto) != len(original):
        # Plegar puede cambiar la longitud (ligaduras): entonces las posiciones no valen.
        original = texto
    tipo, nombre = _que_es(" ".join(texto.split()))
    hasta, cita = _hasta_cuando(original, texto)
    return LecturaCertificado(tipo=tipo, nombre=nombre, vigente_hasta=hasta, cita=cita)


def leer_pdf(datos: bytes) -> LecturaCertificado:
    return leer_certificado(primeras_paginas(datos))
