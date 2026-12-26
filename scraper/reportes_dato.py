"""Contrasta con la fuente lo que los usuarios reportan como mal (F6.2).

Paso ``reportes_dato`` del cierre, una vez al día. Por cada reporte abierto:

1. Si la fuente deja leer un aviso suelto (TED por número de publicación, PSCP
   por expediente), se relee y se escribe por el upsert de siempre: si publica
   otra cosa, el dato queda corregido ahí mismo, con su historial.
2. Se compara lo que hay ahora con lo que había al reportar
   (``services.reportes_dato.contrastar``) y se cierra: ``corregido`` o
   ``coincide_con_la_fuente``.

PLACSP y el resto no se pueden leer por expediente (``robots.txt`` de PLACSP
excluye las fichas y el ZIP mensual no cabe en un cierre): el reporte espera a que
la ingesta normal vuelva a traer la fila. Si en :data:`MAX_INTENTOS` días no pasa,
se cierra ``no_contrastable``.

De los ``no_contrastable`` se avisa al propietario: son los únicos que piden que
alguien mire. Vive en ``scraper/`` porque lee de la fuente; las reglas están en
``services/reportes_dato.py``. Se apaga con ``REPORTES_DATO_BUDGET_S=0``.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from db.repositories.base import PREFIJO_AUTO
from db.repositories.feedback import FeedbackRepository
from observability.alerts import notify
from observability.logging import get_logger
from scraper.connectors.base import escribir_relectura
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector
from services.reportes_dato import (
    NO_CONTRASTABLE,
    PREFIJO_SOURCE,
    Resolucion,
    cerrar,
    contrastar,
    huella,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from db.repositories.feedback import DatosReportables, ReporteAbierto

log = get_logger(__name__)

_repo = FeedbackRepository()

#: Una pasada al día: una semana esperando a que la fuente vuelva a hablar.
MAX_INTENTOS: Final = 7

#: Reportes por pasada. El 2026-12-26 había dos en total.
_MAX_POR_PASADA: Final = 50

#: Lo que se lee de la fuente. ``duplicado`` lo decide la cola de duplicados.
_TIPOS_DE_LA_FUENTE: Final = frozenset({"importe", "ccaa", "adjudicatario"})

#: Fuentes que dejan leer un aviso suelto.
_CONECTORES: Final[dict[str, type[TedConnector] | type[PscpConnector]]] = {
    "ted": TedConnector,
    "pscp": PscpConnector,
}


@dataclass(slots=True)
class ResumenReportes:
    """Qué hizo una pasada de :func:`resolver_reportes`."""

    evaluados: int = 0
    releidos: int = 0
    por_estado: Counter[str] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, object]:
        return {
            "evaluados": self.evaluados,
            "releidos": self.releidos,
            "por_estado": dict(self.por_estado),
        }


def _releer(ids_por_fuente: Mapping[str, list[str]], quedan: Callable[[], float]) -> int:
    """Relee y escribe. Una fuente caída no impide contrastar el resto."""
    releidos = 0
    for fuente, ids in ids_por_fuente.items():
        if quedan() <= 0:
            break
        try:
            conector = _CONECTORES[fuente]()
            avisos = conector.releer(ids, presupuesto_s=quedan())
            escribir_relectura(conector, avisos)
            releidos += len(avisos)
        except Exception:
            log.warning("reportes_dato_relectura_fallida", fuente=fuente, exc_info=True)
    return releidos


def _completar_huella(reporte: ReporteAbierto, datos: DatosReportables | None) -> str | None:
    """La huella del reporte; la de ahora si se envió antes de guardarla (v210)."""
    if reporte["huella"] is not None:
        return reporte["huella"]
    actual = huella(reporte["tipo"], datos)
    if actual is not None:
        _repo.fijar_huella(reporte["id"], actual)
    return actual


def resolver_reportes(
    *, presupuesto_s: float, reloj: Callable[[], float] = time.monotonic
) -> ResumenReportes:
    """Contrasta y cierra los reportes abiertos. El presupuesto acota la red."""
    inicio = reloj()
    resumen = ResumenReportes()
    reportes = _repo.reportes_por_contrastar(prefijo=PREFIJO_SOURCE, limit=_MAX_POR_PASADA)
    if not reportes:
        return resumen
    expedientes = sorted({r["expediente"] for r in reportes})
    antes = _repo.datos_reportables(expedientes)
    huellas = {r["id"]: _completar_huella(r, antes.get(r["expediente"])) for r in reportes}

    por_fuente: dict[str, list[str]] = {}
    for id_externo in sorted(
        {r["expediente"] for r in reportes if r["tipo"] in _TIPOS_DE_LA_FUENTE}
    ):
        fuente = antes[id_externo]["fuente"] if id_externo in antes else None
        if fuente in _CONECTORES:
            por_fuente.setdefault(str(fuente), []).append(id_externo)
    resumen.releidos = _releer(por_fuente, lambda: presupuesto_s - (reloj() - inicio))

    ahora = _repo.datos_reportables(expedientes)
    sin_contrastar: list[str] = []
    for reporte in reportes:
        resumen.evaluados += 1
        veredicto = contrastar(
            reporte["tipo"],
            creado_en=reporte["created_at"],
            huella_reportada=huellas[reporte["id"]],
            datos=ahora.get(reporte["expediente"]),
        )
        if veredicto is None:
            if reporte["intentos"] + 1 < MAX_INTENTOS:
                _repo.anotar_intento(reporte["id"])
                resumen.por_estado["abierto"] += 1
                continue
            veredicto = Resolucion(NO_CONTRASTABLE, "la_fuente_no_se_ha_vuelto_a_leer")
        if not cerrar(
            reporte["id"],
            estado=veredicto.estado,
            resuelto_por=f"{PREFIJO_AUTO}{veredicto.regla}",
        ):
            continue
        resumen.por_estado[veredicto.estado] += 1
        if veredicto.estado == NO_CONTRASTABLE:
            sin_contrastar.append(f"- {reporte['tipo']} · {reporte['expediente']}")
    if sin_contrastar:
        notify(
            "warn",
            f"{len(sin_contrastar)} reporte(s) de dato sin poder contrastar",
            "La fuente no permite comprobar estos reportes de usuarios. Se deciden en "
            "Administración > Datos, donde está su comentario:\n" + "\n".join(sin_contrastar),
        )
    log.info("reportes_dato_resueltos", **resumen.as_dict())
    return resumen
