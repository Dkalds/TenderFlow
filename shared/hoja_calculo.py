"""Las filas de una hoja de cálculo ajena (``.xlsx`` o ``.csv``), como texto.

Un ``.xlsx`` es un ZIP con XML dentro que sube cualquiera: se lee en un proceso
aparte, con memoria y tiempo acotados, después de medir cuánto ocupa descomprimido.
De una fórmula se lee el resultado que guardó Excel; aquí no se evalúa nada.
"""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Final, NamedTuple

from shared.memoria import acotar_memoria

#: Una hoja con miles de ofertas no llega a medio mega; el resto es formato e imágenes.
MAX_BYTES: Final = 5 * 1024 * 1024
#: Filas con algo escrito, cabecera y títulos aparte.
MAX_FILAS: Final = 2_000
#: Cuántas filas de más se admiten por los títulos que van encima de la cabecera.
MARGEN_TITULOS: Final = 20
MAX_COLUMNAS: Final = 60
MAX_CELDA: Final = 1_000
_MAX_HOJAS = 10
#: El tope de Excel para el nombre de una pestaña.
_MAX_NOMBRE = 31
#: Letras entre todas las celdas, las que caben en un CSV. Excel guarda un texto una vez y lo
#: cita en cada celda: sin este tope, un fichero de 99 KB salía como más de un giga.
_MAX_TEXTO = MAX_BYTES
_MAX_DESCOMPRIMIDO = 40 * 1024 * 1024
_MAX_MEMORIA_BYTES = 512 * 1024 * 1024
_ESPERA_SEGUNDOS = 20
_RAIZ = Path(__file__).resolve().parents[1]

_ZIP = b"PK\x03\x04"
#: El contenedor de los ``.xls`` y de los ``.xlsx`` con contraseña.
_OLE = b"\xd0\xcf\x11\xe0"


class HojaIlegibleError(ValueError):
    """El fichero no se puede leer como hoja de cálculo. Su mensaje es para la persona."""


class HojaDemasiadoGrandeError(HojaIlegibleError):
    """Pasa de los topes de tamaño o de filas."""


class FilaDeHoja(NamedTuple):
    """Una fila con algo escrito y el número que tiene en la hoja."""

    n: int
    celdas: list[str]


class Pestana(NamedTuple):
    """Una hoja visible con algo escrito. Sin filas, es una que no se llegó a abrir."""

    nombre: str
    filas: list[FilaDeHoja]


def leer_hojas(datos: bytes) -> list[Pestana]:
    """Las hojas visibles, cada una con sus filas no vacías. Un CSV es una sola, sin nombre."""
    if len(datos) > MAX_BYTES:
        raise HojaDemasiadoGrandeError(
            f"El fichero pasa de {MAX_BYTES // 1024 // 1024} MB. Quita las imágenes y las hojas que sobren."
        )
    if datos.startswith(_OLE):
        raise HojaIlegibleError(
            "Es un Excel antiguo (.xls) o con contraseña. Guárdalo como .xlsx sin contraseña o como CSV."
        )
    hojas = _hojas_de_xlsx(datos) if datos.startswith(_ZIP) else [Pestana("", _filas_de_csv(datos))]
    if not any(hoja.filas for hoja in hojas):
        raise HojaIlegibleError("El fichero no tiene ninguna fila escrita.")
    return hojas


def _con_algo(filas: Iterable[list[str]]) -> Iterator[FilaDeHoja]:
    """Las filas con algo escrito. Pasarse del tope es un error, no un recorte callado."""
    leidas = 0
    for n, celdas in enumerate(filas, start=1):
        limpias = [celda.strip()[:MAX_CELDA] for celda in celdas[:MAX_COLUMNAS]]
        while limpias and not limpias[-1]:
            limpias.pop()
        if not limpias:
            continue
        leidas += 1
        if leidas > MAX_FILAS + MARGEN_TITULOS:
            raise HojaDemasiadoGrandeError(
                f"La hoja pasa de {MAX_FILAS} filas. Pártela en varias y súbelas una a una."
            )
        yield FilaDeHoja(n, limpias)


# ── CSV ─────────────────────────────────────────────────────────────────────


def _decodificar(datos: bytes) -> str:
    """Lo que escribe Excel en español: UTF-8 con BOM, «Texto Unicode» o Windows-1252."""
    if datos.startswith((b"\xff\xfe", b"\xfe\xff")):
        return datos.decode("utf-16", "replace")
    try:
        return datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return datos.decode("cp1252", "replace")


def _filas_de_csv(datos: bytes) -> list[FilaDeHoja]:
    texto = _decodificar(datos)
    if "\0" in texto:
        raise HojaIlegibleError("No es una hoja de cálculo. Sube un .xlsx o un .csv.")
    primera = next((linea for linea in texto.splitlines() if linea.strip()), "")
    if primera.lower().startswith("sep="):
        # La línea con la que Excel apunta el separador: no es una fila.
        separador = primera[4:5] or ";"
        texto = texto.replace(primera, "", 1)
    else:
        separador = max(";\t,", key=primera.count)
    try:
        return list(_con_algo(csv.reader(io.StringIO(texto, newline=""), delimiter=separador)))
    except csv.Error as exc:
        raise HojaIlegibleError("El CSV está mal formado: unas comillas no se cierran.") from exc


# ── XLSX ────────────────────────────────────────────────────────────────────


def _hojas_de_xlsx(datos: bytes) -> list[Pestana]:
    try:
        proceso = subprocess.run(
            [sys.executable, "-m", "shared.hoja_calculo"],
            input=datos,
            capture_output=True,
            timeout=_ESPERA_SEGUNDOS,
            cwd=_RAIZ,
            check=True,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise HojaIlegibleError(
            "No se pudo leer el Excel. Guárdalo otra vez como .xlsx o como CSV."
        ) from exc
    respuesta = json.loads(proceso.stdout)
    if "error" in respuesta:
        raise (HojaDemasiadoGrandeError if respuesta["grande"] else HojaIlegibleError)(
            respuesta["error"]
        )
    return [
        Pestana(nombre, [FilaDeHoja(int(n), celdas) for n, celdas in filas])
        for nombre, filas in respuesta["hojas"]
    ]


def _texto_de_celda(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, date):  # también ``datetime``
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, float):
        # Con coma: «12.345» se leería como doce mil.
        return str(int(valor)) if valor.is_integer() else f"{valor:.2f}".replace(".", ",")
    return str(valor)


def _leer_xlsx(datos: bytes) -> list[Pestana]:
    import zipfile

    # ``openpyxl`` solo lo usa si está, y reserva memoria por hilo al importarse.
    sys.modules["numpy"] = None  # type: ignore[assignment]  # así se declara ausente un módulo
    import openpyxl

    quedan = _MAX_DESCOMPRIMIDO
    with zipfile.ZipFile(io.BytesIO(datos)) as archivo:
        for entrada in archivo.infolist():
            with archivo.open(entrada) as parte:
                contenido = parte.read(quedan + 1)
            quedan -= len(contenido)
            if quedan < 0:
                raise HojaDemasiadoGrandeError("El Excel ocupa demasiado al abrirlo.")
            if b"<!DOCTYPE" in contenido or "<!DOCTYPE".encode("utf-16-le") in contenido:
                raise HojaIlegibleError("El Excel trae contenido que no se admite.")
    with closing(
        openpyxl.load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
    ) as libro:
        visibles = [hoja for hoja in libro.worksheets if hoja.sheet_state == "visible"]
        escrito = sum(len(hoja.title) for hoja in visibles)
        pestanas: list[Pestana] = []
        for hoja in visibles[:_MAX_HOJAS]:
            # El tamaño que declara la hoja puede ser falso, y ``openpyxl`` corta ahí.
            hoja.reset_dimensions()
            filas: list[FilaDeHoja] = []
            for fila in _con_algo(
                [_texto_de_celda(valor) for valor in fila]
                for fila in hoja.iter_rows(max_col=MAX_COLUMNAS, values_only=True)
            ):
                escrito += sum(len(celda) for celda in fila.celdas)
                if escrito > _MAX_TEXTO:
                    raise HojaDemasiadoGrandeError(
                        "El Excel tiene demasiado texto. Deja solo las columnas de las ofertas."
                    )
                filas.append(fila)
            if filas:
                pestanas.append(Pestana(hoja.title[:_MAX_NOMBRE], filas))
        return pestanas + [Pestana(hoja.title[:_MAX_NOMBRE], []) for hoja in visibles[_MAX_HOJAS:]]


if __name__ == "__main__":
    acotar_memoria(_MAX_MEMORIA_BYTES)
    try:
        salida: dict[str, object] = {"hojas": _leer_xlsx(sys.stdin.buffer.read())}
    except HojaIlegibleError as exc:
        salida = {"error": str(exc), "grande": isinstance(exc, HojaDemasiadoGrandeError)}
    json.dump(salida, sys.stdout)
