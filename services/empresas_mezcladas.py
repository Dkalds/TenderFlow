"""Separa las fichas que juntaron empresas distintas bajo un NIF que no es de nadie.

Hasta el 2026-12-24 un NIF enmascarado (``***1234**``) o de relleno (``0``) se
guardaba como NIF canónico y servía de clave: todo el que llegara con las mismas
cifras a la vista acababa en la misma ficha. El 2026-12-26 eran 13.270 fichas y
13.794 adjudicaciones; la mayoría con un solo nombre, alguna con más de cuarenta.

Cada ficha se reparte por nombre, con el criterio de similitud de la resolución
(``services.empresas_dudosas.grupos_de_la_ficha``):

- El grupo del nombre canónico se queda la ficha, y con ella quien la siga.
- Cada otro grupo con contratos va a la ficha que las reglas le reconozcan o, si
  no hay, a una nueva.
- Los nombres sueltos sin contratos se retiran: no son de nadie que podamos nombrar.
- El NIF falso deja de ser el canónico. La máscara se conserva como variante de
  su nombre, que es para lo que sirve.
- Los socios de una UTE se rehacen a partir de los nombres con los que firma.

Idempotente: una ficha separada ya no tiene NIF de relleno y no se vuelve a mirar.
Lo recorre de noche ``scheduler.reparacion_protegida``, que comprueba cada lote con
:func:`comprobar_lote` antes de confirmarlo.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from db.empresas import (
    CandidataEmpresa,
    add_aliases,
    cargar_candidatas,
    create_empresa,
    en_transaccion,
    mover_adjudicaciones,
    set_nif_canonico_if_null,
)
from db.empresas_mezcladas import (
    ContratoDeFicha,
    TrasladoAlias,
    alias_de_miembros,
    contratos_de_fichas,
    empresas_vacias,
    fichas_con_nif_de_relleno,
    fijar_miembros,
    quitar_nif_canonico,
    trasladar_alias,
    utes_por_revisar,
)
from services.empresas_dudosas import Fichas, grupos_de_la_ficha
from shared.normalization import (
    nif_de_relleno,
    nif_identificador,
    normalize_company,
    normalize_nif,
    parse_ute_members,
)

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter
    from db.diario_reparaciones import Cambio

_FUENTE = "separacion"


@dataclass
class Grupo:
    """Los nombres de una misma empresa dentro de una ficha, y sus contratos."""

    alias: set[str]
    contratos: list[ContratoDeFicha] = field(default_factory=list)

    def nif(self, variantes: set[tuple[str, str | None]]) -> str | None:
        """El NIF que la identifica si es uno solo; si no, la máscara más repetida."""
        vistos = [normalize_nif(c.nif) for c in self.contratos]
        vistos += [nif for alias, nif in variantes if alias in self.alias]
        claves = {clave for nif in vistos if (clave := nif_identificador(nif))}
        if len(claves) == 1:
            return claves.pop()
        mascaras = Counter(nif for nif in vistos if nif and "*" in nif)
        return min(mascaras, key=lambda m: (-mascaras[m], m)) if mascaras else None

    def nombre(self) -> str:
        """El nombre con el que más contratos firma."""
        veces = Counter(c.nombre.strip() for c in self.contratos)
        return min(veces, key=lambda n: (-veces[n], n))


def repartir(
    ficha: CandidataEmpresa, contratos: list[ContratoDeFicha]
) -> tuple[Grupo, list[Grupo]]:
    """El grupo que se queda la ficha y los que salen de ella."""
    con_alias = [(normalize_company(c.nombre), c) for c in contratos]
    grupos = [
        Grupo(nombres) for nombres in grupos_de_la_ficha(ficha, (a for a, _ in con_alias if a))
    ]
    canonico = normalize_company(ficha.nombre)
    se_queda = next((g for g in grupos if canonico in g.alias), Grupo(set()))
    for alias, contrato in con_alias:
        next((g for g in grupos if alias in g.alias), se_queda).contratos.append(contrato)
    return se_queda, [g for g in grupos if g is not se_queda]


def pendientes() -> list[int]:
    """Las fichas que quedan por separar, por ``empresa_id``."""
    return en_transaccion(fichas_con_nif_de_relleno)


def _repartos(
    conn: _PgConnAdapter, ids: list[int]
) -> list[tuple[CandidataEmpresa, Grupo, list[Grupo]]]:
    por_ficha: dict[int, list[ContratoDeFicha]] = {}
    for contrato in contratos_de_fichas(conn, ids):
        por_ficha.setdefault(contrato.empresa_id, []).append(contrato)
    return [
        (f, *repartir(f, por_ficha.get(f.empresa_id, []))) for f in cargar_candidatas(conn, ids=ids)
    ]


#: Lo único que la separación cambia en una ficha que ya existía.
_COLUMNAS_DE_FICHA = frozenset({"nif_canonico", "es_ute", "updated_at"})


def comprobar_lote(conn: _PgConnAdapter, ids: list[int], hechos: list[Cambio]) -> list[str]:
    """Por qué no se puede confirmar un lote separado; vacío si está bien.

    ``hechos`` es lo que anotó el diario. Los contratos solo pueden cambiar de
    ficha: con eso su número y sus importes se conservan.
    """
    motivos: list[str] = []
    ajenos = [
        c.id
        for c in hechos
        if c.tabla == "adjudicaciones"
        and (
            c.op != "U"
            or c.columnas() != {"empresa_id"}
            or (c.despues or {}).get("empresa_id") is None
        )
    ]
    if ajenos:
        motivos.append(f"{len(ajenos)} cambios en adjudicaciones que no son un traslado")
    impropios = [
        c.id
        for c in hechos
        if c.tabla == "empresas"
        and (c.op == "D" or (c.op == "U" and not c.columnas() <= _COLUMNAS_DE_FICHA))
    ]
    if impropios:
        motivos.append(f"{len(impropios)} cambios en empresas que la separación no hace")
    for ficha, _, otros in _repartos(conn, ids):
        if nif_de_relleno(ficha.nif_canonico):
            motivos.append(f"la ficha {ficha.empresa_id} conserva un NIF de relleno")
        if otros:
            motivos.append(f"la ficha {ficha.empresa_id} sigue mezclada")
    creadas = [
        int(str((c.despues or {})["empresa_id"]))
        for c in hechos
        if c.tabla == "empresas" and c.op == "I"
    ]
    motivos += [f"la ficha nueva {e} está vacía" for e in empresas_vacias(conn, creadas)]
    return motivos


def separar_lote(conn: _PgConnAdapter, ids: list[int]) -> dict[str, int]:
    """Separa esas fichas en la transacción de quien llama y dice cuánto movió."""
    repartos = _repartos(conn, ids)
    fichas = [f for f, _, _ in repartos]
    salen = [g for _, _, otros in repartos for g in otros]
    nombres = {a for g in salen if g.contratos for a in g.alias}
    en_el_lote = set(ids)
    maestro = Fichas(
        [
            *fichas,
            *(c for c in cargar_candidatas(conn, alias=nombres) if c.empresa_id not in en_el_lote),
        ]
    )
    # Antes de dar de alta a nadie: el índice único es sobre este NIF.
    quitar_nif_canonico(conn, ids)
    traslados: list[TrasladoAlias] = []
    movimientos: list[tuple[int, int]] = []
    variantes: list[tuple[int, str, str | None, str]] = []
    for ficha, se_queda, otros in repartos:
        for grupo in otros:
            destino = _destino(conn, maestro, ficha, grupo) if grupo.contratos else None
            traslados += [TrasladoAlias(ficha.empresa_id, a, destino) for a in sorted(grupo.alias)]
            if destino is not None:
                movimientos += [(c.id, destino) for c in grupo.contratos]
                variantes += _variantes(destino, grupo)
        propias = _variantes(ficha.empresa_id, se_queda)
        mascara, canonico = ficha.nif_canonico, normalize_company(ficha.nombre)
        if mascara and "*" in mascara and canonico:
            propias.append((ficha.empresa_id, canonico, mascara, _FUENTE))
        variantes += propias
        nif = nif_identificador(se_queda.nif(ficha.variantes))
        if nif:
            set_nif_canonico_if_null(conn, ficha.empresa_id, nif)
        # Desde aquí la ficha es de una sola empresa y otra del lote puede unirse a ella.
        ficha.nif_canonico = nif
        ficha.variantes = {v for v in ficha.variantes if v[0] in se_queda.alias} | {
            (alias, visto) for _, alias, visto, _ in propias
        }
    trasladar_alias(conn, traslados)
    add_aliases(conn, variantes)
    mover_adjudicaciones(conn, movimientos)
    tocadas = {f.empresa_id for f, _, otros in repartos if otros} | {d for _, d in movimientos}
    _rehacer_miembros(conn, sorted(tocadas))
    return {
        "fichas": len(fichas),
        "mezcladas": sum(bool(otros) for _, _, otros in repartos),
        # Las que salen de su ficha: a otra que ya existía o a una nueva.
        "empresas_separadas": sum(bool(g.contratos) for g in salen),
        "adjudicaciones_movidas": sum(len(g.contratos) for g in salen),
        "nombres_retirados": sum(len(g.alias) for g in salen if not g.contratos),
    }


def _rehacer_miembros(conn: _PgConnAdapter, tocadas: list[int]) -> None:
    """Los socios de cada UTE, según los nombres con los que firma después del reparto.

    La ficha de origen conservaba los de las UTE que salieron de ella, y una UTE
    ajena seguía apuntando a la ficha mezclada de la que salió su socio.
    """
    if not tocadas:
        return
    esperados = {
        ute: {m for nombre in nombres for m in parse_ute_members(nombre)}
        for ute, nombres in utes_por_revisar(conn, tocadas).items()
    }
    actuales = alias_de_miembros(conn, list(esperados))
    todos: set[str] = set().union(*esperados.values())
    # El socio de «Acme UTE» es la empresa Acme, no la propia UTE.
    maestro = Fichas(c for c in cargar_candidatas(conn, alias=todos) if not c.es_ute)
    miembros: dict[int, set[int]] = {}
    for ute, socios in esperados.items():
        siguen = {
            m: alias & socios
            for m, alias in actuales.get(ute, {}).items()
            if alias & socios and m != ute
        }
        faltan = socios.difference(*siguen.values())
        miembros[ute] = set(siguen) | {_miembro(conn, maestro, s) for s in sorted(faltan)}
    fijar_miembros(conn, miembros)


def _variantes(empresa_id: int, grupo: Grupo) -> list[tuple[int, str, str | None, str]]:
    """Los nombres con el NIF de sus contratos, máscara incluida."""
    vistas = {
        (normalize_company(c.nombre), nif)
        for c in grupo.contratos
        if (nif := normalize_nif(c.nif)) and ("*" in nif or nif_identificador(nif))
    }
    return [(empresa_id, alias, nif, _FUENTE) for alias, nif in sorted(vistas) if alias]


def _destino(conn: _PgConnAdapter, maestro: Fichas, origen: CandidataEmpresa, grupo: Grupo) -> int:
    """La ficha de un grupo que sale: una que las reglas reconozcan, o nueva."""
    nombre = grupo.nombre()
    # Un contrato cuyo nombre no deja nada al normalizar no sale de su ficha.
    alias = normalize_company(nombre) or nombre
    nif = grupo.nif(origen.variantes)
    elegida = maestro.elegir(nombre, alias, nif)
    if elegida is not None and elegida[1] is not None and elegida[1].unir:
        destino = elegida[0]
    else:
        destino = create_empresa(
            conn,
            nombre_canonico=nombre,
            es_ute=bool(parse_ute_members(nombre)),
            es_pyme=next((c.es_pyme for c in grupo.contratos if c.es_pyme is not None), None),
        )
    clave = nif_identificador(nif)
    if clave:
        set_nif_canonico_if_null(conn, destino, clave)
    maestro.anotar(destino, nombre, alias, nif)
    return destino


def _miembro(conn: _PgConnAdapter, maestro: Fichas, alias: str) -> int:
    """La ficha de una empresa de la UTE, que solo se conoce por su nombre."""
    elegida = maestro.elegir(alias, alias, None)
    if elegida is not None and elegida[1] is not None:
        return elegida[0]
    empresa_id = create_empresa(conn, nombre_canonico=alias)
    add_aliases(conn, [(empresa_id, alias, None, f"{_FUENTE}:ute_member")])
    maestro.anotar(empresa_id, alias, alias, None)
    return empresa_id
