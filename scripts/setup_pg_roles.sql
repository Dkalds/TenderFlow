-- `tenderflow_app`: el rol de la app, el scheduler y el scraper. Lee y escribe datos,
-- pero no puede crear ni alterar tablas ni saltarse la RLS: si su credencial se
-- filtra, el esquema queda a salvo.
--
-- Lo aplica `migrate.yml` con el rol dueño, detrás de cada migración y al cambiar este
-- fichero. Es idempotente y no toca LOGIN ni la contraseña: nace NOLOGIN y lo activa
-- el propietario (docs/runbooks/persistence-tripwires.md, Parte 1).
--
-- Tiene que ejecutarlo el dueño de las tablas: `ALTER DEFAULT PRIVILEGES` solo alcanza
-- a lo que cree quien lo ejecuta.
--
-- Se lanza con psql y sin `--single-transaction`: la sección 3 hace un commit por tabla.
--
-- Los roles del MCP viven en `scripts/setup_pg_role_mcp.sql`, que es generado.

-- CREATE POLICY bloquea la tabla entera: mejor fallar y repetir que tener a la app
-- esperando detrás de una consulta larga.
SET lock_timeout = '5s';

-- ── 1. Rol ──────────────────────────────────────────────────────────────────

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN
        CREATE ROLE tenderflow_app NOLOGIN;
    END IF;
    -- Supabase no deja escribir el atributo SUPERUSER, ni para quitarlo.
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = 'tenderflow_app') THEN
        RAISE EXCEPTION 'tenderflow_app no puede ser superusuario';
    END IF;
END $$;

ALTER ROLE tenderflow_app NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
-- Para quien conecte sin el pool de db/connection.py, que fija los suyos.
ALTER ROLE tenderflow_app SET statement_timeout = '30s';
ALTER ROLE tenderflow_app SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE tenderflow_app SET search_path = pg_catalog, public;

-- ── 2. Privilegios ──────────────────────────────────────────────────────────

GRANT USAGE ON SCHEMA public TO tenderflow_app;
REVOKE CREATE ON SCHEMA public FROM tenderflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tenderflow_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tenderflow_app;
-- La app la lee para saber qué esquema hay; escribirla desviaría las migraciones.
REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM tenderflow_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO tenderflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO tenderflow_app;

DO $$
DECLARE
    f regprocedure;
    v name;
BEGIN
    -- Alguna migración le quita EXECUTE a PUBLIC (v181). Las de trigger no lo necesitan
    -- para dispararse, y una SECURITY DEFINER daría los permisos del dueño.
    FOR f IN
        SELECT p.oid::regprocedure
        FROM pg_proc p
        WHERE p.pronamespace = 'public'::regnamespace
          AND NOT p.prosecdef
          AND p.prorettype NOT IN ('trigger'::regtype, 'event_trigger'::regtype)
          AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
    LOOP
        EXECUTE format('GRANT EXECUTE ON ROUTINE %s TO tenderflow_app', f);
    END LOOP;

    -- REFRESH MATERIALIZED VIEW sin ser el dueño (Postgres 17).
    FOR v IN SELECT matviewname FROM pg_matviews WHERE schemaname = 'public' LOOP
        EXECUTE format('GRANT MAINTAIN ON public.%I TO tenderflow_app', v);
    END LOOP;
END $$;

-- ── 3. Políticas RLS ────────────────────────────────────────────────────────
-- Sin política, un rol que no es dueño no ve ninguna fila. Es permisiva entera porque
-- `tenderflow_app` es la aplicación, no un usuario: el aislamiento por organización lo
-- ponen los repositorios y lo respaldan las políticas restrictivas `tenant_guard_*`
-- (v128), que a este rol sí le aplican.

DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN
        SELECT tablename FROM pg_tables
        WHERE schemaname = 'public' AND tablename <> 'alembic_version'
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = r.tablename
              AND policyname = 'tenderflow_app_full_access'
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenderflow_app_full_access ON public.%I '
                'FOR ALL TO tenderflow_app USING (true) WITH CHECK (true)',
                r.tablename
            );
            COMMIT;  -- suelta el bloqueo de esta tabla antes de pedir el de la siguiente
        END IF;
    END LOOP;
END $$;
