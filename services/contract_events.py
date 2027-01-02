"""Eventos de contrato derivados de ``licitaciones_history`` (Fase 4).

``licitaciones_history`` guarda, por cada cambio detectado en el upsert, un
snapshot del estado *anterior* y la lista ``changed_fields``. Este módulo
convierte esos diffs en eventos tipados del ciclo de vida del contrato:

- ``estado`` → ADJ: **adjudicacion** · RES: **formalizacion** ·
  ANUL: **anulacion** · resto: **cambio_estado**
- ``importe`` → **modificacion** con ``importe_delta``
- ``fecha_fin`` / ``duracion_*`` → **prorroga** si extiende, **modificacion**
  si recorta; un plazo que pasa de vacío a tener valor no es evento

El valor "después" de un cambio es el snapshot del siguiente registro de
historial de la misma licitación (cada snapshot es el estado previo al
cambio siguiente) o, para el último cambio, la fila actual.

Incremental e idempotente: cursor en ``ingestion_cursors``
(source='contract_events', last_entry_id = último history_id procesado) +
índice único sobre (history_id, tipo, campo).

El SQL —lectura del historial, escritura de eventos, la transacción del lote,
y las lecturas de la línea de tiempo y del feed que sirve ``GET /eventos``—
vive en ``db/contrato_eventos.py`` (ADR-022); aquí queda la clasificación.

Nota: las renovaciones (Fase 2) no necesitan estos eventos para reflejar
prórrogas — la fila actual de licitaciones ya contiene la fecha_fin
extendida. Los eventos aportan el *cuándo y cuánto* del cambio.

**Alertas de expediente seguido (S4.5).** El mismo recorrido emite además un
evento ``licitacion.cambiada`` en el outbox cuando el expediente que cambió lo
sigue alguien: está en los favoritos de un usuario o es una oportunidad abierta
de alguna organización. Se hace aquí, dentro de ``derive_new_events``, y no en
un productor aparte, por dos razones que son la misma: este bucle **ya** tiene
el cursor de ``ingestion_cursors`` que evita releer el historial entero, y
**ya** compara antes/después con ``values_equal``, que es lo que impide que una
re-ingesta sin cambio real genere un aviso. Un segundo productor habría tenido
que duplicar las dos cosas y habrían divergido.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, SupportsFloat

from pydantic import BaseModel

from db.contrato_eventos import (
    EventoContratoPendiente,
    contar_historial_pendiente,
    en_transaccion,
    estados_actuales,
    historial_pendiente,
    insertar_eventos,
    siguientes_snapshots_post_lote,
)
from db.database import get_cursor, set_cursor
from db.events import append_domain_event, seguidores_de_licitaciones
from db.repositories.resultados import motivos_de_expedientes
from observability.errores import ContadorDeErrores
from observability.logging import get_logger
from observability.runtime_metrics import scraper_conector_errores_total
from services.avisos import (
    aviso_de_cierre,
    aviso_generico,
    clasificar_cambio,
    destino_por_organizacion,
    rellena_un_hueco,
)
from shared.dates import instante_de_plazo
from shared.duracion import DIAS_POR_MES, meses_de
from shared.numeric import FLOAT_REL_TOL_HISTORIAL, values_equal

if TYPE_CHECKING:
    # Solo la anotación de la conexión que `en_transaccion` presta al lote.
    from db.connection import _PgConnAdapter
    from db.events import Seguidor

log = get_logger(__name__)
_contar_error = ContadorDeErrores("scraper_conector", scraper_conector_errores_total)
#: El mismo paso con el que la ingesta cuenta un fallo de este módulo entero.
_PASO = "eventos_contrato"


# ---------------------------------------------------------------------------
# DTOs — respuesta tipada de GET /eventos (el feed reciente, no la timeline
# por licitación, que sigue siendo dict[str, Any] de forma variable por UNION).
# ---------------------------------------------------------------------------


class EventoFeedItem(BaseModel):
    """Un evento del feed reciente de movimientos de contrato."""

    licitacion_id: str
    tipo: str
    fecha: str | None = None
    detalle: str | None = None
    importe_delta: float | None = None
    titulo: str | None = None
    organo_contratacion: str | None = None
    fuente: str | None = None


class EventosPorTipo(BaseModel):
    """Movimientos de un tipo en la ventana del feed."""

    tipo: str
    n: int


class EventosFeedResult(BaseModel):
    """Respuesta de ``GET /eventos``.

    ``por_tipo`` cuenta **todos** los movimientos de la ventana y el ámbito, por
    tipo y de mayor a menor; ``items`` es solo la página más reciente, con su
    ``limit``. El reparto sale de la misma cláusula que la lista
    (``db.contrato_eventos._filtro_eventos``), así que ``total`` —la suma de ``por_tipo``— es el
    total del que ``items`` es una muestra.
    """

    items: list[EventoFeedItem] = []
    dias: int = 30
    por_tipo: list[EventosPorTipo] = []
    total: int = 0


_CURSOR_SOURCE = "contract_events"

#: Tope de una llamada: corre dentro del step de cada conector (5-10 min), que ya
#: reparte casi todo en otros topes. Un lote de 1.000 filas tarda unos 2 s.
PRESUPUESTO_EVENTOS_S = 30.0

_ESTADO_EVENTO = {
    "ADJ": "adjudicacion",
    "ADJUDICADA": "adjudicacion",
    "RES": "formalizacion",
    "ANUL": "anulacion",
}

# Campos de historial que generan evento (titulo/descripcion son ruido editorial)
_CAMPOS_EVENTO = ("estado", "importe", "fecha_fin", "duracion_valor", "duracion_unidad")

#: Campos cuyo cambio se avisa a quien sigue el expediente (S4.5).
#:
#: Es un superconjunto de :data:`_CAMPOS_EVENTO` con ``fecha_limite``, ``cpv``
#: y ``url``: al seguidor de un expediente le importa sobre todo que le hayan
#: movido el plazo, que es justo el campo que NO genera evento de contrato
#: (mover el plazo no modifica el contrato, modifica la oportunidad). Siguen
#: fuera ``titulo`` y ``descripcion`` por lo mismo que arriba — un retoque de
#: redacción no es una novedad.
_CAMPOS_SEGUIDOS = (
    "estado",
    "importe",
    "fecha_limite",
    "fecha_fin",
    "duracion_valor",
    "duracion_unidad",
    "cpv",
    "url",
)


def _cambios_seguidos_reales(
    antes: Mapping[str, object],
    despues: Mapping[str, object],
    changed: list[str],
) -> dict[str, dict[str, object]]:
    """Campos de :data:`_CAMPOS_SEGUIDOS` cuyo valor cambió de verdad."""
    valores: dict[str, dict[str, object]] = {}
    for campo in changed:
        if campo not in _CAMPOS_SEGUIDOS or rellena_un_hueco(campo, antes):
            continue
        valor_antes = antes.get(campo)
        valor_despues = despues.get(campo)
        if _mismo_valor(campo, valor_antes, valor_despues):
            continue
        valores[campo] = {"antes": valor_antes, "despues": valor_despues}
    return valores


def _mismo_valor(campo: str, antes: object, despues: object) -> bool:
    try:
        if (
            campo == "fecha_limite"
            and (instante := instante_de_plazo(antes))
            and instante == instante_de_plazo(despues)
        ):
            return True
        return values_equal(antes, despues, rel_tol=FLOAT_REL_TOL_HISTORIAL)
    except Exception:
        # Ante la duda se avisa: el historial ya dice que el campo cambió.
        _contar_error(_PASO)
        log.warning("contract_events_comparacion_fallida", campo=campo, exc_info=True)
        return False


def _emitir_cambio_seguido(
    conn: _PgConnAdapter,
    *,
    id_externo: str,
    history_id: int,
    antes: dict[str, Any],
    despues: dict[str, Any],
    changed: list[str],
    seguidores: Sequence[Seguidor],
    admite_empresas: bool,
) -> bool:
    """Escribe ``licitacion.cambiada`` si el expediente lo sigue alguien.

    Devuelve ``True`` si emitió. Tres cortes, y los tres importan:

    1. Sin seguidores, no hay evento: es el caso del 99% de las filas de
       historial. Quien llama los trae ya consultados para todo el lote.
    2. Sin campos con cambio **real** (``values_equal``), no hay evento: una
       re-ingesta que reescribe los mismos valores no despierta a nadie.
    3. El evento va en la transacción del cursor (``conn``): si la pasada se
       revierte, el aviso se va con ella. Es el outbox, no un efecto lateral.

    Se escribe **un evento por organización**, con ``organization_id`` y solo
    los seguidores de esa organización: el webhook de una organización no
    puede enterarse de quién sigue qué en las demás.
    """
    if not seguidores:
        return False
    valores = _cambios_seguidos_reales(antes, despues, changed)
    if not valores:
        return False

    destinos = destino_por_organizacion(seguidores)
    if not destinos:
        return False

    # F5.3: el cambio sale con nombre. La clasificación es la misma función
    # pura que usa «desde tu última visita», así que la campana, el digest y
    # Mi Watchlist llaman igual a lo mismo. Se clasifica sobre los campos con
    # cambio real (`valores`), no sobre `changed`, para que un campo que la
    # fuente reescribió con el mismo valor no gane el titular.
    try:
        aviso = clasificar_cambio(
            antes, {**despues, "admite_empresas": admite_empresas}, sorted(valores)
        )
    except Exception:
        # Sin titular propio, pero avisado: el lote lleva los expedientes que
        # siguen todas las organizaciones y no puede pararse en uno.
        _contar_error(_PASO)
        log.warning("contract_events_aviso_sin_clasificar", id_externo=id_externo, exc_info=True)
        aviso = aviso_generico(valores)
    # Un evento por organización, con solo sus seguidores (como
    # `services/avisos_outbox`). Con uno solo y sin dueño, el webhook de cada
    # organización recibía los seguidores de todas las demás.
    for organization_id, destino in destinos.items():
        append_domain_event(
            "licitacion.cambiada",
            id_externo,
            "licitacion",
            {
                "id_externo": id_externo,
                "licitacion_id": id_externo,
                "titulo": despues.get("titulo") or antes.get("titulo"),
                "changed_fields": sorted(valores),
                "valores": valores,
                "history_id": history_id,
                "subtipo": aviso.subtipo,
                "aviso_titulo": aviso.titulo,
                "aviso_detalle": aviso.detalle,
                **destino,
            },
            organization_id=organization_id,
            conn=conn,
        )
    return True


def _como_float(valor: object) -> float | None:
    """Convierte un valor de snapshot a ``float``, o ``None`` si no es numérico."""
    if isinstance(valor, bool) or not isinstance(valor, SupportsFloat | str):
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _clasificar_estado(
    antes: object, despues: object, resultado: object
) -> tuple[str, float | None, str]:
    """Clasifica un cambio del campo ``estado``; ``resultado``, el de ``clasificar_cambio``."""
    tipo = _ESTADO_EVENTO.get(str(despues or "").upper(), "cambio_estado")
    if resultado and tipo != "anulacion":
        tipo = "cambio_estado"
    aviso = aviso_de_cierre(antes, despues, resultado)
    return tipo, None, aviso.titulo if aviso else f"estado {antes or '—'} → {despues or '—'}"


def _clasificar_importe(antes: object, despues: object) -> tuple[str, float | None, str] | None:
    """Clasifica un cambio del campo ``importe`` con su delta."""
    valor_antes = _como_float(antes)
    valor_despues = _como_float(despues)
    if valor_antes is None or valor_despues is None:
        return None
    delta = valor_despues - valor_antes
    if not delta:
        return None
    return "modificacion", delta, f"importe {antes} → {despues}"


def _unidad_estado(estado: Mapping[str, object] | None) -> str | None:
    raw = (estado or {}).get("duracion_unidad")
    return str(raw) if raw is not None else None


def _clasificar_duracion(
    campo: str,
    antes: object,
    despues: object,
    *,
    antes_estado: Mapping[str, object] | None = None,
    despues_estado: Mapping[str, object] | None = None,
) -> tuple[str, float | None, str] | None:
    """Clasifica cambios de plazo (``fecha_fin``, ``duracion_valor``, ``duracion_unidad``)."""
    if antes in (None, ""):
        # Un plazo que llega por primera vez no amplía ni recorta el contrato.
        return None
    if campo == "fecha_fin":
        if not despues:
            return None
        tipo = "prorroga" if str(despues) > str(antes) else "modificacion"
        return tipo, None, f"fecha_fin {antes or '—'} → {despues}"
    if despues is None:
        return None
    meses_antes = meses_de((antes_estado or {}).get("duracion_valor"), _unidad_estado(antes_estado))
    meses_despues = meses_de(
        (despues_estado or {}).get("duracion_valor"), _unidad_estado(despues_estado)
    )
    if meses_antes is not None and meses_despues is not None:
        # Menos de un día de diferencia es la misma duración en otra unidad
        # (12 meses → 1 año, 365 días → 1 año), no un cambio de contrato.
        if abs(meses_despues - meses_antes) < 1 / DIAS_POR_MES:
            return None
        tipo = "prorroga" if meses_despues > meses_antes else "modificacion"
    elif campo == "duracion_valor":
        num_antes = _como_float(antes)
        num_despues = _como_float(despues)
        extiende = num_antes is not None and num_despues is not None and num_despues > num_antes
        tipo = "prorroga" if extiende else "modificacion"
    else:
        tipo = "modificacion"
    return tipo, None, f"{campo} {antes or '—'} → {despues}"


def _classify(
    campo: str,
    antes: Any,
    despues: Any,
    *,
    antes_estado: Mapping[str, Any] | None = None,
    despues_estado: Mapping[str, Any] | None = None,
) -> tuple[str, float | None, str] | None:
    """Devuelve (tipo, importe_delta, detalle) o None si el cambio no es evento.

    ``antes_estado`` y ``despues_estado`` son las filas completas: una duración
    solo se compara con su unidad (24 meses → 3 años amplía, aunque el número baje).
    """
    # Con la tolerancia del historial y no `==`: un snapshot escrito cuando
    # `importe` era `real` (hasta v156) difiere del valor actual sólo por el
    # redondeo a float4, sin que nadie haya modificado el contrato. Esto protege
    # de las filas de historial basura escritas antes del fix en db/upsert.py
    # (ver shared/numeric.py): siguen en la tabla y el cursor las procesará.
    if values_equal(antes, despues, rel_tol=FLOAT_REL_TOL_HISTORIAL):
        return None
    if campo == "estado":
        return _clasificar_estado(antes, despues, (despues_estado or {}).get("resultado"))
    if campo == "importe":
        return _clasificar_importe(antes, despues)
    if campo in ("fecha_fin", "duracion_valor", "duracion_unidad"):
        return _clasificar_duracion(
            campo,
            antes,
            despues,
            antes_estado=antes_estado,
            despues_estado=despues_estado,
        )
    return None


def _resolver_estados_posteriores(
    conn: _PgConnAdapter,
    rows: list[Mapping[str, object]],
    snapshots: list[dict[str, object] | None],
    siguiente: list[int | None],
) -> list[dict[str, object] | None]:
    """Resuelve el estado «después» de cada fila en bloque (lote → post-lote → actual)."""
    ultimos_por_expediente: dict[str, int] = {}
    for i, row in enumerate(rows):
        if snapshots[i] is not None and siguiente[i] is None:
            ultimos_por_expediente[str(row["id_externo"])] = int(str(row["id"]))

    post_lote = siguientes_snapshots_post_lote(conn, ultimos_por_expediente)

    parciales: list[dict[str, object] | None] = [None] * len(rows)
    ids_actuales: list[str] = []
    for i, row in enumerate(rows):
        if snapshots[i] is None:
            continue
        j = siguiente[i]
        ext_id = str(row["id_externo"])
        despues = snapshots[j] if j is not None else post_lote.get(ext_id)
        if despues is not None:
            parciales[i] = despues
        else:
            ids_actuales.append(ext_id)

    actuales = estados_actuales(conn, ids_actuales) if ids_actuales else {}

    for i, row in enumerate(rows):
        if snapshots[i] is not None and parciales[i] is None:
            parciales[i] = actuales.get(str(row["id_externo"]))
    return parciales


def derive_new_events(
    batch_size: int = 1000, *, presupuesto_s: float = PRESUPUESTO_EVENTOS_S
) -> int:
    """Deriva eventos de las filas de historial aún no procesadas.

    Devuelve el número de eventos insertados. Pensado para ejecutarse tras
    cada ingesta (fail-open en los llamadores) o manualmente para backfill.

    Vacía la cola por lotes, cada uno en su transacción: una reingesta deja miles
    de filas y el aviso de un cambio real espera detrás. Pasado *presupuesto_s* no
    empieza otro lote; el resto queda para la llamada siguiente y
    ``contract_events_pendientes`` dice en el log cuántas filas son.
    """
    fin = time.monotonic() + presupuesto_s
    total = 0
    while True:
        inserted, lleno_hasta = _derivar_siguiente_lote(batch_size)
        total += inserted
        if lleno_hasta is None:
            return total
        if time.monotonic() >= fin:
            break
    if pendientes := contar_historial_pendiente(lleno_hasta):
        log.warning(
            "contract_events_pendientes", pendientes=pendientes, hasta_history_id=lleno_hasta
        )
    return total


def _derivar_siguiente_lote(batch_size: int) -> tuple[int, int | None]:
    """Procesa un lote desde el cursor: eventos insertados y, si se llenó, su último id."""
    cursor = get_cursor(_CURSOR_SOURCE)
    last_id = int((cursor or {}).get("last_entry_id") or 0)

    # El lote entero —eventos y avisos del outbox— va en una transacción, que
    # abre `db/` (ADR-022); el cursor avanza después, solo si hubo commit. Lo que
    # falla al clasificar una fila se cuenta y no lo revierte; lo que falla al
    # leer o escribir, sí.
    def _derivar_lote(c: _PgConnAdapter) -> tuple[int, int, int, int] | None:
        rows = historial_pendiente(c, last_id, batch_size)
        if not rows:
            return None

        avisados = 0
        max_id = last_id
        # Snapshot parseado de cada fila (``None`` si no parsea), una sola vez,
        # y el índice de la siguiente fila de la misma licitación dentro del
        # lote, en una pasada hacia atrás. Antes cada fila recorría (y copiaba)
        # el resto del lote buscando su siguiente: cuadrático con 1000 filas.
        snapshots: list[dict[str, object] | None] = []
        for row in rows:
            try:
                parsed = json.loads(row["snapshot_json"])
                snapshots.append(parsed if isinstance(parsed, dict) else None)
            except (TypeError, ValueError):
                snapshots.append(None)
        siguiente: list[int | None] = [None] * len(rows)
        ultima_vista: dict[str, int] = {}
        for i in range(len(rows) - 1, -1, -1):
            clave = str(rows[i]["id_externo"])
            siguiente[i] = ultima_vista.get(clave)
            ultima_vista[clave] = i

        despues_por_fila = _resolver_estados_posteriores(
            c,
            list(rows),
            snapshots,
            siguiente,
        )

        campos_por_fila = [
            [f.strip() for f in (row["changed_fields"] or "").split(",")] for row in rows
        ]
        # Una sola consulta de seguidores para el lote, y solo por los
        # expedientes con cambio real: por fila, cada una era un viaje a la
        # base con la transacción abierta.
        seguidores = seguidores_de_licitaciones(
            {
                str(row["id_externo"])
                for row, antes, despues, campos in zip(
                    rows, snapshots, despues_por_fila, campos_por_fila, strict=True
                )
                if antes is not None
                and despues is not None
                and _cambios_seguidos_reales(antes, despues, campos)
            }
        )
        # «Resuelta» lo es también la desierta: sin esto se contaba como formalizada.
        resultados = motivos_de_expedientes(
            {
                str(row["id_externo"])
                for row, campos in zip(rows, campos_por_fila, strict=True)
                if "estado" in campos
            }
        )
        eventos_pendientes: list[EventoContratoPendiente] = []

        for i, row in enumerate(rows):
            max_id = max(max_id, int(row["id"]))
            snapshot = snapshots[i]
            despues_state = despues_por_fila[i]
            if snapshot is None or despues_state is None:
                continue

            ext_id = str(row["id_externo"])
            changed = campos_por_fila[i]
            if ext_id in resultados:
                despues_state = {**despues_state, "resultado": resultados[ext_id]}
            if _emitir_cambio_seguido(
                c,
                id_externo=ext_id,
                history_id=int(row["id"]),
                antes=snapshot,
                despues=despues_state,
                changed=changed,
                seguidores=seguidores.get(ext_id, []),
                admite_empresas=row["admite_empresas"],
            ):
                avisados += 1
            for campo in changed:
                if campo not in _CAMPOS_EVENTO:
                    continue
                if campo == "duracion_unidad" and "duracion_valor" in changed:
                    # `_classify` compara la duración entera (valor y unidad):
                    # el cambio de los dos campos es un solo evento, no dos.
                    continue
                try:
                    evento = _classify(
                        campo,
                        snapshot.get(campo),
                        despues_state.get(campo),
                        antes_estado=snapshot,
                        despues_estado=despues_state,
                    )
                except Exception:
                    _contar_error(_PASO)
                    log.warning(
                        "contract_events_sin_clasificar",
                        id_externo=ext_id,
                        campo=campo,
                        exc_info=True,
                    )
                    continue
                if evento is None:
                    continue
                tipo, delta, detalle = evento
                antes_valor = snapshot.get(campo)
                despues_valor = despues_state.get(campo)
                eventos_pendientes.append(
                    EventoContratoPendiente(
                        licitacion_id=ext_id,
                        tipo=tipo,
                        fecha=str(row["captured_at"])[:10],
                        campo=campo,
                        valor_antes=str(antes_valor) if antes_valor is not None else None,
                        valor_despues=str(despues_valor) if despues_valor is not None else None,
                        importe_delta=delta,
                        detalle=detalle,
                        history_id=int(row["id"]),
                    )
                )

        insertar_eventos(c, eventos_pendientes)
        return len(eventos_pendientes), avisados, max_id, len(rows)

    resultado = en_transaccion(_derivar_lote)
    if resultado is None:
        return 0, None
    inserted, avisados, max_id, leidas = resultado
    set_cursor(_CURSOR_SOURCE, last_entry_id=str(max_id))
    if inserted or avisados:
        log.info(
            "contract_events_derived",
            inserted=inserted,
            cambios_seguidos=avisados,
            hasta_history_id=max_id,
        )
    return inserted, max_id if leidas >= batch_size else None
