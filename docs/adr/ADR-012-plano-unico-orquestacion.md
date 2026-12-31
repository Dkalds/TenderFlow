---
id: ADR-012
title: "Plano único de orquestación por entorno + convergencia de entrypoints"
status: accepted
date: 2026-06-10
deciders: "Daniel Kalitovics"
superseded_parcialmente_por: "[[ADR-028-cola-de-trabajo-y-worker]]"
related:
  - "[[ADR-028-cola-de-trabajo-y-worker]]"
  - "[[ADR-004-sqlite-turso-vs-postgres]]"
  - "[[ADR-007-services-domain-layer]]"
tags: [adr]
---

# ADR-012 — Plano único de orquestación por entorno + convergencia de entrypoints

* **Estado:** Aceptado — **parcialmente superado** por [ADR-028](ADR-028-cola-de-trabajo-y-worker.md): la regla «un solo plano por
  entorno» gobierna el **cron**; el trabajo *a demanda* corre en un segundo
  plano (`worker`) disjunto por tipo de job.
* **Fecha:** 2026-06-10
* **Deciders:** Daniel Kalitovics
* **Relacionados:** [ADR-004](ADR-004-sqlite-turso-vs-postgres.md) (SQLite/Turso, supuesto single-writer), [ADR-007](ADR-007-services-domain-layer.md)
  (capa `services/`), RFC-086 (linaje analítico — flaggeó el drift de `run_update.py`)

## Contexto

El proyecto programa trabajos batch (scraping, KPI, agregados, drift, backup,
retención, alertas) en dos planos de orquestación independientes sin
coordinación entre ellos:

* **Plano A — GitHub Actions cron** (`.github/workflows/`): `run_update.py`
* **Plano B — APScheduler** (`scheduler/loop.py`): bucle Docker con jobs registrados

### Problemas concretos

1. **Divergencia de código entre planos.** `run_update.py` (plano A) solo llamaba
   KPI precompute pero **no** aggregates precompute ni analytics export. `daily_atom`
   (plano B) sí ejecutaba la pipeline completa.

2. **Materializaciones stale en serverless.** En la topología recomendada (Opción A),
   `mat_clusters` y `mat_top_empresas_ccaa` nunca se refrescaban.

3. **Riesgo de doble disparo.** Ambos planos activos contra la misma BD: doble
   escritura y jobs no idempotentes (retención, retrain) en carrera.

## Decisión

1. **Un plano dueño por entorno, mutuamente excluyente.** Variable de entorno
   `SCHEDULER_PLANE` (`actions` | `docker`).

2. **Pipeline canónica en `scheduler/pipeline_runs.py`.** `run_daily_pipeline()`,
   `run_bulk_pipeline(months)` y `run_backfill_pipeline(year, month)` encapsulan
   la secuencia oficial. Ambos planos delegan en estas funciones.

3. **Tabla `job_locks` con TTL.** Lock liviano en SQLite para jobs no idempotentes.
   `acquire(name, ttl)` → False si hay lock vigente → job se vuelve no-op.

4. **Healthcheck reporta plano activo** y timestamp de última pipeline canónica.

## Archivos modificados

| Archivo | Cambio |
|---|---|
| `scheduler/pipeline_runs.py` | **Nuevo** — pipeline canónica |
| `scheduler/run_update.py` | Delega en `pipeline_runs` |
| `scheduler/jobs/daily_atom.py` | Delega en `pipeline_runs` |
| `scheduler/jobs/recent_bulk.py` | Delega en `pipeline_runs` |
| `db/job_locks.py` | **Nuevo** — acquire/release/is_held (vivía en `services/`; movido a `db/` en 2026-08 por ADR-022) |
| `db/schema.py` | DDL tabla `job_locks` |
| `db/migrations.py` | Migración v34 |
| `db/alembic/versions/v34_job_locks.py` | **Nuevo** — migración Alembic |
| `scheduler/healthcheck.py` | Plano activo + última pipeline run + locks |

## Consecuencias

**Positivas:**
* Una sola definición de pipeline: imposible que un plano corra pasos que el otro omite.
* `mat_clusters` / `mat_top_empresas_ccaa` dejan de quedar stale en serverless.
* El doble disparo deja de corromper jobs no idempotentes.

**Negativas:**
* Nueva tabla `job_locks` → migración alembic append-only.
* Requiere documentar qué plano gobierna cada topología.

## Revisión 2026-12-26: la API relanza turnos perdidos

GitHub descarta parte de los `schedule` y el rescate horario, que es otro
`schedule`, también se pierde. Desde esta fecha un hilo de la API de producción
(`scheduler/vigia_turnos.py`) encola por `workflow_dispatch` el turno que falta.

No es un segundo plano: no ejecuta ningún job, no abre la ingesta y no tiene
horario propio. Pregunta a GitHub por los turnos de Actions y pide a Actions que los
corra, así que el dueño del cron sigue siendo `SCHEDULER_PLANE=actions`. Si un día
el cron pasa a otro plano, se deshabilitan los workflows, y un workflow
deshabilitado no lo relanzan ni el vigía ni el rescate. Dos procesos de la API a la
vez se excluyen con `job_locks`, y la concurrencia de cada workflow impide dos
pasadas simultáneas.

## Revisión 2026-12-31: el resumen, a la hora de cada persona

Quien elige día y hora para su resumen (`user_notification_settings`, v243) lo recibe
a esa hora y no al cerrar la pasada. Tampoco es un segundo plano: el reloj sigue
siendo la pasada del plano dueño, que deja encolada en `jobs` la próxima entrega de
cada hora elegida (`resumen_a_su_hora`, con `run_after`), y quien la ejecuta es el
consumidor de la cola de ADR-028. Guardar los ajustes encola también la suya.

Si la cola no la atiende, la recoge la pasada siguiente: cada pasada manda los
resúmenes cuya hora ya pasó. Cada persona se reclama con un único `UPDATE … RETURNING`
que anota el día, así que cola y pasada a la vez no mandan dos. Quien no ha elegido
nada sigue en la ventana de siempre.
