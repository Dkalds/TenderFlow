"""Reglas de watchlist por criterio (keyword/CPV/importe/CCAA) — persistencia
server-side.

A diferencia de la watchlist de empresas (v36, ``services/watchlist.py``, cuyo eje
es la empresa), estas reglas vigilan **criterios de búsqueda**. Sustituyen el
``localStorage`` del frontend de mi-watchlist (RFC ux-mi-watchlist; ADR-014 §2: el
estado de usuario es server-side, ``localStorage`` solo caché/migración one-shot).

Este módulo cubre el **CRUD** y el *matching* sobre el dataset completo. El
*job de alertas por frecuencia* vive en ``scheduler/watchlist_rules_alerts.py``.

Desde S4.4 del plan 2026-09 v2 una regla no se agota en keyword + CPV +
importe + CCAA: también sabe de tecnología, órgano, procedimiento, tipo de
contrato, banda del Radar y plazo mínimo. Los seis criterios se aplican en el
MISMO ``_rule_clauses``, que es lo que hace que la vista previa y el detalle no
puedan divergir: los dos cuentan con ``count_matches``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ColumnElement, and_, bindparam, func, literal_column, or_, text

from db.audit import log_event
from db.models import licitaciones
from db.repositories.investigador import Ambito
from db.repositories.licitaciones.filtros import Clausula, tecnologia_en_csv
from db.repositories.watchlist_rules import (
    FilaRegla,
    FilaReglaRecibida,
    ValoresRegla,
    actualizar_regla,
    borrar_regla,
    borrar_reglas_de_usuario,
    bounded_match_counts,
    contar_matches,
    crear_reglas_por_defecto,
    daily_match_counts,
    evaluar_criterios,
    filas_de_reglas,
    filas_de_reglas_activas,
    ids_que_casan,
    insertar_regla,
    listar_matches,
    margen_al_publicarse,
    matches_pendientes,
    ofertas_esperadas_hasta,
    pausar_reglas_de_usuario,
    plazo_vigente,
    reglas_que_recibe,
)
from db.sql_fragments import (
    ES_RELANZADA_SQL,
    FOLD_TABLE,
    dia_plazo_sql,
    escape_like,
    exclude_duplicados_presentacion_sql,
    fold_expr,
    iso_guard,
    normaliza_codigo,
    palabras_de_organo,
)
from db.terminos_busqueda import a_core, casa_con_todos_sql, es_literal, plegar, terminos_de
from observability.logging import get_logger
from services.dedupe import normalize_organo
from shared.audit_events import WATCHLIST_RULE_CREATED
from shared.dates import fecha_de_plazo, hoy_peninsular, instante_de_plazo, instante_utc
from shared.dto import OrganizationSettings, RadarBanda
from shared.estados import abierta_core
from shared.geo import PROVINCIAS
from shared.procedimientos import (
    NEGOCIADO_SIN_PUBLICIDAD,
    codigo_tipo_contrato,
    textos_de_tipo_contrato,
)
from shared.types import JsonDict

log = get_logger(__name__)

Frequency = Literal["immediate", "daily", "weekly"]

#: Las bandas son ``RadarBanda`` de ``shared/dto/``, la declaración canónica.
#: Aquí vivía una copia (``Banda``) alineada a mano; como ``typing.Literal``
#: compara por conjunto, dos copias en distinto orden hacían que el enumerado
#: del contrato saliera en el orden de quien se importase antes, y el «Codegen
#: Drift Check» fallaba al azar. Una sola declaración lo cierra.
#:
#: La escala ordinal, de menor a mayor, que es lo que ``banda_min`` necesita
#: para comparar. Vive aquí y no en el orden del ``Literal`` precisamente
#: porque aquel no puede llevar significado: es un conjunto.
ORDEN_BANDAS: tuple[RadarBanda, ...] = ("Descarte", "Tibia", "Atractiva", "Caliente")

#: Tamaño de lote del scorer. No se recortan candidatas antes de puntuar.
MAX_CANDIDATAS_BANDA = 1000

#: Días que una licitación abierta **sin** fecha límite sigue contando. Con un
#: año entran los anuncios previos, que tardan meses en licitarse, y salen los
#: expedientes que nadie cerró en origen: el 2026-12-26 eran dos de cada tres
#: de los abiertos sin plazo con tecnología, alguno publicado en 2018.
DIAS_VIGENCIA_SIN_PLAZO = 365

#: Días hacia atrás que mira la primera evaluación de una regla recién creada.
DIAS_PRIMERA_EVALUACION = 30

#: Días que la ventana de búsqueda retrocede sobre la última notificación.
#:
#: La ventana va por cuándo entró el expediente en la base, así que lo publicado
#: hace semanas que llega hoy entra sin necesidad de gracia. Los dos días cubren
#: lo que cambia **después** de entrar: el alta que se confirma mientras el job
#: ya corre, y la que se clasifica o se corrige en una pasada posterior y hasta
#: entonces no casaba con la regla. Volver a mirarlos es gratis: el anti-join
#: contra ``user_notifications`` descarta lo ya avisado.
#:
#: shortcut: con ``solo_relanzadas``, si la anterior consta como desierta más de dos días
#: después de entrar la nueva, la regla la cuenta y no avisa (a quien la seguía sí le
#: llega el suyo). Guardar en ``relanzamientos`` cuándo se hizo el par y mirarlo también,
#: si al medir el emparejado (backlog) son más que unas pocas.
_VENTANA_GRACIA_DIAS = 2


def buscar_desde(ultima: object, ahora: datetime) -> str:
    """Fecha desde la que la vigilancia busca: la última notificación menos la gracia.

    Restar :data:`_VENTANA_GRACIA_DIAS` hace que la ventana **se solape a
    propósito**: el anti-join de :func:`matches_since` descarta lo ya notificado
    antes de gastar el ``LIMIT``.
    """
    evaluada = instante_utc(ultima)
    if evaluada is None:
        # Sin marca, o ilegible: se cae al lookback largo en vez de inventar un corte.
        # Con el anti-join, mirar de más es barato; mirar de menos pierde avisos.
        return (ahora - timedelta(days=DIAS_PRIMERA_EVALUACION)).date().isoformat()
    return (evaluada - timedelta(days=_VENTANA_GRACIA_DIAS)).date().isoformat()


class WatchlistRule(BaseModel):
    """Regla de seguimiento por criterio. ``id`` es ``None`` hasta persistir."""

    id: int | None = None
    nombre: str | None = None
    keyword: str | None = None
    cpv: str | None = None
    min_importe: float | None = None
    ccaa: str | None = None
    frequency: Frequency = "daily"
    active: bool = True
    organization_id: int | None = None
    user_id: int | None = Field(default=None, exclude=True, repr=False)
    visibility: Literal["private", "organization"] = "private"
    # ── Criterios de S4.4. Todos ``None`` por defecto, que significa «este
    # criterio no filtra»: por eso las reglas que ya existían no cambian de
    # resultado al desplegar esta revisión.
    tecnologia: str | None = None
    organo: str | None = None
    procedimiento: str | None = None
    tipo_contrato: str | None = None
    banda_min: RadarBanda | None = None
    plazo_min_dias: int | None = None
    # ── Criterios de v204: lo que el Investigador entiende y una regla perdía.
    max_importe: float | None = None
    #: Clave de ``shared.geo.PROVINCIAS``; la valida :func:`comprobar_criterios`.
    provincia: str | None = None
    #: Días entre los que acaba el plazo de presentación, los dos incluidos.
    cierre_desde: date | None = None
    cierre_hasta: date | None = None
    # ── Criterios de v230: multi-valor, exclusiones y enrutado a webhook propio.
    ccaas: list[str] = Field(default_factory=list)
    provincias: list[str] = Field(default_factory=list)
    cpvs: list[str] = Field(default_factory=list)
    tecnologias: list[str] = Field(default_factory=list)
    excluir_organos: list[str] = Field(default_factory=list)
    excluir_cpvs: list[str] = Field(default_factory=list)
    webhook_id: int | None = None
    #: «Poca competencia»: cuántas ofertas se esperan como mucho, según la ficha (v245).
    max_ofertas_esperadas: int | None = None
    #: Solo lo que parece volver a sacar un concurso que quedó desierto o se anuló.
    solo_relanzadas: bool = False

    @field_validator(
        "ccaas",
        "provincias",
        "cpvs",
        "tecnologias",
        "excluir_organos",
        "excluir_cpvs",
        mode="before",
    )
    @classmethod
    def _none_como_lista_vacia(cls, value: object) -> object:
        # Postgres devuelve NULL en columnas TEXT[] sin informar; al validar
        # filas crudas (ej. avisos_renovacion_segmento) se normaliza a [].
        return [] if value is None else value

    @property
    def ccaas_efectivas(self) -> tuple[str, ...]:
        valores = [*([] if not self.ccaa else [self.ccaa]), *self.ccaas]
        return tuple(dict.fromkeys(v.strip() for v in valores if v and v.strip()))

    @property
    def provincias_efectivas(self) -> tuple[str, ...]:
        valores = [*([] if not self.provincia else [self.provincia]), *self.provincias]
        return tuple(dict.fromkeys(v.strip() for v in valores if v and v.strip()))

    @property
    def cpvs_efectivos(self) -> tuple[str, ...]:
        valores = [*([] if not self.cpv else [self.cpv]), *self.cpvs]
        return tuple(dict.fromkeys(v.strip() for v in valores if v and v.strip()))

    @property
    def tecnologias_efectivas(self) -> tuple[str, ...]:
        valores = [*([] if not self.tecnologia else [self.tecnologia]), *self.tecnologias]
        # Conserva la capitalización original (ej. «Oracle», «Salesforce»):
        # `tecnologia_en_csv` compara sin plegar caja.
        vistos: dict[str, str] = {}
        for v in valores:
            limpio = v.strip()
            if limpio and limpio.lower() not in vistos:
                vistos[limpio.lower()] = limpio
        return tuple(vistos.values())

    @property
    def usuario_radar(self) -> int | None:
        """Toda la organización comparte la misma banda, sin perfil del autor ni del lector."""
        return self.user_id if self.visibility == "private" else None

    @property
    def organo_norm(self) -> str | None:
        """El órgano plegado con ``services/dedupe.normalize_organo``.

        Se calcula aquí y se **persiste** en ``watchlist_rules.organo_norm``:
        normalizar en cada consulta obligaría a aplicar la función sobre la
        columna de la tabla grande, y una expresión sobre la columna no puede
        usar índice.
        """
        return normalize_organo(self.organo)


def comprobar_criterios(rule: WatchlistRule) -> None:
    """``ValueError`` si algún criterio no puede casar con nada.

    Sería una alerta muda para siempre, y una provincia fuera del catálogo hace
    fallar cada lectura de la regla. Lo llama quien recibe una regla de fuera
    (el alta y la edición); no es un validador del modelo porque el modelo
    también lee lo ya guardado.
    """
    ccaas_plegadas = {plegar(c) for c in rule.ccaas_efectivas}
    for nombre_prov in rule.provincias_efectivas:
        provincia = PROVINCIAS.get(nombre_prov)
        if provincia is None:
            raise ValueError("Provincia desconocida.")
        if ccaas_plegadas and plegar(provincia.ccaa) not in ccaas_plegadas:
            raise ValueError(f"{nombre_prov} no es de la comunidad elegida.")
    if rule.webhook_id is not None and rule.visibility != "organization":
        raise ValueError("Solo las reglas compartidas con el equipo pueden enviarse a un webhook.")
    if (
        rule.min_importe is not None
        and rule.max_importe is not None
        and rule.min_importe > rule.max_importe
    ):
        raise ValueError("El importe máximo no puede ser menor que el mínimo.")
    if rule.cierre_desde and rule.cierre_hasta and rule.cierre_desde > rule.cierre_hasta:
        raise ValueError("El cierre no puede acabar antes de empezar.")
    if (
        rule.max_ofertas_esperadas is not None
        and normaliza_codigo(rule.procedimiento or "") == NEGOCIADO_SIN_PUBLICIDAD
    ):
        raise ValueError("De un negociado sin publicidad no se sabe cuántas ofertas esperar.")


def _valores(rule: WatchlistRule) -> ValoresRegla:
    """Las columnas editables de ``rule`` tal y como las guarda la tabla."""
    return ValoresRegla(
        nombre=rule.nombre,
        keyword=rule.keyword,
        cpv=rule.cpv,
        min_importe=rule.min_importe,
        ccaa=rule.ccaa,
        frequency=rule.frequency,
        active=1 if rule.active else 0,
        tecnologia=rule.tecnologia,
        organo=rule.organo,
        organo_norm=rule.organo_norm,
        procedimiento=rule.procedimiento,
        tipo_contrato=rule.tipo_contrato,
        banda_min=rule.banda_min,
        plazo_min_dias=rule.plazo_min_dias,
        max_importe=rule.max_importe,
        provincia=rule.provincia,
        cierre_desde=rule.cierre_desde,
        cierre_hasta=rule.cierre_hasta,
        ccaas=list(rule.ccaas) or None,
        provincias=list(rule.provincias) or None,
        cpvs=list(rule.cpvs) or None,
        tecnologias=list(rule.tecnologias) or None,
        excluir_organos=list(rule.excluir_organos) or None,
        excluir_cpvs=list(rule.excluir_cpvs) or None,
        webhook_id=rule.webhook_id,
        max_ofertas_esperadas=rule.max_ofertas_esperadas,
        solo_relanzadas=rule.solo_relanzadas,
    )


def create_rule(
    user_id: int,
    rule: WatchlistRule,
    *,
    organization_id: int | None = None,
    visibility: str = "private",
) -> int:
    """Persiste una regla nueva y devuelve su id."""
    return insertar_regla(
        user_id,
        _valores(rule),
        organization_id=organization_id,
        visibility=visibility,
    )


# ── Alerta por defecto (D53, B1 del plan 2026-10) ─────────────────────────────
#
# En producción había cero reglas el 2026-10-26, y el resumen diario sale de
# ellas: nadie recibía nada. Quien configura las tecnologías de su organización
# ya ha dicho qué mercado le interesa; con eso basta para una primera alerta,
# que después se edita, se pausa o se borra en /mi-watchlist como cualquier otra.

#: Techo de reglas que crea la alerta por defecto. Una por tecnología, y la
#: organización puede declarar hasta treinta: treinta bloques diarios no son
#: una alerta, son un boletín que nadie lee. Las primeras cinco, en el orden en
#: que se guardaron, que es el que el administrador eligió.
MAX_REGLAS_POR_DEFECTO = 5


def reglas_por_defecto(ajustes: OrganizationSettings) -> list[WatchlistRule]:
    """Las reglas que le tocan a una organización por su configuración. Pura.

    **Una regla por tecnología** (hasta :data:`MAX_REGLAS_POR_DEFECTO`): la
    regla guarda una sola (``watchlist_rules.tecnologia``) y su formulario en
    /mi-watchlist también, así que juntar varias en una no se podría editar.
    Sin tecnologías pero con CPVs, una por prefijo CPV. Sin ninguno de los dos,
    ninguna: una regla sin criterio casaría con el corpus entero.

    El resto del ámbito se copia **solo si cabe en la regla sin ensancharla ni
    estrecharla**: la CCAA y el CPV cuando la organización declaró exactamente
    uno (con varios, la regla —que admite uno— dejaría fuera los demás, así que
    no filtra por ese campo), y el importe mínimo tal cual. Es la misma
    conjunción que aplica el Radar (``services.analytics.scoring``): tecnología
    *y* CPV *y* CCAA *y* importe.

    Frecuencia diaria: es la mitigación del riesgo «correos que nadie pidió»
    del plan (§6) —un resumen por la mañana, nunca un aviso por expediente—.
    """
    ccaa = ajustes.ccaas[0] if len(ajustes.ccaas) == 1 else None
    ccaas = list(ajustes.ccaas) if len(ajustes.ccaas) > 1 else []
    cpv_unico = ajustes.cpvs[0] if len(ajustes.cpvs) == 1 else None
    cpvs = list(ajustes.cpvs) if len(ajustes.cpvs) > 1 else []
    importe = ajustes.importe_min if ajustes.importe_min else None
    if ajustes.tecnologias:
        return [
            WatchlistRule(
                nombre=f"Alerta por defecto · {tecnologia}",
                tecnologia=tecnologia,
                cpv=cpv_unico,
                cpvs=cpvs,
                ccaa=ccaa,
                ccaas=ccaas,
                min_importe=importe,
                frequency="daily",
            )
            for tecnologia in ajustes.tecnologias[:MAX_REGLAS_POR_DEFECTO]
        ]
    return [
        WatchlistRule(
            nombre=f"Alerta por defecto · CPV {cpv}",
            cpv=cpv,
            ccaa=ccaa,
            ccaas=ccaas,
            min_importe=importe,
            frequency="daily",
        )
        for cpv in ajustes.cpvs[:MAX_REGLAS_POR_DEFECTO]
    ]


def areas_sin_vigilar(
    ajustes: OrganizationSettings, reglas: Sequence[WatchlistRule]
) -> list[WatchlistRule]:
    """Lo que el ámbito de la organización dice que interesa y ninguna regla mira. Pura.

    Una regla en pausa cuenta como que se mira: quien la apagó ya ha decidido. Sin
    nombre, que «Alerta por defecto» solo lo es la que se crea sola.
    """
    # Antes de ``reglas_por_defecto``, que se queda con las primeras.
    if ajustes.tecnologias:
        campo = "tecnologias"
        tecnologias = {t for r in reglas for t in r.tecnologias_efectivas}
        pendientes = [t for t in ajustes.tecnologias if t not in tecnologias]
    else:
        campo = "cpvs"
        # Un CPV casa por prefijo: la regla del 72 ya mira el 72260000.
        prefijos = tuple({c for r in reglas for c in r.cpvs_efectivos})
        pendientes = [c for c in ajustes.cpvs if not c.startswith(prefijos)]
    if not pendientes:
        return []
    return [
        r.model_copy(update={"nombre": None})
        for r in reglas_por_defecto(ajustes.model_copy(update={campo: pendientes}))
    ]


def asegurar_alerta_por_defecto(
    organization_id: int, user_id: int, ajustes: OrganizationSettings
) -> list[int]:
    """Crea la alerta por defecto de la organización si no tiene ninguna regla.

    Devuelve los ids creados; ``[]`` si no tocaba. Idempotente: con alguna
    regla en la organización —de quien sea— o con la alerta por defecto ya
    creada alguna vez, no hace nada (``db.repositories.watchlist_rules.
    crear_reglas_por_defecto``, que decide bajo el cerrojo de la fila de la
    organización). Por eso volver a guardar los ajustes no duplica, y borrar la
    regla es una baja definitiva.

    **A nombre de quién queda.** De ``user_id``: quien guarda los ajustes
    (owner o admin, los únicos que pueden) o, desde
    ``scripts/crear_alertas_por_defecto.py``, el owner de la organización. Una
    regla es de una persona *dentro* de una organización (``user_id`` +
    ``organization_id``), y el correo sale a la dirección guardada en la regla:
    no existe una regla «de la organización» que mande correo a nadie. Se
    escribe con la identidad dual de ADR-030 —``user_id`` y la clave heredada
    derivada del correo, igual que en el login—, así que aparece en su
    /mi-watchlist, la edita y la da de baja como cualquier otra. Visibilidad
    ``private``: con ``organization`` la verían los demás miembros sin poder
    editarla ni recibirla.

    Sin correo en la cuenta no se crea: una alerta sin destinatario no avisaría
    a nadie y además bloquearía, por existir, la de quien sí lo tiene.
    """
    reglas = reglas_por_defecto(ajustes)
    if not reglas:
        return []
    from db.users import get_user_by_id

    usuario = get_user_by_id(user_id)
    email = str((usuario["email"] if usuario else None) or "").strip()
    if not email:
        log.info("alerta_por_defecto_sin_email", organization_id=organization_id)
        return []
    ids = crear_reglas_por_defecto(
        organization_id,
        user_id,
        [_valores(regla) for regla in reglas],
        email=email,
        creada_en=datetime.now(UTC).isoformat(),
    )
    if ids:
        log.info("alerta_por_defecto_creada", organization_id=organization_id, reglas=len(ids))
        for rule_id in ids:
            log_event(
                event_type=WATCHLIST_RULE_CREATED,
                user_id=user_id,
                resource=f"org:{organization_id}",
                detail={"rule_id": rule_id, "frequency": "daily", "origen": "alerta_por_defecto"},
            )
    return ids


def _fila_a_regla(row: FilaRegla, user_id: int | None = None) -> WatchlistRule:
    # `model_validate` y no el constructor: `frequency`, `visibility` y
    # `banda_min` llegan como texto y el vocabulario cerrado lo valida el modelo.
    return WatchlistRule.model_validate(
        {
            **row,
            "ccaas": list(row.get("ccaas") or ()),
            "provincias": list(row.get("provincias") or ()),
            "cpvs": list(row.get("cpvs") or ()),
            "tecnologias": list(row.get("tecnologias") or ()),
            "excluir_organos": list(row.get("excluir_organos") or ()),
            "excluir_cpvs": list(row.get("excluir_cpvs") or ()),
            "user_id": user_id or row.get("user_id"),
        }
    )


def list_rules(user_id: int, organization_id: int | None = None) -> list[WatchlistRule]:
    """Reglas de un usuario, más recientes primero."""
    filas = filas_de_reglas(user_id, organization_id)
    return [_fila_a_regla(fila, user_id) for fila in filas]


def reglas_recibidas(user_id: int) -> list[tuple[WatchlistRule, FilaReglaRecibida]]:
    """Las reglas que avisan a esa persona, con la fila que dice desde cuándo.

    En una regla del equipo la banda se mide con el perfil de su dueño, que es con
    el que la evalúa el job.
    """
    return [
        (_fila_a_regla(fila, user_id if fila["propia"] else None), fila)
        for fila in reglas_que_recibe(user_id)
    ]


def update_rule(
    user_id: int,
    rule_id: int,
    rule: WatchlistRule,
    organization_id: int | None = None,
    *,
    visibility: str | None = None,
) -> bool:
    """Actualiza una regla propia. ``False`` si no existe o no es del usuario.

    ``visibility=None`` conserva la que tenga la regla.
    """
    return actualizar_regla(user_id, rule_id, _valores(rule), organization_id, visibility)


delete_rule = borrar_regla
delete_all_for_user = borrar_reglas_de_usuario
#: La «baja» del enlace del pie de cada digest: no borra nada, las reglas siguen
#: en Mi Watchlist y se reactivan desde allí. Va por clave porque los correos ya
#: enviados llevan la clave firmada y no un ``user_id``.
deactivate_all_for_user = pausar_reglas_de_usuario


# ---------------------------------------------------------------------------
# Matching sobre el dataset completo
#
# RFC ux-mi-watchlist: el matching aplica keyword + CPV + min_importe + ccaa
# (no solo keyword/ccaa como el frontend), y el conteo se calcula en backend
# sobre TODO el dataset (no un ``limit=20`` cliente). SQLAlchemy Core →
# parametrizado (sin SQL string-built, sin S608). Aquí se construyen las
# cláusulas; las sentencias se ejecutan en ``db/repositories/watchlist_rules.py``
# (ADR-022).
# ---------------------------------------------------------------------------

_MATCH_COLS = (
    licitaciones.c.id_externo,
    licitaciones.c.titulo,
    licitaciones.c.organo_contratacion,
    licitaciones.c.importe,
    licitaciones.c.cpv,
    licitaciones.c.ccaa,
    licitaciones.c.estado,
    licitaciones.c.fecha_publicacion,
    licitaciones.c.primera_extraccion,
    licitaciones.c.fecha_limite,
    licitaciones.c.url,
)


def _hoy(hoy_iso: str | None) -> date:
    """Fecha de corte del predicado temporal.

    Se inyecta y no se lee del reloj dentro del predicado —mismo criterio que
    ``scoring_candidates``— para que la vista previa y el detalle de una regla
    usen EXACTAMENTE el mismo día aunque la pasada cruce la medianoche.
    """
    if hoy_iso:
        return datetime.fromisoformat(hoy_iso).date()
    return hoy_peninsular()


def _clausula_organo(organo_norm: str) -> Clausula:
    """Órgano por las palabras de su nombre, plegadas en los dos lados.

    Casa si el órgano contiene **cada** palabra que distingue al de la regla
    (:func:`db.sql_fragments.palabras_de_organo`): «Diputación de Granada»
    avisa de lo de la «Diputación Provincial de Granada», y «Ayuntamiento de
    Barcelona» de lo del «Ajuntament de Barcelona». Es el mismo criterio que el
    órgano de la frase del Investigador, desde donde se crean reglas con un
    clic: la regla avisa de lo que la búsqueda enseñaba.

    El needle ya viene normalizado con ``services/dedupe.normalize_organo``
    (sin acentos, sin formas societarias, en minúsculas) y la columna se pliega
    con ``db.sql_fragments.fold_expr``, que es la misma aproximación que usan
    el ranking de órganos y el constructor de filtros de Equipo. Sin plegar
    los dos lados, «Ayuntamiento de Alcañiz» y «ayuntamiento de alcaniz» eran
    dos órganos distintos y la regla no disparaba nunca.

    El plegado entra como ``literal_column`` y la comparación es el ``.like()``
    de SA Core, no un ``text()`` montado con f-string: el fragmento es una
    constante de ``db/sql_fragments`` y el needle ya viajaba como bind param,
    pero Semgrep (``avoid-sqlalchemy-text``) no distingue una cosa de la otra y
    su hallazgo dejaba en rojo el barrido semanal de ``security.yml``.

    El ``bindparam`` lleva nombre propio a propósito: sin él, SA deriva el del
    parámetro anónimo del texto de la columna —tildes y comillas incluidas— y
    ``compile_query`` no lo encuentra al ordenar los posicionales.
    """
    plegado: ColumnElement[str] = literal_column(fold_expr("licitaciones.organo_contratacion"))
    palabras = palabras_de_organo(organo_norm) or [(organo_norm.translate(FOLD_TABLE),)]
    return and_(
        *(
            or_(
                *(
                    plegado.like(bindparam("wr_organo", f"%{escape_like(v)}%", unique=True))
                    for v in variantes
                )
            )
            for variantes in palabras
        )
    )


def _clausula_procedimiento(procedimiento: str) -> Clausula:
    """El código CODICE de la regla contra la columna, sin ceros a la izquierda.

    La fuente publica ``01`` y ``1`` para el mismo procedimiento; el filtro del
    listado y el del Investigador ya comparan así
    (``db.repositories.base.ambito_busqueda_sql``), y una regla creada desde
    una búsqueda tiene que casar con las mismas filas.
    """
    limpio = procedimiento.strip()
    codigo = str(int(limpio)) if limpio.isdigit() else limpio
    return _sin_ceros(licitaciones.c.procedimiento) == bindparam(
        "wr_procedimiento", codigo, unique=True
    )


def _sin_ceros(columna: ColumnElement[str]) -> ColumnElement[str]:
    """``columna`` sin ceros a la izquierda (``01`` → ``1``), como la normaliza
    ``shared.procedimientos``; ``ltrim`` deja ``''`` de un ``0`` y eso no es
    ningún código."""
    return func.coalesce(func.nullif(func.ltrim(func.trim(columna), "0"), ""), "0")


def _clausula_tipo_contrato(tipo_contrato: str) -> Clausula:
    """El tipo de contrato de la regla, escrito como código o como texto.

    La columna mezcla el código CODICE («2») con el texto de cada fuente en su
    lengua («Serveis», «services»), y el texto es la mayoría
    (``shared.procedimientos.codigo_tipo_contrato``). Por igualdad, una regla
    «servicios» no casaba con ninguna fila. Un valor que no se sabe traducir se
    compara tal cual, como antes.
    """
    codigo = codigo_tipo_contrato(tipo_contrato)
    if codigo is None:
        return licitaciones.c.tipo_contrato == tipo_contrato
    plegado: ColumnElement[str] = literal_column(fold_expr("licitaciones.tipo_contrato"))
    por_codigo = _sin_ceros(licitaciones.c.tipo_contrato) == bindparam(
        "wr_tipo_contrato", codigo, unique=True
    )
    if not (textos := textos_de_tipo_contrato(codigo)):
        return por_codigo
    return or_(
        por_codigo,
        *(plegado == bindparam("wr_tipo_contrato_texto", t, unique=True) for t in textos),
    )


def _clausula_ambito(rule: WatchlistRule) -> Clausula | None:
    """Importe máximo y provincias, con el SQL del Investigador.

    Es ``Ambito`` y no una copia: de cada tres expedientes, dos no traen
    provincia, y con qué se decide entonces —el órgano, el texto— tiene que ser
    lo mismo en la lista desde la que se crea la alerta y en la alerta. ``None``
    si la regla no usa ninguno de los dos.
    """
    ambito = Ambito(
        provincia_del_texto=rule.provincias_efectivas,
        importe_max=rule.max_importe,
    )
    clausulas, valores = ambito.sql("licitaciones")
    return a_core(" AND ".join(clausulas), valores) if clausulas else None


def _clausulas_universo_puntuable(hoy_iso: str | None) -> list[Clausula]:
    """Estado no terminal **y** plazo vivo, incluida la hora si se publicó."""
    return [
        abierta_core(licitaciones.c.estado),
        text(iso_guard("licitaciones.fecha_limite")),
        plazo_vigente(_hoy(hoy_iso)),
    ]


def _sin_duplicadas() -> Clausula:
    """Una fila por expediente, como el listado y el Radar (ADR-026 §D23)."""
    return text(exclude_duplicados_presentacion_sql("licitaciones.id_externo"))


def _clausulas_a_tiempo(hoy_iso: str | None) -> list[Clausula]:
    """Lo que todavía sirve recibir: ni duplicado, ni cerrado, ni fuera de plazo.

    Medido el 2026-12-26 en producción: de las 156 alertas de los 30 días
    anteriores, 63 eran de un duplicado ya marcado y 28 de un plazo vencido.

    Sin fecha límite no se descarta: el anuncio previo, la consulta preliminar
    y algunas fuentes no la traen (65 de esas 156, 38 de ellas también
    duplicadas; los grupos se solapan). Se le piden dos cosas para
    no arrastrar lo que nadie cerró en origen: que no esté en evaluación (``EV``
    es plazo acabado) y que se publicara hace menos de
    :data:`DIAS_VIGENCIA_SIN_PLAZO`.
    """
    hoy = _hoy(hoy_iso)
    return [
        _sin_duplicadas(),
        abierta_core(licitaciones.c.estado),
        or_(
            and_(
                text(iso_guard("licitaciones.fecha_limite")),
                plazo_vigente(hoy),
            ),
            and_(
                licitaciones.c.fecha_limite.is_(None),
                func.coalesce(licitaciones.c.estado, "") != "EV",
                licitaciones.c.fecha_publicacion
                >= (hoy - timedelta(days=DIAS_VIGENCIA_SIN_PLAZO)).isoformat(),
            ),
        ),
    ]


def _rule_clauses(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[Clausula]:
    """Con qué licitaciones casa la regla **hoy**: sus criterios sobre lo que aún está a tiempo.

    Es el predicado de la tarjeta, el detalle, la vista previa, el feed, la
    agenda y el job de alertas.
    """
    return [*clausulas_criterios(rule, hoy_iso=hoy_iso), *_clausulas_a_tiempo(hoy_iso)]


def clausulas_criterios(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[Clausula]:
    """Traduce los filtros de la regla a condiciones SQLAlchemy.

    Pública porque los vencimientos de un segmento
    (``services/segmento_renovaciones.py``) casan con estos mismos criterios
    sobre contratos ya adjudicados, donde :func:`_clausulas_a_tiempo` no aplica.

    Aplica TODOS los criterios: keyword (todas sus palabras), cpv (prefijo),
    min_importe (>=), ccaa (=), tecnología (código dentro del CSV), órgano (plegado),
    procedimiento, tipo de contrato, plazo mínimo (abierta y con plazo), importe
    máximo, provincia y ventana de cierre (:func:`_clausula_ambito`), ofertas esperadas
    (:func:`db.repositories.watchlist_rules.ofertas_esperadas_hasta`) y —vía el
    universo puntuable— banda mínima del Radar. El CPV deja de ser un control
    muerto.

    ``banda_min`` aporta **aquí** el universo puntuable y nada más: el score del
    Radar se calcula en proceso (``services/analytics/scoring``) a partir de
    señales que no viven en una columna, así que la banda concreta la filtra
    :func:`_ids_desde_banda` sobre el resultado de este predicado. Las dos
    mitades las aplican por igual la vista previa y el detalle, que es lo que
    garantiza la paridad de sus totales.

    La keyword casa como el primer escalón del Investigador: el anuncio o su
    órgano tienen **todas** las palabras, en cualquier orden
    (``db.terminos_busqueda``). Buscaba la frase como subcadena, y una alerta
    creada desde una búsqueda avisaba de otra cosa: «mantenimiento sap» eran 11
    expedientes para la alerta y 522 en la lista (producción, 2026-12-26). Si
    no queda ningún término («de la»), o la keyword trae ``\\``, ``_`` o un
    ``%`` que no es de un porcentaje entre palabras, se busca lo escrito tal
    cual.
    """
    clauses: list[Clausula] = []
    if rule.keyword:
        terminos = terminos_de(rule.keyword)
        if terminos.vacio or es_literal(rule.keyword):
            like = f"%{escape_like(rule.keyword)}%"
            clauses.append(
                or_(
                    licitaciones.c.titulo.ilike(like),
                    licitaciones.c.descripcion.ilike(like),
                )
            )
        else:
            clauses.append(a_core(*casa_con_todos_sql("licitaciones", terminos)))
    if cpvs := rule.cpvs_efectivos:
        clauses.append(or_(*(licitaciones.c.cpv.like(f"{escape_like(c)}%") for c in cpvs)))
    if rule.min_importe is not None:
        clauses.append(licitaciones.c.importe >= rule.min_importe)
    if ccaas := rule.ccaas_efectivas:
        clauses.append(
            licitaciones.c.ccaa == ccaas[0] if len(ccaas) == 1 else licitaciones.c.ccaa.in_(ccaas)
        )
    if tecnologias := rule.tecnologias_efectivas:
        clauses.append(tecnologia_en_csv(list(tecnologias)))
    if rule.excluir_cpvs:
        clauses.append(
            and_(
                *(
                    or_(
                        licitaciones.c.cpv.is_(None),
                        ~licitaciones.c.cpv.like(f"{escape_like(c.strip())}%"),
                    )
                    for c in rule.excluir_cpvs
                    if c and c.strip()
                )
            )
        )
    if rule.excluir_organos:
        exclusiones = [
            or_(licitaciones.c.organo_contratacion.is_(None), ~_clausula_organo(norm))
            for organo in rule.excluir_organos
            if (norm := normalize_organo(organo))
        ]
        if exclusiones:
            clauses.append(and_(*exclusiones))
    organo_norm = rule.organo_norm
    if organo_norm:
        clauses.append(_clausula_organo(organo_norm))
    if rule.procedimiento:
        clauses.append(_clausula_procedimiento(rule.procedimiento))
    if rule.tipo_contrato:
        clauses.append(_clausula_tipo_contrato(rule.tipo_contrato))
    if rule.plazo_min_dias is not None:
        # Un expediente adjudicado o anulado conserva su fecha límite: sin mirar
        # el estado, «me queda plazo» avisaba de uno al que ya no se puede ir.
        clauses.append(abierta_core(licitaciones.c.estado))
        corte = (_hoy(hoy_iso) + timedelta(days=int(rule.plazo_min_dias))).isoformat()
        clauses.append(text(iso_guard("licitaciones.fecha_limite")))
        clauses.append(literal_column(dia_plazo_sql("licitaciones.fecha_limite")) >= corte)
    if (ambito := _clausula_ambito(rule)) is not None:
        clauses.append(ambito)
    dia: ColumnElement[str] = literal_column(dia_plazo_sql("licitaciones.fecha_limite"))
    if rule.cierre_desde:
        clauses.append(dia >= rule.cierre_desde.isoformat())
    if rule.cierre_hasta:
        clauses.append(dia <= rule.cierre_hasta.isoformat())
    if rule.max_ofertas_esperadas is not None:
        clauses.append(ofertas_esperadas_hasta(rule.max_ofertas_esperadas))
    if rule.solo_relanzadas:
        clauses.append(text(ES_RELANZADA_SQL))
    if rule.banda_min:
        clauses.extend(_clausulas_universo_puntuable(hoy_iso))
    return clauses


def _lotes(clauses: list[Clausula]) -> Iterator[list[str]]:
    pagina = clauses
    while ids := ids_que_casan(pagina, limit=MAX_CANDIDATAS_BANDA):
        yield ids
        if len(ids) < MAX_CANDIDATAS_BANDA:
            break
        pagina = [*clauses, licitaciones.c.id_externo > ids[-1]]


def _alcanza(banda: str, minimo: RadarBanda | None) -> bool:
    return minimo is None or (
        banda in ORDEN_BANDAS and ORDEN_BANDAS.index(banda) >= ORDEN_BANDAS.index(minimo)
    )


def _bandas_vivas(rule: WatchlistRule, *, hoy_iso: str | None = None) -> dict[str, str]:
    """Banda y puntuación por expediente que llega a ``banda_min``.

    Dos pasos y los dos necesarios:

    1. **SQL** acota al universo puntuable con el resto de criterios de la
       regla (``_rule_clauses`` ya mete ``_clausulas_universo_puntuable``). Son
       del orden de mil filas, no 1,6 millones.
    2. **El scorer del Radar** puntúa exactamente esas filas en modo
       *page-aligned* (``ScoringFilters.ids``) y se queda con las que alcanzan
       la banda. No hay una columna con el score —depende del perfil, de los
       percentiles del universo vivo y de la señal técnica— así que empujarlo
       a SQL exigiría una reimplementación paralela que divergiría del Radar al
       primer cambio de pesos, y la banda dejaría de significar lo mismo en las
       dos pantallas.

    """
    from services.analytics.scoring import ScoringFilters, get_scoring

    bandas: dict[str, str] = {}
    for candidatas in _lotes(_rule_clauses(rule, hoy_iso=hoy_iso)):
        resultado = get_scoring(
            ScoringFilters(ids=candidatas, limit=len(candidatas)),
            organization_id=rule.organization_id,
            user_id=rule.usuario_radar,
        )
        for oportunidad in resultado.opportunities:
            if _alcanza(oportunidad.band, rule.banda_min):
                bandas[oportunidad.id_externo] = f"{oportunidad.band} ({oportunidad.score}/100)"
    return bandas


def _ids_desde_banda(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[str]:
    return list(_bandas_vivas(rule, hoy_iso=hoy_iso))


def predicado_de_regla(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[Clausula] | None:
    """Las cláusulas con que casa ``rule``, banda incluida, para otro lector.

    Es el predicado de la vista previa y del job de alertas, para que la
    agenda (``db.repositories.agenda.signal_rows``) no lleve una copia que se
    quede atrás: la suya solo sabía de keyword, CPV, importe y CCAA, y la
    alerta por defecto —solo tecnología— señalaba el corpus entero. ``None``
    si la banda mínima no deja ninguna candidata: la regla no casa con nada.
    """
    if not rule.banda_min:
        return _rule_clauses(rule, hoy_iso=hoy_iso)
    ids = _ids_desde_banda(rule, hoy_iso=hoy_iso)
    return [licitaciones.c.id_externo.in_(ids)] if ids else None


def saldria_hoy(rule: WatchlistRule, id_externo: str, *, ultima: object) -> bool:
    """Si la vigilancia lo sacaría hoy, con ``ultima`` como última evaluación de la regla.

    :func:`exclusiones` mira el día en que se publicó. Esto aplica el corte del job, que
    además de casar pide que siga en plazo o que se publicara hace poco.
    """
    clausulas = predicado_de_regla(rule)
    return clausulas is not None and bool(
        matches_pendientes(
            [*clausulas, licitaciones.c.id_externo == id_externo],
            [licitaciones.c.id_externo],
            desde=buscar_desde(ultima, datetime.now(UTC)),
            limit=1,
        )
    )


def count_matches(rule: WatchlistRule, *, hoy_iso: str | None = None) -> int:
    """Conteo de todos los matches que siguen a tiempo (no un ``limit=20`` cliente).

    Es la ÚNICA fuente del total: la vista previa (``POST /preview``) y el
    detalle (``GET /{id}/matches``) llaman aquí los dos, así que su ``total`` no
    puede divergir por construcción — que es el criterio de paridad de S4.4.
    """
    if rule.banda_min:
        return len(_ids_desde_banda(rule, hoy_iso=hoy_iso))
    return contar_matches(_rule_clauses(rule, hoy_iso=hoy_iso))


#: Semanas de historia que mira la vista previa de ruido (F5.5).
SEMANAS_PREVIEW = 8

#: Coincidencias por semana por encima de las cuales la vista previa avisa.
#:
#: Cincuenta es aproximadamente «diez al día laborable»: por ahí es donde una
#: alerta deja de leerse y empieza a archivarse en bloque, que es peor que no
#: tenerla —el usuario deja de mirar también las buenas—. Es configurable
#: porque el umbral correcto depende del tamaño del equipo, y se **declara**
#: en la respuesta para que la UI no tenga que repetirlo.
UMBRAL_RUIDO_SEMANAL = 50


class SemanaSerie(TypedDict):
    """Un punto de :func:`serie_semanal`, en la forma del DTO ``SemanaMatches``."""

    #: Lunes de la semana, ``YYYY-MM-DD``.
    semana: str
    n: int


#: Los criterios que admiten varios valores, con el campo que guarda la lista.
_LISTA_DE = {
    "cpv": "cpvs",
    "ccaa": "ccaas",
    "provincia": "provincias",
    "tecnologia": "tecnologias",
}


def _criterios_con_nombre(rule: WatchlistRule) -> dict[str, str]:
    nombres = {
        "keyword": "Texto",
        "cpv": "CPV",
        "min_importe": "Importe mínimo",
        "max_importe": "Importe máximo",
        "ccaa": "Comunidad",
        "provincia": "Provincia",
        "tecnologia": "Tecnología",
        "organo": "Órgano",
        "procedimiento": "Procedimiento",
        "tipo_contrato": "Tipo de contrato",
        "cierre_desde": "Cierre desde",
        "cierre_hasta": "Cierre hasta",
        "plazo_min_dias": "Margen mínimo (días)",
        "banda_min": "Banda mínima del Radar",
        "max_ofertas_esperadas": "Ofertas esperadas, como mucho",
        "excluir_organos": "Órganos excluidos",
        "excluir_cpvs": "CPV excluidos",
        "solo_relanzadas": "Solo las que parece que vuelven a salir",
    }
    varios = {
        "cpv": rule.cpvs_efectivos,
        "ccaa": rule.ccaas_efectivas,
        "provincia": rule.provincias_efectivas,
        "tecnologia": rule.tecnologias_efectivas,
        "excluir_organos": rule.excluir_organos,
        "excluir_cpvs": rule.excluir_cpvs,
        "solo_relanzadas": ["sí"] if rule.solo_relanzadas else [],
    }
    return {
        campo: f"{nombre}: {valor}"
        for campo, nombre in nombres.items()
        if (valor := ", ".join(varios[campo]) if campo in varios else getattr(rule, campo))
        not in (None, "")
    }


def _al_publicarse(rule: WatchlistRule) -> dict[str, Clausula]:
    """Mismos criterios que en vivo, sin exigir que siga abierto hoy."""
    condiciones: dict[str, Clausula] = {}
    for campo in _criterios_con_nombre(rule):
        if campo not in {"banda_min", "plazo_min_dias"}:
            criterio = WatchlistRule.model_validate(
                {c: getattr(rule, c) for c in (campo, _LISTA_DE.get(campo, campo))}
            )
            if clausulas := clausulas_criterios(criterio):
                condiciones[campo] = and_(*clausulas)
    margen = margen_al_publicarse(rule.plazo_min_dias or 0)
    if rule.plazo_min_dias is None and not rule.banda_min:
        margen = or_(
            margen,
            and_(
                licitaciones.c.fecha_limite.is_(None),
                abierta_core(licitaciones.c.estado),
                func.coalesce(licitaciones.c.estado, "") != "EV",
            ),
        )
    condiciones["plazo_min_dias"] = margen
    return condiciones


def clausulas_publicadas_desde(rule: WatchlistRule, desde: date) -> list[Clausula]:
    """Lo que habría avisado la regla desde ``desde``, aunque hoy ya esté cerrado."""
    return [
        *_al_publicarse(rule).values(),
        _sin_duplicadas(),
        licitaciones.c.fecha_publicacion >= desde.isoformat(),
        licitaciones.c.fecha_publicacion < (hoy_peninsular() + timedelta(days=1)).isoformat(),
    ]


def _bandas_al_publicarse(rule: WatchlistRule, ids: list[str]) -> dict[str, str]:
    """Simulación: perfil y señales actuales, con el margen que había al publicarse."""
    import pandas as pd

    from db.repositories.aggregates import AggregateRepository
    from services.analytics import scoring
    from services.analytics._scoring_core import _puntuar
    from services.analytics.scoring_signals import load_importe_percentiles

    filas = AggregateRepository().licitaciones_by_ids(ids)
    if not filas:
        return {}
    df = scoring._marco_puntuable(filas)
    perfil = None
    if rule.usuario_radar is not None:
        perfil, _ = scoring._perfil_guardado(rule.organization_id, rule.usuario_radar)
    ctx = scoring._build_context(
        df,
        profile=perfil,
        organization_id=rule.organization_id,
        importe_percentiles=load_importe_percentiles(),
    )
    # El scorer resta un único reloj a todo el lote: desplazar ambos extremos
    # por fila conserva el intervalo sin una consulta de señales por fecha.
    publicacion = pd.to_datetime(df["fecha_publicacion"], format="mixed", utc=True, errors="coerce")
    cierre = pd.to_datetime(df["fecha_limite"], format="mixed", utc=True, errors="coerce")
    puntuacion = _puntuar(df.assign(fecha_limite_dt=ctx.now + (cierre - publicacion)), ctx)
    return dict(zip(puntuacion.ids, puntuacion.bandas, strict=True))


def serie_semanal(rule: WatchlistRule, *, semanas: int = SEMANAS_PREVIEW) -> list[SemanaSerie]:
    """Coincidencias por semana de las últimas ``semanas``, antiguas primero.

    El total del preview dice cuántos expedientes casan **ahora mismo** entre
    los que siguen a tiempo, y no responde a la otra pregunta de quien crea una
    regla: «¿cuánto correo me va a llegar por semana?». La serie sí, y por eso
    cuenta también los que ya cerraron pero admitían oferta al publicarse.

    Postgres agrupa los días. Si hay banda se puntúa antes, por lotes.
    """
    hoy = hoy_peninsular()
    desde = hoy - timedelta(days=hoy.weekday() + 7 * (semanas - 1))
    clauses = clausulas_publicadas_desde(rule, desde)
    por_dia: dict[str, int] = {}
    if rule.banda_min:
        for lote in _lotes(clauses):
            bandas = _bandas_al_publicarse(rule, lote)
            ids = [k for k, v in bandas.items() if _alcanza(v, rule.banda_min)]
            if ids:
                dias = daily_match_counts(
                    [licitaciones.c.id_externo.in_(ids)], desde_iso=desde.isoformat()
                )
                for dia_iso, n in dias.items():
                    por_dia[dia_iso] = por_dia.get(dia_iso, 0) + n
    else:
        por_dia = daily_match_counts(clauses, desde_iso=desde.isoformat())
    por_semana: dict[str, int] = {}
    for texto, n in por_dia.items():
        try:
            dia = date.fromisoformat(texto)
        except ValueError:
            continue  # fila legacy malformada (v59): no cae en ninguna semana
        lunes = (dia - timedelta(days=dia.weekday())).isoformat()
        por_semana[lunes] = por_semana.get(lunes, 0) + n

    # Semanas completas y contiguas, incluidas las de cero. Una serie que sólo
    # trae las semanas con coincidencias se lee como constante: ocho puntos
    # seguidos de 40 cuando en realidad hubo 40 una semana y nada en siete.
    serie: list[SemanaSerie] = []
    for i in range(semanas):
        lunes = (desde + timedelta(weeks=i)).isoformat()
        serie.append({"semana": lunes, "n": por_semana.get(lunes, 0)})
    return serie


class OportunidadOmitida(BaseModel):
    id_externo: str
    titulo: str | None
    empresa: str
    adjudicacion: str | None
    publicacion: str | None
    primera_extraccion: str | None
    cierre: str | None
    llegada_tardia: bool | None
    exclusiones: list[str]
    exclusiones_simuladas: list[str]


class RevisionOmitidas(BaseModel):
    """Cruce de una regla con adjudicaciones de empresas vigiladas, no un registro de envíos."""

    desde: date
    limite_adjudicaciones: int
    analizadas: int
    omitidas: list[OportunidadOmitida]
    recuperadas: int
    perdidas: int
    media_semanal_actual: float
    media_semanal_simulada: float


def llegada_tardia(fila: JsonDict) -> bool | None:
    llegada = instante_utc(fila["primera_extraccion"])
    cierre = fecha_de_plazo(fila["fecha_limite"])
    if llegada is None or cierre is None:
        return None
    instante = instante_de_plazo(fila["fecha_limite"])
    if instante is not None:
        if len(str(fila["primera_extraccion"])) == 10 and hoy_peninsular(llegada) == cierre:
            return None
        return llegada >= instante
    return hoy_peninsular(llegada) > cierre


def exclusiones(regla: WatchlistRule, ids: list[str]) -> dict[str, tuple[JsonDict, list[str]]]:
    """Por qué criterios la regla deja fuera cada expediente; lista vacía si casa.

    Los duplicados y los que no existen no salen en el resultado.
    """
    condiciones = _al_publicarse(regla)
    nombres = _criterios_con_nombre(regla)
    nombres.setdefault("plazo_min_dias", "Sin plazo válido al publicarse")
    bandas = _bandas_al_publicarse(regla, ids) if regla.banda_min else {}
    resultado = {}
    for fila in evaluar_criterios(ids, condiciones, _sin_duplicadas()):
        lic = str(fila["id_externo"])
        motivos = [nombres[k] for k in condiciones if not fila[k]]
        if regla.banda_min and fila["plazo_min_dias"]:
            banda = bandas.get(lic, "")
            if not _alcanza(banda, regla.banda_min):
                motivos.append(f"Banda {banda or 'no disponible'}; mínimo: {regla.banda_min}")
        resultado[lic] = (fila, motivos)
    return resultado


def revisar_omitidas(
    user_id: int,
    organization_id: int,
    guardada: WatchlistRule,
    propuesta: WatchlistRule,
    media_simulada: float,
) -> RevisionOmitidas:
    """Un expediente por adjudicación, aunque el rival se llevara varios lotes."""
    from db.watchlist_empresas import (
        MOVIMIENTOS_LIMITE,
        AdjudicacionVigilada,
        movimientos_vigiladas,
    )

    desde = hoy_peninsular() - timedelta(days=90)
    movimientos = movimientos_vigiladas(user_id, organization_id, desde_iso=desde.isoformat())
    adjudicaciones: dict[str, AdjudicacionVigilada] = {}
    for adj in movimientos["adjudicaciones"]:
        adjudicaciones.setdefault(adj["licitacion_id"], adj)
    ids = list(adjudicaciones)
    mismas = clave_predicado_regla(guardada) == clave_predicado_regla(propuesta)
    actual = exclusiones(guardada, ids) if ids else {}
    simulada = actual if mismas or not ids else exclusiones(propuesta, ids)
    media_actual = media_simulada
    if not mismas:
        media_actual = sum(s["n"] for s in serie_semanal(guardada)) / SEMANAS_PREVIEW
    omitidas: list[OportunidadOmitida] = []
    perdidas = recuperadas = 0
    for lic, adj in adjudicaciones.items():
        if lic not in actual or lic not in simulada:
            continue
        fila, motivos = actual[lic]
        _, nuevos = simulada[lic]
        tarde = llegada_tardia(fila)
        if not motivos and tarde is not True:
            perdidas += bool(nuevos)
            continue
        recuperadas += bool(motivos and not nuevos and tarde is False)
        omitidas.append(
            OportunidadOmitida(
                id_externo=lic,
                titulo=adj["titulo"],
                empresa=adj["nombre"],
                adjudicacion=adj["fecha_adjudicacion"],
                publicacion=fila["fecha_publicacion"],
                primera_extraccion=fila["primera_extraccion"],
                cierre=fila["fecha_limite"],
                llegada_tardia=tarde,
                exclusiones=motivos,
                exclusiones_simuladas=nuevos,
            )
        )
    return RevisionOmitidas(
        desde=desde,
        limite_adjudicaciones=MOVIMIENTOS_LIMITE,
        analizadas=len(actual.keys() & simulada.keys()),
        omitidas=omitidas,
        recuperadas=recuperadas,
        perdidas=perdidas,
        media_semanal_actual=media_actual,
        media_semanal_simulada=media_simulada,
    )


def count_matches_bounded(rules: Sequence[WatchlistRule]) -> list[int]:
    """Conteo ACOTADO de varias reglas de una sentada (badge del listado).

    ``count_matches`` es exacto y por eso caro: escaneo secuencial completo por
    regla. Para el listado —donde el número solo alimenta un badge— se usa el
    conteo con techo de ``db.repositories.watchlist_rules``, que además resuelve
    todas las reglas con una única conexión en vez de una por regla. Un valor
    igual a ``MATCH_COUNT_CAP`` quiere decir «al menos tantas».

    Una regla con ``banda_min`` paga aquí su pasada por el scorer: sin ella, la
    tarjeta contaba el universo puntuable y los resultados listaban la banda.
    """
    predicados = [predicado_de_regla(rule) for rule in rules]
    conteos = iter(bounded_match_counts([p for p in predicados if p is not None]))
    return [0 if p is None else next(conteos) for p in predicados]


def clave_predicado_regla(rule: WatchlistRule) -> tuple[object, ...]:
    """Huella canónica de los criterios de filtrado de ``rule``.

    Dos reglas con la misma clave generan exactamente el mismo predicado y los
    mismos resultados; deduplicar por esta clave evita repetir consultas.
    """
    return (
        rule.keyword.lower() if rule.keyword else None,
        rule.cpvs_efectivos,
        rule.min_importe,
        rule.ccaas_efectivas,
        rule.tecnologias_efectivas,
        tuple(rule.excluir_organos),
        tuple(rule.excluir_cpvs),
        rule.organo_norm,
        rule.procedimiento.strip() if rule.procedimiento else None,
        rule.tipo_contrato,
        rule.banda_min,
        (rule.organization_id, rule.usuario_radar) if rule.banda_min else None,
        rule.plazo_min_dias,
        rule.max_importe,
        rule.provincias_efectivas,
        rule.cierre_desde,
        rule.cierre_hasta,
        rule.max_ofertas_esperadas,
        rule.solo_relanzadas,
    )


def list_matches(
    rule: WatchlistRule, *, limit: int = 50, hoy_iso: str | None = None
) -> list[dict[str, Any]]:
    """Matches de la regla (preview en vivo), más recientes primero."""
    return _detalle(rule, limit, hoy_iso=hoy_iso)[0]


def detalle_con_total(rule: WatchlistRule, limit: int) -> tuple[list[JsonDict], int]:
    """Una sola puntuación: la banda que se explica es la que se ha contado."""
    filas, total = _detalle(rule, limit)
    return filas, total if total is not None else count_matches(rule)


def _detalle(
    rule: WatchlistRule, limit: int, *, hoy_iso: str | None = None
) -> tuple[list[JsonDict], int | None]:
    bandas: dict[str, str] = {}
    if rule.banda_min:
        bandas = _bandas_vivas(rule, hoy_iso=hoy_iso)
        if not bandas:
            return [], 0
        clauses: list[Clausula] = [licitaciones.c.id_externo.in_(list(bandas))]
    else:
        clauses = _rule_clauses(rule, hoy_iso=hoy_iso)
    filas = listar_matches(clauses, _MATCH_COLS, limit=limit)
    criterios = _criterios_con_nombre(rule)
    if rule.banda_min:
        perfil = (
            "criterio corporativo"
            if rule.visibility == "organization"
            else "tu Radar en esta organización"
        )
        criterios["banda_min"] += f" ({perfil})"
    for fila in filas:
        motivo = " · ".join(criterios.values()) or "Abierta y vigente"
        if bandas:
            motivo = f"{bandas[fila['id_externo']]} · {motivo}"
        fila["motivo"] = motivo
    return filas, len(bandas) if rule.banda_min else None


def list_matches_batch(
    rules: Sequence[WatchlistRule],
    *,
    limit_per_rule: int = 50,
    hoy_iso: str | None = None,
) -> list[list[JsonDict]]:
    """Matches de varias reglas compartiendo una única conexión de lectura.

    Deduplica reglas con predicado idéntico (:func:`clave_predicado_regla`) y
    envuelve las lecturas en ``db.connection.lecturas_agrupadas`` (respetando
    ADR-022 / TID251: sin SQL ni ``connect_read`` en ``services/``). Devuelve
    una lista alineada 1:1 con ``rules``.
    """
    if not rules:
        return []
    from db.connection import lecturas_agrupadas

    claves = [clave_predicado_regla(rule) for rule in rules]
    # Con una sola consulta no hay nada que agrupar.
    contexto = lecturas_agrupadas() if len(set(claves)) > 1 else nullcontext()
    cache: dict[tuple[object, ...], list[JsonDict]] = {}
    resultados: list[list[JsonDict]] = []
    with contexto:
        for rule, clave in zip(rules, claves, strict=True):
            if clave not in cache:
                if hoy_iso is None:
                    cache[clave] = list_matches(rule, limit=limit_per_rule)
                else:
                    cache[clave] = list_matches(rule, limit=limit_per_rule, hoy_iso=hoy_iso)
            resultados.append(cache[clave])
    return resultados


def reglas_activas() -> list[WatchlistRule]:
    """Las reglas activas de todos los usuarios (barrido del job nocturno)."""
    return [_fila_a_regla(fila) for fila in filas_de_reglas_activas()]


def ids_abiertas_que_casan(
    reglas: Sequence[WatchlistRule] | None = None,
    *,
    hoy_iso: str | None = None,
    estricta: bool = False,
) -> list[str]:
    """Los expedientes de :func:`abiertas_por_organizacion`, sin decir de quién."""
    return list(abiertas_por_organizacion(reglas, hoy_iso=hoy_iso, estricta=estricta))


def abiertas_por_organizacion(
    reglas: Sequence[WatchlistRule] | None = None,
    *,
    hoy_iso: str | None = None,
    estricta: bool = False,
) -> dict[str, set[int | None]]:
    """``id_externo`` abiertos con plazo vigente que casan con alguna regla.

    Con cada uno, las organizaciones de las reglas con las que casa: el lote de
    pliegos se reparte por turnos entre ellas.

    Es la selección de D52 (plan 2026-10): la ficha del pliego nocturna va
    primero a lo que el resumen diario va a enseñar. Cada regla se evalúa con
    **su** predicado de siempre (:func:`_rule_clauses`, el mismo de la vista
    previa, el detalle y el job de alertas) acotado al universo «abierta con
    plazo vigente» (:func:`_clausulas_universo_puntuable`, la definición de
    ``mcp_server/glosario.md`` §3). Con ``banda_min`` se resuelve con
    :func:`_ids_desde_banda`, que ya trae ese universo.

    El techo por regla es :data:`MAX_CANDIDATAS_BANDA`: lo abierto con plazo
    son del orden de mil filas en total, así que no recorta en la práctica.

    Fail-open por regla: una regla que no se puede evaluar (un criterio
    corrupto, el scorer caído) se registra y se salta. Lo que está en juego es
    un orden, y perderlo para todas por una regla rota sería peor. Con
    ``estricta`` el fallo se propaga: es para quien enseña la lista como completa.

    Un predicado repetido se evalúa una sola vez. Con banda, el perfil
    forma parte del predicado.
    """
    if reglas is None:
        reglas = reglas_activas()
    casan: dict[str, set[int | None]] = {}
    evaluadas: dict[tuple[object, ...], list[str]] = {}
    for regla in reglas:
        clave = clave_predicado_regla(regla)
        try:
            if clave in evaluadas:
                ids = evaluadas[clave]
            elif regla.banda_min:
                ids = _ids_desde_banda(regla, hoy_iso=hoy_iso)
            else:
                ids = ids_que_casan(
                    [
                        *_rule_clauses(regla, hoy_iso=hoy_iso),
                        *_clausulas_universo_puntuable(hoy_iso),
                    ],
                    limit=MAX_CANDIDATAS_BANDA,
                )
        except Exception as exc:
            log.warning(
                "watchlist_rule_match_failed",
                rule_id=regla.id,
                error=str(exc),
                exc_info=True,
            )
            if estricta:
                raise
            continue
        evaluadas[clave] = ids
        for lic in ids:
            casan.setdefault(lic, set()).add(regla.organization_id)
    return casan


def matches_since(
    rule: WatchlistRule,
    since: str | None,
    *,
    limit: int = 50,
    user_id: int | None = None,
    despues_de: str | None = None,
) -> list[dict[str, Any]]:
    """Matches de la regla que entraron en la base desde ``since`` y no se han notificado.

    ``since`` es una fecha ISO ``YYYY-MM-DD`` y el corte es **inclusivo**: con
    uno exclusivo y una ventana que el job adelanta en cada evaluación, lo del
    mismo día no se notificaba jamás. Además de haber entrado, tiene que seguir
    en plazo o haberse publicado también desde ``since``: una carga histórica no
    avisa. El razonamiento completo está en ``db.repositories.watchlist_rules``.

    Devuelve una página de ``limit`` por ``id_externo``; la siguiente empieza
    ``despues_de`` el último.

    ``user_id`` activa el anti-join contra las notificaciones ya escritas, que
    es lo que hace seguro el solape de ventanas. Sin él —los tests que no
    ejercen el job— la función es un listado con corte temporal y basta.
    """
    if user_id is not None and rule.user_id is None:
        rule = rule.model_copy(update={"user_id": user_id})
    clauses = predicado_de_regla(rule)
    if clauses is None:
        return []
    return matches_pendientes(
        clauses,
        _MATCH_COLS,
        desde=since,
        limit=limit,
        user_id=user_id,
        despues_de=despues_de,
    )
