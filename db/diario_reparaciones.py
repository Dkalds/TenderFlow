"""Diario de las reparaciones masivas: tabla ``diario_reparaciones`` (``v234``).

Los triggers de ``v234`` anotan cada fila que toca una transacción, pero solo si
esa transacción llamó a :func:`activar`. ``scheduler/reparacion_protegida.py`` lo
usa para comprobar cada lote antes de confirmarlo y para deshacer los ya hechos.

Las tablas de :data:`_SIN_TRIGGER` no lo tienen: una reparación las escribe con
:func:`borrar` y :func:`cambiar`, que anotan en la misma sentencia (ADR-043).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

import psycopg
from psycopg.types.json import Jsonb

from db.database import connect, connect_read

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: Tablas de las que también caduca lo borrado; de las demás se conserva. Las que
#: nombran a personas (autónomos en sus nombres y NIF), y la etiqueta que se quita al
#: retirar una fila del radar: lo que se cambió en la fila caduca, y ella sola no la devuelve.
TABLAS_QUE_CADUCAN: Final = (
    "adjudicaciones",
    "empresa_aliases",
    "empresa_review_queue",
    "empresas",
    "licitacion_tecnologia_score",
    "ute_miembros",
)

#: Las que se anotan sin trigger, y su clave. De las tres que pierden filas no cuelga
#: ninguna otra con ``ON DELETE CASCADE``: su sentencia anota todo lo que se borra.
_SIN_TRIGGER: Final[dict[str, tuple[str, ...]]] = {
    "contrato_eventos": ("id",),
    "licitacion_tecnologia_score": ("licitacion_id", "tecnologia"),
    "licitaciones": ("id_externo",),
    "licitaciones_history": ("id",),
}

#: Las tablas que :func:`deshacer` escribe, y sus columnas que nombran a una empresa.
_TABLAS: Final[dict[str, tuple[str, ...]]] = {
    **dict.fromkeys(_SIN_TRIGGER, ()),
    "adjudicaciones": ("empresa_id",),
    "empresa_aliases": ("empresa_id",),
    "empresa_review_queue": ("candidato_empresa_id", "empresa_resuelta_id"),
    "empresas": ("empresa_id",),
    "predicciones_retencion": ("empresa_id",),
    "predicciones_retencion_historico": ("empresa_id",),
    "ute_miembros": ("ute_empresa_id", "miembro_empresa_id"),
}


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

    def empresas(self) -> set[object]:
        """Las empresas que nombra la fila, antes o después."""
        nombradas = {
            fila.get(columna)
            for fila in (self.antes or {}, self.despues or {})
            for columna in _TABLAS.get(self.tabla, ())
        }
        return nombradas - {None}


def activar(conn: _PgConnAdapter, corrida: str) -> None:
    """Empieza a anotar, hasta que acabe esta transacción."""
    conn.execute("SELECT set_config('tenderflow.reparacion', %s, true)", (corrida,))


#: Sin :func:`activar` sale ``NULL`` y la columna no lo admite: no se escribe nada.
_CORRIDA_SQL: Final = "NULLIF(current_setting('tenderflow.reparacion', true), '')"


def _clave_sql(tabla: str, alias: str) -> str:
    campos = ", ".join(f"'{c}', {alias}.{c}" for c in _SIN_TRIGGER[tabla])
    return f"jsonb_build_object({campos})"


def borrar(
    conn: _PgConnAdapter, tabla: str, condicion: str, parametros: Sequence[object] = ()
) -> int:
    """Borra las filas de ``tabla`` (alias ``t``) que cumplen ``condicion`` y las anota."""
    return int(
        conn.execute(
            f"WITH fuera AS (DELETE FROM {tabla} t WHERE {condicion} RETURNING t.*) "
            "INSERT INTO diario_reparaciones (corrida, tabla, clave, op, antes) "
            f"SELECT {_CORRIDA_SQL}, %s, {_clave_sql(tabla, 'f')}, 'D', to_jsonb(f) FROM fuera f",
            (*parametros, tabla),
        ).rowcount
    )


def cambiar(
    conn: _PgConnAdapter,
    tabla: str,
    valores: Mapping[str, str | None],
    condicion: str,
    parametros: Sequence[object] = (),
) -> int:
    """Pone ``valores`` en las filas de ``tabla`` (alias ``t``) y anota solo esas columnas."""
    clave = _SIN_TRIGGER[tabla]
    columnas = (*clave, *valores)
    return int(
        conn.execute(
            f"WITH previas AS (SELECT {', '.join(columnas)} FROM {tabla} t "
            f"WHERE {condicion} FOR UPDATE), "
            f"nuevas AS (UPDATE {tabla} t SET {', '.join(f'{c} = %s' for c in valores)} "
            f"FROM previas p WHERE {' AND '.join(f't.{c} = p.{c}' for c in clave)} "
            f"RETURNING {', '.join(f't.{c}' for c in columnas)}) "
            "INSERT INTO diario_reparaciones (corrida, tabla, clave, op, antes, despues) "
            f"SELECT {_CORRIDA_SQL}, %s, {_clave_sql(tabla, 'n')}, 'U', to_jsonb(p), to_jsonb(n) "
            f"FROM previas p JOIN nuevas n USING ({', '.join(clave)})",
            (*parametros, *valores.values(), tabla),
        ).rowcount
    )


def cambios(conn: _PgConnAdapter) -> list[Cambio]:
    """Lo anotado por esta transacción, en orden."""
    return [
        Cambio(*fila)
        for fila in conn.execute(
            "SELECT id, tabla, op, antes, despues FROM diario_reparaciones "
            "WHERE tx = txid_current() ORDER BY id"
        ).fetchall()
    ]


def anotados(corrida: str) -> int:
    """Cuántos cambios de ``corrida`` y de las que empiezan por ella quedan, deshechos o no."""
    with connect_read() as conn:
        fila = conn.execute(
            "SELECT count(*) FROM diario_reparaciones "
            "WHERE corrida = %(corrida)s OR starts_with(corrida, %(corrida)s || ':')",
            {"corrida": corrida},
        ).fetchone()
    return int(fila[0]) if fila else 0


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


class _Anotado(NamedTuple):
    cambio: Cambio
    clave: dict[str, object]
    #: Tabla y clave: la fila, para reconocerla en otro cambio.
    fila: tuple[str, str]


def _conservado(conn: _PgConnAdapter) -> list[tuple[int, tuple[str, str], object]]:
    """Lo que un deshacer anterior dejó como estaba: id, fila y, si lo es, su empresa."""
    return [
        (int(id_), (str(tabla), str(clave)), empresa)
        for id_, tabla, clave, empresa in conn.execute(
            "SELECT id, tabla, clave::text, "
            "CASE WHEN tabla = 'empresas' THEN (clave->>'empresa_id')::int END "
            "FROM diario_reparaciones WHERE conservado"
        ).fetchall()
    ]


def _pasada(
    conn: _PgConnAdapter,
    anotados: list[_Anotado],
    intocables: set[tuple[str, str]],
    sin_referencias: str,
) -> tuple[set[int], set[object]]:
    """Revierte lo que se pueda. Devuelve sus ids y las empresas que no se dejaron."""
    hechos: set[int] = set()
    chocan: set[object] = set()
    # Un borrado en cascada se anota después que el de su empresa: al revés, lo suyo
    # toca antes que ella y espera a que haya vuelto.
    esperan: list[_Anotado] = []
    for anotado in anotados:
        cambio, clave, fila = anotado
        if fila in intocables:
            continue
        hecho = _intentar(conn, cambio, clave, sin_referencias)
        if hecho is None:
            esperan.append(anotado)
        elif not hecho:
            intocables.add(fila)
            # Una creada que no se puede borrar solo se queda; no arrastra a la otra.
            if cambio.tabla == "empresas" and cambio.op != "I":
                chocan |= cambio.empresas()
        else:
            hechos.add(cambio.id)
            if cambio.tabla == "empresas" and cambio.op == "D":
                vueltas = {
                    e.cambio.id
                    for e in esperan
                    if _intentar(conn, e.cambio, e.clave, sin_referencias)
                }
                hechos |= vueltas
                esperan = [e for e in esperan if e.cambio.id not in vueltas]
    return hechos, chocan


def _deshacer_transaccion(
    conn: _PgConnAdapter,
    anotados: list[_Anotado],
    intocables: set[tuple[str, str]],
    vedadas: set[object],
) -> set[int]:
    """Revierte una transacción de la reparación y devuelve los ids revertidos.

    La unidad es la empresa y no la fila. Si la ficha cambió después (la ingesta le
    puso su NIF, alguien la corrigió), devolverle los contratos que salieron de ella
    la mezclaría otra vez, y con un NIF de verdad ya no la encontraría nadie. Se
    queda como está con todas las que intercambiaron algo con ella.
    """
    sin_referencias = _apuntan_a_empresas(conn)
    while True:
        crece = True
        while crece:
            antes = len(vedadas)
            for a in anotados:
                if not vedadas.isdisjoint(a.cambio.empresas()):
                    vedadas |= a.cambio.empresas()
            crece = len(vedadas) > antes
        libres = [a for a in anotados if vedadas.isdisjoint(a.cambio.empresas())]
        conn.execute("SAVEPOINT transaccion")
        hechos, chocan = _pasada(conn, libres, set(intocables), sin_referencias)
        if not chocan:
            conn.execute("RELEASE SAVEPOINT transaccion")
            return hechos
        conn.execute("ROLLBACK TO SAVEPOINT transaccion")
        vedadas |= chocan


def deshacer(corrida: str) -> Deshecho:
    """Devuelve a su estado previo lo que cambió ``corrida``, del último al primero.

    Vale una corrida o el principio de varias: ``separar-empresas`` alcanza a todas
    sus versiones y pasadas. Lo que alguien cambió después se queda como está
    (:func:`_deshacer_transaccion`). Va por transacciones de la reparación: si se
    corta, se retoma donde quedó, sin olvidar lo que ya había dejado como estaba.

    shortcut: tres viajes a la base por cambio, agruparlos si deshacer una
    reparación entera no cabe en el plazo de ``reprocesos.yml``.
    """
    revertidas = conservadas = 0
    pendiente = (
        "deshecho_at IS NULL AND "
        "(corrida = %(corrida)s OR starts_with(corrida, %(corrida)s || ':'))"
    )
    while True:
        with connect() as conn:
            anotados = [
                _Anotado(Cambio(*campos), clave, (campos[1], clave_texto))
                for *campos, clave, clave_texto in conn.execute(
                    "SELECT id, tabla, op, antes, despues, clave, clave::text "
                    f"FROM diario_reparaciones WHERE {pendiente} AND tx = ("
                    f"SELECT tx FROM diario_reparaciones WHERE {pendiente} "
                    "ORDER BY id DESC LIMIT 1) ORDER BY id DESC",
                    {"corrida": corrida},
                ).fetchall()
            ]
            if not anotados:
                return Deshecho(revertidas, conservadas)
            # Solo lo conservado que ocurrió después: una reparación posterior a aquel
            # deshacer sí se puede revertir.
            ultimo = anotados[0].cambio.id
            previos = [c for c in _conservado(conn) if c[0] > ultimo]
            hechos = _deshacer_transaccion(
                conn,
                anotados,
                {fila for _, fila, _ in previos},
                {empresa for _, _, empresa in previos if empresa is not None},
            )
            conn.execute(
                "UPDATE diario_reparaciones "
                "SET deshecho_at = now(), conservado = NOT (id = ANY(%s)) WHERE id = ANY(%s)",
                (sorted(hechos), [a.cambio.id for a in anotados]),
            )
        revertidas += len(hechos)
        conservadas += len(anotados) - len(hechos)
