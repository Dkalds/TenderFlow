"""Resolución de entidades: adjudicaciones → maestro de empresas.

Cadena de resolución por adjudicación sin ``empresa_id``:

1. UTE detectada (``parse_ute_members``) → empresa UTE propia (``es_ute=1``)
   con sus miembros resueltos/creados y registrados en ``ute_miembros``. Solo la
   identifican su nombre y un NIF de UTE; una ficha que no lo es no se reutiliza.
2. Match exacto por NIF normalizado → enlace automático.
3. Match exacto por nombre normalizado (alias) → enlace automático. Si además
   trae un NIF que no es el de la ficha, deciden las reglas de
   ``services.empresas_dudosas``: unir, o alta de una empresa propia.
4. Match fuzzy (difflib, umbral ``FUZZY_THRESHOLD``) → empresa propia, con la
   parecida anotada para poder unirlas después.
5. Sin match → alta de empresa nueva + enlace.

Lo que deciden 3 y 4 queda en ``empresa_review_queue`` ya resuelto
(``auto:<regla>``). Solo se encola pendiente lo que las reglas no pueden decidir
todavía (la candidata mezcla varias empresas) o, con ``EMPRESAS_DUDOSAS_AUTO``
apagado, todo lo dudoso.

Idempotente y reanudable: opera solo sobre filas con ``empresa_id IS NULL``
y salta las que tienen revisión pendiente. Sirve igual para el backfill
histórico (scripts/backfill_empresas.py) y para el hook post-ingesta.
"""

from __future__ import annotations

import difflib
import time
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

from rapidfuzz import fuzz, process

from config import settings
from db.database import get_cursor, set_cursor
from db.empresas import (
    AdjudicacionSinEmpresa,
    DecisionAutomatica,
    EmpresaCaches,
    add_aliases,
    add_ute_member,
    cargar_candidatas,
    create_empresa,
    en_transaccion,
    enqueue_review,
    fetch_unlinked,
    link_adjudicaciones,
    load_caches,
    pending_review_keys,
    registrar_decisiones,
    set_nif_canonico_if_null,
)
from observability.logging import get_logger
from services.empresas_dudosas import Decision, Fichas
from shared.normalization import (
    FUZZY_THRESHOLD,
    nif_de_relleno,
    nif_de_ute,
    nif_identificador,
    normalize_company,
    normalize_nif,
    parse_ute_members,
)

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)

# Presupuesto de pared por defecto para la resolución colgada de un hook
# post-ingesta. Los steps de conector del workflow diario tienen 5-10 min: la
# resolución se lleva como mucho estos 2 min, deja el cursor persistido y le
# cede el resto del step a dedupe, eventos de contrato y la señal de caché.
# Drenar un backlog grande no es trabajo del carril de ingesta sino de
# `.github/workflows/operaciones-datos.yml` (operacion `backfill-empresas`).
HOOK_TIME_BUDGET_S = 120.0


@dataclass
class ResolutionStats:
    linked_nif: int = 0
    linked_alias: int = 0
    created: int = 0
    queued_review: int = 0
    utes: int = 0
    skipped: int = 0
    fetched: int = 0
    last_id: int = 0  # cursor: máximo id de adjudicación visto en el lote
    #: Adjudicaciones cuyo NIF tenía forma española y control incorrecto: se
    #: resuelven solo por nombre, como si no trajeran NIF (2026-09-14).
    nif_invalido: int = 0
    #: Adjudicaciones con un NIF de relleno (``0``, ``N/A``…) o enmascarado
    #: (``*****0413**``): también se resuelven solo por nombre (2026-12-06).
    nif_relleno: int = 0
    #: Dudas que una regla resolvió al entrar, sin pasar por la cola.
    decididas: int = 0

    @property
    def processed(self) -> int:
        return self.linked_nif + self.linked_alias + self.created + self.utes

    def as_dict(self) -> dict[str, int]:
        return {k: v for k, v in asdict(self).items() if k not in ("fetched", "last_id")}


@dataclass
class _EscriturasDelLote:
    """Alias y enlaces de un lote, que se escriben juntos al final.

    Eran una sentencia por adjudicación cada uno. Medido el 2026-10-03 sobre el
    lote real de PSCP (5.000 filas, 4.904 por NIF exacto): 10.126 escrituras, una
    por viaje, frente a 2 s de CPU. Desde un runner de GitHub en EE. UU. —95 a
    150 ms por viaje a la BD de París— el lote tardaba 16 minutos o más: no cabía
    en los 10 del step de PSCP, el presupuesto de tiempo (que solo se mira entre
    lotes) no llegaba a actuar y el 91 % de las adjudicaciones de PSCP se quedaba
    sin enlazar.

    Ninguna sentencia del lote lee ``empresa_aliases`` ni
    ``adjudicaciones.empresa_id`` —las decisiones salen de los cachés en
    memoria—, así que aplazarlas no cambia el resultado. Lo que sí necesita su
    respuesta al momento (el id de una empresa nueva, si se fijó un NIF
    canónico) sigue yendo por separado: son decenas por lote, no miles.
    """

    #: ``(empresa_id, alias, nif_variante, fuente)``. Un dict y no una lista: la
    #: misma variante se ve muchas veces en un lote y basta escribirla una.
    alias: dict[tuple[int, str, str | None, str], None] = field(default_factory=dict)
    #: ``(empresa_id, adjudicacion_id)``.
    enlaces: list[tuple[int, int]] = field(default_factory=list)
    #: Lo que decidieron las reglas, para dejarlo consultable en la cola.
    decisiones: list[DecisionAutomatica] = field(default_factory=list)

    def anotar_alias(
        self, empresa_id: int, alias: str, *, nif_variante: str | None = None, fuente: str = ""
    ) -> None:
        self.alias.setdefault((empresa_id, alias, nif_variante, fuente))

    def anotar_enlace(self, adjudicacion_id: int, empresa_id: int) -> None:
        self.enlaces.append((empresa_id, adjudicacion_id))

    def volcar(self, conn: _PgConnAdapter) -> None:
        add_aliases(conn, list(self.alias))
        link_adjudicaciones(conn, self.enlaces)
        registrar_decisiones(conn, self.decisiones)


def _fuzzy_candidate(alias: str, caches: EmpresaCaches) -> tuple[int, float] | None:
    """Mejor alias existente por similitud, o None si no llega al umbral."""
    alias_length = len(alias)
    candidates = [
        candidate
        for length, aliases in caches.alias_by_length.items()
        if 2 * min(alias_length, length) / (alias_length + length) >= FUZZY_THRESHOLD
        for candidate in aliases
    ]
    # rapidfuzz solo descarta; decide difflib. Su ratio mide la subsecuencia común más
    # larga, que nunca es menor que los bloques de difflib: no se pierde ningún casamiento.
    plausibles = [
        candidate
        for candidate, _, _ in process.extract(
            alias, candidates, scorer=fuzz.ratio, score_cutoff=FUZZY_THRESHOLD * 100, limit=None
        )
    ]
    matches = difflib.get_close_matches(alias, plausibles, n=1, cutoff=FUZZY_THRESHOLD)
    if not matches:
        return None
    best = matches[0]
    score = difflib.SequenceMatcher(None, alias, best).ratio()
    return caches.alias[best], score


def _resolve_simple(
    conn: _PgConnAdapter,
    caches: EmpresaCaches,
    pending: set[tuple[str, str]],
    stats: ResolutionStats,
    escrituras: _EscriturasDelLote,
    fichas: Fichas,
    *,
    nombre: str,
    nif_norm: str | None,
    nif_enmascarado: str | None = None,
    alias: str,
    en_cola: tuple[str, str],
    es_pyme: int | None,
    fuente: str,
    fuzzy: bool,
) -> int | None:
    """Resuelve una empresa individual (no-UTE). Devuelve empresa_id o None (en revisión).

    ``nif_norm`` es una clave; ``nif_enmascarado``, solo un indicio que se compara
    con el de la ficha que ya tiene ese nombre. ``en_cola`` es la clave de la cola.
    """
    # 2. NIF exacto
    if nif_norm and nif_norm in caches.nif:
        empresa_id = caches.nif[nif_norm]
        if nif_norm in caches.nif_por_corregir:
            caches.nif_por_corregir.discard(nif_norm)
            set_nif_canonico_if_null(conn, empresa_id, nif_norm)
        escrituras.anotar_alias(empresa_id, alias, nif_variante=nif_norm, fuente=fuente)
        caches.anotar_alias(alias, empresa_id)
        fichas.anotar(empresa_id, nombre, alias, nif_norm)
        stats.linked_nif += 1
        return empresa_id

    indicio = nif_norm or nif_enmascarado
    automatico = settings.EMPRESAS_DUDOSAS_AUTO
    # Quien trae un NIF que no es de UTE no es la UTE que comparte su nombre, salvo
    # que una persona las uniera.
    titular = caches.alias.get(alias)
    ute_ajena = (
        titular in caches.utes
        and indicio is not None
        and not nif_de_ute(indicio)
        and (titular, indicio) not in caches.unidas_por_persona
    )

    def encolar(candidata: int, score: float) -> None:
        if en_cola not in pending:
            enqueue_review(
                conn,
                nombre_original=nombre,
                alias_normalizado=alias,
                nif=en_cola[1] or None,
                candidato_empresa_id=candidata,
                score=score,
            )
            pending.add(en_cola)
            stats.queued_review += 1

    def registrar(candidata: int, score: float, decision: Decision, resuelta: int) -> None:
        escrituras.decisiones.append(
            DecisionAutomatica(
                nombre, alias, indicio, candidata, score, decision.unir, decision.regla, resuelta
            )
        )
        stats.decididas += 1

    #: La ficha de la que se separa la empresa nueva, si la hay, y su similitud.
    separada_de: tuple[int, float, Decision] | None = None

    # 3. Alias exacto
    if titular is not None and not ute_ajena:
        # shortcut: sin NIF no se elige entre homónimas y puede tocar una ficha que
        # solo tiene el nombre de alias; cargarlas también si se ven contratos así.
        elegida = fichas.elegir(nombre, alias, indicio) if indicio else None
        empresa_id, decision = elegida or (titular, Decision(True, "sin_nif"))
        dudosa = (
            decision is None or not decision.unir or decision.regla not in ("sin_nif", "mismo_nif")
        )
        if nif_norm and dudosa and (decision is None or not automatico):
            encolar(empresa_id, 1.0)
            return None
        if decision is not None and not decision.unir and automatico:
            separada_de = (empresa_id, 1.0, decision)
        else:
            # Aquí cae también el enmascarado cuya candidata mezcla empresas: se
            # enlaza por nombre, y al separar la ficha se irá con el suyo.
            escrituras.anotar_alias(empresa_id, alias, nif_variante=indicio, fuente=fuente)
            fichas.anotar(empresa_id, nombre, alias, indicio)
            if (
                nif_norm
                and not caches.nif_canonico.get(empresa_id)
                and set_nif_canonico_if_null(conn, empresa_id, nif_norm)
            ):
                caches.nif_canonico[empresa_id] = nif_norm
                caches.nif[nif_norm] = empresa_id
                if nif_de_ute(nif_norm):
                    caches.utes.add(empresa_id)
                    caches.anotar_alias(alias, empresa_id)
            elif nif_norm in caches.nif_por_corregir:
                caches.nif[nif_norm] = empresa_id
            if decision is not None and dudosa and automatico:
                registrar(empresa_id, 1.0, decision, empresa_id)
            stats.linked_alias += 1
            return empresa_id

    # 4. Fuzzy: nombre parecido pero no igual → nunca se une solo
    elif fuzzy and titular is None and (parecida := _fuzzy_candidate(alias, caches)) is not None:
        if not automatico:
            encolar(*parecida)
            return None
        separada_de = (*parecida, Decision(False, "nombre_distinto"))

    # 5. Empresa nueva. El NIF que guarda una UTE se le quita antes: es único.
    por_corregir = nif_norm in caches.nif_por_corregir
    empresa_id = create_empresa(
        conn,
        nombre_canonico=nombre.strip(),
        nif_canonico=None if por_corregir else nif_norm,
        es_pyme=es_pyme,
    )
    if nif_norm and por_corregir:
        set_nif_canonico_if_null(conn, empresa_id, nif_norm)
    escrituras.anotar_alias(empresa_id, alias, nif_variante=indicio, fuente=fuente)
    if nif_de_ute(nif_norm):
        caches.utes.add(empresa_id)
    caches.anotar_alias(alias, empresa_id)
    fichas.anotar(empresa_id, nombre, alias, indicio)
    caches.nif_canonico[empresa_id] = nif_norm
    if nif_norm:
        caches.nif[nif_norm] = empresa_id
    if separada_de is not None:
        registrar(*separada_de, empresa_id)
    stats.created += 1
    return empresa_id


def _resolve_ute(
    conn: _PgConnAdapter,
    caches: EmpresaCaches,
    stats: ResolutionStats,
    escrituras: _EscriturasDelLote,
    *,
    nombre: str,
    nif_norm: str | None,
    alias: str,
    members: list[str],
    fuente: str,
) -> int:
    """Resuelve una UTE: entidad propia + miembros en ute_miembros.

    Solo se reutiliza una ficha que ya sea UTE. La fuente publica a veces la UTE con
    el NIF de un socio o de otra empresa: ese NIF no la identifica ni se le guarda.
    """
    nif_propio = nif_norm if nif_de_ute(nif_norm) else None
    ute_id = caches.alias_ute.get(alias)
    if ute_id is None and nif_propio and caches.nif.get(nif_propio) in caches.utes:
        ute_id = caches.nif[nif_propio]
    if ute_id is None:
        ute_id = create_empresa(
            conn, nombre_canonico=nombre.strip(), nif_canonico=nif_propio, es_ute=True
        )
        caches.utes.add(ute_id)
        caches.nif_canonico[ute_id] = nif_propio
        if nif_propio:
            caches.nif[nif_propio] = ute_id
    caches.anotar_alias(alias, ute_id)
    escrituras.anotar_alias(ute_id, alias, nif_variante=nif_propio, fuente=fuente)

    for member_alias in members:
        # Los miembros llegan ya normalizados desde parse_ute_members y sin
        # NIF propio; alta directa sin fuzzy para no inflar la cola de revisión.
        member_id = caches.alias.get(member_alias)
        if member_id is None or member_id in caches.utes:
            member_id = create_empresa(conn, nombre_canonico=member_alias)
            escrituras.anotar_alias(member_id, member_alias, fuente=f"{fuente}:ute_member")
            caches.anotar_alias(member_alias, member_id)
            caches.nif_canonico[member_id] = None
        add_ute_member(conn, ute_id, member_id)
    stats.utes += 1
    return ute_id


def _nombres_por_contrastar(rows: list[AdjudicacionSinEmpresa], caches: EmpresaCaches) -> set[str]:
    """Nombres del lote que ya tienen ficha y llegan con un NIF que ella no conoce."""
    alias_y_nif = ((normalize_company(r.get("nombre")), normalize_nif(r.get("nif"))) for r in rows)
    return {
        alias
        for alias, nif in alias_y_nif
        if nif and nif not in caches.nif and alias in caches.alias
    }


def resolve_unlinked_adjudicaciones(
    batch_size: int = 5000,
    *,
    fuente: str = "placsp",
    fuzzy: bool = True,
    after_id: int = 0,
    scope_fuente: str | None = None,
) -> ResolutionStats:
    """Procesa un lote de adjudicaciones sin empresa_id. Devuelve estadísticas.

    Llamar en bucle (backfill) o una vez tras la ingesta (hook). Cada lote
    corre en una única transacción, y sus alias y enlaces se escriben juntos al
    final (:class:`_EscriturasDelLote`): los viajes a la BD de un lote no crecen
    con sus filas.

    ``fuente`` y ``scope_fuente`` son ejes independientes y deliberadamente
    distintos: el primero es la ETIQUETA de procedencia que se graba en
    ``empresa_aliases.fuente``, el segundo ACOTA qué adjudicaciones entran en
    el lote. Confundirlos fue el bug de 2026-08: el hook pasaba ``fuente`` con
    la intención de acotar, pero ``fetch_unlinked`` lo ignoraba y barría la
    tabla entera. Se mantienen separados para que un backfill pueda etiquetar
    los aliases de una forma y recorrer otra cosa.
    """
    stats = ResolutionStats(last_id=after_id)
    escrituras = _EscriturasDelLote()

    def _resolver_lote(conn: _PgConnAdapter) -> None:
        caches = load_caches(conn)
        pending = pending_review_keys(conn)
        rows = fetch_unlinked(conn, batch_size, after_id, fuente=scope_fuente)
        stats.fetched = len(rows)
        fichas = Fichas(cargar_candidatas(conn, alias=_nombres_por_contrastar(rows, caches)))
        for row in rows:
            stats.last_id = max(stats.last_id, int(row["id"]))
            nombre = (row.get("nombre") or "").strip()
            alias = normalize_company(nombre)
            visto = normalize_nif(row.get("nif"))
            nif_norm = nif_identificador(visto)
            nif_enmascarado = visto if visto and "*" in visto else None
            if nif_de_relleno(visto):
                # `0` o `*****0413**` no son de nadie: casar por ellos juntaba
                # decenas de licitadores distintos en una sola empresa.
                stats.nif_relleno += 1
            elif visto and nif_norm is None:
                # Un CIF con la letra de control mal no es una clave: casar por
                # él uniría dos erratas o crearía una empresa inexistente. Se
                # resuelve por nombre y se cuenta, para que el dato de origen
                # pueda corregirse en vez de propagarse al maestro.
                stats.nif_invalido += 1
            if not alias:
                if nif_norm and nif_norm in caches.nif:
                    escrituras.anotar_enlace(int(row["id"]), caches.nif[nif_norm])
                    stats.linked_nif += 1
                    continue
                stats.skipped += 1
                continue
            # La cola guarda el NIF como `nif_normalizado`, que es con lo que casa.
            en_cola = (alias, visto if visto and nif_norm else "")
            if en_cola in pending:
                stats.skipped += 1
                continue

            members = parse_ute_members(nombre)
            empresa_id: int | None
            if members:
                empresa_id = _resolve_ute(
                    conn,
                    caches,
                    stats,
                    escrituras,
                    nombre=nombre,
                    nif_norm=nif_norm,
                    alias=alias,
                    members=members,
                    fuente=fuente,
                )
            else:
                empresa_id = _resolve_simple(
                    conn,
                    caches,
                    pending,
                    stats,
                    escrituras,
                    fichas,
                    nombre=nombre,
                    nif_norm=nif_norm,
                    nif_enmascarado=nif_enmascarado,
                    alias=alias,
                    en_cola=en_cola,
                    es_pyme=row.get("es_pyme"),
                    fuente=fuente,
                    fuzzy=fuzzy,
                )
            if empresa_id is not None:
                escrituras.anotar_enlace(int(row["id"]), empresa_id)
        escrituras.volcar(conn)

    en_transaccion(_resolver_lote)

    if stats.processed or stats.queued_review:
        log.info("entity_resolution_batch", **stats.as_dict())
    return stats


def _cursor_source(scope_fuente: str | None) -> str:
    """Nombre en ``ingestion_cursors`` del cursor de resolución de un ámbito.

    Mismo patrón que ``dedupe_{fuente}`` (services/dedupe.py:121): un cursor
    por ámbito, para que el avance de una fuente no arrastre el de otra.
    """
    return f"entity_resolution_{scope_fuente or 'all'}"


def _resume_from(cursor_source: str) -> int:
    """Último id resuelto y persistido, o 0. Degrada a 0 si el valor no es un id.

    Un cursor corrupto no debe tumbar la resolución: peor que empezar de cero
    es dejar de resolver en silencio.
    """
    raw = (get_cursor(cursor_source) or {}).get("last_entry_id")
    if raw is None:
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        log.warning("entity_resolution_cursor_invalid", source=cursor_source, value=str(raw))
        return 0


def reset_resolution_cursor(scope_fuente: str | None = None) -> None:
    """Devuelve el cursor de un ámbito al principio de la tabla.

    Para volver a mirar las filas que quedaron por debajo del cursor: las que
    salieron ``skipped`` (sin alias, o con revisión pendiente en su momento) no
    se reintentan mientras el cursor esté por delante de ellas. Tras resolver
    la cola de revisión, un backfill con el cursor reseteado las recupera.
    """
    set_cursor(_cursor_source(scope_fuente), last_entry_id=None)


def resolve_all_unlinked(
    batch_size: int = 5000,
    *,
    fuente: str = "placsp",
    fuzzy: bool = True,
    scope_fuente: str | None = None,
    resume: bool = False,
    time_budget_s: float | None = None,
) -> ResolutionStats:
    """Itera lotes hasta agotar las adjudicaciones resolubles (backfill).

    ``scope_fuente`` acota el recorrido a una fuente (ver ``fetch_unlinked``);
    ``None`` recorre la tabla entera.

    ``resume=True`` lee y persiste el cursor en ``ingestion_cursors``
    (``last_entry_id`` = último id de adjudicación procesado), igual que
    ``contract_events`` (services/contract_events.py:200). Sin él cada llamada
    arranca en 0 y vuelve a recorrer el prefijo de filas irresolubles -- las
    que salen como ``skipped`` por no tener alias o estar en cola de revisión,
    ~59 % de cada lote en producción. Ese prefijo no se vacía nunca y crece,
    así que el trabajo útil por ejecución tendía a cero.

    ``time_budget_s`` acota el tiempo de pared: al agotarse corta tras el lote
    en curso, dejando el cursor persistido. Es lo que permite colgar esto de un
    step con timeout sin que lo mate a mitad -- se avanza lo que se pueda y la
    siguiente ejecución sigue desde ahí. Siempre se ejecuta al menos un lote,
    así que el progreso nunca es nulo (``time_budget_s=0`` = exactamente uno).
    """
    total = ResolutionStats()
    cursor_source = _cursor_source(scope_fuente)
    cursor = _resume_from(cursor_source) if resume else 0
    started = time.monotonic()
    while True:
        batch = resolve_unlinked_adjudicaciones(
            batch_size,
            fuente=fuente,
            fuzzy=fuzzy,
            after_id=cursor,
            scope_fuente=scope_fuente,
        )
        for campo, valor in batch.as_dict().items():
            setattr(total, campo, getattr(total, campo) + valor)
        total.fetched += batch.fetched
        if batch.fetched == 0:
            break
        cursor = batch.last_id
        total.last_id = cursor
        if resume:
            set_cursor(cursor_source, last_entry_id=str(cursor))
        if time_budget_s is not None and time.monotonic() - started >= time_budget_s:
            log.info(
                "entity_resolution_budget_exhausted",
                scope=scope_fuente or "all",
                last_id=cursor,
                fetched=total.fetched,
            )
            break
    return total
