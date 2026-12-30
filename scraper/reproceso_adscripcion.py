"""Completa ``organo_adscripcion`` con los organismos que ya compraban antes de ella.

La ingesta solo ve los que publican algo nuevo. Los demás salen de donde está su
histórico: PSCP los da todos en una consulta, y PLACSP y las plataformas agregadas
en sus ZIP mensuales, que se leen del más nuevo al más viejo porque basta un
anuncio de cada organismo. No toca ``licitaciones``.

Lo corre de noche ``scheduler.reprocesos`` (``adscripcion-organos``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from db.database import now_utc_iso
from db.repositories import organo_adscripcion as repo
from observability import get_logger
from scraper.codice_parser import (
    ESQUEMAS_ORGANO_AGREGADAS,
    ESQUEMAS_ORGANO_PLACSP,
    adscripcion_de_entry,
    identificador_organo,
)
from scraper.connectors import placsp_agregadas, pscp
from scraper.reproceso_lotes import entries_del_mes
from services.organos_adscripcion import ministerio_de, sector_de

log = get_logger(__name__)

_PREFIJO_PSCP = f"{pscp.SOURCE_ID}:"


@dataclass(frozen=True)
class Resumen:
    #: Organismos sin jerarquía al empezar. Con cero no se descarga nada.
    pendientes: int
    escritas: int


def recalcular() -> int:
    """Vuelve a deducir ministerio y sector de las cadenas guardadas."""
    return repo.guardar(
        [
            replace(
                fila,
                ministerio=ministerio_de(fila.cadena),
                sector=sector_de(fila.nombre, fila.cadena, fila.actividades),
            )
            for fila in repo.todas()
        ]
    )


def completar_pscp() -> int:
    pendientes = {c for c in repo.claves_pendientes() if c.startswith(_PREFIJO_PSCP)}
    if not pendientes:
        return 0
    organismos = pscp.PscpConnector().leer_organismos()
    return repo.guardar([fila for fila in organismos if fila.clave in pendientes])


def completar_mes(mes: str) -> Resumen:
    """Busca los organismos pendientes en los dos ZIP de ``mes`` (``YYYY-MM``)."""
    pendientes = {c for c in repo.claves_pendientes() if not c.startswith(_PREFIJO_PSCP)}
    if not pendientes:
        return Resumen(0, 0)
    year, month = int(mes[:4]), int(mes[5:7])
    filas = []
    leidas = 0
    for entries, esquemas in (
        (entries_del_mes(year, month), ESQUEMAS_ORGANO_PLACSP),
        (
            entries_del_mes(
                year,
                month,
                url_template=placsp_agregadas.URL_ZIP_1044,
                prefijo=placsp_agregadas.SOURCE_ID,
            ),
            ESQUEMAS_ORGANO_AGREGADAS,
        ),
    ):
        for entry in entries:
            leidas += 1
            clave = identificador_organo(entry, esquemas=esquemas)
            if clave in pendientes and (
                fila := adscripcion_de_entry(entry, clave, esquemas=esquemas)
            ):
                filas.append(fila)
    if not leidas and mes < now_utc_iso()[:7]:
        # Una web en mantenimiento se lee igual que un mes sin publicar: si se diera por
        # leído, una mala noche acabaría el reproceso sin haber leído nada.
        raise RuntimeError(f"Ningún ZIP de {mes}: no se da por leído")
    resumen = Resumen(len(pendientes), repo.guardar(filas))
    log.info(
        "reproceso_adscripcion_mes",
        mes=mes,
        pendientes=resumen.pendientes,
        escritas=resumen.escritas,
    )
    return resumen
