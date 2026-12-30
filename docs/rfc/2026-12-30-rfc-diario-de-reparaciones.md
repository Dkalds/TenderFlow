---
rfc: 2026-12-30-diario-de-reparaciones
title: "Aplicar `v234`: disparadores que anotan las reparaciones masivas de datos"
issue: "(sin issue: operación sin intervención humana, pedida por el propietario el 2026-12-30)"
author: agent:claude-code
date: 2026-12-30
status: implemented
evidence: "db/alembic/versions/v234_diario_reparaciones.py, db/diario_reparaciones.py, scheduler/reparacion_protegida.py, tests/test_diario_reparaciones.py"
related:
  - "[[ADR-043-reparaciones-sin-ok-previo]]"
  - "[[ADR-042-entrega-automatica-tras-ci]]"
---

## Por qué RFC

`v234` crea disparadores en tablas en uso, así que `scripts/clasificar_migracion.py`
no la da por aditiva y AGENTS.md §6 pide un RFC antes de lanzar `migrate.yml`. Qué
reparaciones corren solas y con qué protección está decidido en
[ADR-043](../adr/ADR-043-reparaciones-sin-ok-previo.md); aquí va solo el cambio de
esquema: qué toca, qué cuesta, cómo se aplica y cómo se quita.

**No destruye datos.** No borra, renombra ni cambia ninguna tabla, columna o fila que
ya exista.

## Qué cambia

- Tabla `diario_reparaciones`, con RLS activada y cerrada a `anon` y `authenticated`:
  corrida, tabla, clave, operación y el contenido de la fila antes y después.
- Función `anotar_reparacion()`, que escribe en ella.
- Un disparador `AFTER INSERT OR UPDATE OR DELETE` por fila en siete tablas:
  `empresas`, `empresa_aliases`, `empresa_review_queue`, `ute_miembros`,
  `adjudicaciones`, `predicciones_retencion` y `predicciones_retencion_historico`.

El disparador solo actúa en la transacción que fija `tenderflow.reparacion`, y eso
solo lo hace una reparación protegida. Para la ingesta y la aplicación es una
condición que da falso.

## Compatibilidad

- **Código anterior con `v234` aplicada:** funciona igual, porque nunca activa el
  diario. Se puede migrar antes de desplegar.
- **Código nuevo sin `v234`:** la pasada nocturna corre el último commit compatible con
  la BD ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)) y no
  repara nada.

## Qué cuesta

Medido en un Postgres local, no en producción:

| Prueba | Resultado |
|---|---|
| `UPDATE` de 50.000 filas de `empresas` sin el disparador | 0,52 s |
| Lo mismo con el disparador y el diario sin activar | 0,41 a 0,55 s: sin diferencia apreciable |
| Lo mismo con el diario activado | 1,59 s y 33 MB de diario |
| `upgrade`, `downgrade` y `upgrade` con 5.000 fichas | filas idénticas en cada paso |

- **Bloqueo al aplicarla.** `CREATE TRIGGER` impide escribir en la tabla, no leer, hasta
  que la migración confirma. No reescribe ni recorre ninguna tabla. Si otra
  transacción tiene una de ellas, espera 10 s, falla y no deja nada a medias: se
  relanza.
- **Espacio.** Separar las 13.263 fichas mueve unas 14.000 adjudicaciones, que en
  producción ocupan de media 725 bytes por fila en JSON. Con nombres, fichas y
  predicciones, el diario debería quedarse en decenas de MB; es una estimación. Se
  purga a los 30 días, salvo lo borrado de tablas sin datos personales.

## Cómo se aplica

1. Comprobar en Supabase › *Database › Backups* que hay copia de hoy.
2. Fusionar el PR. La entrega automática se para en rojo, también para lo que se
   fusione después, y manda un correo con los comandos de los pasos 3 y 4.
3. Migrar. Si hay una pasada de ingesta en curso el run falla y dice cuál esperar:

   ```bash
   gh workflow run migrate.yml -f mode=apply -f target=head
   ```

4. Con la migración en verde, desplegar:

   ```bash
   gh workflow run deploy.yml
   ```

5. Esa noche corre el ensayo con el 1 % de las fichas. El avance se mira como dice
   [empresas-dudosas.md](../runbooks/empresas-dudosas.md#separar-las-fichas-mezcladas).

## Vuelta atrás

- **Parar las reparaciones:** variable de repositorio `REPROCESOS_ENABLED=false`. Los
  disparadores quedan inertes.
- **Deshacer lo reparado:** `deshacer` en `reprocesos.yml`, durante 30 días.
- **Volver al código anterior:** funciona con `v234` puesta y no hay que tocar la BD.
  La entrega no lo hace sola, porque hay una migración no aditiva por medio: se lanza
  `deploy.yml` con ese `commit` y `vuelta_atras=true`.
- **Quitar los disparadores:** una migración nueva. El `downgrade` borra también el
  diario, y con él la posibilidad de deshacer.

## Alternativas

| Alternativa | Motivo de descarte |
|---|---|
| Anotar desde el código de cada reparación, con una migración aditiva | Lo que una función olvide anotar no se puede deshacer, y los borrados en cascada no pasan por el código. |
| Crear los disparadores al empezar cada reparación y quitarlos al acabar | Bloquea las tablas cada noche y exige que la credencial de la ingesta pueda cambiar el esquema. |
| Restaurar la copia de Supabase si sale mal | Se lleva lo que la ingesta y los usuarios escribieron desde entonces. |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto |
|---|---|
| §3.2 Upsert idempotente | Ninguno: el diario no se activa en la ingesta. |
| §3.3 Migraciones append-only | Revisión nueva, sobre `v233`. |
| §3.9 Un plano de orquestación | Usa la pasada nocturna que ya existe. |
| §3.10 SQL en `db/` | Lectura y vuelta atrás, en `db/diario_reparaciones.py`. |

## Riesgos aceptados

- El diario copia durante 30 días nombres y NIF que pueden ser de autónomos. Está en el
  [registro de tratamientos](../legal/registro-tratamientos.md) y oculto en el servidor
  MCP.
- Una columna nueva en esas siete tablas entra sola en el diario; una tabla nueva que
  una reparación llegue a tocar, no: necesita su disparador.
