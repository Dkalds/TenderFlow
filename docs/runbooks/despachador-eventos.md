---
tags: [runbook, operacion, eventos, notificaciones]
---

# Runbook — despachador del outbox (`domain_events`)

**Qué es:** el paso `event_dispatch` del cierre de cada pasada
(`scheduler/pipeline_runs.py`, plano `pipeline`, ADR-012) llama a
`scheduler/jobs/event_dispatch.run()`, que reparte los eventos pendientes de
`domain_events` hacia la campana (`user_notifications`), el digest
(`pending_digests`), los webhooks y la señal de caché
([ADR-027](../adr/ADR-027-backbone-de-eventos-outbox.md)). Estuvo escrito y sin
cablear desde S4.1 hasta el 2026-09-19: ningún evento se entregaba.

## Pasadas a demanda (2026-10)

Además del cierre, el despachador corre **a demanda** en el consumidor de la
cola de trabajo (ADR-028, job `despacho_eventos`,
`scheduler/worker.py::ejecutar_despacho_eventos`). Lo encola
`services.jobs.solicitar_despacho_de_eventos` después del commit de una mutación
cuyo aviso alguien espera ya: hoy la asignación de una oportunidad
(`pursuit.assigned`) y la solicitud de acceso de la landing
(`solicitud_acceso.creada`). La pasada a demanda **solo reparte**
(`dispatch_pending`); los productores sin mutación de abajo siguen siendo del
cierre. Si la cola no responde no pasa nada: el evento ya está en
`domain_events` y sale en el siguiente cierre.

Dos pasadas a la vez (cierre y worker) no duplican: el reclamo
`(event_id, canal)` es único, y un canal que falla libera su reclamo **y
reabre el evento** (`db.events.release_channel`), así que no se pierde aunque
la otra pasada ya lo hubiera dado por despachado. Dentro del correo inmediato y
de los webhooks, un destinatario que falla no frena a los demás ni los repite:
cada uno que ya lo recibió deja su propia fila en `domain_event_dispatches`, con
`canal` = `digest:<organización>:<usuario>`, `digest:<entrada>` (la watchlist de
instancia) o `webhook:<id>`, y el reintento solo sale a los que faltan. Un plazo que
llega en un resumen deja `digest:<organización>:<usuario>:resumen`: así no se repite
a quien releva a otra persona en su pausa. El aviso
inmediato de esa watchlist no caduca: se reintenta en cada pasada hasta que sale o
hasta que la dirección queda suprimida. En el stack local
(docker-compose) el job `event_dispatch` del registry lo corre cada cinco
minutos (`SCHEDULER_EVENT_DISPATCH_INTERVAL_MINUTES`).

## Orden dentro de una pasada

1. `emitir_tareas_que_vencen` — `pursuit.task_due` del día (C6.1).
2. `services/avisos_outbox.emitir_avisos` — los productores sin mutación:
   documentos nuevos (F5.1), publicaciones nuevas y vencimientos a seis meses
   de las cuentas objetivo (F1.5). Cada uno con su cursor en
   `ingestion_cursors` (`outbox_documentos_nuevos`,
   `outbox_cuentas_publicaciones`); la primera pasada **fija el cursor en el
   máximo actual y no emite nada**.
3. `caducar_viejos` — sale de la cola sin entregarse lo que lleva más de
   `EVENT_DISPATCH_MAX_AGE_HOURS` si ya se intentó o avisa de algo que vence mañana o
   antes (`vence` en su payload), y lo demás que no tiene ningún canal reclamado, a los
   siete días (`ANTIGUEDAD_SIN_INTENTO_H`).
   Detrás, `sellar_sin_canal` saca de una vez los eventos de log
   (`cache.invalidated`, la señal de tecnología): no tienen canal y se cuentan en
   `ignorados`.
4. `dispatch_pending` — en lotes de 200, hasta vaciar la cola o gastar cinco
   minutos (`PRESUPUESTO_PASADA_S`); lo que no entre queda para la pasada
   siguiente y se ve como `quedan=true` en `event_dispatch_done`. Cada lote va por
   turnos: el evento más antiguo de cada organización, luego el segundo de cada una; los
   que no son de ninguna comparten turno. Un evento que falla se intenta una vez por
   pasada. La pasada a demanda hace un solo lote.

El paso va **después** de `watchlist_notify` (que escribe los eventos de reglas
y de competidores, F3.4) y **antes** de `digests`, así que lo que el
despachador encola en modo `daily` sale en el digest de la misma mañana.

## Decisión sobre la cola acumulada (2026-09-19)

Al cablearlo, la cola traía todo lo escrito desde S4.1. **No se entrega.** Un
«te han asignado» de hace diez días o un webhook que anuncia un plazo ya
vencido es ruido que enseña a ignorar el canal. Lo que supera la antigüedad
máxima se marca `dispatched_at` sin pasar por ningún canal; el evento no se
borra (sigue en `domain_events` para la cronología).

La regla es permanente, no sólo del arranque: un evento que salió por un canal y se
atasca en otro caduca a las `EVENT_DISPATCH_MAX_AGE_HOURS`. El que no tiene ninguna
fila en `domain_event_dispatches` espera hasta siete días, porque lo normal es que la
cola fuera larga y no le tocara; ahí entra también el que falla en todos sus canales,
que se reintenta en cada pasada. El aviso de algo que vence mañana o antes no espera más
que `EVENT_DISPATCH_MAX_AGE_HOURS`, se intentara o no: lo que dice del plazo ya no es
verdad. El de un plazo con más margen sale tarde, porque su productor no lo repite.

Los tipos de `shared/events.py::TIPOS_SIN_CADUCIDAD` (reglas, watchlist y
renovaciones) no caducan enteros: su campana y su correo salen tarde, porque el
productor no vuelve a emitir esas coincidencias. Su webhook sí caduca
(`event_dispatch_webhook_caducado` en el log).

## Variables

| Variable | Defecto | Efecto |
|---|---|---|
| `EVENT_DISPATCH_ENABLED` | `1` | `0`/`false`/`off` apaga el paso (queda `skipped` en el resumen del cierre). Los eventos se siguen escribiendo y esperan en la cola. |
| `EVENT_DISPATCH_MAX_AGE_HOURS` | `48` | Antigüedad máxima de lo que ya se intentó y de los avisos de algo que vence mañana o antes. Lo demás espera siete días, o esto si es más. Mínimo 1; un valor ilegible cae al defecto. |

Las dos se leen en cada pasada: cambiarlas no exige desplegar, sólo que el
siguiente cierre las vea (variables del workflow o del entorno del runner).

## Cómo saber qué pasó

- **Log del cierre:** `event_dispatch_done` (procesados, caducados, in_app,
  digest, correos, webhooks, fallidos) y `event_dispatch_caducados` con el
  conteo por tipo. `avisos_outbox_emitidos` para los productores.
- **`ops_events`:** la serie `domain_events_caducados` (valor = cuántos,
  detalle = conteo por tipo). Es la que sobrevive a los runners efímeros de
  Actions:

  ```sql
  SELECT ts, value, detail FROM ops_events
  WHERE event_type = 'domain_events_caducados' ORDER BY ts DESC LIMIT 20;
  ```

- **Cola:** `/metrics` expone `domain_events_pending`; la alerta
  `DomainEventsBacklogHigh` salta con más de 1.000 durante una hora. Con el
  paso cableado, una cola alta significa que no está corriendo (cierre caído o
  `EVENT_DISPATCH_ENABLED=0`) o que entra más de lo que cabe en la pasada: lo dice
  `quedan=true` en `event_dispatch_done`. De quién es:

  ```sql
  SELECT organization_id, COUNT(*), MIN(created_at) FROM domain_events
  WHERE dispatched_at IS NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
  ```

## Apagar y volver a encender

1. `EVENT_DISPATCH_ENABLED=0` en el entorno del cierre. El paso queda
   `skipped` y no se envía nada.
2. Para encender, quitar la variable. En la primera pasada sale lo escrito en los
   últimos siete días, y de los avisos de algo que vence mañana o antes solo los de las
   últimas `EVENT_DISPATCH_MAX_AGE_HOURS`; lo anterior caduca. Si la parada fue más larga y
   **sí** se quiere entregar lo acumulado, subir temporalmente esa variable para esa
   pasada y devolverla después: salen también los avisos de plazos que ya pasaron.

## Límites conocidos

- **Digest con `entry_id` negativo.** `pending_digests` no tiene columna para
  el evento ni destinatario en su único, así que las filas del despachador
  codifican `-(event_id * 100 + posición del destinatario)`
  (`event_dispatch.entry_id_de_digest`). Más de 99 destinatarios por evento, o
  ids de evento por encima de ~21 millones, se quedan sin línea de digest (la
  campana sí llega; queda `event_dispatch_digest_sin_hueco` en el log). Una
  columna propia lo retira.
