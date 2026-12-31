---
id: ADR-042
title: "Un merge verde llega solo a producción: migra si es aditivo, despliega, y vuelve atrás si sale mal"
status: accepted
date: 2026-12-26
deciders: "Daniel Kalitovics"
supersedes: "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-036-acceso-interno-por-mcp]]"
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
  `scripts/entregas.py`, `scripts/clasificar_migracion.py`,
  `scripts/esperar_plano_de_datos.py`,
  `scripts/avisar_entrega.py`, y las entradas `workflow_call` de `migrate.yml` y
  `deploy.yml`.
- **Revisión (2026-12-30):** «una persona» incluye a una sesión de Claude Code que
  cumple las condiciones de AGENTS.md §6 para una migración no aditiva. La entrega
  automática no cambia: sigue parándose ante ella. El PR que trae una lo dice antes
  de integrarse (`Migración: …` en la descripción, `scripts/check_pr.py`).
- **Revisión (2026-12-30):** la web espera a la API. La entrega marca cada commit con
  el estado «API lista para la web» y Vercel no publica hasta verlo: está
  elegido en *Deployment Checks* desde ese día. Antes se aceptaba que la web fuera por
  delante; ese día una pantalla estuvo 26 minutos en producción sin su ruta.
- **Revisión (2026-12-30, tercera):** una entrega que ya migró despliega aunque
  `master` haya avanzado, y el servidor MCP se comprueba como la API. Cambia «Lo
  que decide una persona manda» y «Cuándo no se vuelve atrás».
- **Revisión (2026-12-30, cuarta):** los PR que abre una sesión de Claude Code llevan el
  automerge de GitHub (`.claude/hooks/posttooluse_pr_automerge.py`). El ruleset de
  `master` exige ya todos los checks y estar al día, así que el motivo de descartarlo
  no se aplica a ellos. Renovate sigue fusionando lo suyo con sus reglas.
- **Revisión (2026-12-30, quinta):** «Dependencias» la sustituye
  [ADR-047](ADR-047-ampliar-contraer-y-ensayar.md): las mayores, lo que carga modelos,
  credenciales y la capa de BD también se fusionan solos, con más antigüedad. Cada
  migración se ensaya en una copia antes de aplicarse, y una no aditiva declara cuál
  la preparó.
- **Revisión (2026-12-30, sexta):** el ruleset deja de exigir que el PR esté al día
  con `master`: cada merge obligaba a repetir la CI de los demás PR abiertos, y la
  cuenta corre 20 jobs a la vez. Dos PR que fallan solo juntos se ven ahora en la CI de
  `master`, antes de desplegar. Esa CI no repite lo que un PR ya pasó sobre el mismo
  árbol y corre lo que ese PR se saltó (`scripts/alcance_ci.py`): todo commit que
  se despliega sigue probado entero.
- **Revisión (2026-12-30, séptima):** el fuzzing de la API corre en un PR solo si toca
  `api/`, `shared/`, las migraciones o las dependencias. Un 5xx que nazca en otro
  paquete que use la API (`db/`, `services/`, `config/`…) sale en la CI de `master`: no
  se entrega solo, y las entregas esperan al arreglo. Mientras tanto también sale en rojo
  el fuzzing de los PR que sí toquen la API. El arreglo se comprueba con `make fuzz-api`,
  porque su PR puede no fuzzearse. Lo aceptó el propietario para aliviar la cola de los PR.
- **Revisión (2026-12-31, octava):** la web la pide la entrega, con un deploy hook de
  Vercel, y solo si `web/` cambió desde la publicada. El 2026-12-30 los 96 commits de
  `master` pidieron un despliegue cada uno, 51 sin tocar la web, y se agotó el cupo del
  plan Hobby (100 al día): se rechazaron 19. Con esta regla, las entregas de ese día
  habrían pedido unos 33. Se descartó `ignoreCommand` porque un build
  cancelado también gasta cupo. Se compara con lo publicado, no con el push: la web que
  Vercel rechaza la vuelve a pedir la entrega siguiente. Vercel sigue construyendo en
  cada push hasta que se vea publicar una web con el hook; entonces se apaga `master` en
  `git.deploymentEnabled` (`web/vercel.json`). La documentación de Vercel no dice si el
  hook sigue construyendo con eso apagado: se comprueba con la primera entrega que cambie
  la web y, si no se publica, se vuelve a encender.
- **Revisión (2026-12-31, novena):** los push a `master` ya no construyen la web
  (`web/vercel.json`), sin esperar a ver una publicada con el hook: los push agotaban el
  cupo con el que había que probarlo. La primera petición recibió un 201 y un segundo
  después el rechazo, así que el job espera a que el commit tenga un estado `Vercel` nuevo
  y falla si es un rechazo o si no llega. La prueba es la entrega de este cambio, que toca
  `web/`: si Vercel no construye, llega el correo. Con «rate limited» se espera, porque la
  entrega siguiente la vuelve a pedir; por cualquier otro motivo se revierte el commit.
  Cambia el punto de Consecuencias sobre `web/`: en los casos en que la web espera (CI en
  rojo, entrega parada, apagada o sin configurar, `skip_smoke`, tras una vuelta atrás)
  puede no estar ni construida, y *Force Promote* no tiene qué publicar. La pide `deploy.yml`
  lanzado a mano sobre la punta de `master`, si la API pasa el smoke. Tras una vuelta atrás o
  con la API caída, un `POST` al hook y *Force Promote*: `deploy.yml` volvería a desplegar
  la API que se quitó.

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
5. **Avisar** por correo si algo se para o falla. Si se para otra vez por lo mismo,
   el run queda en rojo pero no se repite el correo.

### Qué es una migración aditiva

La que deja funcionando al código **anterior**: es lo que hace posible migrar
antes de desplegar y también volver atrás. `scripts/clasificar_migracion.py`
ejecuta `upgrade()` contra una conexión simulada, recoge el SQL por todos los
caminos que puede tomar y lo compara con una **lista de sentencias admitidas**:

- tabla o vista nueva, y cualquier cosa sobre una tabla creada en esa migración;
- columna nueva que admite nulos o con un *default* constante;
- índice no único `CONCURRENTLY` sobre columnas o sobre funciones que no fallan con
  ningún valor (`lower`, `coalesce`…): un índice sobre `1/importe` tumbaría cada
  `INSERT` con importe 0, con el código viejo y con el nuevo;
- ajustes de *autovacuum*; `ANALYZE`; comentarios; `lock_timeout` de 30 s o menos.

Todo lo demás espera a una persona, también lo que no se entiende: `DROP`,
renombrados, cambios de tipo, `NOT NULL`, restricciones e índices únicos sobre
tablas en uso, `UPDATE`/`DELETE`/`INSERT` en ellas, funciones y disparadores. En
ese caso no se migra ni se despliega, el run queda en rojo y el correo trae los
comandos. Se puede excluir una migración que pasaría el filtro (necesita una
ventana o un paso previo) con `ENTREGA_AUTOMATICA = False` en su módulo.

Medido sobre las 200 migraciones del repo: 75 se habrían aplicado solas. Entre
las 34 últimas (`v174` a `v207`), 13.

### Cuándo no se vuelve atrás

- La API ya había pasado su verificación y falló solo el MCP. Desde el 2026-12-30 el
  fallo incluye que no llegue a servir el commit: su `/healthz` lo publica y
  `deploy.yml` lo espera hasta 15 minutos. Antes bastaba con que Render aceptara el
  deploy, y uno que no arrancaba salía en verde. No se espera en una vuelta atrás ni
  con `skip_smoke`.
- El smoke ya fallaba antes de desplegar (una clave caducada, por ejemplo): el
  commit nuevo no es el culpable y volver no lo arregla.
- Entre el commit que servía y el nuevo hay una migración no aditiva, aplicada a
  mano: el código viejo no funcionaría con ese esquema.

### Qué pasa después de una vuelta atrás

El plan compara el commit con lo que sirve la API, y tras una vuelta atrás eso
incluye el código que se quitó. Por eso mira también, en los runs de Actions, cuál
fue el último commit que se desplegó y si pasó la verificación:

- **Lo quitó la verificación**: un push que desde entonces no cambia nada de la
  imagen no despliega. Uno que sí la cambia se intenta, porque puede ser el
  arreglo; si no lo es, el mismo smoke lo vuelve a quitar.
- **Lo quitó una persona**: el smoke no ve lo que falla, así que no hay red. La
  entrega se para y avisa una vez, hasta que alguien lance `deploy.yml` con el
  arreglo.

### Lo que decide una persona manda

Entre el plan y el deploy pueden pasar horas. Justo antes de migrar y de desplegar
se comprueba que el commit sigue siendo la punta y que nadie ha lanzado `deploy.yml`
mientras tanto; antes de desplegar, también que la API sirve lo que el plan vio. Si
algo cambió, la entrega se retira en verde, con un aviso en el run. Lo mismo cubre
un «Re-run failed jobs» de una entrega vieja, salvo si ya había migrado y la API sigue
sirviendo lo que vio su plan: entonces despliega, con el esquema y el smoke delante.

**Si la entrega ya migró, que `master` avance no la retira** (2026-12-30). Ese día una
aplicó sus migraciones, entró otro merge mientras tanto y se retiró: la BD quedó por
delante de la API hasta la entrega siguiente, que depende de que la CI de ese merge
salga en verde. Ahora despliega el commit que migró, que pasó CI, y la siguiente
lleva el más nuevo. Lo mismo si el upgrade terminó y falló un paso posterior, como los
permisos del MCP, y si solo había permisos que reaplicar, sin migraciones: despliega, y
el run queda en rojo y avisa. A cambio, si ese merge
deshacía el cambio, lo deshecho sirve hasta la entrega siguiente, con el smoke delante. Un deploy a mano, o que la API sirva algo distinto de
lo que vio el plan, la siguen retirando.

### Apagarla

Variable de repo `ENTREGA_AUTOMATICA=off`. `migrate.yml` y `deploy.yml` se siguen
pudiendo lanzar a mano, con la entrega encendida o apagada. Se mira al empezar: una
entrega en curso no se entera, porque el `GITHUB_TOKEN` no puede leer las variables
del repo. Esa se cancela con `gh run cancel`.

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

**Automerge de la plataforma de GitHub para Renovate**. Descartado: solo espera a los
checks obligatorios de `master`, y esa lista (`.github/ruleset-master.json`) se mantiene a
mano: uno nuevo no cuenta hasta añadirlo. Renovate los espera a todos.

## Consecuencias

- Más despliegues al día, y cada uno corta los trabajos a demanda que la API
  tenga en curso; la cola los reintenta ([ADR-028](ADR-028-cola-de-trabajo-y-worker.md)).
- Entre migrar y desplegar pasan unos minutos con la BD por delante del código:
  `/health/ready` da `ahead` y una pasada de `smoke.yml` en ese rato sale en rojo.
  Tras una vuelta atrás, ese estado dura hasta que un arreglo llega a `master`.
- Queda una carrera pequeña: una pasada del plano de datos puede arrancar justo
  después de la comprobación. Con migraciones aditivas, su código aguanta.
- `web/` la construye Vercel al mergear y la publica cuando el commit lleva el estado
  «API lista para la web». Lo escribe `deploy.yml` tras verificar la API, o el plan si
  no había nada que desplegar en ella. Con CI en rojo, la entrega parada, apagada o
  sin configurar, un deploy con `skip_smoke` o tras una vuelta atrás, la web nueva
  espera; para publicarla igual, *Force Promote* en Vercel. Si el estado se quita de
  *Deployment Checks*, Vercel vuelve a publicar al mergear, antes que la API.
- Si CI del commit más nuevo sale en rojo, el anterior, ya superado y sin migrar, tampoco se
  entrega: producción espera al arreglo.
- Mientras una migración no aditiva siga sin aplicar, cada push a `master` deja un
  run en rojo. El correo sale solo la primera vez; el desfase lo sigue
  señalando `healthcheck.yml` (`schema_behind`, crítico).
- Tras una vuelta atrás automática, un cambio de código que no sea el arreglo vuelve
  a servir el código malo mientras corre el smoke, unos minutos.
- Si la versión nueva no llegó a servir, la vuelta atrás no se puede dar por
  comprobada: su build puede seguir en marcha y entrar después. El correo lo dice y
  pide mirar los Events de Render.
- El clasificador no mide tiempos: un índice `CONCURRENTLY` sobre una tabla enorme
  es aditivo aunque tarde. El paso de Alembic corta a los 80 minutos.
