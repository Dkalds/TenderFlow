"""Por qué no salió la ficha de un pliego, dicho para quien no lee excepciones.

Se clasifica con las mismas subcadenas que deciden los reintentos
(``FALLOS_DE_DOCUMENTOS`` y ``FALLOS_DEL_PROVEEDOR``): la consola y el selector no
pueden llamar de dos formas al mismo fallo. ``tests/test_unit_motivos_ficha.py``
comprueba que las dos listas están enteras aquí.
"""

from __future__ import annotations

from typing import Final, Literal, NamedTuple

OrigenFallo = Literal["documento", "proveedor", "otro"]


class MotivoFicha(NamedTuple):
    origen: OrigenFallo
    texto: str


_DEL_DOCUMENTO: Final[dict[str, str]] = {
    "no referencia ningún pliego descargable": "El anuncio no enlaza ningún pliego",
    "ha publicado el pliego": "PLACSP anuncia el pliego, pero aún no lo ha publicado",
    "PLACSP no está respondiendo": "PLACSP no respondía al descargar los documentos",
    "siguen en cola de procesado": "Los documentos están esperando a que se lean",
    "en un formato que todavía no": "El pliego está en un formato que no sabemos leer",
    "sin capa de texto": "El pliego está escaneado y no se le pudo sacar el texto",
    "No se pudo extraer texto de los pliegos": "Las descargas de los documentos fallaron",
    "No hay texto por página": "Los documentos no tienen texto que leer",
    # Fuera de FALLOS_DE_DOCUMENTOS: el selector no lo distingue de un fallo genérico.
    "ha rechazado la descarga de los documentos": "La plataforma de origen bloqueó la descarga",
}

_DEL_PROVEEDOR: Final[dict[str, str]] = {
    "El proveedor rechazó la API key": "El proveedor de IA rechazó nuestra clave",
    "El proveedor no sirve el modelo": "El proveedor de IA ya no ofrece el modelo",
    "no disponible. Modelos soportados": "El modelo elegido no está entre los admitidos",
    "devolvió una respuesta vacía": "El proveedor de IA contestó en blanco",
    "superó el tope de": "El proveedor de IA tardó más de lo permitido",
    "no hay segundo lector": "Falta un segundo modelo que confirme lo dudoso",
    "el segundo lector no contestó": "El segundo modelo, el que confirma, no contestó",
}

#: Cómo acaba todo ``json.JSONDecodeError`` y qué dice el extractor sin JSON.
_ILEGIBLES: Final = ("(char ", "no devolvió un objeto JSON")


def motivo_de_ficha(error_detail: str | None) -> MotivoFicha:
    detalle = error_detail or ""
    for subcadena, texto in _DEL_DOCUMENTO.items():
        if subcadena in detalle:
            return MotivoFicha("documento", texto)
    for subcadena, texto in _DEL_PROVEEDOR.items():
        if subcadena in detalle:
            return MotivoFicha("proveedor", texto)
    if any(s in detalle for s in _ILEGIBLES):
        return MotivoFicha("otro", "El modelo contestó algo que no se pudo leer")
    return MotivoFicha("otro", "Otro fallo al sacar la ficha")
