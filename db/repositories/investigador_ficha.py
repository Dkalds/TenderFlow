"""La ficha del Investigador → SQL → contratos (spec 2026-12-30, §4 y §5).

La ficha llega validada (:class:`shared.dto.Ficha`); aquí cada grupo de filtros es una
función que devuelve ``(cláusulas, parámetros)``. Los contratos se consultan como ``l`` y
lo de la adjudicación, sobre una misma fila, ``a``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal, NamedTuple

from db.database import connect_read
from db.repositories.base import ambito_busqueda_sql, rows_to_dicts
from db.repositories.investigador import provincia_sql
from db.sql_fragments import (
    FECHA_FIN_SQL,
    FOLD_TABLE,
    TARIFAS_SQL,
    bajas_por_lote_sql,
    clave_adscripcion_sql,
    clave_organo_sql,
    columna_nucleo_sql,
    dia_plazo_sql,
    empresa_key_sql,
    exclude_duplicados_presentacion_sql,
    exclude_duplicados_sql,
    fold_expr,
    importe_hasta_sql,
    importe_sql,
    nombre_organo_agregado_sql,
    palabras_completas_sql,
    palabras_de_organo,
    patron_palabra,
    plazo_vivo_sql,
    tecnologia_comprobada_sql,
    tecnologia_en_csv_sql,
)
from shared.dto import (
    AvisoInvestigador,
    Cifra,
    ContratoEncontrado,
    Duda,
    Ficha,
    FilaRanking,
    TarifaLeida,
)
from shared.estados import abierta_sql
from shared.geo import PROVINCIAS
from shared.normalization import normalize_company

#: Por tecnología, las palabras del diccionario que no pueden ser otra cosa.
Firmes = Mapping[str, Sequence[str]]

_MAX_DUDOSOS = 20
_MAX_CERCANOS = 5
_MAX_RANKING = 20
_ESTADOS = {"en_evaluacion": ("EV",), "adjudicada": ("ADJ", "RES", "EJEC"), "anulada": ("ANUL",)}

_PRESUPUESTO_SQL = (
    "CASE WHEN COALESCE(l.importe_tipo, '') <> 'con_iva' "
    f"THEN COALESCE(l.importe_base_sin_iva, {importe_sql('l')}) END"
)

#: Lo que se puede sumar: sin IVA declarado, y no el valor estimado (ADR-032).
_BASE_DECLARADA_SQL = "l.importe_tipo = 'sin_iva' AND l.importe_base_sin_iva > 0"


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


#: Donde se tocan una letra y una cifra, con o sin separador (ya escapado) en medio.
_JUNTA = re.compile(r"(?<=[a-z])(?:\\?[\s/-])*(?=\d)|(?<=\d)(?:\\?[\s/-])*(?=[a-z])")


_LETRA_SUELTA = re.compile(r"(?:\\m|[\s/-])[a-z]$")


def _separador(junta: re.Match[str]) -> str:
    # «A3» no es «de 1 a 3 años»: tras una letra suelta, el espacio solo si lo escribió.
    if _LETRA_SUELTA.search(junta.string[: junta.start()]) and not re.search(r"\s", junta[0]):
        return "[/-]*"
    return r"[\s/-]*"


def _con_plural(patron: str) -> str:
    return patron.removesuffix(r"\M") + r"(e?s)?\M" if patron.endswith(r"\M") else patron


def _patron_texto(texto: str) -> str:
    plegado = texto.translate(FOLD_TABLE).lower()
    patron = patron_palabra([plegado])
    # «S/4HANA» se publica también «S/4 HANA» y «S4HANA». Si empieza por la cifra, literal:
    # «5G» no es «5 g».
    if plegado[0].isalpha():
        patron = _JUNTA.sub(_separador, patron)
    # El diccionario español no reduce los plurales catalanes: «webs», «servidors».
    return _con_plural(patron)


#: En plural solo si es el nombre entero, que es la categoría de la fuente: lo que cuelga del
#: «Ministerio de Ciencia, Innovación y Universidades» no es una universidad.
_UNIVERSIDAD = r"(\muniversi(dad|dade|tat)\M|^universi(dades|tats)$)"


def _patrones_organo(nombre: str) -> list[str]:
    # Los símbolos separan palabras: «ADIF - Presidencia», «(SEPE)». Los de «C++» y «C#», no.
    palabras = palabras_de_organo(re.sub(r"[^\w'\u2019+#]", " ", nombre))
    return [
        _UNIVERSIDAD if "universidad" in variantes else patron_palabra(variantes)
        for variantes in palabras
    ]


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
            f"OR {fold_expr('l.titulo')} ~ %s OR {fold_expr('l.descripcion')} ~ %s)"
        )
        f.y("(" + " OR ".join([una] * len(ficha.texto)) + ")")
        for texto in ficha.texto:
            f.params += [texto, *[_patron_texto(texto)] * 2]
    if ficha.organos:
        ids, params = _alguno(ficha.organos, _patrones_organo, _en_organo_o_cadena, " UNION ALL ")
        f.y(f"l.id_externo IN {ids}", *params)
    if ficha.organos_excluir:
        ids, params = _alguno(
            ficha.organos_excluir, _patrones_organo, _en_organo_o_cadena, " UNION ALL "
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
    if _pide_tarifa(ficha):
        perfil, params = _del_perfil(ficha)
        f.y(
            f"l.id_externo IN (SELECT r.licitacion_id FROM ({TARIFAS_SQL}) r "
            f"WHERE {perfil} AND {_distancia_sql('r.eur_hora')} = 0)",
            *params,
            ficha.tarifa_min,
            ficha.tarifa_max,
        )
    f.dias(
        columna_nucleo_sql("fecha_publicacion", "l"), ficha.publicada_desde, ficha.publicada_hasta
    )
    return f


def _distancia_sql(valor: str) -> str:
    """Cuánto le falta o le sobra a ``valor`` para entrar entre dos límites, que son sus dos
    marcadores; 0 si entra. ``GREATEST`` no mira el límite que venga a ``NULL``."""
    return (
        f"CASE WHEN {valor} IS NOT NULL "
        f"THEN GREATEST(%s::float8 - {valor}, {valor} - %s::float8, 0) END"
    )


def _pide_tarifa(ficha: Ficha) -> bool:
    return bool(ficha.perfiles) or ficha.tarifa_min is not None or ficha.tarifa_max is not None


def _acota_baja(ficha: Ficha) -> bool:
    return ficha.baja_min is not None or ficha.baja_max is not None


def _exige_baja(ficha: Ficha) -> bool:
    return _acota_baja(ficha) or ficha.salida == "baja_media"


def _del_perfil(ficha: Ficha) -> tuple[str, list[object]]:
    """El perfil de una tarifa ``r`` es alguno de los pedidos."""
    if not ficha.perfiles:
        return "TRUE", []
    return _alguno(
        ficha.perfiles,
        lambda nombre: [_con_plural(p) for p in _patrones_organo(nombre)],
        lambda contiene: contiene("r.perfil"),
    )


def comunidades_que_filtran(ficha: Ficha) -> tuple[str, ...]:
    """Las pedidas menos la de una provincia pedida, que no la ensancha."""
    cubiertas = {PROVINCIAS[p].ccaa for p in ficha.provincia}
    return tuple(c for c in ficha.ccaa if c not in cubiertas)


def _lugar(f: _Filtros, ficha: Ficha) -> None:
    """Provincias y comunidades son alternativas."""
    casos: list[str] = []
    for nombre in ficha.provincia:
        clausula, params = provincia_sql("l", nombre)
        casos.append(clausula)
        f.params += params
    if ccaa := comunidades_que_filtran(ficha):
        casos.append("l.ccaa = ANY(%s)")
        f.params.append(list(ccaa))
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


class _Expresion(NamedTuple):
    sql: str
    params: Sequence[object] = ()


#: Lo que hace falta de un contrato para medir su baja y agruparlo sin volver a la tabla.
_COLUMNAS_CANDIDATO = (
    "l.id_externo, l.fuente, l.estado, l.importe, l.importe_tipo, l.importe_base_sin_iva, "
    "l.fecha_inicio, l.fecha_fin, l.duracion_valor, l.duracion_unidad, l.fecha_publicacion, "
    "l.organo_id, l.organo_contratacion"
)


def _base(
    ficha: Ficha,
    firmes: Firmes,
    hoy: date,
    orden: _Expresion | Literal["baja_pct", "distancia"],
) -> _Expresion:
    """``WITH`` que acaba en ``base``, con una fila por contrato que cumple la ficha.

    Columnas: ``id, orden, posible, clasificado, pendiente, con_baja, baja_pct, baja_base,
    baja_adjudicado, baja_duda``. Lo que no está ``clasificado`` o no va ``con_baja`` no la
    cumple: viene para decir cuántos quedan fuera por falta del dato. Si la baja hace falta,
    ``por_lote`` trae la de cada lote y su ``distancia`` a los límites. Con ``orden`` por
    ``distancia`` los límites de la baja no filtran, solo miden lo que falta.
    """
    f = _del_contrato(ficha, hoy)
    adjudicacion = _de_la_adjudicacion(ficha)
    exige_baja = _exige_baja(ficha)
    if exige_baja:
        f.y("COALESCE(l.estado, '') <> 'AGR'")
    if adjudicacion.clausulas or exige_baja:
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

    por = _Expresion("NULL") if isinstance(orden, str) else orden
    candidatos = (
        f"candidatos AS MATERIALIZED (SELECT {_COLUMNAS_CANDIDATO}, {por.sql} AS orden, "
        f"{posible} AS posible, {clasificado} AS clasificado, "
        f"NOT ({exclude_duplicados_presentacion_sql()}) AS pendiente FROM licitaciones l {cruce}WHERE {exclude_duplicados_sql()} AND {f.sql})"
    )
    params = [*por.params, *params_posible, *params_clasificado, *f.params]
    if not (exige_baja or ficha.orden == "baja"):
        return _Expresion(
            f"WITH {candidatos}, base AS (SELECT id_externo AS id, orden, posible, clasificado, "
            "pendiente, TRUE AS con_baja, NULL::float8 AS baja_pct, NULL::float8 AS baja_base, "
            "NULL::float8 AS baja_adjudicado, NULL::text AS baja_duda FROM candidatos)",
            params,
        )

    # De los lotes de cada contrato se enseña el que entra en los límites; entre ellos, uno
    # confirmado antes que uno dudoso; y el de más baja. Si no entra ninguno, el más cercano.
    bajas = (
        f"por_lote AS (SELECT v.*, {_distancia_sql('v.baja_pct')} AS distancia "
        f"FROM ({bajas_por_lote_sql('candidatos', adjudicacion.sql)}) v), "
        "bajas AS (SELECT DISTINCT ON (v.licitacion_id) v.* FROM por_lote v "
        "ORDER BY v.licitacion_id, v.distancia > 0, v.duda IS NOT NULL, v.distancia, "
        "v.baja_pct DESC)"
    )
    con_baja = "b.baja_pct IS NOT NULL" if exige_baja else "TRUE"
    entra = "TRUE" if orden == "distancia" else "COALESCE(b.distancia, 0) = 0"
    return _Expresion(
        f"WITH {candidatos}, {bajas}, base AS MATERIALIZED (SELECT l.id_externo AS id, "
        f"{f'b.{orden}' if isinstance(orden, str) else 'l.orden'} AS orden, l.posible, "
        f"l.clasificado, l.pendiente, {con_baja} AS con_baja, b.baja_pct, b.base AS baja_base, "
        "b.adjudicado AS baja_adjudicado, b.duda AS baja_duda "
        f"FROM candidatos l LEFT JOIN bajas b ON b.licitacion_id = l.id_externo WHERE {entra})",
        [*params, ficha.baja_min, ficha.baja_max, *adjudicacion.params],
    )


def _orden(ficha: Ficha, hoy: date) -> tuple[_Expresion | Literal["baja_pct"], _Expresion]:
    """La columna ``orden`` y el ``ORDER BY`` que la usa."""
    descendente = _Expresion("orden DESC NULLS LAST")
    # Lo que ya pasó va detrás de lo que está por acabar.
    proximo = _Expresion("(orden < %s) NULLS LAST, orden", [hoy.isoformat()])
    adj = _de_la_adjudicacion(ficha)
    de_la_adjudicacion = (
        f"FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo AND {adj.sql})"
    )
    if ficha.orden == "plazo":
        return _Expresion(dia_plazo_sql("l.fecha_limite")), proximo
    if ficha.orden == "vencimiento":
        return _Expresion(f"(SELECT max({FECHA_FIN_SQL}) {de_la_adjudicacion}", adj.params), proximo
    if ficha.orden == "importe" and adj.clausulas:
        mayor = f"(SELECT max(a.importe_adjudicado) {de_la_adjudicacion}"
        return _Expresion(mayor, adj.params), descendente
    if ficha.orden == "importe":
        return _Expresion(_PRESUPUESTO_SQL), descendente
    if ficha.orden == "baja":
        return "baja_pct", descendente
    return _Expresion(columna_nucleo_sql("fecha_publicacion", "l")), descendente


_COLUMNAS_FILA = "id, posible, baja_pct, baja_base, baja_adjudicado, baja_duda"


class _Fila(NamedTuple):
    """:data:`_COLUMNAS_FILA`."""

    id: str
    posible: bool
    baja_pct: float | None
    baja_base: float | None
    baja_adjudicado: float | None
    baja_duda: Duda | None


def listado(ficha: Ficha, firmes: Firmes, *, hoy: date, limite: int, desde: int) -> Listado:
    expresion, orden = _orden(ficha, hoy)
    base = _base(ficha, firmes, hoy, expresion)
    pagina = (
        f"(SELECT {_COLUMNAS_FILA}, dudoso, "
        f"row_number() OVER (ORDER BY {orden.sql}, id) AS pos "
        "FROM visibles WHERE {cuales} ORDER BY pos LIMIT %s OFFSET %s)"
    )
    with connect_read() as c:
        filas = c.execute(
            f"{base.sql}, "
            "visibles AS (SELECT *, (posible OR baja_duda IS NOT NULL) AS dudoso FROM base "
            "  WHERE clasificado AND con_baja AND NOT pendiente), "
            "cuentas AS (SELECT "
            "  (SELECT count(*) FROM visibles WHERE NOT dudoso) AS total, "
            "  (SELECT count(*) FROM visibles WHERE dudoso) AS dudosos, "
            "  count(*) FILTER (WHERE NOT clasificado AND NOT pendiente) AS sueltos, "
            "  count(*) FILTER (WHERE clasificado AND con_baja AND pendiente) AS repetidos, "
            "  count(*) FILTER (WHERE clasificado AND NOT con_baja AND NOT pendiente) AS sin_baja "
            "  FROM base) "
            "SELECT c.total, c.dudosos, c.sueltos, c.repetidos, c.sin_baja, "
            f"  {', '.join(f'p.{x}' for x in _COLUMNAS_FILA.split(', '))} "
            f"FROM cuentas c LEFT JOIN ({pagina.format(cuales='NOT dudoso')} UNION ALL "
            f"{pagina.format(cuales='dudoso')}) p ON TRUE ORDER BY p.dudoso, p.pos",
            [
                *base.params,
                *orden.params,
                limite,
                desde,
                *orden.params,
                0 if desde else _MAX_DUDOSOS,
                0,
            ],
        ).fetchall()
    total, total_dudosos, sueltos, repetidos, sin_baja = filas[0][:5]
    encontrados = _detalle([_Fila(*fila[5:]) for fila in filas if fila[5] is not None], ficha)
    avisos = [
        AvisoInvestigador(tipo="organismos_sin_clasificar", n=sueltos),
        AvisoInvestigador(tipo="posibles_repetidos", n=repetidos),
        AvisoInvestigador(tipo="baja_no_calculable", n=sin_baja),
    ]
    return Listado(
        [x for x in encontrados if not x.dudas],
        total,
        [x for x in encontrados if x.dudas],
        total_dudosos,
        [a for a in avisos if a.n] + ([_pliegos_leidos()] if _pide_tarifa(ficha) else []),
    )


def cercanos(ficha: Ficha, firmes: Firmes, *, hoy: date) -> list[ContratoEncontrado]:
    """Lo más parecido cuando nada llega al límite: se quita **un** filtro numérico, el primero
    que haya de baja, tarifa, adjudicado y presupuesto, y se ordena por lo que le falta."""
    adj = _de_la_adjudicacion(
        ficha.model_copy(update={"adjudicado_min": None, "adjudicado_max": None})
    )
    sin = ficha
    orden: _Expresion | Literal["distancia"]
    if _acota_baja(ficha):
        orden = "distancia"
    elif ficha.tarifa_min is not None or ficha.tarifa_max is not None:
        sin = ficha.model_copy(update={"tarifa_min": None, "tarifa_max": None})
        perfil, params = _del_perfil(ficha)
        orden = _Expresion(
            f"(SELECT min({_distancia_sql('r.eur_hora')}) FROM ({TARIFAS_SQL}) r "
            f"WHERE r.licitacion_id = l.id_externo AND {perfil})",
            [ficha.tarifa_min, ficha.tarifa_max, *params],
        )
    elif ficha.adjudicado_min is not None or ficha.adjudicado_max is not None:
        sin = ficha.model_copy(update={"adjudicado_min": None, "adjudicado_max": None})
        orden = _Expresion(
            f"(SELECT min({_distancia_sql('NULLIF(a.importe_adjudicado, 0)')}) "
            f"FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo AND {adj.sql})",
            [ficha.adjudicado_min, ficha.adjudicado_max, *adj.params],
        )
    elif ficha.presupuesto_min is not None or ficha.presupuesto_max is not None:
        sin = ficha.model_copy(update={"presupuesto_min": None, "presupuesto_max": None})
        orden = _Expresion(
            _distancia_sql(f"NULLIF({_PRESUPUESTO_SQL}, 0)"),
            [ficha.presupuesto_min, ficha.presupuesto_max],
        )
    else:
        return []
    base = _base(sin, firmes, hoy, orden)
    with connect_read() as c:
        filas = c.execute(
            f"{base.sql} SELECT {_COLUMNAS_FILA} FROM base "
            "WHERE clasificado AND con_baja AND NOT pendiente AND orden > 0 "
            "ORDER BY orden, id LIMIT %s",
            [*base.params, _MAX_CERCANOS],
        ).fetchall()
    return _detalle([_Fila(*fila) for fila in filas], sin, tarifa_de=ficha)


# ── Rankings y cifras ────────────────────────────────────────────────────


def _anio_sql(columna: str) -> str:
    return f"substring({columna}::text from '^((19|20)[0-9][0-9])-')::int"


#: Los contratos que cuentan: comprobados y, si hace falta, con la baja confirmada.
_CUENTA_SQL = (
    "b.clasificado AND NOT b.posible AND b.con_baja AND b.baja_duda IS NULL "
    "AND COALESCE(c.estado, '') <> 'AGR'"
)


def _contables(ficha: Ficha, firmes: Firmes, hoy: date) -> _Expresion:
    """``WITH`` con ``contados`` (un contrato por fila), ``ganadas`` (sus adjudicaciones que
    cumplen la ficha, ``g``) y ``fuera`` (una fila con lo que no se cuenta, en el orden de
    :func:`_avisos_de_cuentas`)."""
    base = _base(ficha.model_copy(update={"orden": "recientes"}), firmes, hoy, _Expresion("NULL"))
    adjudicacion = _de_la_adjudicacion(ficha)
    en_baja = ""
    if _exige_baja(ficha):
        # ``IS TRUE`` impide que el IN pase a join: Postgres cree que aquí hay una o dos
        # filas, elige comparar todas con todas y la baja media del mercado no acaba en 15 s.
        en_baja = (
            "AND ((a.licitacion_id, COALESCE(a.lote_id, 0)) IN (SELECT v.licitacion_id, "
            "COALESCE(v.lote_id, 0) FROM por_lote v WHERE v.duda IS NULL "
            "AND COALESCE(v.distancia, 0) = 0)) IS TRUE"
        )
    return _Expresion(
        f"{base.sql}, "
        "contados AS MATERIALIZED (SELECT c.*, b.pendiente AS repetido FROM candidatos c "
        f"JOIN base b ON b.id = c.id_externo WHERE {_CUENTA_SQL}), "
        "ganadas AS MATERIALIZED (SELECT a.licitacion_id AS id, a.lote_id, "
        "NULLIF(a.importe_adjudicado, 0) AS importe, "
        f"{_anio_sql('a.fecha_adjudicacion')} AS anio, {empresa_key_sql('a')} AS empresa, "
        "COALESCE(e.nombre_canonico, a.nombre) AS nombre "
        "FROM contados l JOIN adjudicaciones a ON a.licitacion_id = l.id_externo "
        "LEFT JOIN empresas e ON e.empresa_id = a.empresa_id "
        f"WHERE {adjudicacion.sql} {en_baja}), "
        "fuera AS (SELECT "
        "count(*) FILTER (WHERE NOT b.clasificado AND NOT agr) AS sueltos, "
        "count(*) FILTER (WHERE b.clasificado AND b.con_baja AND b.posible AND NOT agr) AS posibles, "
        "count(*) FILTER (WHERE b.clasificado AND NOT b.posible AND b.baja_duda IS NOT NULL) "
        "AS dudosas, "
        "count(*) FILTER (WHERE b.clasificado AND NOT b.posible AND NOT b.con_baja) AS sin_baja, "
        "count(*) FILTER (WHERE b.clasificado AND NOT b.posible AND agr) AS agregados, "
        "(SELECT count(*) FROM contados WHERE repetido) AS repetidos "
        "FROM base b JOIN (SELECT id_externo, COALESCE(estado, '') = 'AGR' AS agr "
        "FROM candidatos) c ON c.id_externo = b.id)",
        [*base.params, *adjudicacion.params],
    )


def _avisos_de_cuentas(
    sueltos: int, posibles: int, dudosas: int, sin_baja: int, agregados: int, repetidos: int
) -> list[AvisoInvestigador]:
    avisos = [
        AvisoInvestigador(tipo="organismos_sin_clasificar", n=sueltos),
        AvisoInvestigador(tipo="tecnologia_posible", n=posibles),
        AvisoInvestigador(tipo="baja_dudosa", n=dudosas),
        AvisoInvestigador(tipo="baja_no_calculable", n=sin_baja),
        AvisoInvestigador(tipo="avisos_agregados", n=agregados),
        AvisoInvestigador(tipo="posibles_repetidos", n=repetidos),
    ]
    return [a for a in avisos if a.n]


def ranking(
    ficha: Ficha, firmes: Firmes, *, hoy: date
) -> tuple[list[FilaRanking], list[AvisoInvestigador]]:
    """Los 20 primeros. Cada socio de una UTE suma el importe entero."""
    base = _contables(ficha, firmes, hoy)
    if ficha.salida == "ranking_empresas":
        filas_sql = (
            "SELECT u.empresa AS clave, max(u.nombre) AS nombre, "
            "count(DISTINCT u.id) AS contratos, sum(u.importe) AS importe FROM ("
            "SELECT empresa, id, lote_id, importe, max(nombre) AS nombre FROM ganadas "
            "WHERE empresa IS NOT NULL GROUP BY empresa, id, lote_id, importe) u GROUP BY 1"
        )
    else:
        filas_sql = (
            f"SELECT {clave_organo_sql('l')} AS clave, "
            f"{nombre_organo_agregado_sql('l', 'o')} AS nombre, count(*) AS contratos, "
            "sum(i.importe) AS importe FROM contados l "
            "LEFT JOIN organos o ON o.organo_id = l.organo_id "
            "LEFT JOIN (SELECT id, sum(importe) AS importe FROM "
            "(SELECT DISTINCT id, lote_id, importe FROM ganadas) u GROUP BY id) i "
            "ON i.id = l.id_externo "
            f"WHERE {clave_organo_sql('l')} IS NOT NULL GROUP BY 1"
        )
    orden = "contratos DESC, importe DESC NULLS LAST"
    if ficha.medida == "importe":
        orden = "importe DESC NULLS LAST, contratos DESC"
    with connect_read() as c:
        filas = c.execute(
            f"{base.sql}, primeros AS (SELECT * FROM ({filas_sql}) t "
            f"ORDER BY {orden}, nombre, clave LIMIT {_MAX_RANKING}) "
            "SELECT f.*, p.clave, p.nombre, p.contratos, p.importe "
            f"FROM fuera f LEFT JOIN primeros p ON TRUE ORDER BY {orden}, nombre, clave",
            base.params,
        ).fetchall()
    return [
        FilaRanking(clave=clave, nombre=nombre, contratos=contratos, importe=importe)
        for *_, clave, nombre, contratos, importe in filas
        if clave is not None
    ], _avisos_de_cuentas(*filas[0][:6])


#: El año de un contrato ``l``: el de su primera adjudicación o el de publicación.
_ANIO_DEL_CONTRATO = {
    True: "(SELECT min(g.anio) FROM ganadas g WHERE g.id = l.id_externo)",
    False: _anio_sql(columna_nucleo_sql("fecha_publicacion", "l")),
}


def cifras(
    ficha: Ficha, firmes: Firmes, *, hoy: date
) -> tuple[list[Cifra], list[AvisoInvestigador]]:
    """Una cifra o, con ``por_anio``, una por año. Un contrato con adjudicaciones de varios
    años cuenta en el primero."""
    base = _contables(ficha, firmes, hoy)
    anio = _ANIO_DEL_CONTRATO[bool(ficha.adjudicada_desde or ficha.adjudicada_hasta)]
    valor = "sum(h.valor)"
    if ficha.salida == "suma_adjudicado":
        hechos = (
            "SELECT id, min(anio) AS anio, importe AS valor FROM ganadas "
            "WHERE importe IS NOT NULL GROUP BY id, lote_id, importe"
        )
    elif ficha.salida == "baja_media":
        valor = "avg(h.valor)"
        hechos = (
            f"SELECT v.licitacion_id AS id, {_anio_sql('v.fecha')} AS anio, v.baja_pct AS valor "
            "FROM por_lote v WHERE v.duda IS NULL AND COALESCE(v.distancia, 0) = 0 "
            "AND (v.licitacion_id IN (SELECT id_externo FROM contados)) IS TRUE"
        )
    elif ficha.salida == "suma_presupuesto":
        hechos = (
            f"SELECT l.id_externo AS id, {anio} AS anio, l.importe_base_sin_iva AS valor "
            f"FROM contados l WHERE {_BASE_DECLARADA_SQL}"
        )
    else:
        valor = "count(DISTINCT h.id)::float8"
        hechos = f"SELECT l.id_externo AS id, {anio} AS anio, 1 AS valor FROM contados l"
    grupo = "h.anio" if ficha.por_anio else "NULL::int"
    # Sin ``GROUP BY`` hay una fila aunque no haya contratos: un recuento de 0.
    por_anio = "WHERE h.anio IS NOT NULL GROUP BY h.anio" if ficha.por_anio else ""
    with connect_read() as c:
        filas = c.execute(
            f"{base.sql}, hechos AS MATERIALIZED ({hechos}), "
            f"cifra AS (SELECT {grupo} AS anio, {valor} AS valor, "
            f"count(DISTINCT h.id) AS contratos FROM hechos h {por_anio}) "
            "SELECT f.*, (SELECT count(DISTINCT id) FROM hechos WHERE anio IS NULL), "
            "(SELECT count(*) FROM contados l "
            f"WHERE l.importe > 0 AND ({_BASE_DECLARADA_SQL}) IS NOT TRUE), "
            "p.anio, p.valor, p.contratos FROM fuera f LEFT JOIN cifra p ON TRUE ORDER BY p.anio",
            base.params,
        ).fetchall()
    avisos = _avisos_de_cuentas(*filas[0][:6])
    if ficha.por_anio and (sin_fecha := filas[0][6]):
        avisos.append(AvisoInvestigador(tipo="sin_fecha", n=sin_fecha))
    if ficha.salida == "suma_presupuesto" and (no_declarados := filas[0][7]):
        avisos.append(AvisoInvestigador(tipo="presupuesto_no_declarado", n=no_declarados))
    return [
        Cifra(anio=anio_, valor=valor_, contratos=contratos)
        for *_, anio_, valor_, contratos in filas
        if contratos is not None
    ], avisos


# ── Lo que se enseña de cada contrato ────────────────────────────────────


def _pliegos_leidos() -> AvisoInvestigador:
    """Cuántos pliegos leídos traen algún precio por hora."""
    with connect_read() as c:
        fila = c.execute(
            f"SELECT (SELECT count(DISTINCT r.licitacion_id) FROM ({TARIFAS_SQL}) r), "
            "(SELECT count(*) FROM tender_fact_sheets WHERE data_json IS NOT NULL)"
        ).fetchone()
    con_tarifa, leidos = fila or (0, 0)
    return AvisoInvestigador(tipo="pliegos_leidos", n=con_tarifa, de=leidos)


def _detalle(
    filas: Sequence[_Fila], ficha: Ficha, *, tarifa_de: Ficha | None = None
) -> list[ContratoEncontrado]:
    """Los contratos en el orden de ``filas``. De la adjudicación, solo lo que cumple la ficha.

    La tarifa es la más alta que entra en los límites de ``tarifa_de``, o la más cercana.
    """
    if not filas:
        return []
    ids = [fila.id for fila in filas]
    adj = _de_la_adjudicacion(ficha)
    limites = tarifa_de or ficha
    # Si no se pregunta por la baja, solo se enseña la que no ofrece dudas.
    sin_baja = [] if _acota_baja(ficha) or ficha.orden == "baja" else ids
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
        bajas = c.execute(
            f"SELECT DISTINCT ON (v.licitacion_id) v.licitacion_id, v.baja_pct, v.base, v.adjudicado "
            f"FROM ({bajas_por_lote_sql()}) v WHERE v.licitacion_id = ANY(%s) AND v.duda IS NULL "
            "ORDER BY v.licitacion_id, v.baja_pct DESC",
            (sin_baja,),
        ).fetchall()
        tarifas = []
        if _pide_tarifa(limites):
            perfil, params = _del_perfil(limites)
            tarifas = c.execute(
                "SELECT DISTINCT ON (r.licitacion_id) r.licitacion_id, r.perfil, r.eur_hora, "
                f"r.documento_id, r.pagina FROM ({TARIFAS_SQL}) r "
                f"WHERE r.licitacion_id = ANY(%s) AND {perfil} ORDER BY r.licitacion_id, "
                f"{_distancia_sql('r.eur_hora')}, r.eur_hora DESC",
                [ids, *params, limites.tarifa_min, limites.tarifa_max],
            ).fetchall()

    por_contrato: dict[str, list[tuple[object, ...]]] = {}
    for lote in lotes:
        por_contrato.setdefault(str(lote[0]), []).append(lote)

    def ultima(suyos: list[tuple[object, ...]], columna: int) -> str | None:
        return max((str(x[columna]) for x in suyos if x[columna] is not None), default=None)

    datos = {str(contrato["id_externo"]): contrato for contrato in contratos}
    confirmadas = {str(id_): tuple(resto) for id_, *resto in bajas}
    leidas = {
        str(id_): TarifaLeida(perfil=p, eur_hora=eur, documento_id=documento, pagina=pagina)
        for id_, p, eur, documento, pagina in tarifas
    }
    encontrados = []
    for fila in filas:
        suyos = por_contrato.get(fila.id, [])
        importes = [x[1] for x in suyos if isinstance(x[1], float)]
        nombres = {str(n) for x in suyos if isinstance(x[4], list) for n in x[4] if n}
        baja_pct, base, adjudicado = confirmadas.get(
            fila.id, (fila.baja_pct, fila.baja_base, fila.baja_adjudicado)
        )
        dudas: list[Duda] = ["tecnologia_posible"] if fila.posible else []
        if fila.baja_duda:
            dudas.append(fila.baja_duda)
        encontrados.append(
            ContratoEncontrado(
                **datos[fila.id],
                fecha_adjudicacion=ultima(suyos, 2),
                vence=ultima(suyos, 3),
                adjudicatarias=sorted(nombres),
                adjudicado=sum(importes) if importes else None,
                baja_pct=baja_pct,
                baja_base=base,
                baja_adjudicado=adjudicado,
                tarifa=leidas.get(fila.id),
                dudas=dudas,
            )
        )
    return encontrados
