"""Persistencia del seguimiento unificado (`follows`, ADR-031, v130).

Todo el SQL de `follows` vive aquí (ADR-022).

Dónde está el proyecto en el camino de ADR-031 §B
-------------------------------------------------
Fase **aditiva**, la primera de tres:

1. **Ahora.** `follows` existe, la rellenó el backfill de v130 y las tres
   tablas de origen la mantienen al día por escritura doble
   (`registrar` / `olvidar`, llamadas desde `watchlist_items`,
   `watchlist_empresas` y `radar_dismissals`). Las lecturas de esas tres
   pantallas **siguen leyendo de su tabla**: `follows` todavía no manda.
2. **Siguiente.** `scripts/check_follows_paridad.py` contra producción, con
   cero diferencias por usuario. Hasta que ese número sea cero, mover una
   lectura a `follows` es apostar el dato del cliente a que el backfill salió
   bien. El código de esa lectura ya está (ver «Lectura desde `follows`» más
   abajo), detrás de `FOLLOWS_LECTURA`: encenderlo es la fase 2, y lo hace
   solo `scheduler/jobs/cambios_solos.py` cuando la serie lo demuestra.
3. **Después, por RFC y con fecha.** Retirada de los endpoints antiguos
   (`docs/rfc/2026-09-19-rfc-retirada-endpoints-watchlist.md`).

Lo que este módulo **sí** sirve hoy en producción es lo que antes no existía:
seguir CPV (que no tenía tabla) y la pregunta inversa —«¿quién sigue esto?»—
que ADR-031 §D le pide al despachador de eventos, y que con tres tablas había
que hacer tres veces. Los órganos **no** entran por aquí desde la interfaz: el
seguimiento con efectos es la cuenta objetivo de la organización
(`cuentas_objetivo`, ver `services/cuentas.py`), y una fila `organo` de esta
tabla es personal y no la lee ningún productor de avisos.

Identidad
---------
Desde v181 (ADR-030 fase 3) el usuario se identifica solo por `user_id`. La
fila es tuya por `user_id`, o —si no lo tiene— por la clave legada que
`clave_legada_de_usuario(user_id)` calcula en la base con tu correo actual:
la misma mitad legacy del predicado dual de v129, sin que el llamador tenga
que conocer la clave. Una fila con OTRO id y tu misma clave no es tuya — es lo
que impide que quien registre mañana el correo que tú usabas herede lo que
seguías. La columna `user_key` se sigue escribiendo, derivada igual, porque la
paridad con las tablas de origen la compara; retirarla va por RFC.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypedDict

from db import lecturas
from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import admite_empresas_sql
from observability.logging import get_logger

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)

#: Enumeración cerrada de ADR-031 §A. Está aquí **y** en el `CHECK` de v130:
#: la base rechaza lo que no esté, y el DTO lo rechaza antes de llegar. Dos
#: copias de una lista de cinco valores es un precio razonable por un 422 en
#: vez de un 500.
TARGET_TYPES: frozenset[str] = frozenset({"licitacion", "lote", "empresa", "organo", "cpv"})
KINDS: frozenset[str] = frozenset({"seguir", "descartar"})

_COLS = (
    "id, organization_id, user_id, user_key, target_type, target_id, kind, "
    "visibility, channels_json, hasta, created_at"
)

#: Ver el docstring del módulo. Recibe siempre el par `(user_id, user_id)`.
_IDENT = "(user_id = %s OR (user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))"

#: ``target_type`` → tabla de origen de su ``seguir`` y la columna del objetivo. Mientras
#: las dos vivan, lo que se cambia o se quita aquí se cambia o se quita también allí: si
#: no, lo que ve el usuario dependería de cuál se lea.
_ORIGEN_DE_SEGUIR = {
    "licitacion": ("watchlist_items", "id_externo"),
    "empresa": ("watchlist_empresas", "empresa_id::text"),
}


class _FilaFollowCruda(TypedDict):
    """``_COLS`` tal como las devuelve psycopg (``hasta`` y ``created_at`` son ``timestamptz``)."""

    id: int
    organization_id: int | None
    user_id: int | None
    user_key: str
    target_type: str
    target_id: str
    kind: str
    visibility: str
    channels_json: str | None
    hasta: datetime | str | None
    created_at: datetime | str


class FollowRow(TypedDict):
    """Un seguimiento en la forma del DTO ``FollowItem``: fechas en ISO, ``channels`` parseado."""

    id: int
    organization_id: int | None
    user_id: int | None
    user_key: str
    target_type: str
    target_id: str
    kind: str
    visibility: str
    hasta: str | None
    created_at: str
    channels: dict[str, object] | None


class ParidadOrigen(TypedDict):
    """Lo que devuelve :func:`paridad_con_origen` para una tabla de origen."""

    tabla: str
    target_type: str
    kind: str
    filas_origen: int
    filas_follows: int
    faltan: list[tuple[str, str]]
    sobran: list[tuple[str, str]]


def _fila(row: _FilaFollowCruda) -> FollowRow:
    """Normaliza una fila para el DTO: fechas a ISO y `channels_json` a objeto."""
    crudo = row["channels_json"]
    try:
        canales = json.loads(crudo) if crudo else None
    except (TypeError, ValueError):
        # Un JSON corrupto no puede tumbar la lista de seguimientos de nadie.
        log.warning("follow_channels_json_invalido", follow_id=row["id"])
        canales = None
    if canales is not None and not isinstance(canales, dict):
        # El DTO declara un objeto: un JSON válido que no lo es se trata como corrupto.
        log.warning("follow_channels_json_invalido", follow_id=row["id"])
        canales = None
    # Mismo orden de claves que la fila: es el del export GDPR (`follows.json`).
    return {
        "id": row["id"],
        "organization_id": row["organization_id"],
        "user_id": row["user_id"],
        "user_key": row["user_key"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "kind": row["kind"],
        "visibility": row["visibility"],
        "hasta": _iso(row["hasta"]),
        "created_at": (
            creado.isoformat() if isinstance(creado := row["created_at"], datetime) else creado
        ),
        "channels": canales,
    }


def sincronizar_descarte(
    c: _PgConnAdapter,
    user_id: int | None,
    organization_id: int | None,
    id_externo: str,
    hasta: str | None,
) -> FollowRow:
    """El negativo del equipo pertenece a la organización, no al autor (ADR-030)."""
    filas = typed_rows(
        _FilaFollowCruda,
        rows_to_dicts(
            c.execute(
                "INSERT INTO follows "
                "(organization_id, user_id, user_key, target_type, target_id, kind, visibility, hasta) "
                "VALUES (%s, %s, COALESCE(clave_legada_de_usuario(%s), %s), "
                "'licitacion', %s, 'descartar', %s, %s) "
                "ON CONFLICT (user_id, organization_id, target_id) "
                "WHERE target_type = 'licitacion' AND kind = 'descartar' "
                "AND (user_id IS NOT NULL OR visibility = 'organization') "
                "DO UPDATE SET hasta = EXCLUDED.hasta, visibility = EXCLUDED.visibility "
                f"RETURNING {_COLS}",
                (
                    organization_id,
                    user_id,
                    user_id,
                    f"org:{organization_id}",
                    id_externo,
                    "private" if user_id is not None else "organization",
                    hasta,
                ),
            )
        ),
    )
    return _fila(filas[0])


def registrar(
    *,
    user_id: int,
    organization_id: int | None,
    target_type: str,
    target_id: str,
    kind: str = "seguir",
    visibility: str = "private",
    hasta: str | None = None,
) -> FollowRow | None:
    """Da de alta un seguimiento; idempotente por `(usuario, objetivo, signo)`.

    Devuelve la fila resultante, sea la recién creada o la que ya estaba. El
    `DO UPDATE` no es un `DO NOTHING` a propósito: volver a descartar algo que
    ya descartaste con otra caducidad tiene que mover la caducidad, o el botón
    «posponer una semana» no haría nada la segunda vez.

    **No lanza.** Esto lo llaman las tres tablas de origen como escritura doble
    (ver el docstring del módulo): mientras `follows` sea una copia, un fallo
    aquí no puede tumbar el favorito que el usuario acaba de marcar. Cuando
    `follows` pase a ser la fuente de verdad, esta indulgencia se retira con la
    lectura.
    """
    if target_type not in TARGET_TYPES or kind not in KINDS:
        log.warning("follow_tipo_desconocido", target_type=target_type, kind=kind)
        return None
    try:
        if target_type == "licitacion" and kind == "descartar":
            from db import radar_dismissals

            if visibility != "private":
                return None
            return radar_dismissals.add(
                target_id,
                user_id=user_id,
                organization_id=organization_id,
                hasta=hasta,
                accion="silenciar" if hasta else None,
            )
        with connect() as c:
            filas = typed_rows(
                _FilaFollowCruda,
                rows_to_dicts(
                    c.execute(
                        "INSERT INTO follows "
                        " (organization_id, user_id, user_key, target_type, target_id,"
                        "  kind, visibility, hasta) "
                        "VALUES (%s, %s, clave_legada_de_usuario(%s), %s, %s, %s, %s, %s) "
                        # Árbitro por id (v181): tras un cambio de correo la clave
                        # nueva no chocaba con la fila de la antigua y la duplicaba.
                        "ON CONFLICT (user_id, target_type, target_id, kind) "
                        "WHERE user_id IS NOT NULL "
                        "AND NOT (target_type = 'licitacion' AND kind = 'descartar') DO UPDATE SET "
                        " organization_id = COALESCE(EXCLUDED.organization_id, follows.organization_id),"
                        " visibility = EXCLUDED.visibility,"
                        " hasta = EXCLUDED.hasta "
                        f"RETURNING {_COLS}",
                        (
                            organization_id,
                            user_id,
                            user_id,
                            target_type,
                            str(target_id),
                            kind,
                            visibility,
                            hasta,
                        ),
                    )
                ),
            )
            if kind == "seguir" and target_type in _ORIGEN_DE_SEGUIR:
                # Volver a seguirlo desde otra organización lo mueve en los dos sitios.
                tabla, objetivo = _ORIGEN_DE_SEGUIR[target_type]
                c.execute(
                    f"UPDATE {tabla} SET visibility = %s, "
                    "organization_id = COALESCE(%s, organization_id) "
                    f"WHERE {objetivo} = %s AND {_IDENT}",
                    (visibility, organization_id, str(target_id), user_id, user_id),
                )
        return _fila(filas[0]) if filas else None
    except Exception as exc:
        log.warning(
            "follow_registrar_fallido",
            target_type=target_type,
            kind=kind,
            error=str(exc),
            exc_info=True,
        )
        return None


def olvidar(
    *,
    user_id: int,
    target_type: str,
    target_id: str,
    kind: str = "seguir",
    organization_id: int | None = None,
) -> bool:
    """Borra un seguimiento propio, también en su tabla de origen. `True` si había algo.

    No acota por organización: se borra **lo tuyo**. Un seguimiento compartido
    lo ve toda la organización, pero la fila es de quien la creó, igual que la
    nota personal de un favorito (ADR-030 §D). No lanza, por lo mismo que
    `registrar`.
    """
    try:
        if target_type == "licitacion" and kind == "descartar":
            from db import radar_dismissals

            return radar_dismissals.remove(
                target_id, user_id=user_id, organization_id=organization_id
            )
        with connect() as c:
            cur = c.execute(
                "DELETE FROM follows WHERE target_type = %s AND target_id = %s "
                f"AND kind = %s AND {_IDENT}",
                (target_type, str(target_id), kind, user_id, user_id),
            )
            borrado = bool(cur.rowcount > 0)
            if kind == "seguir" and target_type in _ORIGEN_DE_SEGUIR:
                tabla, objetivo = _ORIGEN_DE_SEGUIR[target_type]
                origen = c.execute(
                    f"DELETE FROM {tabla} WHERE {objetivo} = %s AND {_IDENT}",
                    (str(target_id), user_id, user_id),
                )
                borrado = borrado or bool(origen.rowcount > 0)
            return borrado
    except Exception as exc:
        log.warning("follow_olvidar_fallido", target_type=target_type, error=str(exc))
        return False


def listar_con_total(
    *,
    user_id: int,
    organization_id: int | None = None,
    target_type: str | None = None,
    kind: str = "seguir",
    vigentes: bool = True,
    limit: int = 1000,
    offset: int = 0,
) -> tuple[list[FollowRow], int]:
    """Seguimientos del usuario y los compartidos de su organización, con el total sin truncar.

    `vigentes` descarta los que ya caducaron (`hasta` en el pasado): un
    descarte pospuesto una semana **es** un seguimiento vencido, no uno
    borrado, y la fila se conserva para poder decir «lo descartaste el día X».
    Pedir `vigentes=False` es lo que quiere la auditoría, no la interfaz.

    Usa ``COUNT(*) OVER()`` para resolver filas y total en una sola consulta en
    el caso común; cuando ``offset > 0`` cae pasado el final y la ventana sale
    vacía, calcula ``COUNT(*)`` en la misma conexión de lectura.
    """
    condiciones = [f"({_IDENT} OR (organization_id = %s AND visibility = 'organization'))"]
    filtro_params: list[object] = [user_id, user_id, organization_id]
    condiciones.append("kind = %s")
    filtro_params.append(kind)
    if kind == "descartar" and organization_id is not None:
        condiciones.append("organization_id = %s")
        filtro_params.append(organization_id)
    if target_type is not None:
        condiciones.append("target_type = %s")
        filtro_params.append(target_type)
    if vigentes:
        condiciones.append("(hasta IS NULL OR hasta > now())")

    where_sql = " AND ".join(condiciones)
    limite = max(1, min(int(limit), 5000))
    desplazamiento = max(0, int(offset))

    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"SELECT {_COLS}, COUNT(*) OVER() AS _total_count "
                f"FROM follows WHERE {where_sql} "
                "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
                tuple([*filtro_params, limite, desplazamiento]),
            )
        )
        if filas:
            total = int(filas[0]["_total_count"])
        elif desplazamiento > 0:
            fila_total = c.execute(
                f"SELECT COUNT(*) FROM follows WHERE {where_sql}",
                tuple(filtro_params),
            ).fetchone()
            total = int(fila_total[0]) if fila_total else 0
        else:
            total = 0

    for fila in filas:
        fila.pop("_total_count", None)
    return [_fila(f) for f in typed_rows(_FilaFollowCruda, filas)], total


def seguidores(target_type: str, target_id: str, *, kind: str = "seguir") -> list[FollowRow]:
    """Quién sigue este objetivo (ADR-031 §D).

    La pregunta del despachador de eventos, y la razón de ser del índice
    `idx_follows_target`. Con las tres tablas antiguas había que hacerla tres
    veces y unir a mano; con un `target_type` nuevo, cuatro.

    Deliberadamente **sin** ámbito de organización: el despachador corre fuera
    de una petición y tiene que ver a todo el mundo que sigue algo, no a los de
    un tenant. El paso franco de las políticas de v128 lo permite justamente
    para este caso.
    """
    with connect_read() as c:
        filas = typed_rows(
            _FilaFollowCruda,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_COLS} FROM follows "
                    "WHERE target_type = %s AND target_id = %s AND kind = %s "
                    "AND (hasta IS NULL OR hasta > now()) "
                    "ORDER BY id",
                    (target_type, str(target_id), kind),
                )
            ),
        )
    return [_fila(f) for f in filas]


# ── Lectura desde `follows` (ADR-031 §B, fase 2) ────────────────────────────
#
# Detrás de `FOLLOWS_LECTURA` (`db/lecturas.py`). Con el flag encendido, las
# tres pantallas antiguas —favoritos, empresas vigiladas y descartes del
# Radar— siguen llamando a sus endpoints de siempre, pero **qué** sigue el
# usuario lo decide `follows`; la tabla de origen sólo aporta las columnas que
# `follows` no tiene (la nota del favorito, el correo y la frecuencia de la
# alerta de empresa, la acción y el score del descarte). Por eso el cruce con
# ella es un `LEFT JOIN`: si una fila falta en origen, el seguimiento se ve
# igual, con esas columnas vacías — que es exactamente lo que habrá el día que
# la tabla de origen se retire (ver `docs/rfc/2026-09-19-rfc-retirada-endpoints-watchlist.md`).
#
# Cada función devuelve la MISMA forma que su gemela antigua, clave a clave,
# para que la ruta no tenga que saber de dónde leyó. Lo fija
# `tests/test_follows_lectura.py`.


def lectura_desde_follows() -> bool:
    """¿Se lee ya de ``follows``? Lo decide ``db.lecturas``."""
    return lecturas.activa("FOLLOWS_LECTURA")


def _iso(valor: datetime | str | None) -> str | None:
    return valor.isoformat() if isinstance(valor, datetime) else valor


class FavoritoListado(TypedDict):
    """Favorito con la licitación unida: la forma de ``WatchlistRepository.list_items``."""

    id: int
    id_externo: str
    #: ``timestamptz`` en ``follows``; ``text`` en ``watchlist_items``.
    created_at: datetime | str
    organization_id: int | None
    visibility: str | None
    nota: str | None
    titulo: str | None
    organo_contratacion: str | None
    importe: float | None
    estado: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    admite_empresas: bool


def favoritos_desde_follows(
    organization_id: int,
    user_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[FavoritoListado]:
    """Forma de ``WatchlistRepository.list_items``, con la pertenencia de ``follows``.

    Mismo ámbito que la gemela: la organización activa, y dentro de ella lo
    compartido o lo propio (identidad dual). ``id`` es el del favorito de
    origen si existe; si no, el de ``follows`` —el DTO lo exige entero y el
    frontend sólo lo usa como clave de fila—.
    """
    sql = (
        "SELECT COALESCE(wi.id, f.id) AS id, f.target_id AS id_externo, "
        "       f.created_at, f.organization_id, f.visibility, "
        # Por la fila de origen y no por `f`: el join es por `user_key`, que tras un
        # cambio de correo puede traer la nota de quien tuvo antes esa clave.
        "       CASE WHEN wi.user_id = %s OR (wi.user_id IS NULL "
        "       AND wi.user_key = clave_legada_de_usuario(%s)) THEN wi.nota END AS nota, "
        "       l.titulo, l.organo_contratacion, l.importe, l.estado, l.fecha_publicacion, "
        f"       l.fecha_limite, {admite_empresas_sql()} AS admite_empresas "
        "FROM follows f "
        "LEFT JOIN watchlist_items wi "
        "  ON wi.id_externo = f.target_id AND wi.user_key = f.user_key "
        "LEFT JOIN licitaciones l ON l.id_externo = f.target_id "
        "WHERE f.target_type = 'licitacion' AND f.kind = 'seguir' "
        "AND f.organization_id = %s AND (f.visibility = 'organization' OR "
        "(f.user_id = %s OR (f.user_id IS NULL AND f.user_key = clave_legada_de_usuario(%s)))) "
        "ORDER BY f.created_at DESC, f.id DESC"
    )
    params: list[object] = [user_id, user_id, organization_id, user_id, user_id]
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        params.extend([max(1, int(limit)), max(0, int(offset))])
    elif offset > 0:
        sql += " OFFSET %s"
        params.append(int(offset))
    with connect_read() as c:
        return typed_rows(FavoritoListado, rows_to_dicts(c.execute(sql, tuple(params))))


class EmpresaSeguida(TypedDict):
    """Empresa vigilada con su nombre canónico: la forma de ``watchlist_empresas.list_entries``.

    Correo y frecuencia son nulos cuando el seguimiento existe en ``follows``
    sin fila en ``watchlist_empresas``.
    """

    id: int
    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    email: str | None
    frequency: str | None
    created_at: str | None
    last_notified_at: str | None
    organization_id: int | None
    visibility: str


def empresas_desde_follows(organization_id: int, *, user_id: int) -> list[EmpresaSeguida]:
    """Forma de ``db.watchlist_empresas.list_entries``, con la pertenencia de ``follows``.

    ``target_id`` es texto (el objetivo es polimórfico); se compara contra
    ``empresa_id::text`` y no al revés para que un ``target_id`` que no sea un
    entero no tumbe la consulta con un error de cast. Las fechas salen en ISO:
    el DTO de la ruta las declara ``str``.
    """
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT COALESCE(w.id, f.id) AS id, e.empresa_id, e.nombre_canonico, "
                "       e.nif_canonico, w.email, w.frequency, f.created_at, "
                "       w.last_notified_at, f.organization_id, f.visibility "
                "FROM follows f "
                "JOIN empresas e ON e.empresa_id::text = f.target_id "
                "LEFT JOIN watchlist_empresas w "
                "  ON w.empresa_id = e.empresa_id AND w.user_key = f.user_key "
                " AND w.organization_id = f.organization_id "
                "WHERE f.target_type = 'empresa' AND f.kind = 'seguir' "
                "AND f.organization_id = %s AND (f.visibility = 'organization' OR "
                "(f.user_id = %s OR (f.user_id IS NULL AND f.user_key = clave_legada_de_usuario(%s)))) "
                "ORDER BY e.nombre_canonico",
                (organization_id, user_id, user_id),
            )
        )
    return typed_rows(EmpresaSeguida, [{**f, "created_at": _iso(f["created_at"])} for f in filas])


class DescarteVigente(TypedDict):
    """Un descarte vigente del Radar: la forma de ``radar_dismissals.list_detalle``."""

    id_externo: str
    #: ISO-8601; ``None`` es un descarte permanente.
    hasta: str | None
    accion: str | None
    score: int | None
    banda: str | None


def descartes_desde_follows(
    *, user_id: int, organization_id: int | None = None
) -> list[DescarteVigente]:
    """Forma de ``db.radar_dismissals.list_detalle``, con la pertenencia de ``follows``.

    Vigencia y caducidad (``hasta``) salen de ``follows``; ``accion``,
    ``score`` y ``banda`` del descarte de origen más reciente, que es lo que
    ``follows`` no guarda. Nunca se cruza el motivo de otro ámbito.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT f.target_id, f.hasta, rd.accion, rd.score, "
            "       rd.banda, f.created_at "
            "FROM follows f "
            "LEFT JOIN LATERAL ("
            "  SELECT accion, score, banda FROM radar_dismissals "
            "  WHERE id_externo = f.target_id AND user_id IS NOT DISTINCT FROM f.user_id "
            "  AND organization_id IS NOT DISTINCT FROM f.organization_id "
            "  AND restaurado_at IS NULL "
            "  ORDER BY created_at DESC LIMIT 1"
            ") rd ON TRUE "
            "WHERE f.target_type = 'licitacion' AND f.kind = 'descartar' "
            "AND (f.hasta IS NULL OR f.hasta > now()) "
            "AND (f.user_id = %s OR (f.user_id IS NULL AND f.user_key = clave_legada_de_usuario(%s)) "
            "OR (f.visibility = 'organization' AND f.organization_id = %s)) "
            "AND (%s::int IS NULL OR f.organization_id = %s) ORDER BY f.created_at DESC",
            (user_id, user_id, organization_id, organization_id, organization_id),
        )
        return a_descartes(sorted(cur.fetchall(), key=lambda row: row[5], reverse=True))


def a_descartes(filas: Sequence[Sequence[Any]]) -> list[DescarteVigente]:
    """Filas ``(id_externo, hasta, accion, score, banda, …)`` con su forma pública."""
    return [
        {
            "id_externo": str(row[0]),
            "hasta": row[1].isoformat() if row[1] is not None else None,
            "accion": row[2],
            "score": row[3],
            "banda": row[4],
        }
        for row in filas
    ]


def borrar_de_usuario(*, user_id: int) -> int:
    """Borra todos los seguimientos del usuario. Lo llama el borrado GDPR."""
    with connect() as c:
        cur = c.execute(
            f"DELETE FROM follows WHERE {_IDENT}",
            (user_id, user_id),
        )
        return int(cur.rowcount or 0)


def exportar_de_usuario(*, user_id: int) -> list[FollowRow]:
    """Seguimientos del usuario para el export de datos personales (GDPR)."""
    with connect_read() as c:
        filas = typed_rows(
            _FilaFollowCruda,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_COLS} FROM follows WHERE {_IDENT} ORDER BY id LIMIT 5000",
                    (user_id, user_id),
                )
            ),
        )
    return [_fila(f) for f in filas]


# ── Paridad con las tablas de origen (ADR-031 §B) ───────────────────────────
#
# El SQL vive aquí y no en `scripts/` porque ahí está prohibido (ADR-022,
# TID251). El script `scripts/check_follows_paridad.py` es la presentación.

#: `(tabla de origen, expresión del target_id, target_type, kind)`. Es la MISMA
#: proyección que hace el backfill de v130; si una de las dos cambia sin la
#: otra, la paridad mide otra cosa y deja de servir para decidir nada.
PARES_DE_ORIGEN: tuple[tuple[str, str, str, str], ...] = (
    ("watchlist_items", "id_externo", "licitacion", "seguir"),
    ("watchlist_empresas", "empresa_id::text", "empresa", "seguir"),
    ("radar_dismissals", "id_externo", "licitacion", "descartar"),
)


def paridad_con_origen(tabla: str, target_expr: str, target_type: str, kind: str) -> ParidadOrigen:
    """Compara una tabla de origen con su proyección en ``follows``.

    Devuelve filas de cada lado y las parejas ``(user_key, target_id)`` que
    faltan y que sobran, completas: acotar cuántas se enseñan es cosa de quien
    llama. ``EXCEPT`` y no un ``LEFT JOIN ... IS NULL``: la
    comparación es sobre la tupla entera (usuario, objetivo y ámbito), y
    ``EXCEPT`` la escribe una vez en vez de repetir la condición con sus NULLs.
    El ámbito cuenta porque las lecturas filtran por organización y visibilidad.

    Los literales que se interpolan salen de :data:`PARES_DE_ORIGEN`, nunca de
    entrada externa.
    """
    ambito = "organization_id, COALESCE(NULLIF(visibility, ''), 'private')"
    origen = f"SELECT user_key, {target_expr} AS target_id, {ambito} FROM {tabla}"
    destino = (
        f"SELECT user_key, target_id, {ambito} FROM follows "
        f"WHERE target_type = '{target_type}' AND kind = '{kind}'"
    )
    if tabla == "radar_dismissals":
        identidad = "concat_ws(':', COALESCE(user_id::text, 'equipo'), organization_id, hasta)"
        origen = f"SELECT {identidad}, id_externo FROM radar_dismissals WHERE restaurado_at IS NULL"
        destino = (
            f"SELECT {identidad}, target_id FROM follows "
            "WHERE target_type = 'licitacion' AND kind = 'descartar'"
        )
    vacio: ParidadOrigen = {
        "tabla": tabla,
        "target_type": target_type,
        "kind": kind,
        "filas_origen": 0,
        "filas_follows": 0,
        "faltan": [],
        "sobran": [],
    }

    with connect_read() as c:
        existe = c.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = %s",
            (tabla,),
        ).fetchone()
        if existe is None:
            return vacio

        filas_origen = int(c.execute(f"SELECT COUNT(*) FROM ({origen}) o").fetchone()[0])
        filas_follows = int(c.execute(f"SELECT COUNT(*) FROM ({destino}) f").fetchone()[0])
        faltan = c.execute(f"{origen} EXCEPT {destino}").fetchall()
        sobran = c.execute(f"{destino} EXCEPT {origen}").fetchall()

    return {
        "tabla": tabla,
        "target_type": target_type,
        "kind": kind,
        "filas_origen": filas_origen,
        "filas_follows": filas_follows,
        "faltan": [(str(r[0]), str(r[1])) for r in faltan],
        "sobran": [(str(r[0]), str(r[1])) for r in sobran],
    }
