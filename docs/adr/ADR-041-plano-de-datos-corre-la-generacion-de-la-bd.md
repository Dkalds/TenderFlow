---
id: ADR-041
title: "El plano de datos programado corre la generación de código que casa con la BD, no la punta de master"
status: accepted
date: 2026-12-01
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-016-destino-persistencia-supabase]]"
tags: [adr]
---

# ADR-041 — El plano de datos corre la generación que casa con la BD

- **Estado:** aceptado
- **Fecha:** 2026-12-01
- **Complementa:** [ADR-012](ADR-012-plano-unico-orquestacion.md). Ese ADR fija
  *qué plano* orquesta (Actions); este fija *qué commit* corre ese plano. No
  cambia nada de ADR-012 ni de [ADR-016](ADR-016-destino-persistencia-supabase.md)
  (Supabase sigue siendo el host y Alembic el único camino del esquema).
- **Implementa:** `scheduler/generacion_compatible.py`, pasos «Elegir la
  generación compatible con la BD» y «Pasar al commit compatible» de
  `scrape-daily.yml` y `ml-scoring.yml`.

---

## Contexto

Código y esquema llegan a producción por tres caminos:

| Qué | Camino | Disparo |
|---|---|---|
| API (`tenderflow-api`) | `deploy.yml` | manual; su preflight no despliega con la BD por detrás |
| Esquema | `migrate.yml` | manual a propósito (su cabecera) |
| Ingesta y scoring | `scrape-daily.yml`, `ml-scoring.yml` | cron y `workflow_run`, checkout de `master` |

El preflight de schema (`python -m db.schema_revision`) para cualquier job cuyo
código no sea de la misma generación que la BD, y falla cerrado. Es correcto:
del 2026-10-26 al 10-28 la ingesta escribió con código de `v164` sobre una BD
sin `v164` (#577). Pero con el plano de datos en la punta de `master`, **cada
merge con migración paraba la ingesta y el scoring hasta que el propietario
migraba**. Pasó del 2026-11-14 al 16 y otra vez del 2026-11-25 (scoring, a
la hora y cuarto del merge de `v192`) y 11-26 (ingesta) al 12-01, con 23
correos críticos sin respuesta y cuatro migraciones más mergeadas encima
(`v193`–`v196`).

## Decisión

Antes del preflight, los dos workflows programados del plano de datos eligen
el commit **más nuevo de la historia `--first-parent` del ref que los disparó
cuyas migraciones son exactamente las que tiene la BD**, y corren ese:

1. Revisiones pendientes = las del árbol de `master` que no son ni las
   aplicadas en la BD ni sus antecesoras.
2. Sin pendientes: la punta, como siempre.
3. Con pendientes: el primer padre del commit (de la línea `--first-parent`)
   que trajo la más antigua de ellas. Todo lo mergeado antes sigue corriendo;
   lo de después espera a que se migre.
4. La BD con revisiones que la rama no conoce, una BD ilegible o una historia
   incompleta: se queda en la punta y el preflight decide (falla cerrado).

El preflight no cambia y sigue siendo el gate: confirma la alineación sobre el
código que de verdad corre. Migrar sigue siendo manual. Los workflows manuales
(`scrape-bulk`, `operaciones-datos`) y `deploy.yml` no cambian: ahí el operador
elige el commit y el preflight le dice si no casa.

Cuando el job cambia de commit, lo anota en el run («Migración pendiente», con
las revisiones y qué lanzar), y el healthcheck de `healthcheck.yml`, que corre
la punta, sigue dando `schema_behind` como crítico: el plano de datos queda
congelado en código viejo y `deploy.yml` no despliega hasta que alguien migre.

## Alternativas

**Correr el commit que sirve la API** (`/health` publica `commit`). Fue la
propuesta inicial. Resuelve el `behind` (la API no se despliega sin migrar), pero:

- la ventana `ahead` —entre `migrate.yml` y `deploy.yml`, con la BD ya en la
  nueva generación y la API todavía en la vieja— vuelve a parar la ingesta, y
  exige un segundo candidato (la punta) para cubrirla;
- ata la ingesta a que la API responda: una caída de Render pararía la ingesta;
- un arreglo de ingesta sin migración no corre hasta el siguiente deploy, que
  es manual, cuando hoy corre en la pasada siguiente al merge.

La regla elegida cubre `behind` y `ahead` con el mismo cálculo, no depende de la
API y no retrasa lo que no necesita migración. Las dos comparten el límite del
YAML más nuevo que el código (ver Consecuencias).

**Migrar al mergear** (`migrate.yml` en `push`). Descartado: migrar producción
es una decisión manual (cabecera de `migrate.yml`).

**Que el preflight tolere `behind`**. Descartado: es exactamente #577.

**Migraciones expand/contract** para que dos generaciones convivan. Es
disciplina, no algo que el preflight pueda comprobar; sigue siendo deseable
pero no sustituye a esto.

## Consecuencias

- Mergear una migración ya no para la ingesta ni el scoring. Mientras no se
  migre, el plano de datos corre el último commit compatible (verificado contra
  la historia real el 2026-12-01: con la BD en `v191` elige `8a3ce0e`, el commit
  de la última pasada verde).
- **Límite conocido:** el YAML del workflow es el de la punta y el código, el del
  commit elegido. Un paso nuevo que llame a un módulo o flag que ese commit no
  tiene falla (p. ej. el conector de consultas preliminares de #801, con
  `continue-on-error`). Se anota en el run («Workflow más nuevo que el código»)
  y se resuelve migrando. Un `uses: ./…` después del cambio de commit leería la
  acción local vieja; un test lo prohíbe.
- El checkout trae la historia entera sin blobs (`fetch-depth: 0`,
  `filter: blob:none`).
- Una migración pendiente deja de ser una urgencia de ingesta y pasa a ser una
  deuda que crece: cuanto más se tarde, más código mergeado no corre. Por eso
  `schema_behind` sigue siendo crítico y su asunto lo nombra.
