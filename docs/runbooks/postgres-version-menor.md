---
tags: [runbook, operacion, postgres]
---

# Runbook — subir la versión menor de Postgres en Supabase

**Cuándo:** cada vez que Supabase ofrezca una 17.x con arreglos de seguridad.
Importa más que en otros proyectos: el MCP ejecuta SQL escrito por un LLM, y su rol
de solo lectura no protege de un fallo del propio servidor.

**Quién lo ejecuta:** el propietario, desde el panel de Supabase. La base queda
**fuera de línea** mientras dura; el panel estima cuánto antes de confirmar. Una
subida menor no cambia el esquema ni el código: no lleva migración ni despliegue.

## 1. Antes, sin prisa

1. Supabase → Project Settings → [Service Versions](https://supabase.com/dashboard/project/_/settings/service-versions): qué versión ofrece y
   qué avisa. Si avisa de un cambio de **colación** o de algo que haya que quitar antes,
   parar y mirarlo.
2. Leer las notas de cada versión intermedia, en
   [postgresql.org](https://www.postgresql.org/docs/release/) y en el
   [changelog de Supabase](https://supabase.com/changelog), buscando `REINDEX` y los
   cambios de comportamiento.
3. Database → Backups: que haya copia **de ese día**.
4. Elegir una hora de poco uso y sin PR por fusionar.

## 2. Parar lo que usa la base

**Primero la entrega.** Una que espere hueco para migrar lo encuentra en cuanto se
paran las demás pasadas, justo cuando se pulsa el botón. Se para deshabilitando el
workflow, que se comprueba al momento: el 2026-12-30 se dio por puesta la variable
`ENTREGA_AUTOMATICA`, no se comprobó, y la entrega siguió saliendo.

```bash
gh workflow disable entrega.yml
```

```bash
gh run list --workflow entrega.yml --limit 5
```

Deshabilitarla no para la que ya corre: si hay una sin terminar, `gh run cancel <id>`. Si
su job «Migrar» está en `alembic upgrade`, esperar a que acabe.

**Después, lo programado:**

```bash
for w in rescate-turnos scrape-daily reprocesos pliegos ml-scoring ml-entrenar mantenimiento-mensual healthcheck secretos domain-truth smoke; do gh workflow disable "$w.yml"; done
```

**Y comprobar que no queda nada a medias.** Deshabilitar no corta lo que ya corre. Lo
que salga aquí se espera, salvo la CI, que no toca producción:

```bash
gh run list --limit 300 --json name,status,url --jq '.[] | select(.status != "completed") | "\(.name) · \(.status) · \(.url)"'
```

## 3. Subir

Supabase → Project Settings → Service Versions → **Upgrade project**. La API y la web dan
error mientras dura. Si falla, Supabase vuelve a levantar la base anterior. La URL,
los roles y las contraseñas no cambian.

Una vez terminada con éxito no hay botón para volver: deshacerla es restaurar la
copia ([disaster-recovery.md §2](disaster-recovery.md)) y perder lo escrito desde
entonces.

## 4. Después, en este orden

**4.1 Comprobar la base**, en el SQL Editor. La primera columna dice la versión; las
otras cuatro tienen que dar `0`:

```sql
SELECT current_setting('server_version') AS version,
       (SELECT count(*) FROM pg_index WHERE NOT indisvalid) AS indices_invalidos,
       (SELECT count(*) FROM pg_extension e
          JOIN pg_available_extensions a ON a.name = e.extname
         WHERE e.extversion <> a.default_version) AS extensiones_sin_actualizar,
       (SELECT count(*) FROM pg_database
         WHERE datcollversion <> pg_database_collation_actual_version(oid)) AS colacion_cambiada,
       (SELECT count(*) FROM pg_class c
         WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'm')
           AND pg_relation_size(c.oid) > 1048576
           AND NOT EXISTS (SELECT 1 FROM pg_stats s
                            WHERE s.schemaname = 'public' AND s.tablename = c.relname)
       ) AS tablas_sin_estadisticas;
```

| Si no da 0 | Qué hacer |
|---|---|
| `tablas_sin_estadisticas` | La subida no conserva las estadísticas y Supabase las recalcula con la base ya abierta: hasta entonces las consultas van lentas. Esperar 10 minutos; si sigue, `ANALYZE;` |
| `extensiones_sin_actualizar` | `ALTER EXTENSION "<nombre>" UPDATE;` por cada una |
| `colacion_cambiada` | Supabase rehace esos índices solo. Si el aviso sigue al día siguiente, abrir un ticket; no refrescar la versión a mano |
| `indices_invalidos` | `REINDEX INDEX CONCURRENTLY <nombre>;`. Si acaba en `_ccnew` o `_ccold` es el resto de un corte: `DROP INDEX CONCURRENTLY <nombre>;` |

**4.2 Comprobar la aplicación.**

```bash
curl -s https://tenderflow-jrtr.onrender.com/api/v1/health/ready | python -m json.tool
```

`db` en `ok` y `schema_revision` empezando por `ok`. La API se reconecta sola; si a los
5 minutos sigue en error, reiniciar el servicio en Render. Después, entrar en la web,
buscar una licitación y hacerle una pregunta al MCP.

**4.3 Rehacer los índices GIN, solo si las notas de la versión lo piden.** La 17.12 lo
pide: corrige dos fallos que podían dejar un índice GIN devolviendo filas ajenas o
perdiendo alguna, y no arregla los ya construidos. Son doce (los de la búsqueda por
texto, 943 MB el 2026-12-30). No bloquea lecturas ni escrituras, y necesita libre lo que
ocupa el mayor (647 MB). No hace falta que los procesos sigan parados:

```bash
gh workflow run migrate.yml -f mode=reindex-gin
```

Si se corta, la consulta de 4.1 cuenta un índice inválido: se relanza igual, borra lo que
quedó a medias y vuelve a hacer los doce. El tope son 90 minutos; si no caben, subirlo en
`migrate.yml`. Mejor no lanzarlo con `mantenimiento-mensual.yml` en curso, porque espera a
que acabe su transacción. A mano, el comando está en
[`scripts/reindexar_gin.sql`](../../scripts/reindexar_gin.sql).

**4.4 Reactivar.**

```bash
for w in scrape-daily reprocesos pliegos ml-scoring ml-entrenar mantenimiento-mensual healthcheck secretos domain-truth smoke entrega rescate-turnos; do gh workflow enable "$w.yml"; done
```

```bash
gh workflow run scrape-daily.yml
```

`ml-scoring` sale detrás del scrape, y `rescate-turnos` relanza en su hora los turnos
perdidos de su lista. Fuera de ella quedan tres: si la ventana pisó las 09:37 UTC, lanzar
`pliegos.yml`; `secretos` (06:17) y `domain-truth` (07:30) esperan al día siguiente.

Si se fusionó algo entre medias, `migrate.yml` si traía migración y luego `deploy.yml`.

**4.5 Paridad.** Si cambió la versión de `vector` (`SELECT extversion FROM
pg_extension WHERE extname = 'vector'`), subir la constante de
`tests/test_unit_version_postgres.py` y las imágenes que ese test recorre. La versión de
producción que cita su cabecera se actualiza siempre.

## 5. La última: 17.6 → 17.12, el 2026-12-30

- **Corte**: 5 minutos (16:58:55–17:03:57 UTC) con 15 GB. La API se reconectó sola.
- **Después**: mismos recuentos, permisos y políticas RLS. Extensiones, estadísticas y
  colación al día sin tocar nada: las cuatro comprobaciones de 4.1 dieron `0`.
- **CI** se quedó en `pgvector/pgvector:0.8.2-pg17`, que lleva Postgres 17.10: el proyecto
  no publica la 17.12 con `pgvector` 0.8.2, y la búsqueda depende más de esa versión.
