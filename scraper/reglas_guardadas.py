"""Reglas de la ingesta aplicadas a filas ya guardadas, sin releer la fuente.

Las usan los backfills de ``scripts/`` y el reproceso automático
(``scheduler/reprocesos.py``), que las vuelve a aplicar cuando cambian.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from config.constants import CPV_PREFIXES_OTRO_SECTOR
from config.keywords import etiquetas_con_senal_firme
from db.criterios_precio import CriteriosDeLicitacion, Recalculo
from db.events import casaron_con_una_alerta
from db.reparaciones_datos import avisos_con_cpv_principal
from db.repositories.dedupe import (
    canonicas_de,
    tapadas_por_un_aviso_del_radar,
    tapan_un_aviso_del_radar,
)
from db.repositories.feedback import FeedbackRepository
from db.repositories.purga_licitaciones import ids_protegidos
from db.upsert import Licitacion
from scraper.codice_parser import (
    criterio_es_precio,
    peso_precio_de_criterios,
    peso_publicado,
)
from scraper.filters import matches_technology
from scraper.puerta_tecnologica import MOTIVO_OTRO_CPV_TI, es_de_otro_sector, tiene_cpv_ti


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


def _se_quedan(ids: Sequence[str]) -> set[str]:
    """De ``ids``, todas de otro sector, las que siguen en el radar aun así.

    Las que un cliente sigue, tiene entre manos o casaron con su alerta, y las que una
    persona revisó como tecnología: fuera del radar dejarían de actualizarse sin avisar a
    nadie. Y con ellas la que está escondida detrás: el expediente de PLACSP que entró por
    su aviso TED solo se refresca mientras el aviso siga. Después, las que tapan a otra que
    se queda.
    """
    canonicas = canonicas_de(ids)
    todas = [*ids, *canonicas.values()]
    de_una_persona = (
        ids_protegidos(todas)
        | casaron_con_una_alerta(todas)
        | FeedbackRepository().revisadas_como_ti(todas)
    )
    quedan = {i for i in ids if i in de_una_persona or canonicas.get(i) in de_una_persona}
    return quedan | tapan_un_aviso_del_radar([i for i in ids if i not in quedan])


def se_queda(*ids: str) -> bool:
    """¿Se queda alguna de ``ids``, las versiones de un mismo anuncio? Para la ingesta.

    Si la consulta falla, lanza: el runner lleva el aviso a la DLQ. Darlo por descartado
    perdería la actualización, porque el cursor avanza igual.
    """
    return bool(_se_quedan(ids))


def de_otro_sector() -> list[str]:
    """Los ``id_externo`` del radar que la ingesta ya no admitiría por su CPV principal.

    Con las mismas excepciones que ella, :func:`se_queda` y la que entró por otro CPV, y
    una más: la escondida detrás de otra que se queda, porque es quien la refresca.
    """
    salen = [
        a.id_externo
        for a in avisos_con_cpv_principal(CPV_PREFIXES_OTRO_SECTOR)
        if a.motivo != MOTIVO_OTRO_CPV_TI and es_de_otro_sector(a.cpv, a.titulo, a.descripcion)
    ]
    quedan = _se_quedan(salen)
    quedan |= tapadas_por_un_aviso_del_radar([i for i in salen if i not in quedan])
    return [i for i in salen if i not in quedan]
