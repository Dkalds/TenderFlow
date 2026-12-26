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

from collections.abc import Sequence
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypedDict

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, bindparam, func, literal_column, or_, text

from db.audit import log_event
from db.models import licitaciones
from db.repositories.investigador import Ambito
from db.repositories.licitaciones.filtros import Clausula
from db.repositories.watchlist_rules import (
    FilaRegla,
    ValoresRegla,
    actualizar_regla,
    borrar_regla,
    borrar_reglas_de_usuario,
    bounded_match_counts,
    contar_matches,
    crear_reglas_por_defecto,
    daily_match_counts,
    filas_de_reglas,
    filas_de_reglas_activas,
    ids_que_casan,
    insertar_regla,
    listar_matches,
    matches_pendientes,
    pausar_reglas_de_usuario,
)
from db.sql_fragments import (
    FOLD_TABLE,
    escape_like,
    exclude_duplicados_presentacion_sql,
    fold_expr,
    iso_guard,
    palabras_de_organo,
)
from db.terminos_busqueda import a_core, casa_con_todos_sql, es_literal, plegar, terminos_de
from observability.logging import get_logger
from services.dedupe import normalize_organo
from shared.audit_events import WATCHLIST_RULE_CREATED
from shared.dto import OrganizationSettings, RadarBanda
from shared.estados import abierta_core
from shared.geo import PROVINCIAS
from shared.procedimientos import codigo_tipo_contrato, textos_de_tipo_contrato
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

#: Techo de filas que se puntúan para resolver ``banda_min``. Es el mismo que
#: el conteo acotado del listado: por encima, lo que el usuario necesita es
#: afinar la regla, no un dígito más.
MAX_CANDIDATAS_BANDA = 1000

#: Días que una licitación abierta **sin** fecha límite sigue contando. Con un
#: año entran los anuncios previos, que tardan meses en licitarse, y salen los
#: expedientes que nadie cerró en origen: el 2026-12-26 eran dos de cada tres
#: de los abiertos sin plazo con tecnología, alguno publicado en 2018.
DIAS_VIGENCIA_SIN_PLAZO = 365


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
    # ── Criterios de v203: lo que el Investigador entiende y una regla perdía.
    max_importe: float | None = None
    #: Clave de ``shared.geo.PROVINCIAS``; la valida :func:`comprobar_criterios`.
    provincia: str | None = None
    #: Días entre los que acaba el plazo de presentación, los dos incluidos.
    cierre_desde: date | None = None
    cierre_hasta: date | None = None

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
    (el alta y la edición, y las plantillas de miembro); no es un validador del
    modelo porque el modelo también lee lo ya guardado.
    """
    if rule.provincia:
        provincia = PROVINCIAS.get(rule.provincia)
        if provincia is None:
            raise ValueError("Provincia desconocida.")
        if rule.ccaa and plegar(rule.ccaa) != plegar(provincia.ccaa):
            raise ValueError(f"{rule.provincia} no es de la comunidad elegida.")
    if (
        rule.min_importe is not None
        and rule.max_importe is not None
        and rule.min_importe > rule.max_importe
    ):
        raise ValueError("El importe máximo no puede ser menor que el mínimo.")
    if rule.cierre_desde and rule.cierre_hasta and rule.cierre_desde > rule.cierre_hasta:
        raise ValueError("El cierre no puede acabar antes de empezar.")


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
    cpv_unico = ajustes.cpvs[0] if len(ajustes.cpvs) == 1 else None
    importe = ajustes.importe_min if ajustes.importe_min else None
    if ajustes.tecnologias:
        return [
            WatchlistRule(
                nombre=f"Alerta por defecto · {tecnologia}",
                tecnologia=tecnologia,
                cpv=cpv_unico,
                ccaa=ccaa,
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
            min_importe=importe,
            frequency="daily",
        )
        for cpv in ajustes.cpvs[:MAX_REGLAS_POR_DEFECTO]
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
    derivada del correo, igual que en el login y que
    ``services.cuentas._copiar_para_miembro``—, así que aparece en su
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


def _fila_a_regla(row: FilaRegla) -> WatchlistRule:
    # `model_validate` y no el constructor: `frequency`, `visibility` y
    # `banda_min` llegan como texto y el vocabulario cerrado lo valida el modelo.
    return WatchlistRule.model_validate({**row, "active": bool(row["active"])})


def list_rules(user_id: int, organization_id: int | None = None) -> list[WatchlistRule]:
    """Reglas de un usuario, más recientes primero."""
    filas = filas_de_reglas(user_id, organization_id)
    return [_fila_a_regla(fila) for fila in filas]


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


def delete_rule(user_id: int, rule_id: int, organization_id: int | None = None) -> bool:
    """Borra una regla propia. ``False`` si no existe o no es del usuario."""
    return borrar_regla(user_id, rule_id, organization_id)


def delete_all_for_user(user_id: int) -> int:
    """Borra todas las reglas del usuario (GDPR). Devuelve el numero de filas borradas."""
    return borrar_reglas_de_usuario(user_id)


def deactivate_all_for_user(user_key: str) -> int:
    """Pausa todas las reglas con esa clave. Devuelve cuántas estaban activas.

    Es la «baja» del enlace que va al pie de cada digest: no borra nada —las
    reglas siguen en Mi Watchlist y se reactivan desde allí— pero corta el
    correo de inmediato, que es lo único que quien pulsa ese enlace quiere. Va
    **por clave** porque los correos ya enviados llevan la ``user_key`` firmada
    y no un ``user_id``.
    """
    return pausar_reglas_de_usuario(user_key)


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
        return date.fromisoformat(hoy_iso[:10])
    return datetime.now(UTC).date()


def _clausula_tecnologia(tecnologia: str) -> Clausula:
    """«Esta tecnología está en el CSV de la fila», no ``tecnologia = %s``.

    ``licitaciones.tecnologia`` guarda ``"SAP,SALESFORCE"``: la igualdad se
    dejaba fuera todos los expedientes multi-tecnología, que es el defecto que
    ``db.sql_fragments.tecnologia_en_csv_sql`` ya corrigió en el listado y los
    agregados. Aquí se escribe con ``text()`` porque el resto de la regla se
    compone con SA Core y el fragmento compartido emite texto; el valor viaja
    como bind param, nunca interpolado.
    """
    return text(
        "EXISTS (SELECT 1 FROM unnest(string_to_array("
        "COALESCE(licitaciones.tecnologia, ''), ',')) AS _tec(code) "
        "WHERE trim(_tec.code) = :wr_tecnologia)"
    ).bindparams(wr_tecnologia=tecnologia)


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
    el ranking de órganos y el constructor de filtros del Resumen. Sin plegar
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
    """Importe máximo, provincia y ventana de cierre, con el SQL del Investigador.

    Es ``Ambito`` y no una copia: de cada tres expedientes, dos no traen
    provincia, y con qué se decide entonces —el órgano, el texto— tiene que ser
    lo mismo en la lista desde la que se crea la alerta y en la alerta. ``None``
    si la regla no usa ninguno de los tres.
    """
    ambito = Ambito(
        provincia_del_texto=(rule.provincia,) if rule.provincia else (),
        importe_max=rule.max_importe,
        cierre_desde=rule.cierre_desde.isoformat() if rule.cierre_desde else None,
        cierre_hasta=rule.cierre_hasta.isoformat() if rule.cierre_hasta else None,
    )
    clausulas, valores = ambito.sql("licitaciones")
    return a_core(" AND ".join(clausulas), valores) if clausulas else None


def _clausulas_universo_puntuable(hoy_iso: str | None) -> list[Clausula]:
    """El universo del Radar: estado no terminal **y** plazo vivo.

    Es literalmente el predicado de ``AggregateRepository.scoring_candidates``
    —``abierta_core`` sobre ``estado`` más la guarda ISO y el corte de hoy sobre
    ``fecha_limite``— y no una reescritura parecida: una banda solo significa
    algo dentro del conjunto sobre el que el Radar la calcula. Puntuar un
    expediente cerrado, o uno cuyo plazo venció, daría una banda que en el Radar
    no existe.
    """
    return [
        abierta_core(licitaciones.c.estado),
        text(iso_guard("licitaciones.fecha_limite")),
        licitaciones.c.fecha_limite >= _hoy(hoy_iso).isoformat(),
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
                licitaciones.c.fecha_limite >= hoy.isoformat(),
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
    return [*_clausulas_criterios(rule, hoy_iso=hoy_iso), *_clausulas_a_tiempo(hoy_iso)]


def _clausulas_criterios(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[Clausula]:
    """Traduce los filtros de la regla a condiciones SQLAlchemy.

    Aplica TODOS los criterios: keyword (todas sus palabras), cpv (prefijo),
    min_importe (>=), ccaa (=), tecnología (explode del CSV), órgano (plegado),
    procedimiento, tipo de contrato, plazo mínimo (abierta y con plazo), importe
    máximo, provincia y ventana de cierre (:func:`_clausula_ambito`) y —vía el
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
    if rule.cpv:
        clauses.append(licitaciones.c.cpv.like(f"{escape_like(rule.cpv)}%"))
    if rule.min_importe is not None:
        clauses.append(licitaciones.c.importe >= rule.min_importe)
    if rule.ccaa:
        clauses.append(licitaciones.c.ccaa == rule.ccaa)
    if rule.tecnologia:
        clauses.append(_clausula_tecnologia(rule.tecnologia))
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
        clauses.append(licitaciones.c.fecha_limite >= corte)
    if (ambito := _clausula_ambito(rule)) is not None:
        clauses.append(ambito)
    if rule.banda_min:
        clauses.extend(_clausulas_universo_puntuable(hoy_iso))
    return clauses


def _ids_desde_banda(rule: WatchlistRule, *, hoy_iso: str | None = None) -> list[str]:
    """``id_externo`` de la regla cuya banda del Radar llega a ``banda_min``.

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

    El techo de :data:`MAX_CANDIDATAS_BANDA` es el mismo del conteo acotado del
    listado: por encima, lo que hace falta es afinar la regla.
    """
    from services.analytics.scoring import ScoringFilters, get_scoring

    candidatas = ids_que_casan(_rule_clauses(rule, hoy_iso=hoy_iso), limit=MAX_CANDIDATAS_BANDA)
    if not candidatas:
        return []

    minimo = ORDEN_BANDAS.index(rule.banda_min) if rule.banda_min else 0
    resultado = get_scoring(ScoringFilters(ids=candidatas, limit=len(candidatas)))
    return [
        oportunidad.id_externo
        for oportunidad in resultado.opportunities
        if oportunidad.band in ORDEN_BANDAS and ORDEN_BANDAS.index(oportunidad.band) >= minimo
    ]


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


def serie_semanal(rule: WatchlistRule, *, semanas: int = SEMANAS_PREVIEW) -> list[SemanaSerie]:
    """Coincidencias por semana de las últimas ``semanas``, antiguas primero.

    El total del preview dice cuántos expedientes casan **ahora mismo** entre
    los que siguen a tiempo, y no responde a la otra pregunta de quien crea una
    regla: «¿cuánto correo me va a llegar por semana?». La serie sí, y por eso
    cuenta también los que ya cerraron pero admitían oferta al publicarse.

    El recuento por semana lo hace Postgres (``db.repositories.watchlist_rules.
    weekly_match_counts``): traer una fila por coincidencia para contarlas aquí
    era un ``fetchall()`` sin techo justo en el caso para el que existe el
    preview —una regla amplia—. El ``iso_guard`` de las cláusulas deja fuera las
    filas legacy malformadas (v59), que es lo que permite castear la columna
    TEXT sin que una fecha en DD/MM/YYYY reviente la consulta.

    ADR-022: aquí se construyen las cláusulas; el SQL se ejecuta en ``db/``.
    """
    desde = (datetime.now(UTC) - timedelta(weeks=semanas)).date()
    # «En plazo» (cero días, lo que manda el Investigador) también se mide al
    # publicarse. shortcut: con más días de margen o con ventana de cierre el
    # criterio se sigue mirando contra las fechas de hoy y la serie cuenta de
    # menos; medirlo si esas reglas se usan.
    en_plazo = rule.plazo_min_dias == 0
    if en_plazo:
        rule = rule.model_copy(update={"plazo_min_dias": None})
    clauses = [
        *_clausulas_criterios(rule),
        *([licitaciones.c.fecha_limite >= licitaciones.c.fecha_publicacion] if en_plazo else []),
        # Lo que habría avisado **entonces**, no lo que sigue abierto hoy: con
        # el corte de `_rule_clauses`, las semanas viejas saldrían vacías.
        _sin_duplicadas(),
        or_(
            abierta_core(licitaciones.c.estado),
            licitaciones.c.fecha_limite >= licitaciones.c.fecha_publicacion,
        ),
        licitaciones.c.fecha_publicacion >= desde.isoformat(),
        licitaciones.c.fecha_publicacion < "3000",
    ]
    # El SQL agrupa por día (acotado por construcción); el lunes se calcula
    # aquí, que es aritmética y no necesita castear una columna TEXT.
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
    hoy = datetime.now(UTC).date()
    primer_lunes = hoy - timedelta(days=hoy.weekday() + 7 * (semanas - 1))
    serie: list[SemanaSerie] = []
    for i in range(semanas):
        lunes = (primer_lunes + timedelta(weeks=i)).isoformat()
        serie.append({"semana": lunes, "n": por_semana.get(lunes, 0)})
    return serie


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
        rule.cpv,
        rule.min_importe,
        rule.ccaa,
        rule.tecnologia,
        rule.organo_norm,
        rule.procedimiento.strip() if rule.procedimiento else None,
        rule.tipo_contrato,
        rule.banda_min,
        rule.plazo_min_dias,
        rule.max_importe,
        rule.provincia,
        rule.cierre_desde,
        rule.cierre_hasta,
    )


def list_matches(
    rule: WatchlistRule, *, limit: int = 50, hoy_iso: str | None = None
) -> list[dict[str, Any]]:
    """Matches de la regla (preview en vivo), más recientes primero."""
    clauses = _rule_clauses(rule, hoy_iso=hoy_iso)
    if rule.banda_min:
        # El filtro de banda no cabe en el WHERE (ver `_ids_desde_banda`), así
        # que se resuelve antes y entra como una pertenencia por id. Sigue
        # siendo el mismo predicado que cuenta `count_matches`.
        ids = _ids_desde_banda(rule, hoy_iso=hoy_iso)
        if not ids:
            return []
        clauses = [licitaciones.c.id_externo.in_(ids)]
    return listar_matches(clauses, _MATCH_COLS, limit=limit)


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
    reglas: Sequence[WatchlistRule] | None = None, *, hoy_iso: str | None = None
) -> list[str]:
    """``id_externo`` abiertos con plazo vigente que casan con alguna regla.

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
    un orden, y perderlo para todas por una regla rota sería peor.

    Un predicado repetido (la alerta por defecto, en cada usuario de la
    organización) se evalúa una sola vez: el resultado no depende de quién sea
    la regla.
    """
    if reglas is None:
        reglas = reglas_activas()
    vistos: dict[str, None] = {}
    evaluadas: set[tuple[object, ...]] = set()
    for regla in reglas:
        clave = clave_predicado_regla(regla)
        if clave in evaluadas:
            continue
        try:
            if regla.banda_min:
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
            continue
        evaluadas.add(clave)
        vistos.update(dict.fromkeys(ids))
    return list(vistos)


def matches_since(
    rule: WatchlistRule,
    since: str | None,
    *,
    limit: int = 50,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """Matches de la regla desde ``since`` que aún no se han notificado.

    ``since`` es una fecha ISO ``YYYY-MM-DD`` y el corte es **inclusivo**. Fue
    exclusivo (``>``) hasta el 2026-08-30 y esa desigualdad, combinada con una
    ventana que el job adelanta en cada evaluación, hacía que ninguna licitación
    publicada el día en que la regla se evaluaba pudiera notificarse jamás: el
    job quedaba mudo sin error, sin log y con sus tests en verde, porque todos
    sembraban días distintos. El razonamiento completo está en
    ``db.repositories.watchlist_rules``.

    ``user_id`` activa el anti-join contra las notificaciones ya escritas, que
    es lo que hace seguro el solape de ventanas. Sin él —vista previa, tests que
    no ejercen el job— la función es un listado con corte temporal y basta.
    """
    clauses = _rule_clauses(rule)
    if rule.banda_min:
        ids = _ids_desde_banda(rule)
        if not ids:
            return []
        clauses = [licitaciones.c.id_externo.in_(ids)]
    return matches_pendientes(
        clauses,
        _MATCH_COLS,
        desde=since,
        limit=limit,
        user_id=user_id,
    )
