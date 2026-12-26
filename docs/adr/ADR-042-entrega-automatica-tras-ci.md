---
id: ADR-042
title: "Un merge verde llega solo a producción: migra si es aditivo, despliega, y vuelve atrás si sale mal"
status: accepted
date: 2026-12-26
deciders: "Daniel Kalitovics"
supersedes: "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-036-servidor-mcp-solo-lectura]]"
  - "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
tags: [adr]
---

# ADR-042 — Entrega automática tras CI

- **Estado:** aceptado
- **Fecha:** 2026-12-26
- **Revisa:** [ADR-041](ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md),
  solo en «Migrar sigue siendo manual» y en la alternativa «Migrar al mergear»,
  que descartó por ese motivo. Lo demás de ADR-041 sigue vigente: mientras haya
  una migración pendiente, el plano de datos corre el último commit compatible.
- **Implementa:** `.github/workflows/entrega.yml`, `scripts/plan_entrega.py`,
  `scripts/clasificar_migracion.py`, `scripts/esperar_plano_de_datos.py`,
  `scripts/avisar_entrega.py`, y las entradas `workflow_call` de `migrate.yml` y
  `deploy.yml`.

---

## Contexto

Cada merge pedía dos acciones a mano, en orden: `migrate.yml` con `mode=apply` y
`deploy.yml`. Si se olvidaban, producción se quedaba atrás: del 2026-11-26 al
12-01 la ingesta no escribió nada por una migración sin aplicar (ADR-041). Un
tercer paso, reaplicar los permisos del rol del MCP, se olvidaba también, y el
servidor contestaba `42501` en las tablas nuevas.

Migrar era manual porque una migración puede romper el código que está sirviendo
o perder datos. Eso es cierto de algunas, no de todas: añadir una columna que
admite nulos o un índice `CONCURRENTLY` no hace ninguna de las dos cosas.

## Decisión

Cuando CI termina en verde sobre un push a `master`, y ese commit sigue siendo la
punta, `entrega.yml` lo lleva a producción:

1. **Plan** (solo lee). Compara lo que sirve la API con el commit y con la BD. Si
   el cambio no llega a la imagen de la API (docs, tests, `web/`, `.github/`) no
   hace nada.
2. **Migrar**, solo si **todas** las migraciones pendientes son aditivas. Espera
   hasta 4 h un hueco entre pasadas del plano de datos y usa `migrate.yml`: misma
   credencial, mismos timeouts. Después reaplica los permisos del rol del MCP, si
   el rol existe.
3. **Desplegar** ese commit, no la punta del momento (`&ref=<sha>` en el deploy
   hook de Render), y verificarlo como siempre: commit servido, esquema y smoke.
4. **Volver** al commit que servía antes si la verificación falla. La BD no se
   toca nunca: no hay *downgrade* automático.
5. **Avisar** por correo si algo se para o falla.

### Qué es una migración aditiva

La que deja funcionando al código **anterior**: es lo que hace posible migrar
antes de desplegar y también volver atrás. `scripts/clasificar_migracion.py`
ejecuta `upgrade()` contra una conexión simulada, recoge el SQL por todos los
caminos que puede tomar y lo compara con una **lista de sentencias admitidas**:

- tabla o vista nueva, y cualquier cosa sobre una tabla creada en esa migración;
- columna nueva que admite nulos o con un *default* constante;
- índice no único `CONCURRENTLY`; ajustes de *autovacuum*; `ANALYZE`, comentarios.

Todo lo demás espera a una persona, también lo que no se entiende: `DROP`,
renombrados, cambios de tipo, `NOT NULL`, restricciones e índices únicos sobre
tablas en uso, `UPDATE`/`DELETE`/`INSERT` en ellas, funciones y disparadores. En
ese caso no se migra ni se despliega, el run queda en rojo y el correo trae los
comandos. Se puede excluir una migración que pasaría el filtro (necesita una
ventana o un paso previo) con `ENTREGA_AUTOMATICA = False` en su módulo.

Medido sobre las 200 migraciones del repo: 76 se habrían aplicado solas. Entre
las 34 últimas (`v174` a `v207`), 13.

### Cuándo no se vuelve atrás

- La API ya había pasado su verificación y falló solo el MCP.
- El smoke ya fallaba antes de desplegar (una clave caducada, por ejemplo): el
  commit nuevo no es el culpable y volver no lo arregla.
- Entre el commit que servía y el nuevo hay una migración no aditiva, aplicada a
  mano: el código viejo no funcionaría con ese esquema.

### Apagarla

Variable de repo `ENTREGA_AUTOMATICA=off`. `migrate.yml` y `deploy.yml` se siguen
pudiendo lanzar a mano, con la entrega encendida o apagada.

### Dependencias

Con esto, fusionar es desplegar, así que `renovate.json` separa lo que puede
fusionarse solo (parches y menores con **todos** los checks en verde y 7 días de
antigüedad) de lo que no: mayores, menores de una 0.x, lo que carga los modelos
entrenados, credenciales y cifrado, la capa de BD y las acciones de terceros.

## Alternativas

**`autoDeploy` de Render**. Descartado: despliega cualquier push, con CI en rojo,
sin migrar antes ni verificar después (cabecera de `render.yaml`).

**Clasificar leyendo el SQL de `alembic upgrade --sql`**. Descartado: once
migraciones hacen otra cosa en ese modo y las que consultan la base no corren.

**Una lista de sentencias prohibidas**. Descartado: lo que se olvide en la lista
se aplica solo. Con una lista de admitidas, lo olvidado espera a una persona.

**Deshacer también la migración**. Descartado: un *downgrade* borra lo que el
código nuevo haya escrito. Con migraciones aditivas no hace falta.

**Automerge de la plataforma de GitHub para Renovate**. Descartado: el ruleset de
`master` exige dos checks; fusionaría con lint, tipos o Trivy en rojo.

## Consecuencias

- Más despliegues al día, y cada uno corta los trabajos a demanda que la API
  tenga en curso; la cola los reintenta ([ADR-028](ADR-028-cola-de-trabajo-y-worker.md)).
- Entre migrar y desplegar pasan unos minutos con la BD por delante del código:
  `/health/ready` da `ahead` y una pasada de `smoke.yml` en ese rato sale en rojo.
  Tras una vuelta atrás, ese estado dura hasta que un arreglo llega a `master`.
- Queda una carrera pequeña: una pasada del plano de datos puede arrancar justo
  después de la comprobación. Con migraciones aditivas, su código aguanta.
- `web/` lo publica Vercel al mergear, antes que la API: una pantalla que necesita
  una ruta nueva la espera unos minutos, y más si la entrega se para. Ya pasaba.
- Si CI del commit más nuevo sale en rojo, el anterior, ya superado, tampoco se
  entrega: producción espera al arreglo.
- Mientras una migración no aditiva siga sin aplicar, cada push a `master` vuelve
  a parar la entrega y a avisar.
- El clasificador no mide tiempos: un índice `CONCURRENTLY` sobre una tabla enorme
  es aditivo aunque tarde. El paso de Alembic corta a los 80 minutos.
