"""CRUD sobre ``watchlist_empresas`` — vigilancia de competidores.

El scheduler (scheduler/competitor_alerts.py) consume ``list_all`` y
actualiza ``last_notified_at`` tras cada notificación.

``organization_id`` es obligatoria y no tiene rama ``None``. La tuvo, y esa
rama era el bug de clase que documenta ``api/tenancy.py``: quien omitía el
argumento no obtenía «sin filtrar por organización» como decisión, lo
obtenía por descuido, y el repositorio caía a una query sin ámbito sin
decir nada. Ahora un llamador que la omita falla al tipar.

Desde v181 (ADR-030 fase 3) el usuario se identifica solo por ``user_id``: la
fila es suya por el id, o —si el backfill no pudo resolverlo— por la clave
legada que ``clave_legada_de_usuario(user_id)`` calcula en la base. Ningún
llamador pasa ya la clave: ver ``db/repositories/follows.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import cortes_adjudicacion_noticia, iso_guard

if TYPE_CHECKING:
    from db.repositories.follows import EmpresaSeguida


class ActividadVigilada(TypedDict):
    """Adjudicaciones e importe de una empresa vigilada en la ventana."""

    empresa_id: int
    nombre: str
    adjudicaciones: int
    importe: float


class AdjudicacionVigilada(TypedDict):
    """Una adjudicación reciente de una empresa vigilada, con sus marcas de novedad."""

    empresa_id: int
    nombre: str
    licitacion_id: str
    titulo: str
    organo_contratacion: str | None
    cpv: str | None
    ccaa: str | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    ccaa_nueva: bool
    cpv_nuevo: bool


class EntradaVigilancia(TypedDict):
    """Entrada con destinatario para el job de alertas (:func:`list_all`)."""

    id: int
    user_id: int | None
    empresa_id: int
    nombre_canonico: str
    #: El correo actual de la cuenta, o el guardado en filas anteriores a v129.
    email: str
    frequency: str
    last_notified_at: str | None
    organization_id: int | None


class AdjudicacionNueva(TypedDict):
    """Adjudicación vista por primera vez (:func:`nuevas_adjudicaciones_de_empresa`)."""

    licitacion_id: str
    titulo: str
    organo_contratacion: str | None
    cpv: str | None
    ccaa: str | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    url: str | None
    ccaa_nueva: bool
    cpv_nuevo: bool
    #: False si se adjudicó hace meses y llegó con una carga de histórico.
    es_noticia: bool


class MovimientosVigiladas(TypedDict):
    """Lo que devuelve :func:`movimientos_vigiladas`."""

    resumen: list[ActividadVigilada]
    adjudicaciones: list[AdjudicacionVigilada]


#: Predicado de identidad. Parámetros: ``(user_id, user_id)``.
_IDENT = "(user_id = %s OR (user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))"
_IDENT_W = "(w.user_id = %s OR (w.user_id IS NULL AND w.user_key = clave_legada_de_usuario(%s)))"


@dataclass
class WatchlistEmpresaEntry:
    """Entrada de vigilancia. ``organization_id`` va sin default a propósito.

    Con default ``None`` se podía construir una entrada sin ámbito y escribir
    una fila con organización nula, invisible después para la consulta con
    ámbito: el favorito existía y el usuario no lo veía en ninguna parte.
    """

    user_id: int
    empresa_id: int
    organization_id: int
    email: str | None = None
    frequency: str = "daily"  # 'immediate' | 'daily' | 'weekly'
    visibility: str = "private"


def add_entry(entry: WatchlistEmpresaEntry) -> int | None:
    """Añade una empresa a la watchlist del usuario. Devuelve el id o None si ya existía.

    Una persona tiene una fila por empresa. La que dejó en un equipo del que ya
    salió no cuenta como existente: ni la ve ni le avisa, y se sustituye.
    """
    with connect() as c:
        c.execute(
            f"DELETE FROM watchlist_empresas w WHERE {_IDENT_W} AND w.empresa_id = %s "
            "AND w.organization_id IS NOT NULL AND NOT EXISTS ("
            "  SELECT 1 FROM organization_memberships m "
            "  WHERE m.organization_id = w.organization_id "
            "    AND m.user_id = %s AND m.status = 'active')",
            (entry.user_id, entry.user_id, entry.empresa_id, entry.user_id),
        )
        existing = c.execute(
            f"SELECT id FROM watchlist_empresas WHERE {_IDENT} AND empresa_id = %s",
            (entry.user_id, entry.user_id, entry.empresa_id),
        ).fetchone()
        if existing is not None:
            return None
        row = c.execute(
            "INSERT INTO watchlist_empresas "
            "(user_key, user_id, empresa_id, email, frequency, created_at, "
            " organization_id, visibility) "
            "VALUES (clave_legada_de_usuario(%s), %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                entry.user_id,
                entry.user_id,
                entry.empresa_id,
                entry.email,
                entry.frequency,
                now_utc_iso(),
                entry.organization_id,
                entry.visibility,
            ),
        ).fetchone()
        nuevo_id = int(row[0])

    # Escritura doble hacia `follows` (ADR-031 §B, fase aditiva). `target_id` es
    # texto porque el objetivo es polimórfico; no lanza nunca, por lo mismo que
    # en `db/radar_dismissals.py`.
    from db.repositories import follows as _follows

    _follows.registrar(
        user_id=entry.user_id,
        organization_id=entry.organization_id,
        target_type="empresa",
        target_id=str(entry.empresa_id),
        visibility=entry.visibility,
    )
    return nuevo_id


def remove_entry(user_id: int, empresa_id: int, organization_id: int) -> bool:
    with connect() as c:
        cur = c.execute(
            "DELETE FROM watchlist_empresas WHERE organization_id = %s "
            f"AND empresa_id = %s AND {_IDENT}",
            (organization_id, empresa_id, user_id, user_id),
        )
        borrado = bool(cur.rowcount)
        en_otra = c.execute(
            f"SELECT 1 FROM watchlist_empresas WHERE empresa_id = %s AND {_IDENT}",
            (empresa_id, user_id, user_id),
        ).fetchone()

    from db.repositories import follows as _follows

    # Si la empresa se vigila desde otra organización, allí sigue.
    if en_otra is None:
        _follows.olvidar(
            user_id=user_id,
            target_type="empresa",
            target_id=str(empresa_id),
        )
    return borrado


def list_entries(user_id: int, organization_id: int) -> list[EmpresaSeguida]:
    """Empresas vigiladas por un usuario, con nombre canónico.

    Con ``FOLLOWS_LECTURA`` encendido la pertenencia sale de ``follows``
    (ADR-031 §B, fase 2) y esta tabla sólo aporta correo, frecuencia y último
    aviso: ver :func:`db.repositories.follows.empresas_desde_follows`.
    """
    from db.repositories import follows as _follows

    if _follows.lectura_desde_follows():
        return _follows.empresas_desde_follows(organization_id, user_id=user_id)
    with connect() as c:
        return typed_rows(
            _follows.EmpresaSeguida,
            rows_to_dicts(
                c.execute(
                    "SELECT w.id, w.empresa_id, e.nombre_canonico, e.nif_canonico, "
                    "       w.email, w.frequency, w.created_at, w.last_notified_at, "
                    "       w.organization_id, w.visibility "
                    "FROM watchlist_empresas w "
                    "JOIN empresas e ON e.empresa_id = w.empresa_id "
                    "WHERE w.organization_id = %s "
                    f"AND (w.visibility = 'organization' OR {_IDENT_W}) "
                    "ORDER BY e.nombre_canonico",
                    (organization_id, user_id, user_id),
                )
            ),
        )


#: Techo de adjudicaciones que devuelve :func:`movimientos_vigiladas`. Las
#: señales se construyen sobre estas filas; el resumen por empresa no depende
#: del techo (lo calcula su propio ``GROUP BY``).
MOVIMIENTOS_LIMITE = 200


def movimientos_vigiladas(
    user_id: int,
    organization_id: int,
    *,
    desde_iso: str,
    limit: int = MOVIMIENTOS_LIMITE,
) -> MovimientosVigiladas:
    """Adjudicaciones recientes de las empresas que vigila el usuario.

    Mismo ámbito de visibilidad que :func:`list_entries` (las propias más las
    compartidas con la organización). Devuelve dos listas:

    - ``resumen``: por empresa vigilada, adjudicaciones e importe desde
      ``desde_iso`` (incluidas las que no tienen ninguna, con 0: «no se mueve»
      también es una respuesta).
    - ``adjudicaciones``: las más recientes, con ``ccaa_nueva``/``cpv_nuevo``
      marcando si abren una CCAA o una familia CPV (2 dígitos) donde la empresa
      no tenía adjudicaciones ANTES de ``desde_iso``. Es la misma pregunta que
      hace ``scheduler/competitor_alerts.py`` para el email, pero sobre la
      fecha de adjudicación (lo que pasó en el mercado) y no sobre la de
      extracción (cuándo lo vimos nosotros).
    """
    ident = (user_id, user_id)
    vigiladas = (
        "SELECT DISTINCT w.empresa_id FROM watchlist_empresas w "
        "WHERE w.organization_id = %s "
        f"AND (w.visibility = 'organization' OR {_IDENT_W})"
    )
    guard = iso_guard("a.fecha_adjudicacion")
    resumen_sql = (
        f"WITH v AS ({vigiladas}) "
        "SELECT v.empresa_id, e.nombre_canonico AS nombre, "
        "       COUNT(a.licitacion_id) AS adjudicaciones, "
        "       COALESCE(SUM(a.importe_adjudicado), 0) AS importe "
        "FROM v "
        "JOIN empresas e ON e.empresa_id = v.empresa_id "
        "LEFT JOIN adjudicaciones a ON a.empresa_id = v.empresa_id "
        f"  AND {guard} AND a.fecha_adjudicacion >= %s "
        "GROUP BY v.empresa_id, e.nombre_canonico "
        "ORDER BY adjudicaciones DESC, e.nombre_canonico"
    )
    # `previo` recorre una vez el historial de cada empresa con movimiento. Con un
    # `NOT EXISTS` sobre `adjudicaciones` por fila, el mismo historial se leía dos
    # veces por adjudicación.
    detalle_sql = (
        f"WITH v AS ({vigiladas}), "
        "detalle AS MATERIALIZED ("
        "SELECT a.empresa_id, a.licitacion_id, l.titulo, l.organo_contratacion, l.cpv, l.ccaa, "
        "       a.importe_adjudicado, a.fecha_adjudicacion "
        "FROM adjudicaciones a "
        "JOIN v ON v.empresa_id = a.empresa_id "
        "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"WHERE {guard} AND a.fecha_adjudicacion >= %s "
        "ORDER BY a.fecha_adjudicacion DESC, a.licitacion_id "
        "LIMIT %s), "
        "previo AS MATERIALIZED ("
        "SELECT DISTINCT a.empresa_id, l.ccaa, substr(l.cpv, 1, 2) AS cpv2 "
        "FROM adjudicaciones a "
        "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        "WHERE a.empresa_id IN (SELECT empresa_id FROM detalle) "
        f"  AND a.fecha_adjudicacion < %s AND {guard}) "
        "SELECT d.empresa_id, e.nombre_canonico AS nombre, d.licitacion_id, "
        "       d.titulo, d.organo_contratacion, d.cpv, d.ccaa, "
        "       d.importe_adjudicado, d.fecha_adjudicacion, "
        "       (d.ccaa IS NOT NULL AND NOT EXISTS ("
        "           SELECT 1 FROM previo p "
        "           WHERE p.empresa_id = d.empresa_id AND p.ccaa = d.ccaa"
        "       )) AS ccaa_nueva, "
        "       (d.cpv IS NOT NULL AND NOT EXISTS ("
        "           SELECT 1 FROM previo p "
        "           WHERE p.empresa_id = d.empresa_id AND p.cpv2 = substr(d.cpv, 1, 2)"
        "       )) AS cpv_nuevo "
        "FROM detalle d "
        "JOIN empresas e ON e.empresa_id = d.empresa_id "
        "ORDER BY d.fecha_adjudicacion DESC, d.licitacion_id"
    )
    with connect_read() as c:
        resumen = rows_to_dicts(c.execute(resumen_sql, (organization_id, *ident, desde_iso)))
        detalle = rows_to_dicts(
            c.execute(
                detalle_sql,
                (
                    organization_id,
                    *ident,
                    desde_iso,
                    max(1, min(int(limit), MOVIMIENTOS_LIMITE)),
                    desde_iso,
                ),
            )
        )
    return {
        "resumen": typed_rows(ActividadVigilada, resumen),
        "adjudicaciones": typed_rows(AdjudicacionVigilada, detalle),
    }


def list_all() -> list[EntradaVigilancia]:
    """Todas las entradas con destinatario — para el job de alertas.

    Con ``user_id`` el destinatario es el correo **actual** de la cuenta, no el
    guardado en la fila: la API aceptó durante un tiempo cualquier correo en el
    alta, y una fila así seguía mandando la vigilancia a un tercero. Una cuenta
    dada de baja deja de recibir, y una fila sin correo sigue siendo solo en la
    app. Las filas anteriores a v129, sin ``user_id``, conservan el correo
    guardado: no hay cuenta con la que contrastarlo. Quien ya no está en la
    organización de la fila tampoco recibe: el correo cuenta qué tiene abierto.
    """
    with connect() as c:
        return typed_rows(
            EntradaVigilancia,
            rows_to_dicts(
                c.execute(
                    "SELECT w.id, w.user_id, w.empresa_id, e.nombre_canonico, "
                    "       d.email, w.frequency, w.last_notified_at, w.organization_id "
                    "FROM watchlist_empresas w "
                    "JOIN empresas e ON e.empresa_id = w.empresa_id "
                    "LEFT JOIN users u ON u.id = w.user_id AND u.deactivated_at IS NULL "
                    "CROSS JOIN LATERAL (SELECT CASE WHEN w.user_id IS NULL THEN w.email "
                    "                                ELSE u.email END AS email) d "
                    # `w.email` vacío sigue siendo «solo en la app», como antes.
                    "WHERE w.email IS NOT NULL AND w.email != '' "
                    "  AND d.email IS NOT NULL AND d.email != '' "
                    "  AND (w.user_id IS NULL OR w.organization_id IS NULL OR EXISTS ("
                    "       SELECT 1 FROM organization_memberships m "
                    "       WHERE m.organization_id = w.organization_id "
                    "         AND m.user_id = w.user_id AND m.status = 'active'))"
                )
            ),
        )


def exportar_de_usuario(user_id: int) -> list[dict[str, object]]:
    """Empresas que vigila el usuario, con su correo de aviso (RGPD Art. 15/20).

    Solo las suyas: una vigilancia que un compañero comparte con la
    organización es dato de ese compañero, no del solicitante.
    """
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT w.id, w.empresa_id, e.nombre_canonico, w.email, w.frequency, "
                "       w.created_at, w.last_notified_at, w.organization_id, w.visibility "
                "FROM watchlist_empresas w "
                "JOIN empresas e ON e.empresa_id = w.empresa_id "
                f"WHERE {_IDENT_W} ORDER BY w.id LIMIT 5000",
                (user_id, user_id),
            )
        )


def borrar_de_usuario(user_id: int) -> int:
    """Borra la vigilancia del usuario (RGPD Art. 17): es dato personal (ADR-030 §D).

    Sin ``except``: un borrado RGPD que falla en silencio es incumplimiento.
    """
    with connect() as c:
        cur = c.execute(f"DELETE FROM watchlist_empresas WHERE {_IDENT}", (user_id, user_id))
        return int(cur.rowcount or 0)


def update_last_notified(entry_id: int, ts: str | None = None) -> None:
    with connect() as c:
        c.execute(
            "UPDATE watchlist_empresas SET last_notified_at = %s WHERE id = %s",
            (ts or now_utc_iso(), entry_id),
        )


def nuevas_adjudicaciones_de_empresa(empresa_id: int, since: str) -> list[AdjudicacionNueva]:
    """Adjudicaciones de la empresa vistas por primera vez después de ``since``.

    Marca ``ccaa_nueva``/``cpv_nuevo`` comparando contra el historial previo
    de la propia empresa (anterior a ``since``). La consume el job de alertas
    de competidores (``scheduler/competitor_alerts.py``); bajó aquí desde ese
    módulo el 2026-10-25 (ADR-022, ratchet TID251).

    «Vistas por primera vez» es ``primera_extraccion`` (v185), no
    ``fecha_extraccion``: la reingesta borra e inserta las adjudicaciones y
    re-sella la segunda, con lo que cada reingesta repetía el aviso. El
    ``COALESCE`` cubre las filas que escribió el código anterior a v185.

    ``es_noticia`` separa la recién adjudicada de la que llegó con una carga de
    histórico. Sin fecha de adjudicación decide cuándo la tocó la fuente por última
    vez y, si tampoco se sabe, no lo es: decir «nueva» de una de 2024 es peor que
    dejarla solo en la ficha de la empresa. En PSCP decide solo esa marca de la fuente:
    publica hoy adjudicaciones de hace medio año, y una relectura puede rescatar un lote
    que publicó hace meses.
    """
    # shortcut: 500 por empresa y ventana, paginar si una empresa gana más en una
    # semana (lo que tarda como mucho en volver a mirarse).
    sql = """
        SELECT a.licitacion_id, l.titulo, l.organo_contratacion, l.cpv, l.ccaa,
               a.importe_adjudicado, a.fecha_adjudicacion, l.url,
               (l.ccaa IS NOT NULL AND NOT EXISTS (
                   SELECT 1 FROM adjudicaciones a2
                   JOIN licitaciones l2 ON l2.id_externo = a2.licitacion_id
                   WHERE a2.empresa_id = a.empresa_id
                     AND l2.ccaa = l.ccaa
                     AND COALESCE(a2.primera_extraccion, a2.fecha_extraccion) < %s
               )) AS ccaa_nueva,
               (l.cpv IS NOT NULL AND NOT EXISTS (
                   SELECT 1 FROM adjudicaciones a3
                   JOIN licitaciones l3 ON l3.id_externo = a3.licitacion_id
                   WHERE a3.empresa_id = a.empresa_id
                     AND substr(l3.cpv, 1, 2) = substr(l.cpv, 1, 2)
                     AND COALESCE(a3.primera_extraccion, a3.fecha_extraccion) < %s
               )) AS cpv_nuevo,
               COALESCE(CASE WHEN l.fuente = 'pscp' THEN l.fecha_actualizacion_fuente >= %s
                             ELSE COALESCE(a.fecha_adjudicacion, l.fecha_actualizacion_fuente,
                                           l.fecha_publicacion) >= %s
                        END, false) AS es_noticia
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        WHERE a.empresa_id = %s AND COALESCE(a.primera_extraccion, a.fecha_extraccion) >= %s
        ORDER BY a.fecha_adjudicacion DESC
        LIMIT 500
    """
    parametros = (since, since, *cortes_adjudicacion_noticia(since), empresa_id, since)
    with connect_read() as c:
        return typed_rows(AdjudicacionNueva, rows_to_dicts(c.execute(sql, parametros)))
