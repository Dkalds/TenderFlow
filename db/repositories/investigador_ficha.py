"""La ficha del Investigador → SQL → contratos (spec 2026-12-30, §4 y §5).

La ficha llega validada (:class:`shared.dto.Ficha`); aquí cada grupo de filtros es una
función que devuelve ``(cláusulas, parámetros)``. Los contratos se consultan como ``l`` y
lo de la adjudicación, sobre una misma fila, ``a``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import NamedTuple

from db.database import connect_read
from db.repositories.base import ambito_busqueda_sql, rows_to_dicts
from db.repositories.investigador import provincia_sql
from db.sql_fragments import (
    FECHA_FIN_SQL,
    clave_adscripcion_sql,
    columna_nucleo_sql,
    dia_plazo_sql,
    escape_like,
    exclude_duplicados_sql,
    fold_expr,
    importe_hasta_sql,
    importe_sql,
    palabras_completas_sql,
    palabras_de_organo,
    patron_palabra,
    plazo_vivo_sql,
    tecnologia_comprobada_sql,
    tecnologia_en_csv_sql,
)
from shared.dto import AvisoInvestigador, ContratoEncontrado, Ficha
from shared.estados import abierta_sql
from shared.geo import PROVINCIAS
from shared.normalization import normalize_company

#: Por tecnología, las palabras del diccionario que no pueden ser otra cosa.
Firmes = Mapping[str, Sequence[str]]

_MAX_DUDOSOS = 20
_ESTADOS = {"en_evaluacion": ("EV",), "adjudicada": ("ADJ", "RES", "EJEC"), "anulada": ("ANUL",)}

_PRESUPUESTO_SQL = (
    "CASE WHEN COALESCE(l.importe_tipo, '') <> 'con_iva' "
    f"THEN COALESCE(l.importe_base_sin_iva, {importe_sql('l')}) END"
)


@dataclass(frozen=True)
class Listado:
    contratos: list[ContratoEncontrado]
    total: int
    dudosos: list[ContratoEncontrado]
    total_dudosos: int
    avisos: list[AvisoInvestigador]


@dataclass
class _Filtros:
    clausulas: list[str] = field(default_factory=list)
    params: list[object] = field(default_factory=list)

    def y(self, clausula: str, *params: object) -> None:
        self.clausulas.append(clausula)
        self.params.extend(params)

    def rango(self, columna: str, minimo: object, maximo: object) -> None:
        if minimo is not None:
            self.y(f"{columna} >= %s", minimo)
        if maximo is not None:
            self.y(f"{columna} <= %s", maximo)

    def euros(self, columna: str, minimo: float | None, maximo: float | None) -> None:
        self.rango(columna, minimo, None)
        if maximo is not None:
            self.y(importe_hasta_sql(columna), maximo)

    def dias(self, columna: str, desde: date | None, hasta: date | None) -> None:
        """Los dos incluidos. La columna es texto ISO, a veces con hora: el tope es el día después."""
        if desde is not None:
            self.y(f"{columna} >= %s", desde.isoformat())
        if hasta is not None:
            self.y(f"{columna} < %s", (hasta + timedelta(days=1)).isoformat())

    @property
    def sql(self) -> str:
        return " AND ".join(self.clausulas) or "TRUE"


# ── Nombres ──────────────────────────────────────────────────────────────


def _patrones_organo(nombre: str) -> list[str]:
    return [patron_palabra(variantes) for variantes in palabras_de_organo(nombre)]


def _patrones_empresa(nombre: str) -> list[str]:
    return [patron_palabra([p.lower()]) for p in (normalize_company(nombre) or "").split()]


def _alguno(
    nombres: Sequence[str],
    patrones_de: Callable[[str], list[str]],
    plantilla: Callable[[Callable[[str], str]], str],
    union: str = " OR ",
) -> tuple[str, list[object]]:
    """Alguno de los ``nombres``, con ``plantilla`` diciendo en qué columnas se mira cada uno."""
    casos: list[str] = []
    params: list[object] = []
    for nombre in nombres:
        patrones = patrones_de(nombre)
        columnas = 0

        def contiene(columna: str, n: int = len(patrones)) -> str:
            nonlocal columnas
            columnas += 1
            return palabras_completas_sql(columna, n)

        casos.append(plantilla(contiene))
        params += patrones * columnas
    return "(" + union.join(casos) + ")", params


def _en_nombres_de_organo(contiene: Callable[[str], str]) -> str:
    # Una consulta por sitio, unidas: con un OR no hay índice que valga y buscar un
    # organismo pasa de 0,3 a 3,4 s (producción, 2026-12-30).
    return (
        "SELECT x.id_externo FROM licitaciones x "
        f"WHERE {contiene('x.organo_contratacion')} UNION ALL "
        "SELECT x.id_externo FROM licitaciones x WHERE x.organo_id IN "
        f"(SELECT o.organo_id FROM organos o WHERE {contiene('o.nombre_canonico')})"
    )


def _en_organo_o_cadena(contiene: Callable[[str], str]) -> str:
    return (
        f"{_en_nombres_de_organo(contiene)} UNION ALL "
        f"SELECT x.id_externo FROM licitaciones x WHERE {clave_adscripcion_sql('x')} IN "
        "(SELECT s.clave FROM organo_adscripcion s "
        f"WHERE EXISTS (SELECT 1 FROM unnest(s.cadena) n WHERE {contiene('n')}))"
    )


def _en_nombres_de_empresa(contiene: Callable[[str], str]) -> str:
    return (
        f"{contiene('a.nombre')} OR a.empresa_id IN "
        f"(SELECT e.empresa_id FROM empresas e WHERE {contiene('e.nombre_canonico')})"
    )


def nombres_sin_resolver(ficha: Ficha) -> list[str]:
    """Los nombres pedidos que no están en ningún contrato, en el orden de la ficha."""
    consultas: list[tuple[str, str, list[object]]] = []
    for nombre in ficha.empresas:
        donde, params = _alguno([nombre], _patrones_empresa, _en_nombres_de_empresa)
        consultas.append((nombre, f"(SELECT 1 FROM adjudicaciones a WHERE {donde})", params))
    for nombre in (*ficha.organos, *ficha.organos_excluir):
        ids, params = _alguno([nombre], _patrones_organo, _en_organo_o_cadena)
        consultas.append((nombre, ids, params))
    if not consultas:
        return []
    with connect_read() as c:
        fila = c.execute(
            "SELECT " + ", ".join(f"EXISTS {sql}" for _, sql, _ in consultas),
            [p for _, _, params in consultas for p in params],
        ).fetchone()
    return [nombre for (nombre, _, _), esta in zip(consultas, fila or (), strict=True) if not esta]


def organismos_incluidos(ficha: Ficha) -> list[str]:
    """Los organismos que entran por ministerio, sector o nombre, para enseñarlos."""
    f = _Filtros()
    if ficha.ministerio:
        f.y("s.ministerio = %s", ficha.ministerio)
    if ficha.sector:
        f.y("s.sector = %s", ficha.sector)
    if ficha.organos:
        donde, params = _alguno(
            ficha.organos,
            _patrones_organo,
            lambda contiene: (
                f"{contiene('s.nombre')} OR "
                f"EXISTS (SELECT 1 FROM unnest(s.cadena) n WHERE {contiene('n')})"
            ),
        )
        f.y(donde, *params)
    if not f.clausulas:
        return []
    with connect_read() as c:
        filas = c.execute(
            f"SELECT DISTINCT s.nombre FROM organo_adscripcion s WHERE {f.sql} "
            "ORDER BY s.nombre LIMIT 500",
            f.params,
        ).fetchall()
    return [str(fila[0]) for fila in filas]


# ── Filtros ──────────────────────────────────────────────────────────────


def _del_contrato(ficha: Ficha, hoy: date) -> _Filtros:
    """Todo lo que se mira en el contrato, menos ministerio y sector."""
    f = _Filtros()
    if n := len(ficha.tecnologias):
        f.y(
            f"({tecnologia_en_csv_sql('l.tecnologia', n=n)} "
            f"OR {tecnologia_en_csv_sql('l.ml_tecnologias', n=n)})",
            *ficha.tecnologias,
            *ficha.tecnologias,
        )
    if ficha.texto:
        una = (
            "(l.search_vector @@ phraseto_tsquery('spanish', %s) "
            f"OR {fold_expr('l.titulo')} LIKE {fold_expr('%s::text')} "
            f"OR {fold_expr('l.descripcion')} LIKE {fold_expr('%s::text')})"
        )
        f.y("(" + " OR ".join([una] * len(ficha.texto)) + ")")
        for texto in ficha.texto:
            f.params += [texto, *[f"%{escape_like(texto)}%"] * 2]
    if ficha.organos:
        ids, params = _alguno(ficha.organos, _patrones_organo, _en_organo_o_cadena, " UNION ALL ")
        f.y(f"l.id_externo IN {ids}", *params)
    if ficha.organos_excluir:
        ids, params = _alguno(
            ficha.organos_excluir, _patrones_organo, _en_nombres_de_organo, " UNION ALL "
        )
        f.y(f"l.id_externo NOT IN {ids}", *params)
    _lugar(f, ficha)
    clausulas, valores = ambito_busqueda_sql(
        "l",
        cierre_desde=ficha.cierra_desde.isoformat() if ficha.cierra_desde else None,
        cierre_hasta=ficha.cierra_hasta.isoformat() if ficha.cierra_hasta else None,
        procedimiento=ficha.procedimiento,
    )
    f.clausulas += clausulas
    f.params += valores
    if ficha.situacion == "admite_ofertas":
        f.y(abierta_sql("l.estado"))
        f.y(plazo_vivo_sql("l.fecha_limite", "%s"), hoy.isoformat())
    elif ficha.situacion:
        f.y("l.estado = ANY(%s)", list(_ESTADOS[ficha.situacion]))
    f.euros(f"({_PRESUPUESTO_SQL})", ficha.presupuesto_min, ficha.presupuesto_max)
    f.rango("l.peso_precio_pct", ficha.peso_precio_min, ficha.peso_precio_max)
    f.dias(
        columna_nucleo_sql("fecha_publicacion", "l"), ficha.publicada_desde, ficha.publicada_hasta
    )
    return f


def _lugar(f: _Filtros, ficha: Ficha) -> None:
    """Provincias y comunidades son alternativas; la comunidad de una provincia pedida sobra."""
    casos: list[str] = []
    for nombre in ficha.provincia:
        clausula, params = provincia_sql("l", nombre)
        casos.append(clausula)
        f.params += params
    cubiertas = {PROVINCIAS[p].ccaa for p in ficha.provincia}
    if ccaa := [c for c in ficha.ccaa if c not in cubiertas]:
        casos.append("l.ccaa = ANY(%s)")
        f.params.append(ccaa)
    if casos:
        f.clausulas.append("(" + " OR ".join(casos) + ")")


def _de_la_adjudicacion(ficha: Ficha) -> _Filtros:
    """Lo que tiene que cumplir **una misma** adjudicación (alias ``a`` y ``l``)."""
    f = _Filtros()
    if ficha.empresas:
        donde, params = _alguno(ficha.empresas, _patrones_empresa, _en_nombres_de_empresa)
        f.y(donde, *params)
    f.euros("a.importe_adjudicado", ficha.adjudicado_min, ficha.adjudicado_max)
    f.dias("a.fecha_adjudicacion", ficha.adjudicada_desde, ficha.adjudicada_hasta)
    f.rango("a.n_ofertas_recibidas", ficha.ofertas_min, ficha.ofertas_max)
    f.dias(f"({FECHA_FIN_SQL})", ficha.vence_desde, ficha.vence_hasta)
    return f


# ── Base: los contratos que cumplen la ficha ─────────────────────────────


class _Base(NamedTuple):
    """``sql`` da ``id, orden, posible, clasificado, pendiente`` por contrato."""

    sql: str
    params: list[object]


def _base(ficha: Ficha, firmes: Firmes, hoy: date, orden: tuple[str, list[object]]) -> _Base:
    f = _del_contrato(ficha, hoy)
    adjudicacion = _de_la_adjudicacion(ficha)
    if adjudicacion.clausulas:
        f.y(
            "EXISTS (SELECT 1 FROM adjudicaciones a "
            f"WHERE a.licitacion_id = l.id_externo AND {adjudicacion.sql})",
            *adjudicacion.params,
        )

    posible, params_posible = "FALSE", list[object]()
    if ficha.tecnologias:
        comprobadas = [tecnologia_comprobada_sql("l", sap=t == "SAP") for t in ficha.tecnologias]
        posible = f"({' OR '.join(comprobadas)}) IS NOT TRUE"
        for t in ficha.tecnologias:
            params_posible += [t, list(firmes.get(t, ()))]

    clasificado, params_clasificado, cruce = "TRUE", list[object](), ""
    if ficha.ministerio or ficha.sector:
        cruce = f"LEFT JOIN organo_adscripcion s ON s.clave = {clave_adscripcion_sql('l')} "
        # Uno que no se sabe de quién depende se queda, para contarlo.
        casa = _Filtros()
        if ficha.ministerio:
            casa.y("s.ministerio = %s", ficha.ministerio)
            f.y("(s.ministerio = %s OR COALESCE(cardinality(s.cadena), 0) = 0)", ficha.ministerio)
        if ficha.sector:
            casa.y("s.sector = %s", ficha.sector)
            f.y("(s.sector = %s OR s.sector IS NULL)", ficha.sector)
        clasificado, params_clasificado = f"({casa.sql}) IS TRUE", casa.params

    return _Base(
        f"SELECT l.id_externo AS id, {orden[0]} AS orden, {posible} AS posible, "
        f"{clasificado} AS clasificado, l.id_externo IN (SELECT licitacion_id "
        "FROM licitaciones_duplicados WHERE status = 'pending') AS pendiente "
        f"FROM licitaciones l {cruce}WHERE {exclude_duplicados_sql()} AND {f.sql}",
        [*orden[1], *params_posible, *params_clasificado, *f.params],
    )


def _orden(ficha: Ficha, hoy: date) -> tuple[tuple[str, list[object]], str, list[object]]:
    """Expresión por la que se ordena, el ``ORDER BY`` sobre ella y sus parámetros."""
    descendente = "orden DESC NULLS LAST"
    # Lo que ya pasó va detrás de lo que está por acabar.
    proximo = "(orden < %s) NULLS LAST, orden"
    adj = _de_la_adjudicacion(ficha)
    de_la_adjudicacion = (
        f"FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo AND {adj.sql})"
    )
    if ficha.orden == "plazo":
        return (dia_plazo_sql("l.fecha_limite"), []), proximo, [hoy.isoformat()]
    if ficha.orden == "vencimiento":
        expr = f"(SELECT max({FECHA_FIN_SQL}) {de_la_adjudicacion}"
        return (expr, adj.params), proximo, [hoy.isoformat()]
    if ficha.orden == "importe" and adj.clausulas:
        return (
            (f"(SELECT max(a.importe_adjudicado) {de_la_adjudicacion}", adj.params),
            descendente,
            [],
        )
    if ficha.orden == "importe":
        return (_PRESUPUESTO_SQL, []), descendente, []
    return (columna_nucleo_sql("fecha_publicacion", "l"), []), descendente, []


def listado(ficha: Ficha, firmes: Firmes, *, hoy: date, limite: int, desde: int) -> Listado:
    expresion, orden, params_orden = _orden(ficha, hoy)
    base = _base(ficha, firmes, hoy, expresion)
    pagina = (
        "(SELECT id, posible, row_number() OVER (ORDER BY {orden}, id) AS pos FROM visibles "
        "WHERE posible = {posible} ORDER BY pos LIMIT %s OFFSET %s)"
    )
    with connect_read() as c:
        filas = c.execute(
            f"WITH base AS MATERIALIZED ({base.sql}), "
            "visibles AS (SELECT * FROM base WHERE clasificado AND NOT pendiente), "
            "cuentas AS (SELECT "
            "  count(*) FILTER (WHERE clasificado AND NOT pendiente AND NOT posible) AS total, "
            "  count(*) FILTER (WHERE clasificado AND NOT pendiente AND posible) AS dudosos, "
            "  count(*) FILTER (WHERE NOT clasificado AND NOT pendiente) AS sin_clasificar, "
            "  count(*) FILTER (WHERE clasificado AND pendiente) AS repetidos FROM base) "
            "SELECT c.total, c.dudosos, c.sin_clasificar, c.repetidos, p.id, p.posible "
            f"FROM cuentas c LEFT JOIN ({pagina.format(orden=orden, posible='FALSE')} UNION ALL "
            f"{pagina.format(orden=orden, posible='TRUE')}) p ON TRUE ORDER BY p.posible, p.pos",
            [
                *base.params,
                *params_orden,
                limite,
                desde,
                *params_orden,
                0 if desde else _MAX_DUDOSOS,
                0,
            ],
        ).fetchall()
    total, total_dudosos, sin_clasificar, repetidos = filas[0][:4]
    elegidos = [(str(fila[4]), bool(fila[5])) for fila in filas if fila[4] is not None]
    datos = _detalle([id_ for id_, _ in elegidos], ficha)
    contratos: list[ContratoEncontrado] = []
    dudosos: list[ContratoEncontrado] = []
    for id_, posible in elegidos:
        if posible:
            datos[id_].dudas.append("tecnologia_posible")
        (dudosos if posible else contratos).append(datos[id_])
    return Listado(
        contratos,
        total,
        dudosos,
        total_dudosos,
        [
            aviso
            for aviso in (
                AvisoInvestigador(tipo="organismos_sin_clasificar", n=sin_clasificar),
                AvisoInvestigador(tipo="posibles_repetidos", n=repetidos),
            )
            if aviso.n
        ],
    )


def _detalle(ids: list[str], ficha: Ficha) -> dict[str, ContratoEncontrado]:
    """Los datos que se enseñan. De la adjudicación, solo las que cumplen la ficha."""
    if not ids:
        return {}
    adj = _de_la_adjudicacion(ficha)
    with connect_read() as c:
        contratos = rows_to_dicts(
            c.execute(
                "SELECT l.id_externo, l.titulo, l.organo_contratacion AS organo, l.estado, "
                "l.ccaa, l.fecha_publicacion, l.fecha_limite, "
                f"NULLIF({_PRESUPUESTO_SQL}, 0) AS presupuesto "
                "FROM licitaciones l WHERE l.id_externo = ANY(%s)",
                (ids,),
            )
        )
        lotes = c.execute(
            "SELECT a.licitacion_id, sum(DISTINCT a.importe_adjudicado), "
            f"max(left(a.fecha_adjudicacion, 10)), max({FECHA_FIN_SQL}), "
            "array_agg(DISTINCT COALESCE(e.nombre_canonico, a.nombre)) "
            "FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
            "LEFT JOIN empresas e ON e.empresa_id = a.empresa_id "
            f"WHERE a.licitacion_id = ANY(%s) AND {adj.sql} GROUP BY a.licitacion_id, a.lote_id",
            [ids, *adj.params],
        ).fetchall()
    por_contrato: dict[str, list[tuple[object, ...]]] = {}
    for fila in lotes:
        por_contrato.setdefault(str(fila[0]), []).append(fila)

    def ultima(suyos: list[tuple[object, ...]], columna: int) -> str | None:
        return max((str(x[columna]) for x in suyos if x[columna] is not None), default=None)

    encontrados: dict[str, ContratoEncontrado] = {}
    for contrato in contratos:
        suyos = por_contrato.get(str(contrato["id_externo"]), [])
        importes = [x[1] for x in suyos if isinstance(x[1], float)]
        nombres = {str(n) for x in suyos if isinstance(x[4], list) for n in x[4] if n}
        encontrados[str(contrato["id_externo"])] = ContratoEncontrado(
            **contrato,
            fecha_adjudicacion=ultima(suyos, 2),
            vence=ultima(suyos, 3),
            adjudicatarias=sorted(nombres),
            adjudicado=sum(importes) if importes else None,
            baja_pct=None,
        )
    return encontrados
