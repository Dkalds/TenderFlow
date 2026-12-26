"""Reglas de la ingesta aplicadas a filas ya guardadas, sin releer la fuente.

Las usan los backfills de ``scripts/`` y el reproceso automático
(``scheduler/reprocesos.py``), que las vuelve a aplicar cuando cambian.
"""

from __future__ import annotations

from dataclasses import replace

from config.keywords import etiquetas_con_senal_firme
from db.criterios_precio import CriteriosDeLicitacion, Recalculo
from db.upsert import Licitacion
from scraper.codice_parser import (
    criterio_es_precio,
    peso_precio_de_criterios,
    peso_publicado,
)
from scraper.filters import matches_technology
from scraper.puerta_tecnologica import tiene_cpv_ti


def recalcular(lic: CriteriosDeLicitacion) -> Recalculo:
    """Aplica la regla del parser a las filas guardadas de una licitación.

    ``peso_precio_pct`` sale, como en ``parse_peso_precio``, de los criterios
    raíz del expediente (sin lote ni padre).
    """
    nuevas = {
        c.id: criterio_es_precio(c.tipo_codigo, c.subtipo_codigo, c.descripcion)
        for c in lic.criterios
    }
    raiz = [c for c in lic.criterios if c.lote_numero is None and c.padre_orden is None]
    return Recalculo(
        es_precio=nuevas,
        peso_antes=peso_precio_de_criterios((c.peso, c.es_precio) for c in raiz),
        peso_despues=peso_precio_de_criterios(
            (peso_publicado(c.peso, c.descripcion), nuevas[c.id]) for c in raiz
        ),
    )


def _con(csv: str | None, nuevos: list[str]) -> str:
    """El CSV con ``nuevos`` añadidos, ordenado como lo escribe la ingesta."""
    return ",".join(sorted({v.strip() for v in (csv or "").split(",") if v.strip()} | set(nuevos)))


def reetiquetada(lic: Licitacion) -> Licitacion | None:
    """La fila con ``SAP``, o ``None`` si la regla de la ingesta no se la da."""
    if not tiene_cpv_ti(lic.cpv):
        return None
    descripcion = lic.descripcion if lic.fuente == "ted" else None
    _, coincidencias = matches_technology(lic.titulo, descripcion)
    keywords = etiquetas_con_senal_firme(coincidencias, cpv_ti=True).get("SAP")
    if not keywords:
        return None
    # Las columnas ML van a `None`, como en un conector: el upsert conserva las de
    # la base, que `ml-scoring.yml` puede estar escribiendo a la vez.
    return replace(
        lic,
        tecnologia=_con(lic.tecnologia, ["SAP"]),
        raw_keywords=_con(lic.raw_keywords, list(keywords)),
        ml_proba=None,
        ml_tecnologias=None,
        ml_proba_max=None,
        ml_tech_principal=None,
    )
