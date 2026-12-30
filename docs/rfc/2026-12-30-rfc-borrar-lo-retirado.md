---
rfc: 2026-12-30-borrar-lo-retirado
title: "Borrar sin preguntar las tablas y columnas que llevan 30 días retiradas"
issue: "(sin issue: operación sin intervención humana, pedida por el propietario el 2026-12-30)"
author: agent:claude-code
date: 2026-12-30
status: approved
related:
  - "[[ADR-047-ampliar-contraer-y-ensayar]]"
  - "[[ADR-042-entrega-automatica-tras-ci]]"
---

## Por qué RFC

Borrar una tabla o una columna no tiene vuelta atrás, y AGENTS.md §5 y §6 piden un RFC
aprobado por el propietario cada vez. Este aprueba **la clase entera** una sola vez.

**Hoy no se borra nada solo.** El propietario aprobó la clase el 2026-12-30, pero el
código que la reconoce y la aplica no está integrado: la entrega se para ante cualquier
borrado y hay que lanzarlo a mano.

## Qué se propone

Dar por aprobada, sin otro RFC, la migración que cumpla todo esto:

1. Solo contiene `DROP TABLE` o `DROP COLUMN` de nombres que empiezan por `retirada_`,
   sin `CASCADE`.
2. El renombrado a ese nombre lleva **30 días** en producción
   (`PREPARADA_POR`, `scripts/contraer_migracion.py`).
3. Ha pasado el ensayo de `migrate.yml` con el código que sirve ese día.
4. La copia diaria de Supabase de ese día existe.

La escribe una sesión de Claude Code en un PR normal. No hay un job que borre por su
cuenta: el esquema solo cambia con una revisión de Alembic (AGENTS.md §3.3).

Ya se comprueban el punto 2 y, del 1, que lo borrado se llame `retirada_…`. Falta
que `clasificar_migracion.py` reconozca la clase, con el `CASCADE` prohibido, y que
`plan_entrega.py` la aplique tras mirar la copia.

## Qué se pierde y cómo se recupera

Lo que hubiera en la tabla o columna. Durante los 30 días basta con renombrarla de
vuelta. Después solo queda lo que guarden las copias de Supabase: cuando caduca la
última anterior al borrado, no se recupera.

## Excepciones

Siguen necesitando su propio OK, aunque lleven 30 días retiradas:

- tablas con datos que una persona escribió (oportunidades, notas, documentos de la
  organización) o con registros que la ley obliga a conservar;
- `audit_log`, `access_log` y `diario_reparaciones`.

## Decisión

- [x] Aprobado como clase, con las excepciones de arriba (el propietario, 2026-12-30).
- [ ] Rechazado: cada borrado sigue pidiendo su RFC.
