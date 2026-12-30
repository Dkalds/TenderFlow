"""Diario de las reparaciones masivas: tabla ``diario_reparaciones`` (``v232``).

Los triggers de ``v232`` anotan cada fila que toca una transacción, pero solo si
esa transacción llamó a :func:`activar`. ``scheduler/reparacion_protegida.py`` lo
usa para comprobar cada lote antes de confirmarlo y para deshacer los ya hechos.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

import psycopg
from psycopg.types.json import Jsonb

from db.database import connect

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: Tablas anotadas que nombran a personas (autónomos en sus nombres y NIF). Lo que
#: el diario guarda de ellas caduca siempre; lo borrado de las demás se conserva.
TABLAS_PERSONALES: Final = (
    "adjudicaciones",
    "empresa_aliases",
    "empresa_review_queue",
    "empresas",
    "ute_miembros",
)

#: Las tablas con trigger en ``v232``: las únicas que :func:`deshacer` escribe.
_TABLAS: Final = (
    *TABLAS_PERSONALES,
    "predicciones_retencion",
    "predicciones_retencion_historico",
)


@dataclass(frozen=True)
class Cambio:
    """Una fila creada (``I``), cambiada (``U``) o borrada (``D``)."""

    id: int
    tabla: str
    op: Literal["I", "U", "D"]
    antes: dict[str, object] | None
    despues: dict[str, object] | None

    def columnas(self) -> frozenset[str]:
        """Las columnas que difieren entre antes y después de una ``U``."""
        antes, despues = self.antes or {}, self.despues or {}
        return frozenset(c for c in antes | despues if antes.get(c) != despues.get(c))


def activar(conn: _PgConnAdapter, corrida: str) -> None:
    """Empieza a anotar, hasta que acabe esta transacción."""
    conn.execute("SELECT set_config('tenderflow.reparacion', %s, true)", (corrida,))


def cambios(conn: _PgConnAdapter) -> list[Cambio]:
    """Lo anotado por esta transacción, en orden."""
    return [
        Cambio(*fila)
        for fila in conn.execute(
            "SELECT id, tabla, op, antes, despues FROM diario_reparaciones "
            "WHERE tx = txid_current() ORDER BY id"
        ).fetchall()
    ]


@dataclass(frozen=True)
class Deshecho:
    """Cuántos cambios volvieron atrás y cuántos se dejaron como están."""

    revertidas: int
    #: Alguien tocó la fila después, algo ajeno ya depende de ella, o devolverla
    #: chocaría con un dato posterior.
    conservadas: int


def _apuntan_a_empresas(conn: _PgConnAdapter) -> str:
    """Condición: ninguna fila apunta ya a la empresa ``t``.

    Las claves foráneas se leen del catálogo porque varias llevan ``ON DELETE
    CASCADE`` y borrarían, por ejemplo, el seguimiento de un usuario.
    ``adjudicaciones`` y el histórico no tienen, y ``follows`` guarda el id en texto.
    """
    foraneas = conn.execute(
        "SELECT c.conrelid::regclass::text, a.attname FROM pg_constraint c "
        "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
        "WHERE c.contype = 'f' AND c.confrelid = 'empresas'::regclass"
    ).fetchall()
    condiciones = [
        f"NOT EXISTS (SELECT 1 FROM {tabla} x WHERE x.{columna} = t.empresa_id)"
        for tabla, columna in [
            *foraneas,
            ("adjudicaciones", "empresa_id"),
            ("predicciones_retencion_historico", "empresa_id"),
        ]
    ]
    condiciones.append(
        "NOT EXISTS (SELECT 1 FROM follows x "
        "WHERE x.target_type = 'empresa' AND x.target_id = t.empresa_id::text)"
    )
    return " AND ".join(condiciones)


def _revertir(
    conn: _PgConnAdapter, cambio: Cambio, clave: dict[str, object], sin_referencias: str
) -> bool:
    """Deshace un cambio si la fila sigue como la dejó la reparación."""
    if cambio.tabla not in _TABLAS:
        raise ValueError(f"tabla ajena al diario: {cambio.tabla!r}")
    tabla = cambio.tabla
    if cambio.op == "D":
        return bool(
            conn.execute(
                f"INSERT INTO {tabla} SELECT * FROM jsonb_populate_record(NULL::{tabla}, %s) "
                "ON CONFLICT DO NOTHING",
                (Jsonb(cambio.antes),),
            ).rowcount
        )

    # La clave se compara por columnas, no por JSON, para que use su índice.
    columnas = ", ".join(clave)
    es_la_fila = (
        f"({columnas}) = (SELECT {columnas} FROM jsonb_populate_record(NULL::{tabla}, %s)) "
        "AND to_jsonb(t) @> %s"
    )
    if cambio.op == "I":
        extra = f" AND {sin_referencias}" if tabla == "empresas" else ""
        return bool(
            conn.execute(
                f"DELETE FROM {tabla} t WHERE {es_la_fila}{extra}",
                (Jsonb(clave), Jsonb(cambio.despues)),
            ).rowcount
        )

    cambiadas = sorted(cambio.columnas())
    despues = cambio.despues or {}
    nuevas = ", ".join(cambiadas)
    return bool(
        conn.execute(
            f"UPDATE {tabla} t SET ({nuevas}) = "
            f"(SELECT {nuevas} FROM jsonb_populate_record(NULL::{tabla}, %s)) "
            f"WHERE {es_la_fila}",
            (
                Jsonb(cambio.antes),
                Jsonb({c: despues[c] for c in clave}),
                Jsonb({c: despues[c] for c in cambiadas}),
            ),
        ).rowcount
    )


def _intentar(
    conn: _PgConnAdapter, cambio: Cambio, clave: dict[str, object], sin_referencias: str
) -> bool | None:
    """:func:`_revertir` aislado: ``False`` si choca, ``None`` si le falta su empresa."""
    conn.execute("SAVEPOINT deshacer")
    hecho: bool | None
    try:
        hecho = _revertir(conn, cambio, clave, sin_referencias)
    except psycopg.IntegrityError as exc:
        conn.execute("ROLLBACK TO SAVEPOINT deshacer")
        hecho = None if isinstance(exc, psycopg.errors.ForeignKeyViolation) else False
    conn.execute("RELEASE SAVEPOINT deshacer")
    return hecho


def deshacer(corrida: str) -> Deshecho:
    """Devuelve a su estado previo lo que cambió ``corrida``, del último al primero.

    Lo que alguien cambió después se queda como está, y con ello lo demás que la
    reparación hizo en esa misma fila: deshacerla a medias mezclaría dos estados.
    Va por transacciones de la reparación: si se corta, se retoma donde quedó.

    shortcut: tres viajes a la base por cambio, agruparlos si deshacer una
    reparación entera no cabe en el plazo de ``reprocesos.yml``.
    """
    revertidas = conservadas = 0
    intocables: set[tuple[str, str]] = set()
    while True:
        with connect() as conn:
            filas = conn.execute(
                "SELECT id, tabla, op, antes, despues, clave, clave::text FROM diario_reparaciones "
                "WHERE corrida = %(corrida)s AND deshecho_at IS NULL AND tx = ("
                "SELECT tx FROM diario_reparaciones "
                "WHERE corrida = %(corrida)s AND deshecho_at IS NULL ORDER BY id DESC LIMIT 1) "
                "ORDER BY id DESC",
                {"corrida": corrida},
            ).fetchall()
            if not filas:
                return Deshecho(revertidas, conservadas)
            sin_referencias = _apuntan_a_empresas(conn)
            # Un borrado en cascada se anota después que el de su empresa: al
            # revés, lo suyo toca antes que ella y espera a que haya vuelto.
            esperan: list[tuple[Cambio, dict[str, object]]] = []
            hechos = 0
            for *campos, clave, clave_texto in filas:
                cambio = Cambio(*campos)
                fila = (cambio.tabla, clave_texto)
                if fila in intocables:
                    continue
                hecho = _intentar(conn, cambio, clave, sin_referencias)
                if hecho is None:
                    esperan.append((cambio, clave))
                elif not hecho:
                    intocables.add(fila)
                else:
                    hechos += 1
                    if cambio.tabla == "empresas" and cambio.op == "D":
                        siguen = []
                        for otro in esperan:
                            if _intentar(conn, *otro, sin_referencias):
                                hechos += 1
                            else:
                                siguen.append(otro)
                        esperan = siguen
            conn.execute(
                "UPDATE diario_reparaciones SET deshecho_at = now() WHERE id = ANY(%s)",
                ([f[0] for f in filas],),
            )
        revertidas += hechos
        conservadas += len(filas) - hechos
