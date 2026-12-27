"""La plantilla de la memoria técnica en Word, a partir del guion ya generado.

D33 sigue mandando: **no lleva una sola frase redactada**. Lleva la estructura
—un apartado por criterio— y, en el estilo «Guía», qué hay que cubrir, dónde lo
pide el pliego y los extractos literales de los documentos de la organización.
Debajo de cada punto queda un párrafo en blanco para el equipo.

Todo lo que no escribe el equipo va en ese único estilo a propósito: en Word se
selecciona entero («Seleccionar texto con formato similar») y se borra de una
vez antes de presentar.
"""

from __future__ import annotations

from collections.abc import Mapping

from services.docx_minimo import CONTENT_TYPE_DOCX, componer_docx, parrafo
from services.rag.guion_oferta import (
    CITAS_FALLIDAS,
    DE_TUS_DOCUMENTOS,
    SIN_BASE,
    GuionOferta,
    PuntoGuion,
    guion_para_descargar,
    origen_de_cita,
    referencias,
)

__all__ = ["CONTENT_TYPE_DOCX", "componer_memoria", "memoria_docx"]

_AVISO = (
    "Lo que va en este formato es guía: bórralo antes de presentar. Los puntos salen del "
    "pliego y los propone la IA; contrasta cada uno con la página que cita."
)
_AVISO_SOBRES = (
    "Comprueba en el pliego qué va en cada sobre: adelantar aquí el precio u otro dato que se "
    "valora con fórmula puede dejar fuera la oferta."
)


def _guia_del_punto(punto: PuntoGuion, nombres: Mapping[int, str]) -> str:
    refs = SIN_BASE if punto.sin_base else referencias(punto, nombres)
    return f"{punto.texto} [{refs}]" if refs else punto.texto


def componer_memoria(
    guion: GuionOferta,
    nombres: Mapping[int, str] | None = None,
    *,
    titulo: str | None = None,
) -> bytes:
    """El ``.docx`` con un apartado por criterio y hueco para redactar cada punto.

    ``nombres`` traduce ``documento_id`` a nombre de fichero y ``titulo`` es el
    objeto del contrato; sin ellos salen el id y el número de expediente.
    """
    nombres = nombres or {}
    cuerpo = [
        parrafo("Memoria técnica", "Title"),
        parrafo(titulo or f"Expediente {guion.licitacion_id}", "Subtitle"),
        parrafo(_AVISO, "Guia"),
        parrafo(_AVISO_SOBRES, "Guia"),
    ]
    if guion.citas_organizacion_fallidas:
        cuerpo.append(parrafo(CITAS_FALLIDAS, "Guia"))
    for numero, criterio in enumerate(guion.criterios, start=1):
        cuerpo.append(parrafo(f"{numero}. {criterio.criterio}", "Heading1"))
        if criterio.peso_pct is not None:
            cuerpo.append(parrafo(f"Vale {criterio.peso_pct:g} puntos.", "Guia"))
        if criterio.citas_organizacion:
            cuerpo.append(parrafo(f"{DE_TUS_DOCUMENTOS}:", "Guia"))
            cuerpo.extend(
                parrafo(f"«{cita.cita}» [{origen_de_cita(cita)}]", "Guia")
                for cita in criterio.citas_organizacion
            )
            # Sin él, los extractos y el primer punto se leen como un bloque.
            cuerpo.append(parrafo())
        for punto in criterio.puntos:
            cuerpo.append(parrafo(_guia_del_punto(punto, nombres), "Guia"))
            cuerpo.append(parrafo())
    return componer_docx(cuerpo, titulo=f"Memoria técnica — {guion.licitacion_id}")


def memoria_docx(licitacion_id: str, organization_id: int | None = None) -> bytes | None:
    """La plantilla del guion ya generado, o ``None`` si no lo hay. Nunca llama al LLM."""
    from db.repositories.licitaciones import LicitacionRepository

    descarga = guion_para_descargar(licitacion_id, organization_id)
    if descarga is None:
        return None
    guion, nombres = descarga
    filas = LicitacionRepository().get_by_ids([licitacion_id])
    return componer_memoria(guion, nombres, titulo=filas[0]["titulo"] if filas else None)
