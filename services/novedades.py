"""F5.4 — qué ha cambiado desde tu última visita.

Quien entra una vez al día no quiere el catálogo: quiere saber qué se movió en
lo suyo desde ayer. El Resumen tiene «novedades de mercado» —expedientes
nuevos del corpus— y eso responde a otra pregunta: qué hay de nuevo en el
mundo, no qué ha pasado con **mis** expedientes, **mis** pliegos y el pipeline
de **mi equipo**.

Cuatro fuentes, un solo diff
----------------------------
Cambios en lo seguido (F5.3, ya nombrados), documentos nuevos (F5.1), recursos
resueltos (F5.2) y oportunidades del equipo que se movieron. Se fusionan y se
ordenan por fecha, porque el usuario piensa en «qué ha pasado», no en «qué ha
pasado en cada una de las cuatro tablas».

Cero ítems no es una banda vacía
--------------------------------
Con nada que contar, la respuesta dice explícitamente que no ha cambiado nada
desde la última visita. Una banda vacía se lee como que la pieza está rota;
«sin novedades desde el jueves» se lee como lo que es, y además confirma que
el producto estaba mirando.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from db.notifications import marcar_visita_ficha, ultima_visita_ficha
from db.repositories.novedades import NovedadesRepository
from observability.logging import get_logger
from services.avisos import (
    Aviso,
    aviso_documento_nuevo,
    aviso_recurso,
    clasificar_cambio,
    rellena_un_hueco,
)
from shared.dates import instante_utc as _instante

log = get_logger(__name__)

_repo = NovedadesRepository()

__all__ = [
    "NOMBRE_FASE",
    "Novedad",
    "NovedadesDesdeUltimaVisita",
    "VisitaMarcada",
    "corte_ultima_visita",
    "desde_ultima_visita",
]

#: Ventana máxima hacia atrás. Sin tope, la primera visita de alguien que
#: llevaba tres meses fuera traería tres meses de cambios y el diff dejaría de
#: ser un diff. Catorce días es lo que cabe leer de una sentada.
DIAS_MAXIMOS = 14

#: Los nombres de fase de `statusCopy` (`web/src/components/pursuits/pursuit-presenters.tsx`):
#: la línea se compone aquí y la web la pinta tal cual. También los lee el PDF de
#: la oportunidad (`services/pursuits_ficha.py`).
NOMBRE_FASE: dict[str, str] = {
    "identified": "Identificada",
    "qualifying": "En cualificación",
    "go_no_go": "Decisión",
    "preparing": "Preparando oferta",
    "submitted": "Presentada",
    "won": "Ganada",
    "lost": "Perdida",
    "withdrawn": "Retirada",
}


class Novedad(BaseModel):
    """Una línea del diff personal."""

    model_config = ConfigDict(extra="forbid")

    #: Uno de `SUBTIPOS` de `services/avisos.py`, o `pursuit` para el equipo.
    subtipo: str
    titulo: str
    detalle: str | None = None
    #: Expediente al que se refiere, para poder abrirlo.
    licitacion_id: str | None = None
    #: ISO. Ordena el diff.
    cuando: str


class NovedadesDesdeUltimaVisita(BaseModel):
    """El diff personal del Resumen."""

    model_config = ConfigDict(extra="forbid")

    #: Marca desde la que se calculó, para que la UI pueda decir «desde el
    #: jueves» en vez de «recientemente».
    desde: str
    items: list[Novedad] = Field(default_factory=list)
    #: Conteo por subtipo, para agrupar sin recontar.
    por_subtipo: dict[str, int] = Field(default_factory=dict)
    #: `True` cuando la ventana se recortó a `DIAS_MAXIMOS`: la UI lo dice, en
    #: vez de dar a entender que no pasó nada antes.
    ventana_recortada: bool = False


class VisitaMarcada(BaseModel):
    """Respuesta de «marcar todo como visto»: la nueva marca de última visita."""

    model_config = ConfigDict(extra="forbid")

    #: ISO-8601 UTC. La siguiente lectura de la banda calcula desde aquí.
    visto_en: str


#: Clave de orden de los ítems sin fecha legible: quedan por debajo de todos.
_SIN_INSTANTE = datetime.min.replace(tzinfo=UTC)


def _cuando_iso(cuando: object) -> str:
    """``cuando`` en ISO-8601 UTC con ``T``, que es lo que el cliente sabe leer.

    El ``2026-09-16 15:00:00+00`` de un pliego antiguo no es un ``dateTime``
    válido para ``<time>`` y ``Date`` no lo lee en todos los navegadores. Una
    fecha sin hora se deja como está (decir «00:00» sería inventar la hora), y
    lo ilegible también: el orden ya lo manda al final.
    """
    texto = str(cuando or "")
    if len(texto) <= 10:
        return texto
    instante = _instante(texto)
    return instante.isoformat() if instante is not None else texto


def _a_novedad(aviso: Aviso, licitacion_id: str | None, cuando: Any) -> Novedad:
    return Novedad(
        subtipo=aviso.subtipo,
        titulo=aviso.titulo,
        detalle=aviso.detalle,
        licitacion_id=str(licitacion_id) if licitacion_id else None,
        cuando=_cuando_iso(cuando),
    )


def _snapshot(raw: Any) -> dict[str, Any]:
    """El estado anterior guardado en el historial, o ``{}`` si no se entiende."""
    try:
        parsed = json.loads(str(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _campos(raw: Any) -> list[str]:
    """``changed_fields`` viene como JSON o como CSV según la época."""
    texto = str(raw or "").strip()
    if not texto:
        return []
    if texto.startswith("["):
        try:
            parsed = json.loads(texto)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        return [str(v) for v in parsed] if isinstance(parsed, list) else []
    return [p.strip() for p in texto.split(",") if p.strip()]


def _aviso_de(fila: Mapping[str, object]) -> Aviso | None:
    """El cambio de una fila del historial, o ``None`` si solo rellenó huecos."""
    anterior = _snapshot(fila.get("snapshot_json"))
    campos = _campos(fila.get("changed_fields"))
    if campos and all(rellena_un_hueco(campo, anterior) for campo in campos):
        return None
    return clasificar_cambio(
        anterior,
        {
            "estado": fila.get("estado"),
            "fecha_limite": fila.get("fecha_limite"),
            "importe": fila.get("importe"),
        },
        campos,
    )


def corte_ultima_visita(last_seen: str | None) -> tuple[datetime, bool]:
    """Desde cuándo mira el Resumen, y si ese corte se recortó al tope.

    ``last_seen`` es la última visita (:func:`db.notifications.get_last_seen_ts`).
    Sin ella —primera visita, o un valor ilegible— el corte es el tope de
    :data:`DIAS_MAXIMOS`; con una anterior al tope, también, y entonces
    ``recortada`` es ``True``.

    Es función aparte porque el Resumen tiene dos bandas «desde tu última
    visita» —lo que sigues (:func:`desde_ultima_visita`) y las licitaciones
    nuevas del mercado (``/analytics/resumen/novedades``)— y las dos tienen que
    decir **la misma fecha**: con dos cortes distintos la pantalla afirmaba dos
    últimas visitas a la vez, y «Marcar todo como visto» solo movía una.
    """
    tope = datetime.now(UTC) - timedelta(days=DIAS_MAXIMOS)
    if not last_seen:
        return tope, False
    # En UTC siempre: el corte viaja al SQL como texto y se compara con
    # columnas escritas en UTC, así que una marca en `+02:00` cortaría en su
    # hora de pared y dejaría fuera las dos horas siguientes.
    marcado = _instante(last_seen)
    if marcado is None:
        log.warning("novedades_last_seen_invalido", valor=str(last_seen)[:40])
        return tope, False
    if marcado < tope:
        return tope, True
    return marcado, False


def desde_ultima_visita(
    *,
    user_id: int,
    last_seen: str | None,
    organization_id: int | None = None,
    limit: int = 40,
) -> NovedadesDesdeUltimaVisita:
    """El diff personal desde ``last_seen``.

    Lo seguido es lo de ``user_id``; un favorito anterior a v129 sin id lo
    resuelve la base por la clave del correo actual (``db/repositories/novedades.py``).

    Sin ``last_seen`` —primera visita, o navegador nuevo— se usa la ventana
    máxima. No se devuelve vacío: alguien que entra por primera vez desde otro
    equipo también quiere ver qué pasó, y decirle «nada» sería falso.

    Cada fuente va en su propio ``try``: que el historial esté caído no puede
    esconder los documentos nuevos. Es la misma decisión que toman el Radar y
    la búsqueda global, por el mismo motivo.
    """
    desde, recortada = corte_ultima_visita(last_seen)
    desde_iso = desde.isoformat()
    items: list[Novedad] = []

    try:
        for fila in _repo.cambios_en_seguidos(user_id=user_id, desde_iso=desde_iso, limit=limit):
            if aviso := _aviso_de(fila):
                items.append(
                    _a_novedad(aviso, _texto(fila.get("id_externo")), fila.get("captured_at"))
                )
    except Exception:
        log.warning("novedades_cambios_error", exc_info=True)

    try:
        for fila in _repo.documentos_nuevos_en_seguidos(
            user_id=user_id, desde_iso=desde_iso, limit=limit
        ):
            items.append(
                _a_novedad(
                    aviso_documento_nuevo(_texto(fila.get("tipo"))),
                    _texto(fila.get("licitacion_id")),
                    fila.get("publicado_en"),
                )
            )
    except Exception:
        log.warning("novedades_documentos_error", exc_info=True)

    try:
        for fila in _repo.recursos_en_seguidos(user_id=user_id, desde_iso=desde_iso):
            items.append(
                _a_novedad(
                    aviso_recurso(_texto(fila.get("sentido"))),
                    _texto(fila.get("licitacion_id")),
                    fila.get("llegada"),
                )
            )
    except Exception:
        log.warning("novedades_recursos_error", exc_info=True)

    if organization_id is not None:
        try:
            for fila in _repo.pursuits_movidos(organization_id, desde_iso=desde_iso):
                titulo = str(fila.get("titulo") or fila.get("licitacion_id") or "")
                fase = str(fila.get("status") or "")
                items.append(
                    Novedad(
                        subtipo="pursuit",
                        titulo=f"Tu equipo movió «{textwrap.shorten(titulo, 70, placeholder='…')}»",
                        detalle=f"Ahora está en {NOMBRE_FASE.get(fase, fase)}.",
                        licitacion_id=str(fila.get("licitacion_id") or "") or None,
                        cuando=_cuando_iso(fila.get("created_at")),
                    )
                )
        except Exception:
            log.warning("novedades_pursuits_error", exc_info=True)

    # Orden por instante descendente, no por el texto (ver `_instante`). Las
    # que vienen sin fecha legible caen al final en vez de encabezar el diff.
    #
    # La clave empieza por «tiene instante» y no por «no lo tiene»: con
    # `reverse=True` la tupla entera se invierte, así que `(True, …)` para los
    # sin fecha los pondría **por encima** de cualquier fecha real.
    def _clave(n: Novedad) -> tuple[bool, datetime]:
        instante = _instante(n.cuando)
        return (instante is not None, instante or _SIN_INSTANTE)

    items.sort(key=_clave, reverse=True)
    items = items[:limit]

    por_subtipo: dict[str, int] = {}
    for item in items:
        por_subtipo[item.subtipo] = por_subtipo.get(item.subtipo, 0) + 1

    return NovedadesDesdeUltimaVisita(
        desde=desde_iso,
        items=items,
        por_subtipo=por_subtipo,
        ventana_recortada=recortada,
    )


class NovedadesDeFicha(BaseModel):
    """Lo que cambió en un expediente desde la visita anterior a su ficha."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    #: Visita anterior, ISO. ``None`` la primera vez: no hay con qué comparar y
    #: la ficha no enseña la franja.
    desde: str | None = None
    items: list[Novedad] = Field(default_factory=list)
    #: La visita que se acaba de registrar; la siguiente compara desde aquí.
    visto_en: str


def visita_a_ficha(user_id: int, licitacion_id: str, *, limit: int = 20) -> NovedadesDeFicha:
    """Registra la visita a la ficha y devuelve lo que cambió desde la anterior.

    Leer y marcar van juntos: con un GET y un POST separados, una segunda
    pestaña o un reintento leería contra una marca que ya movió la primera.
    Las tres fuentes son las de :func:`desde_ultima_visita` acotadas al
    expediente, cada una en su ``try`` por el mismo motivo.
    """
    anterior = ultima_visita_ficha(user_id, licitacion_id)
    items: list[Novedad] = []
    if anterior:
        items = _novedades_de_ficha(licitacion_id, desde_iso=anterior, limit=limit)
    visto_en = marcar_visita_ficha(user_id, licitacion_id)
    return NovedadesDeFicha(
        licitacion_id=licitacion_id,
        desde=_cuando_iso(anterior) if anterior else None,
        items=items,
        visto_en=visto_en,
    )


def _texto(valor: object) -> str | None:
    return str(valor) if valor is not None else None


def _novedades_de_ficha(licitacion_id: str, *, desde_iso: str, limit: int) -> list[Novedad]:
    items: list[Novedad] = []
    try:
        for fila in _repo.cambios_de(licitacion_id, desde_iso=desde_iso, limit=limit):
            if aviso := _aviso_de(fila):
                items.append(_a_novedad(aviso, licitacion_id, fila.get("captured_at")))
    except Exception:
        log.warning("novedades_ficha_cambios_error", exc_info=True)
    try:
        for fila in _repo.documentos_nuevos_de(licitacion_id, desde_iso=desde_iso, limit=limit):
            items.append(
                _a_novedad(
                    aviso_documento_nuevo(_texto(fila.get("tipo"))),
                    licitacion_id,
                    fila.get("publicado_en"),
                )
            )
    except Exception:
        log.warning("novedades_ficha_documentos_error", exc_info=True)
    try:
        for fila in _repo.recursos_de(licitacion_id, desde_iso=desde_iso):
            items.append(
                _a_novedad(
                    aviso_recurso(_texto(fila.get("sentido"))), licitacion_id, fila.get("llegada")
                )
            )
    except Exception:
        log.warning("novedades_ficha_recursos_error", exc_info=True)

    def _clave(n: Novedad) -> tuple[bool, datetime]:
        instante = _instante(n.cuando)
        return (instante is not None, instante or _SIN_INSTANTE)

    items.sort(key=_clave, reverse=True)
    return items[:limit]
