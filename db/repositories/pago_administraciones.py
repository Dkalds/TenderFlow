"""Periodo medio de pago a proveedores de cada administración: ``pago_administraciones`` (``v254``).

Una fila por entidad que Hacienda lista, con su último dato. También las que nunca dan
cifra (``dias`` nulo): sin ellas, un municipio que no publica haría único el nombre de
otro. Qué entidad es la de un órgano lo decide ``services/pago_administraciones.py``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import astuple, dataclass, fields
from typing import Literal

from db.database import connect, connect_read, now_utc_iso
from db.sql_fragments import clave_adscripcion_sql, fold_expr, organo_normalizado_sql

Alcance = Literal["conjunto", "propia", "entidad"]


@dataclass(frozen=True)
class EntidadPago:
    clave: str
    #: La clave de su administración. ``None`` en el conjunto de una administración.
    padre: str | None
    #: ``conjunto``: la administración con sus organismos; ``propia``: ella sola;
    #: ``entidad``: uno de sus organismos.
    alcance: Alcance
    #: Comunidad plegada, para separar dos municipios que se llaman igual. ``""`` en lo estatal.
    comunidad: str
    #: Cómo se busca: su nombre normalizado, y el otro si es bilingüe. ``propia`` lleva
    #: los mismos que su conjunto.
    nombres: tuple[str, ...]
    nombre: str
    #: ``AAAA-MM`` del dato.
    periodo: str
    dias: float | None


@dataclass(frozen=True)
class OrganoPublicado:
    """Un órgano con el nombre y la jerarquía que da su fuente."""

    nombre: str
    #: De abajo arriba. Vacía si la fuente no la publica.
    cadena: tuple[str, ...]


_COLUMNAS = tuple(f.name for f in fields(EntidadPago))
_FILA_SQL = (
    "("
    + ", ".join(
        f"%s::{ {'nombres': 'text[]', 'dias': 'numeric'}.get(c, 'text') }"
        for c in (*_COLUMNAS, "updated_at")
    )
    + ")"
)
_POR_SENTENCIA = 500


def guardar(filas: Sequence[EntidadPago]) -> int:
    """Escribe las entidades y devuelve cuántas filas cambiaron.

    Gana el mes más nuevo que traiga cifra: un mes sin dato no borra el anterior, y volver
    a leer uno viejo no pisa el nuevo. Ordenadas por clave para no cruzar bloqueos.

    shortcut: no borra; si cambia cómo se forma la clave, vaciar la tabla en la misma entrega.
    """
    unicas = sorted({f.clave: f for f in filas}.values(), key=lambda f: f.clave)
    ahora = now_utc_iso()
    escritas = 0
    with connect() as c:
        for inicio in range(0, len(unicas), _POR_SENTENCIA):
            tanda = unicas[inicio : inicio + _POR_SENTENCIA]
            valores = [
                list(valor) if isinstance(valor, tuple) else valor
                for fila in tanda
                for valor in (*astuple(fila), ahora)
            ]
            escritas += (
                c.execute(
                    f"INSERT INTO pago_administraciones ({', '.join(_COLUMNAS)}, updated_at) "
                    f"VALUES {', '.join([_FILA_SQL] * len(tanda))} "
                    "ON CONFLICT (clave) DO UPDATE SET "
                    + ", ".join(f"{x} = EXCLUDED.{x}" for x in (*_COLUMNAS[1:], "updated_at"))
                    + " WHERE (EXCLUDED.dias IS NOT NULL, EXCLUDED.periodo) "
                    ">= (pago_administraciones.dias IS NOT NULL, pago_administraciones.periodo) "
                    f"AND ({', '.join(f'EXCLUDED.{x}' for x in _COLUMNAS[1:])}) IS DISTINCT FROM "
                    f"({', '.join(f'pago_administraciones.{x}' for x in _COLUMNAS[1:])})",
                    valores,
                ).rowcount
                or 0
            )
    return escritas


def con_nombre(nombres: Sequence[str]) -> list[EntidadPago]:
    """Las entidades que se llaman de alguna de estas formas."""
    with connect_read() as c:
        filas = c.execute(
            f"SELECT {', '.join(_COLUMNAS)} FROM pago_administraciones "
            "WHERE nombres && %s::text[] ORDER BY clave",
            (list(nombres),),
        ).fetchall()
    return [
        EntidadPago(
            clave=fila[0],
            padre=fila[1],
            alcance=fila[2],
            comunidad=fila[3],
            nombres=tuple(fila[4]),
            nombre=fila[5],
            periodo=fila[6],
            dias=None if fila[7] is None else float(fila[7]),
        )
        for fila in filas
    ]


# La jerarquía solo vale si es de quien se llama igual: dos plataformas autonómicas repiten
# identificadores cortos, y a un centro gallego le tocaba la de La Rioja.
_PUBLICADO_SQL = (
    f"SELECT DISTINCT {organo_normalizado_sql('l')}, btrim(l.organo_contratacion), "
    "COALESCE(a.cadena, '{}') FROM licitaciones l "
    f"LEFT JOIN organo_adscripcion a ON a.clave = {clave_adscripcion_sql('l')} "
    f"AND {fold_expr('btrim(a.nombre)')} = {organo_normalizado_sql('l')} "
)


def organo_de_licitacion(id_externo: str) -> OrganoPublicado | None:
    with connect_read() as c:
        fila = c.execute(
            _PUBLICADO_SQL + "WHERE l.id_externo = %s AND l.organo_contratacion <> ''",
            (id_externo,),
        ).fetchone()
    return OrganoPublicado(fila[1], tuple(fila[2])) if fila else None


def organos_publicados(organo_norms: Sequence[str]) -> dict[str, list[OrganoPublicado]]:
    """Con qué nombres y jerarquías publica cada órgano. Dos fuentes pueden dar dos."""
    with connect_read() as c:
        filas = c.execute(
            _PUBLICADO_SQL + f"WHERE {organo_normalizado_sql('l')} = ANY(%s)",
            (list(organo_norms),),
        ).fetchall()
    publicados: dict[str, list[OrganoPublicado]] = {}
    for norm, nombre, cadena in filas:
        publicados.setdefault(str(norm), []).append(OrganoPublicado(nombre, tuple(cadena)))
    return publicados
