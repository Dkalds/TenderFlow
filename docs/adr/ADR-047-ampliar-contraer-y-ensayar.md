---
id: ADR-047
title: "Una migración se prepara en otra, se ensaya en una copia y las dependencias mayores entran solas"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
  - "[[ADR-042-entrega-automatica-tras-ci]]"
  - "[[ADR-043-reparaciones-sin-ok-previo]]"
tags: [adr]
---

# ADR-047 — Ampliar y contraer, ensayo en una copia y dependencias mayores

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Implementa:** `scripts/contraer_migracion.py`, `scripts/ensayo_migracion.py`, el job
  `ensayo` de `migrate.yml`, el job `reglas` de `pr-title.yml`,
  `scripts/comparar_puntuacion.py`, el job `puntuacion` de `ci.yml` y `renovate.json`.
- **Revisa:** [ADR-042](ADR-042-entrega-automatica-tras-ci.md), en «Dependencias».

---

## Contexto

Una migración no aditiva se revisaba leyéndola. Nada comprobaba que el código que
sirve ya no usara lo que quitaba, ni que producción cumpliera una restricción nueva:
se sabía al aplicarla. Y las dependencias mayores esperaban a una persona que, para
decidir, miraba si los checks estaban en verde.

## Decisión

### Ampliar y contraer, comprobado en el PR

Una migración que `scripts/clasificar_migracion.py` no da por aditiva solo entra en
`master` si su módulo declara:

```python
PREPARADA_POR = "v241_columna_nueva"
COMPROBACION_PREVIA = {"nif repetido": "SELECT COUNT(*) FROM ..."}
```

- **`PREPARADA_POR`** es la migración anterior con la que el código ya funciona sin lo
  que esta quita. Tiene que estar en lo que producción servía hace 7 días, y en todo lo
  desplegado a mano desde entonces. Así el código al que se puede volver también
  funciona. Los días salen del historial de `deploy.yml` y `entrega.yml` en Actions; si
  no se puede leer, el PR no pasa.
- **`COMPROBACION_PREVIA`** cuenta, por cada restricción nueva, las filas que la
  incumplen. Se lanza en producción justo antes de aplicar.
- Lo que cambia filas no va en una migración: es una reparación
  ([ADR-043](ADR-043-reparaciones-sin-ok-previo.md)).
- Una tabla o columna se retira renombrándola a `retirada_…`. Borrarla exige que el
  renombrado lleve 30 días y, mientras no se apruebe el
  [RFC](../rfc/2026-12-30-rfc-borrar-lo-retirado.md), el OK del propietario.

### Ensayo antes de cada `apply`

`migrate.yml` tiene un job `ensayo` del que depende el que migra:

1. Lanza las comprobaciones previas en producción, en una sesión de solo lectura. Al
   log va el número. Si no es cero, no se migra.
2. Copia a un Postgres del runner las tablas de mercado, como el simulacro mensual. De
   personas y clientes viaja solo la definición de las tablas.
3. Siembra usuarios inventados y llena con filas inventadas las tablas que quedaron
   vacías. Las que reciben una restricción nueva no: las cubre el paso 1.
4. Aplica cada migración pendiente, cronometrada y con los topes de producción
   (`lock_timeout` de 30 s). Ninguna tabla puede perder filas.
5. Pasa el smoke con **el commit que sirve la API hoy**, antes y después de migrar. Si
   ya fallaba antes, lo dice: la culpable no es la migración.

El paso que ejecuta las migraciones y el código de otro commit no recibe secretos. Un
`apply` lanzado desde una rama que no es `master` falla antes de leer nada.

**Apagarlo**: variable de repo `ENSAYO_MIGRACIONES=off`, para una urgencia en la que el
ensayo falle por algo ajeno a la migración.

### Dependencias

Renovate fusiona solo, con todos los checks en verde:

| Qué | Antigüedad | Además |
|---|---|---|
| Menores y parches | 7 días | |
| Mayores de Python y de la web, cada una en su PR | 14 días | |
| Lo que carga modelos entrenados | 14 días | el job `puntuacion` |
| Credenciales, cifrado y capa de BD | 30 días | el E2E de acceso, que corre en todos los PR |

El job `puntuacion` entrena cada modelo con las dependencias de la base, abre esos
artefactos con las del PR y compara lo que predicen (tolerancia 1e-6). Para el codificador
de la búsqueda por significado usa el modelo que sirve la API.

Siguen a mano las menores de una 0.x, las mayores de acciones y de imágenes, las
herramientas de lint y las acciones de terceros. Los vetos con motivo de
`renovate.json` siguen.

## Alternativas

**Una tabla con la fecha de cada migración**. Descartado: Actions ya guarda qué commit
se desplegó y cuándo, y una tabla solo sabría desde cuándo está el esquema, no el código.

**Que la entrega aplique sola una no aditiva preparada y ensayada**. No se hace: la
entrega sigue parándose ante ella ([ADR-042](ADR-042-entrega-automatica-tras-ci.md)).
Sería un cambio en `plan_entrega.decidir` cuando el ensayo tenga historial.

**Restaurar una copia de Supabase en vez de sembrar**. Descartado: llevaría datos
personales al runner.

**Comparar con los modelos que sirven hoy**. Descartado: están en almacenamiento
privado y el job ejecuta código de un PR.

## Consecuencias

- Una entrega con migración tarda más: la copia y dos arranques de la API. El simulacro
  mensual da la medida de la copia; el total no se ha medido todavía.
- Cada ensayo descarga de Supabase las tablas de mercado, que cuentan como tráfico de
  salida. Varias entregas con migración el mismo día lo repiten.
- Si el ensayo falla, no se despliega ese commit. Si el fallo es ajeno a la migración,
  se relanza el run o se apaga el ensayo.
- El control no juzga si la migración que se declara es de verdad la que preparó el
  cambio; eso sigue siendo de quien revisa el PR.
- Las filas inventadas no reproducen los casos raros de las tablas de usuarios. Una
  restricción sobre ellas la decide la comprobación previa, que sí mira producción.
- Una mayor de scikit-learn que no abra los modelos guardados se queda en rojo hasta
  que alguien los reentrene con la versión nueva.
- `PREPARADA_POR` no se exige a las migraciones ya integradas.
