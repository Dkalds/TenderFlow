"""Persistencia de la identidad fiscal de una organización (``organization_nifs``).

Existe desde S2.1 del plan 2026-09 v2 (decisión D11) para que el producto pueda
contestar dos preguntas que hasta ahora no sabía contestar:

1. **¿Esta adjudicación es mía?** — la cruza ``services/pursuit_awards.py`` para
   proponer ``won``/``lost`` sin cerrar la oportunidad por su cuenta.
2. **¿Quién de esta lista de competidores soy yo?** — la resuelve
   :meth:`OrganizationNifRepository.empresa_ids` enlazando el NIF con el
   ``empresa_id`` canónico del maestro, para que «contra quién» no cuente a la
   propia organización como competidora suya.

Los NIFs entran ya normalizados (``services.normalization.normalize_nif``); el
``CHECK`` de la tabla lo impone y este módulo no vuelve a normalizar: si algo
llegara sin normalizar, es mejor que falle la escritura a que se guarde una
fila que ningún cruce va a encontrar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from db.sql_fragments import exclude_duplicados_presentacion_sql
from shared.normalization import (
    nif_compatible,
    nif_identificador,
    nombre_propio,
    normalize_company,
    normalize_nif,
    sin_prefijo_pais,
)

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

# Las columnas, con el ``empresa_id`` de :func:`fichas_de_organizacion`, son
# **exactamente** las de ``OrganizationNifOut``. En particular
# no se selecciona ``n.organization_id`` —la consulta ya filtra por él, así que
# devolverlo solo serviría para repetir el dato que el llamador acaba de pasar—
# ni la contabilidad interna de la fila (``created_by_user_id``,
# ``updated_at``): el DTO declara ``extra="forbid"`` para no publicar de más, y
# la forma de respetarlo es enumerar lo que sale, no ampliar el DTO.
_SELECT = (
    "SELECT n.id, n.nif, n.razon_social, n.principal, n.created_at "
    "FROM organization_nifs n "
    "WHERE n.organization_id = %s "
    "ORDER BY n.principal DESC, n.nif"
)

# El maestro de empresas guarda su NIF en ``empresas.nif_canonico`` con la
# misma forma (mayúsculas, sin separadores), así que el enlace es una igualdad
# y no una normalización en tiempo de consulta.
_FICHAS_SQL = (
    "SELECT n.nif, n.razon_social, o.name AS organizacion, e.empresa_id, e.nombre_canonico "
    "FROM organization_nifs n "
    "JOIN organizations o ON o.id = n.organization_id "
    "JOIN empresas e ON e.nif_canonico = n.nif "
    "WHERE n.organization_id = %s"
)

#: Contratos con su NIF y su nombre que confirman una ficha de nombre distinto
#: al declarado. Uno solo puede ser una errata de la fuente.
_CONTRATOS_QUE_CONFIRMAN = 2

# Lo ganado por esas fichas, por nombre y NIF, con los contratos que hacen falta para
# confirmar. El mismo en dos fuentes es una sola prueba, también antes de confirmarse.
_CONTRATOS_SQL = (
    "SELECT a.empresa_id, a.nombre, a.nif, "
    f"      (array_agg(DISTINCT a.licitacion_id))[1:{_CONTRATOS_QUE_CONFIRMAN}] AS contratos "
    "FROM adjudicaciones a "
    f"WHERE a.empresa_id = ANY(%s) AND {exclude_duplicados_presentacion_sql('a.licitacion_id')} "
    "GROUP BY 1, 2, 3"
)


@dataclass
class _FichaDudosa:
    """Una ficha con el NIF de la organización y otro nombre, y lo que dicen sus contratos."""

    nif: str
    nombre: str | None
    #: Hay una razón social declarada para ese NIF, y no es la de la ficha.
    con_razon_social: bool
    #: Contratos con su NIF y su nombre.
    confirman: set[str] = field(default_factory=set)
    #: Contratos con su nombre y sin un NIF que lo confirme ni lo desmienta.
    callan: set[str] = field(default_factory=set)
    en_contra: bool = False
    #: Alguien con otro nombre firma con ese NIF.
    otro_nombre: bool = False

    def anotar(self, nombre: str | None, nif: str | None, contratos: list[str]) -> None:
        visto = sin_prefijo_pais(normalize_nif(nif) or "")
        mismo_nombre = nombre_propio(normalize_company(nombre), self.nombre)
        if visto == self.nif:
            if mismo_nombre:
                self.confirman.update(contratos)
            else:
                self.otro_nombre = True
        elif mismo_nombre and (
            nif_compatible(visto, self.nif) if "*" in visto else nif_identificador(visto) is None
        ):
            self.callan.update(contratos)
        else:
            self.en_contra = True

    def es_suya(self) -> bool:
        if len(self.confirman) >= _CONTRATOS_QUE_CONFIRMAN:
            return True
        if self.en_contra:
            return False
        return not self.callan or (
            len(self.callan) <= len(self.confirman)
            and not self.otro_nombre
            and not self.con_razon_social
        )


class FichasDeOrganizacion(NamedTuple):
    #: ``{nif: empresa_id}`` de las fichas que son de la organización.
    propias: dict[str, int]
    #: Nombre normalizado de las que llevan su NIF y no constan como suyas.
    nombres_ajenos: frozenset[str]


def fichas_de_organizacion(conn: _PgConnAdapter, organization_id: int) -> FichasDeOrganizacion:
    """Qué fichas del maestro son de la organización, de las que llevan sus NIF.

    La fuente publica a veces el NIF de otra empresa: por sí solo no basta. La
    ficha es suya si se llama como la razón social o la organización, si todos sus
    contratos traen ese NIF, o si lo confirman :data:`_CONTRATOS_QUE_CONFIRMAN`
    contratos con el nombre de la ficha (marcas comerciales y cambios de
    denominación). El NIF es el mismo con ``ES`` delante. Los contratos a su nombre
    sin NIF, o con uno enmascarado que encaja, no cuentan en contra si no son más que
    los que la confirman, nadie más firma con ese NIF y no se ha declarado otra razón
    social.
    """
    propias: dict[str, int] = {}
    dudosas: dict[int, _FichaDudosa] = {}
    for fila in rows_to_dicts(conn.execute(_FICHAS_SQL, (organization_id,))):
        nombre = normalize_company(fila["nombre_canonico"])
        if any(
            nombre_propio(normalize_company(declarado), nombre)
            for declarado in (fila["razon_social"], fila["organizacion"])
        ):
            propias[str(fila["nif"])] = int(fila["empresa_id"])
        else:
            dudosas[int(fila["empresa_id"])] = _FichaDudosa(
                str(fila["nif"]), nombre, normalize_company(fila["razon_social"]) is not None
            )
    if not dudosas:
        return FichasDeOrganizacion(propias, frozenset())

    for fila in rows_to_dicts(conn.execute(_CONTRATOS_SQL, (list(dudosas),))):
        dudosas[int(fila["empresa_id"])].anotar(fila["nombre"], fila["nif"], fila["contratos"])
    ajenos: set[str] = set()
    for empresa_id, ficha in dudosas.items():
        if ficha.es_suya():
            propias[ficha.nif] = empresa_id
        elif ficha.nombre:
            ajenos.add(ficha.nombre)
    return FichasDeOrganizacion(propias, frozenset(ajenos))


def _con_ficha(conn: _PgConnAdapter, organization_id: int) -> list[dict[str, Any]]:
    filas = rows_to_dicts(conn.execute(_SELECT, (organization_id,)))
    propias = fichas_de_organizacion(conn, organization_id).propias
    return [{**fila, "empresa_id": propias.get(str(fila["nif"]))} for fila in filas]


class OrganizationNifRepository:
    """Consultas de ``organization_nifs``, siempre acotadas por organización."""

    def list_for_organization(self, organization_id: int) -> list[dict[str, Any]]:
        """Los NIFs de la organización, con el ``empresa_id`` de su ficha si la tiene."""
        with connect_read() as conn:
            return _con_ficha(conn, organization_id)

    def nifs(self, organization_id: int) -> list[str]:
        """Solo los NIFs, para el cruce con adjudicatarios."""
        with connect_read() as conn:
            rows = conn.execute(
                "SELECT nif FROM organization_nifs WHERE organization_id = %s",
                (organization_id,),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def empresa_ids(self, organization_id: int) -> list[int]:
        """``empresa_id`` canónicos de la organización en el maestro de empresas.

        Es lo que permite excluirla de su propia lista de competidores: la
        analítica competitiva agrupa por identidad canónica, no por NIF suelto.
        Qué fichas son suyas lo decide :func:`fichas_de_organizacion`.
        """
        with connect_read() as conn:
            return sorted(set(fichas_de_organizacion(conn, organization_id).propias.values()))

    def replace_all(
        self,
        organization_id: int,
        *,
        nifs: list[dict[str, Any]],
        actor_user_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Reemplaza el conjunto completo de NIFs en una sola transacción.

        Reemplazo y no ``upsert`` fila a fila: la pantalla manda siempre la
        lista entera, y borrar lo que ya no está es justo lo que el usuario
        acaba de pedir. Todo dentro de la misma transacción para que nadie lea
        una organización sin ningún NIF a mitad de la escritura —ese estado
        intermedio haría que el cierre por NIF contestara ``lost`` a algo que
        sí es suyo.
        """
        now = now_utc_iso()
        with connect() as conn:
            conn.execute(
                "DELETE FROM organization_nifs WHERE organization_id = %s",
                (organization_id,),
            )
            for fila in nifs:
                conn.execute(
                    "INSERT INTO organization_nifs "
                    "(organization_id, nif, razon_social, principal, "
                    " created_by_user_id, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        organization_id,
                        fila["nif"],
                        fila.get("razon_social"),
                        bool(fila.get("principal")),
                        actor_user_id,
                        now,
                        now,
                    ),
                )
            return _con_ficha(conn, organization_id)
