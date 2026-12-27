"""Etiquetas por consenso de dos lecturas LLM (``etiquetas_consenso``, v211).

La tabla es la cola (sin ``computed_at``, o leída con otro prompt) y el resultado.
Qué se lee, cuándo cuenta y para qué vive en ``services.consenso_llm``; aquí solo
está el SQL. Nada de esto escribe en ``ml_feedback``: ahí solo hay personas.
"""

from __future__ import annotations

from typing import Literal, NamedTuple, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.feedback import FUENTE_LEGADO, FUENTE_REVISION_TI, FUENTES_HUMANAS

Pregunta = Literal["es_ti", "sap"]

#: Prefijo de los ejemplos del golden versionado, que no están en ``licitaciones``.
PREFIJO_GOLDEN = "golden:"

#: Orden de lectura: lo que calibra antes que lo que se quiere completar.
_ORDEN = ["humana", "golden", "sap", "muestra"]


class Lectura(NamedTuple):
    """Lo que contestó una pasada; ``None`` es «no se pronunció»."""

    es_ti: bool | None
    sap: bool | None


class EjemploPendiente(TypedDict):
    """Un ejemplo por leer. Lo de ``licitaciones`` va a ``None`` en los del golden."""

    ejemplo_id: str
    procedencia: str
    titulo: str | None
    descripcion: str | None
    cpv: str | None
    importe: float | None
    organo_contratacion: str | None
    estado: str | None
    fecha_publicacion: str | None


class ParCalibracion(TypedDict):
    """Etiqueta humana y consenso (``None`` si las dos lecturas discrepan)."""

    pregunta: Pregunta
    humana: bool
    consenso: bool | None


class EjemploConsenso(TypedDict):
    """Un ejemplo de la muestra en el que las dos lecturas coinciden."""

    id_externo: str
    fuente: str
    fecha_publicacion: str | None
    titulo: str | None
    descripcion: str | None
    cpv: str | None
    importe: float | None
    etiqueta: bool
    computed_at: str


def encolar_humanas() -> int:
    """Encola las licitaciones que ya etiquetó una persona. Idempotente.

    Una que estaba en la muestra pasa a ``humana``: con etiqueta de una persona
    calibra, y deja de completar nada.
    """
    with connect() as c:
        cur = c.execute(
            "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia) "
            "SELECT DISTINCT f.expediente, 'humana' FROM ml_feedback f "
            "JOIN licitaciones l ON l.id_externo = f.expediente "
            "WHERE f.source = ANY(%s) "
            "ON CONFLICT (ejemplo_id) DO UPDATE SET procedencia = 'humana' "
            "WHERE etiquetas_consenso.procedencia <> 'humana'",
            (list(FUENTES_HUMANAS),),
        )
        return int(getattr(cur, "rowcount", 0) or 0)


def encolar_golden(etiquetas: dict[str, bool]) -> None:
    """Encola los ejemplos del golden SAP versionado con su etiqueta humana."""
    if not etiquetas:
        return
    with connect() as c:
        c.execute(
            "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia, sap_humana) "
            "SELECT u.id, 'golden', u.etiqueta "
            "FROM unnest(%s::text[], %s::boolean[]) AS u(id, etiqueta) "
            "ON CONFLICT (ejemplo_id) DO UPDATE SET sap_humana = excluded.sap_humana "
            "WHERE excluded.sap_humana IS DISTINCT FROM etiquetas_consenso.sap_humana",
            ([PREFIJO_GOLDEN + i for i in etiquetas], list(etiquetas.values())),
        )


def hay_muestra() -> bool:
    """¿Se eligió ya la muestra? Se elige una vez: si cambiara, dos modelos se
    medirían sobre conjuntos distintos."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT EXISTS (SELECT 1 FROM etiquetas_consenso WHERE procedencia = 'muestra')"
        ).fetchone()
    return bool(fila and fila[0])


def encolar_muestra(ids: list[str]) -> int:
    """Encola la muestra estratificada; lo ya encolado se queda como está."""
    with connect() as c:
        cur = c.execute(
            "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia) "
            "SELECT u.id, 'muestra' FROM unnest(%s::text[]) AS u(id) "
            "ON CONFLICT (ejemplo_id) DO NOTHING",
            (ids,),
        )
        return int(getattr(cur, "rowcount", 0) or 0)


def encolar_refuerzo_sap(*, limite: int, semilla: str) -> int:
    """Encola hasta ``limite`` licitaciones que el etiquetado diario leyó como SAP.

    SAP es ~1 % del corpus: una muestra de 400 trae cuatro o cinco, y con eso el
    recall no se mide. Se eligen por la lectura del LLM y no por la keyword ni por
    el modelo, que son lo que se va a evaluar.
    """
    from config import settings

    with connect() as c:
        cur = c.execute(
            "INSERT INTO etiquetas_consenso (ejemplo_id, procedencia) "
            "SELECT p.licitacion_id, 'sap' FROM licitacion_tecnologia_pliego p "
            "WHERE p.method = 'llm_metadata' AND p.tecnologia = 'SAP' AND p.score >= %s "
            "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
            "  WHERE d.licitacion_id = p.licitacion_id AND d.status = 'confirmed') "
            "GROUP BY p.licitacion_id ORDER BY md5(p.licitacion_id || %s) LIMIT %s "
            "ON CONFLICT (ejemplo_id) DO NOTHING",
            (settings.PLIEGO_TECH_MIN_SCORE, semilla, limite),
        )
        return int(getattr(cur, "rowcount", 0) or 0)


def pendientes(*, version: str, limite: int, max_intentos: int) -> list[EjemploPendiente]:
    """Lo que falta por leer con ``version``, primero lo que sirve para calibrar.

    ``intentos`` cuenta los fallos con la ``version`` de la fila (lo pone
    :func:`anotar_fallo`): con otra pregunta, la fila vuelve a tener todos.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT e.ejemplo_id, e.procedencia, l.titulo, l.descripcion, l.cpv, l.importe, "
            "l.organo_contratacion, l.estado, l.fecha_publicacion "
            "FROM etiquetas_consenso e LEFT JOIN licitaciones l ON l.id_externo = e.ejemplo_id "
            "WHERE (e.version IS DISTINCT FROM %s OR (e.intentos > 0 AND e.intentos < %s)) "
            "AND (l.id_externo IS NOT NULL OR e.procedencia = 'golden') "
            "ORDER BY e.intentos, array_position(%s::text[], e.procedencia), md5(e.ejemplo_id) "
            "LIMIT %s",
            (version, max_intentos, _ORDEN, limite),
        )
        return typed_rows(EjemploPendiente, rows_to_dicts(cur))


def guardar(
    ejemplo_id: str, a: Lectura, b: Lectura, *, modelo_a: str, modelo_b: str, version: str
) -> None:
    """Guarda las dos lecturas; el consenso lo calcula la base de datos."""
    with connect() as c:
        c.execute(
            "UPDATE etiquetas_consenso SET es_ti_a = %s, sap_a = %s, es_ti_b = %s, sap_b = %s, "
            "modelo_a = %s, modelo_b = %s, version = %s, intentos = 0, computed_at = %s "
            "WHERE ejemplo_id = %s",
            (
                *(a.es_ti, a.sap, b.es_ti, b.sap),
                *(modelo_a, modelo_b, version, now_utc_iso(), ejemplo_id),
            ),
        )


def anotar_fallo(ejemplo_id: str, *, version: str) -> None:
    """Cuenta un intento fallido con ``version``: un anuncio ilegible no bloquea la cola.

    El primero con una versión nueva empieza la cuenta en 1.
    """
    with connect() as c:
        c.execute(
            "UPDATE etiquetas_consenso SET version = %s, intentos = CASE "
            "WHEN version IS DISTINCT FROM %s THEN 1 ELSE intentos + 1 END "
            "WHERE ejemplo_id = %s",
            (version, version, ejemplo_id),
        )


def pares_calibracion() -> list[ParCalibracion]:
    """Humano contra consenso, por pregunta, en todo lo que ya se leyó.

    Cada pregunta solo con las etiquetas humanas que la contestan: ``revision_ti``
    para «es TI»; el feedback ``human`` anterior al plan y el golden del repo para
    «es SAP» (``db.repositories.feedback.FUENTE_LEGADO``).
    """
    with connect_read() as c:
        cur = c.execute(
            "WITH humana AS ("
            "  SELECT DISTINCT ON (expediente, source) expediente, source, relevante "
            "  FROM ml_feedback WHERE source = ANY(%(humanas)s) "
            "  ORDER BY expediente, source, created_at DESC, id DESC"
            ") "
            "SELECT CASE WHEN h.source = %(ti)s THEN 'es_ti' ELSE 'sap' END AS pregunta, "
            "       h.relevante = 1 AS humana, "
            "       CASE WHEN h.source = %(ti)s THEN e.es_ti ELSE e.sap END AS consenso "
            "FROM etiquetas_consenso e JOIN humana h ON h.expediente = e.ejemplo_id "
            "WHERE e.computed_at IS NOT NULL "
            "UNION ALL "
            "SELECT 'sap', e.sap_humana, e.sap FROM etiquetas_consenso e "
            "WHERE e.computed_at IS NOT NULL AND e.sap_humana IS NOT NULL",
            {"humanas": [FUENTE_LEGADO, FUENTE_REVISION_TI], "ti": FUENTE_REVISION_TI},
        )
        return typed_rows(ParCalibracion, rows_to_dicts(cur))


_COLUMNA: dict[Pregunta, str] = {"es_ti": "e.es_ti", "sap": "e.sap"}
#: El refuerzo se eligió por SAP: contar esas filas en «es TI» sesgaría la muestra.
_PROCEDENCIAS: dict[Pregunta, list[str]] = {"es_ti": ["muestra"], "sap": ["muestra", "sap"]}


def ejemplos(pregunta: Pregunta) -> list[EjemploConsenso]:
    """La muestra con consenso en ``pregunta`` y sin ninguna etiqueta humana."""
    columna = _COLUMNA[pregunta]
    with connect_read() as c:
        cur = c.execute(
            "SELECT l.id_externo, l.fuente, l.fecha_publicacion, l.titulo, l.descripcion, l.cpv, "
            f"l.importe, {columna} AS etiqueta, e.computed_at "  # columna de una tabla fija
            "FROM etiquetas_consenso e JOIN licitaciones l ON l.id_externo = e.ejemplo_id "
            f"WHERE e.procedencia = ANY(%s) AND {columna} IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM ml_feedback f "
            "  WHERE f.expediente = e.ejemplo_id AND f.source = ANY(%s)) "
            "ORDER BY l.id_externo",
            (_PROCEDENCIAS[pregunta], list(FUENTES_HUMANAS)),
        )
        return typed_rows(EjemploConsenso, rows_to_dicts(cur))
