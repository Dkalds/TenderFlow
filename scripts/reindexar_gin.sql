-- Rehace los índices GIN de `public`, de menor a mayor, sin bloquear lecturas ni
-- escrituras. Hace falta al pasar por la 17.12 de Postgres, que corrige cómo se
-- construyen pero no arregla los que ya había (docs/runbooks/postgres-version-menor.md).
--
-- Lo lanza `migrate.yml` con `mode=reindex-gin`. A mano, con el dueño
-- del esquema y una conexión de sesión (puerto 5432):
--   psql -X -v ON_ERROR_STOP=1 "$DATABASE_ADMIN_URL" -f scripts/reindexar_gin.sql
--
-- Sin `--single-transaction`: CONCURRENTLY no corre dentro de una transacción.
-- Si se corta, se relanza: empieza borrando lo que dejó a medias.

\set ECHO queries
\timing on

SET statement_timeout = 0;

-- `_ccnew`: la copia sin terminar. `_ccold`: el viejo, ya sustituido. IF EXISTS porque
-- el servidor puede acabar solo un REINDEX cuyo cliente se cortó, y el resto desaparece.
SELECT format('DROP INDEX CONCURRENTLY IF EXISTS %s;', c.oid::regclass)
  FROM pg_index i
  JOIN pg_class c ON c.oid = i.indexrelid
  JOIN pg_am a ON a.oid = c.relam
 WHERE a.amname = 'gin' AND c.relnamespace = 'public'::regnamespace
   AND NOT i.indisvalid AND c.relname ~ '_cc(new|old)[0-9]*$' \gexec

SELECT format('REINDEX INDEX CONCURRENTLY %s;', c.oid::regclass)
  FROM pg_class c
  JOIN pg_am a ON a.oid = c.relam
 WHERE a.amname = 'gin' AND c.relnamespace = 'public'::regnamespace
 ORDER BY pg_relation_size(c.oid) \gexec

SELECT count(*) AS indices_gin,
       count(*) FILTER (WHERE NOT i.indisvalid) AS invalidos,
       pg_size_pretty(sum(pg_relation_size(c.oid))) AS ocupan
  FROM pg_index i
  JOIN pg_class c ON c.oid = i.indexrelid
  JOIN pg_am a ON a.oid = c.relam
 WHERE a.amname = 'gin' AND c.relnamespace = 'public'::regnamespace;
