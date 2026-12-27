"""Servicio de watchlist — queries para alertas y digests.

Centraliza las queries SQL que usa ``scheduler/watchlist_alerts.py``
para buscar licitaciones y gestionar ``pending_digests``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from db.repositories.watchlist import WatchlistRepository
from observability.logging import get_logger
from shared.dates import instante_utc
from shared.numeric import formatear_euros

log = get_logger(__name__)

_repo = WatchlistRepository()


def query_licitaciones_batch(
    entries: list[dict[str, Any]], default_since: str
) -> dict[int, list[dict[str, Any]]]:
    """Candidatas de cada entrada watchlist, por su ``id``; una consulta por ventana."""
    return _repo.query_licitaciones_batch(entries, default_since)


def store_pending_digest(
    user_key: str,
    recipient: str,
    entry_id: int,
    licitacion_id: str,
    frequency: str,
    matched_at: str,
    *,
    user_id: int | None = None,
) -> bool:
    """Persiste una coincidencia en ``pending_digests``. Devuelve ``True`` si tuvo éxito."""
    return _repo.store_pending_digest(
        user_key=user_key,
        recipient=recipient,
        entry_id=entry_id,
        licitacion_id=licitacion_id,
        frequency=frequency,
        matched_at=matched_at,
        user_id=user_id,
    )


def store_pending_digests(
    user_key: str,
    recipient: str,
    entry_id: int,
    licitacion_ids: Sequence[str],
    frequency: str,
    matched_at: str,
    *,
    user_id: int | None = None,
) -> bool:
    """Varias coincidencias de una entrada en una sola conexión; todas o ninguna."""
    return _repo.store_pending_digests(
        user_key=user_key,
        recipient=recipient,
        entry_id=entry_id,
        licitacion_ids=licitacion_ids,
        frequency=frequency,
        matched_at=matched_at,
        user_id=user_id,
    )


def load_pending_digests(frequency: str) -> list[dict[str, Any]]:
    """Carga los digests pendientes (no enviados) para una frecuencia dada."""
    return _repo.load_pending_digests(frequency)


def mark_digests_sent(digest_ids: list[int]) -> None:
    """Marca los digests como enviados."""
    _repo.mark_digests_sent(digest_ids)


#: Cuánto se reintenta un resumen que no sale antes de darlo por perdido: un
#: buzón imposible, o un entorno sin correo, no puede acumular filas para siempre.
PLAZO_REINTENTO_DIGEST = timedelta(days=3)


def reencolar_digests(digest_ids: list[int], *, user_keys: list[str]) -> int:
    """Deja un resumen fallido para la pasada siguiente; devuelve las filas dadas por perdidas."""
    ahora = datetime.now(UTC)
    return _repo.reencolar_digests(
        digest_ids,
        user_keys=user_keys,
        ahora=ahora.isoformat(),
        perdidos_desde=(ahora - PLAZO_REINTENTO_DIGEST).isoformat(),
    )


#: Tope de reglas que se cruzan por petición del feed.
#:
#: Cada regla es una consulta (``list_matches``), y un lector de feeds pide la
#: URL cada pocos minutos. Las reglas llegan de la más reciente a la más
#: antigua, así que el corte deja fuera las que más tiempo llevan sin tocarse.
MAX_REGLAS_FEED = 25


def _rfc3339(valor: object, por_defecto: str) -> str:
    """Fecha de la licitación en el formato que exige Atom, o ``por_defecto``.

    Una fecha con zona se pasa a UTC antes de escribirle la ``Z``: sellar
    ``10:00+02:00`` como ``10:00Z`` la adelantaba dos horas. Una sin zona (las
    de solo día, que son casi todas) se toma como UTC, igual que antes.
    """
    fecha = instante_utc(valor)
    if fecha is None:
        return por_defecto
    return fecha.strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_atom_feed(
    user_id: int,
    limit: int = 50,
    *,
    organization_id: int | None = None,
) -> str:
    """Feed Atom 1.0 con lo que casan las alertas activas del usuario.

    Las alertas son las reglas de ``/mi-watchlist`` (``watchlist_rules``) y lo
    que casa cada una sale de :func:`services.watchlist_rules.list_matches`, el
    mismo predicado que ``GET /watchlist/rules/{id}/matches``: el feed no puede
    ser una versión más ancha de la alerta. Hasta 2026-10 leía la tabla
    heredada ``watchlist_cpv`` y casaba solo por prefijo CPV, de modo que ni
    veía las reglas que la gente crea hoy ni respetaba su importe mínimo.

    Args:
        user_id: Titular de las reglas.
        limit: Número máximo de entradas del feed.
        organization_id: Organización cuyas reglas se leen: las suyas y las
            que el equipo comparte, las mismas que ve en ``/mi-watchlist``.
            ``None`` lee solo las suyas, en todas sus organizaciones.

    Returns:
        El XML del feed. Sin reglas activas, un feed válido y vacío.
    """
    import html
    from datetime import UTC, datetime

    from services.watchlist_rules import list_matches_batch, list_rules

    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    reglas = [regla for regla in list_rules(user_id, organization_id) if regla.active]
    reglas_evaluadas = reglas[:MAX_REGLAS_FEED]
    truncadas = len(reglas) > MAX_REGLAS_FEED

    vistas: set[str] = set()
    lics: list[dict[str, Any]] = []
    for grupo in list_matches_batch(reglas_evaluadas, limit_per_rule=limit):
        for lic in grupo:
            fid = str(lic.get("id_externo") or "")
            if fid and fid not in vistas:
                vistas.add(fid)
                lics.append(lic)

    lics.sort(key=lambda lic: str(lic.get("fecha_publicacion") or ""), reverse=True)
    lics = lics[:limit]

    actualizado = _rfc3339(lics[0].get("fecha_publicacion"), ahora) if lics else ahora
    titulo = "Alertas de TenderFlow" if reglas else "Alertas de TenderFlow — sin alertas activas"
    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom">',
        f"  <title>{html.escape(titulo)}</title>",
    ]
    if truncadas:
        subtitulo = (
            f"Se evaluaron {MAX_REGLAS_FEED} de {len(reglas)} alertas activas (límite del feed)."
        )
        parts.append(f"  <subtitle>{html.escape(subtitulo)}</subtitle>")
    parts += [
        f"  <id>urn:watchlist:{user_id}</id>",
        f"  <updated>{actualizado}</updated>",
        # Atom exige autor en el feed si las entradas no lo llevan.
        "  <author><name>TenderFlow</name></author>",
        # Sin la query: el enlace `self` lo lee el lector y no debe repetir la
        # clave que vino en `?token=`.
        '  <link rel="self" type="application/atom+xml" href="/api/v1/watchlist/feed.xml"/>',
    ]

    for lic in lics:
        fid = html.escape(str(lic.get("id_externo", "")))
        title = html.escape(str(lic.get("titulo") or "(Sin título)"))
        url = html.escape(str(lic.get("url") or ""))
        org = html.escape(str(lic.get("organo_contratacion") or ""))
        importe = lic.get("importe")
        importe_str = formatear_euros(importe) if importe else "—"
        parts += [
            "  <entry>",
            f"    <id>urn:licitacion:{fid}</id>",
            f"    <title>{title}</title>",
            f"    <updated>{_rfc3339(lic.get('fecha_publicacion'), actualizado)}</updated>",
            f"    <content type='text'>Órgano: {org} | Importe: {importe_str}</content>",
        ]
        if url:
            parts.append(f'    <link href="{url}"/>')
        parts.append("  </entry>")

    parts.append("</feed>")
    return "\n".join(parts)
