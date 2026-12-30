---
id: ADR-028
title: "Cola de trabajo y worker: un plano de cron, un plano de trabajo a demanda"
status: accepted
date: 2026-09-06
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-022-frontera-de-persistencia]]"
  - "[[ADR-027-backbone-de-eventos-outbox]]"
tags: [adr]
---

# ADR-028 — Cola de trabajo y worker: un plano de cron, un plano de trabajo a demanda

- **Estado:** aceptado
- **Fecha:** 2026-09-06
- **Supersede parcialmente:** [ADR-012](ADR-012-plano-unico-orquestacion.md)
  (su regla «un solo plano de orquestación por entorno» se refería al **cron**;
  este ADR declara que el trabajo *a demanda* es un segundo plano legítimo y
  disjunto, y ADR-012 se lee desde hoy con esa acotación)
- **Relacionado:** [ADR-022](ADR-022-frontera-de-persistencia.md),
  [ADR-027](ADR-027-backbone-de-eventos-outbox.md)
- **Implementa:** S5 del plan de arquitectura 2026-09 v2

---

## Contexto

ADR-012 fijó que GitHub Actions y APScheduler nunca corren activos contra la
misma BD, con `SCHEDULER_PLANE` declarando el dueño. Esa regla resolvió el
problema real de dos crons duplicando trabajo, y sigue vigente.

Lo que ADR-012 no cubrió es el trabajo **a demanda**: la extracción de una
ficha que un usuario pide, un export PDF grande, los embeddings de un
expediente que alguien acaba de abrir. Hoy eso vive en `BackgroundTasks` de
FastAPI, con tres consecuencias medibles:

1. **Un despliegue mata el trabajo.** `BackgroundTasks` corre en el proceso de
   la API. Render reinicia, la extracción se pierde y el usuario ve un estado
   que nunca avanza.
2. **La API paga en su threadpool** lo que podría esperar, y el OOM del
   2026-08-02 salió de ahí.
3. **No hay reintento ni traza.** Un fallo es una línea de log.

`job_locks` (`v34`) existe, pero es un mutex de cron, no una cola: no guarda
payload, ni intentos, ni resultado.

---

## Decisión

### A. Dos planos disjuntos, con nombres distintos

| Plano | Qué ejecuta | Dueño | Declarado por |
|---|---|---|---|
| **cron** | Trabajo programado (ingesta diaria, KPIs, retención, despachador de eventos) | GitHub Actions en producción | `SCHEDULER_PLANE` (ADR-012, sin cambios) |
| **worker** | Trabajo a demanda encolado por la API | Servicio Render `APP_PROFILE=worker` | `jobs.tipo` en el registry de `make job-parity` |

Ambos planos comparten BD sin conflicto porque **no comparten tipos de
trabajo**: `make job-parity` falla si un tipo aparece en los dos. Esa es la
lectura acotada de ADR-012 que este ADR fija.

El cierre de `scrape-daily` puede consumir su propia cola dentro del job de
Actions: es el mismo código de worker ejecutado en el plano cron, sobre tipos
que ese cierre encoló. No es un segundo consumidor compitiendo.

### B. La cola es una tabla, no un broker

`jobs(id, tipo, payload_json, organization_id, estado, intentos, run_after,
locked_by, locked_at, resultado_json, error_detail)`, reclamada con
`SELECT ... FOR UPDATE SKIP LOCKED`.

Motivo: Postgres ya está, es transaccional con el resto de la escritura, y un
broker (Redis Streams, SQS) añade un componente que hay que operar, pagar y
vigilar para un volumen que hoy no lo justifica. Si el volumen lo justifica, la
frontera `services/jobs.py` (`enqueue`, `claim`, `ack`, `fail`) permite cambiar
el motor sin tocar los call-sites. Todo el SQL vive en
`db/repositories/jobs.py` (ADR-022).

### C. `locked_at` caducado vuelve a `pending`

Un worker que muere con un job reclamado no lo pierde: pasado el TTL de lock,
otro worker lo vuelve a tomar. La consecuencia es **at-least-once**: un job
puede ejecutarse dos veces, así que todo handler es idempotente o declara por
qué no puede serlo. No se promete exactly-once.

**Revisión 2026-12-30: la parada ordenada no espera al TTL.** Al parar, uvicorn
da 8 s a las peticiones abiertas; después el consumidor deja de reclamar, da
12 s al job en curso y, si no acaba, lo suelta (`Worker.esperar`): lo toma la
instancia nueva, que en Render ya está viva. Antes se quedaba `running` hasta
los 15 minutos del TTL, que sigue siendo la red para un proceso que muere sin
avisar. El intento cortado cuenta, y si era el último el job queda `failed`:
`solicitud_acceso` lo mira para saber si es un reintento, y sin él un job que no
acaba nunca volvería a la cola sin fin. Un
`despacho_eventos` cortado a mitad de un canal no lo entrega al retomarse, porque
la reserva del canal dura 5 minutos: sale en el despacho siguiente.

### D. `BackgroundTasks` queda para efectos triviales

Sellar `last_used`, mandar un email suelto. Nada cuya pérdida el usuario note.
El control es `grep -c "BackgroundTasks"` sobre los routers que encolan.

### E. `job_locks` se retira cuando la cola lo cubre

No antes. Mientras haya un cron que dependa de él, sigue.

### F. Excepción: los streams LLM interactivos siguen en línea (2026-09-18)

S5.2 listaba «`resumen` sin caché» entre lo que se encola. Se decide **no
encolarlo**: `POST /licitaciones/{id}/resumen` —como `POST /ask`— sigue
respondiendo en línea con SSE. Es una excepción acotada a los streams que un
usuario está leyendo mientras se escriben, no una puerta para otros trabajos.

Motivos:

1. **El producto es el streaming.** Un resumen sin caché es la generación de
   hasta 1.500 tokens de salida; en SSE el texto se lee mientras se escribe.
   Con 202 + `job_id` + polling el usuario mira un spinner hasta el último
   token: la misma espera total, entera en vacío. Encolar y además
   retransmitir los tokens desde el worker exigiría un canal worker→API
   (pub/sub o tabla de fragmentos) que hoy no existe y que el volumen no
   justifica (§B).
2. **Lo que ADR-028 protege no se pierde aquí.** Un despliegue que corta el
   stream no deja estado a medias: nada se persiste hasta el final (el caché
   solo se escribe con el texto completo), el cliente ve la desconexión al
   instante y reintenta, y desde el 2026-09-17 la desconexión para el hilo del
   LLM (`_stream_sse`, señal `stop`), así que tampoco se sigue gastando
   presupuesto en una respuesta que nadie lee. Es el caso «nada cuya pérdida el
   usuario no note» de §D, pero con la pérdida visible y reintentable en vez
   de silenciosa.
3. **El coste en el threadpool está acotado.** Timeout global
   (`ASK_LLM_TIMEOUT_SECONDS`) y BudgetGuard antes de abrir el stream (429 sin
   tocar al proveedor), y la parte de BD va por `run_db`.
4. **El caso caro se ataca por otro lado.** El resumen se cachea por firma de
   estado, y la pre-generación nocturna (`RESUMEN_PREGEN_ENABLED`, fase 5 del
   job de pliegos) calienta ese caché para las licitaciones seguidas, de
   banda `Caliente` y publicadas hoy: para ellas la ruta sirve el texto
   cacheado sin proveedor. Encolar habría empeorado el caso frecuente para
   proteger uno que ya es raro.

**Disparador de revisión:** si la API pasa a más de una réplica detrás de un
balanceador que no respete conexiones largas, o si el tiempo medio del
resumen sin caché supera el timeout de la plataforma, la decisión se
reabre — en ese punto el canal worker→API deja de ser un coste sin motivo.

`ficha-pliego/extract-async`, el export PDF grande y los embeddings a demanda
**no** entran en esta excepción: no son streams que alguien esté leyendo.
*(2026-12-28: los embeddings a demanda se retiraron, ruta y tipo de job; los
calcula solo el cron.)*

### G. Revisión 2026-10-01: la API consume la cola mientras no haya worker

**Lo que pasó.** El servicio `tenderflow-worker` está declarado en
`render.yaml`, pero el Blueprint nunca se vinculó (O0.2) y el servicio no
existe: la API de Render lista uno solo, el de la API. Los jobs `ficha_pliego`
se encolaban y nadie los reclamaba —siete `pending` con cero intentos, el más
antiguo del 14 de septiembre— y la pestaña Pliego de una oportunidad decía
«Extrayendo la ficha del pliego…» para siempre. Es el riesgo que este ADR ya
nombraba («un worker parado deja la cola creciendo en silencio»), con un worker
que no llegó a arrancar nunca. A la vez, la imagen de la API no traía
`pybreaker` ni `tenacity`, así que la extracción que sí corría en la API (la
de abrir una oportunidad, en `BackgroundTasks`) moría al importar el fetcher.

**Decisión.** El dueño del plano **worker** pasa a ser «el servicio
`APP_PROFILE=worker` si existe; si no, la propia API»:

1. Con `APP_PROFILE=api` el lifespan arranca el mismo consumidor
   (`scheduler/worker.py`, solo `TIPOS_A_DEMANDA`) cuando
   `config.settings.jobs_consumidor_en_api` lo pide: por defecto en
   `prod`/`staging`, nunca en `dev`/`test`. `JOBS_CONSUMIDOR_EN_API=0` lo apaga
   el día que el worker dedicado esté sano; dos consumidores a la vez no son un
   fallo (`SKIP LOCKED`). El plano de cron **no** se mueve: sigue siendo de
   Actions o del worker (ADR-033), nunca de la API.
2. `tenacity` y `pybreaker` pasan a `requirements-api.in`. `python-docx` y
   `odfpy` no (traen `lxml`): un DOCX que la API descarga se queda `pending`
   para el lote nocturno (`ExtractorAusenteError`), en vez de `unsupported`.
   *Nota 2026-11-10:* ya no pasa. OpenDocument (2026-10) y DOCX (2026-11) se
   leen con la biblioteca estándar, así que la API los extrae en el acto.
3. Abrir una oportunidad encola el job en vez de usar `BackgroundTasks` (§D).

**Lo que se acepta.** La extracción vuelve a compartir proceso con la API, que
es lo que §A quería evitar; el parseo del PDF va en un proceso `spawn` aparte
en `prod` (`scraper/document_fetcher.py`), así que lo que comparte es sobre todo
la espera al LLM. Desde 2026-11 también comparte el parseo de DOCX y
OpenDocument (``expat``, sin `spawn`): el peor caso medido, un
`word/document.xml` de 25 MiB (el tope por entrada), son unos 7,6 s de CPU y
58 MiB de pico. Lo que **no** vuelve es lo peor de `BackgroundTasks`: el
trabajo sigue siendo una fila con intentos, error y TTL, y un despliegue lo
devuelve a `pending` en vez de perderlo.

**Disparador de revisión:** crear `tenderflow-worker` en Render. En ese momento
`JOBS_CONSUMIDOR_EN_API=0` en la API y este apartado queda como historia.

**Revisión 2026-10-19: §G es el estado definitivo.** El disparador se cumplió a
medias: `tenderflow-worker` se creó a mano el 2026-10-10, pero en el plan
`free`, que hiberna un web service a los ~15 min sin tráfico HTTP. Sus logs del
2026-10-18 lo muestran despierto solo en los minutos que seguían a cada deploy;
`JOBS_CONSUMIDOR_EN_API` nunca se puso a `0`, así que la cola la siguió
vaciando la API. En vez de pagar `standard` por un servicio que no aportaba
nada que no estuviera cubierto, se retiró: la API es el único consumidor de la
cola a demanda (`scripts/check_job_parity.py` lo comprueba así) y el plano de
cron sigue en Actions (ADR-033, misma fecha). El código de `APP_PROFILE=worker`
se queda; volver a tener worker es recrear su bloque de `render.yaml` en un
plan que no hiberne y entonces sí apagar el consumidor de la API.

---

## Consecuencias

**A favor.** Un despliegue deja de perder trabajo. La API responde 202 con
`job_id` en vez de bloquear. Un fallo tiene intentos, `error_detail` y una
consulta que lo encuentra.

**En contra.** Un servicio más que operar y pagar en Render, y una latencia de
polling entre encolar y ejecutar. El coste mensual del servicio se anota en
[docs/COSTES.md](../COSTES.md).

**Riesgo.** Un worker parado deja la cola creciendo en silencio. La «métrica
de pendientes por tipo» que este párrafo prometía nunca se escribió, y §G es
justo ese silencio. Desde el 2026-11-07 lo cubre el healthcheck
(`scheduler/healthcheck.py`, tras cada pasada y cada seis horas): un job a
demanda reclamable desde hace más de media hora, o `running` con el lock
caducado sin barrer, degrada el estado y sale en el correo. Los restos de un
cierre de pasada que Actions mató a mitad los avisa la pasada siguiente al
descartarlos (`scheduler/pipeline_cierre.py`).

**Reintentos (2026-11-07).** Tres intentos con backoff de 30 s y 60 s, salvo
que el handler lance `services.jobs.JobSinReintento`: entonces el job queda
`failed` al primer intento. La ficha la lanza cuando repetir en minutos no
cambia nada (expediente sin pliegos, pliego anunciado sin publicar, modelo
retirado, key rechazada). `ack` y `fail` del consumidor llevan la valla de su
`worker_id`: un cierre tardío de un lock que ya no es suyo no pisa al
consumidor que lo reclamó después.

**Lo que este ADR no decide.** Qué trabajos concretos se encolan (S5.2) —salvo
la excepción de §F, que dice cuáles **no**—, ni el desglose por pasos del
cierre post-ingesta (S5.4).
