-- GENERADO por scripts/gen_mcp_grants.py a partir de mcp_server/catalogo.py.
-- No lo edites a mano: cambia el catálogo y regenera con
--   python scripts/gen_mcp_grants.py
-- (`--check` falla en CI/tests si este fichero está desfasado).
--
-- Rol `tenderflow_mcp` del MCP interno de solo lectura: SELECT sobre las tablas
-- de mercado del catálogo. Las de clientes, usuarios y auditoría solo las lee
-- `tenderflow_mcp_clientes`, un rol sin login que el MCP asume, consulta a consulta,
-- desde `consultar_sql_clientes`. Ninguno ve credenciales ni secretos (api_keys,
-- sessions, TOTP, tokens, tablas OAuth del MCP, cadena de auditoría), ni columnas
-- con hashes de contraseña o secretos de webhook.
-- Transacciones de solo lectura, timeouts y 8 conexiones como máximo.
--
-- Cómo ejecutar (acción manual del usuario — gate secrets+ops, AGENTS.md §6):
--   1. Generar una password fuerte: openssl rand -base64 32
--   2. Sustituir el placeholder <GENERAR_PASSWORD_FUERTE> abajo con esa password.
--   3. Aplicar antes las migraciones (`alembic upgrade head`): el script exige que
--      existan todas las tablas visibles del catálogo y aborta si falta alguna.
--   4. Ejecutar contra Supabase con el rol ADMIN (dueño del schema, DATABASE_ADMIN_URL),
--      de forma atómica (sin estos flags un error a medias deja el rol sin permisos):
--        psql -v ON_ERROR_STOP=1 --single-transaction "$DATABASE_ADMIN_URL" \
--             -f scripts/setup_pg_role_mcp.sql
--   5. Construir MCP_DATABASE_URL con este rol:
--        postgresql://tenderflow_mcp:<password>@<host>:5432/postgres?sslmode=verify-full
--
-- Idempotente: seguro de re-ejecutar (con los flags de arriba, todo o nada). Los GRANT parten de un REVOKE completo, así
-- que una tabla o columna que el catálogo oculte después pierde el acceso.
-- Fallo cerrado: no hay ALTER DEFAULT PRIVILEGES; una tabla nueva es invisible
-- para este rol hasta clasificarla en el catálogo y regenerar este fichero.

-- ── 1. Rol ──────────────────────────────────────────────────────────────────

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_mcp') THEN
        CREATE ROLE tenderflow_mcp LOGIN PASSWORD '<GENERAR_PASSWORD_FUERTE>';  -- pragma: allowlist secret
    END IF;
END $$;

-- ── 2. Límites del rol ──────────────────────────────────────────────────────
DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = 'tenderflow_mcp') THEN RAISE EXCEPTION 'tenderflow_mcp no puede ser superusuario'; END IF; END $$;
ALTER ROLE "tenderflow_mcp" NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 8;
ALTER ROLE "tenderflow_mcp" SET default_transaction_read_only = on;
ALTER ROLE "tenderflow_mcp" SET statement_timeout = '15s';
ALTER ROLE "tenderflow_mcp" SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE "tenderflow_mcp" SET work_mem = '32MB';
ALTER ROLE "tenderflow_mcp" SET search_path = pg_catalog, public;
ALTER ROLE "tenderflow_mcp" SET extra_float_digits = 3;

-- ── 3. Privilegios de lectura y política RLS ───────────────────────────────
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(t, ', ' ORDER BY t) INTO faltan
    FROM unnest(ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'gasto_ia_diario', 'job_locks', 'kpi_snapshots', 'registros_mantenimiento', 'uso_diario']) AS t
    WHERE to_regclass(format('%I.%I', 'public', t)) IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION
            'tenderflow_mcp: faltan tablas visibles en public: %. '
            'Aplica antes `alembic upgrade head`.', faltan;
    END IF;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA "public" FROM "tenderflow_mcp";
REVOKE CREATE ON SCHEMA "public" FROM "tenderflow_mcp";
GRANT USAGE ON SCHEMA "public" TO "tenderflow_mcp";
GRANT SELECT ON "public"."adjudicaciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."contrato_eventos" TO "tenderflow_mcp";
GRANT SELECT ON "public"."contrato_modificaciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."extracciones_retirada" TO "tenderflow_mcp";
GRANT SELECT ON "public"."extraction_runs" TO "tenderflow_mcp";
GRANT SELECT ON "public"."failed_extractions" TO "tenderflow_mcp";
GRANT SELECT ON "public"."ingestion_cursors" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitacion_criterios_adjudicacion" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitacion_garantias" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitacion_solvencia" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitaciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitaciones_duplicados" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitaciones_history" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitaciones_id_anterior" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitaciones_unicas" TO "tenderflow_mcp";
GRANT SELECT ON "public"."lotes" TO "tenderflow_mcp";
GRANT SELECT ON "public"."relanzamientos" TO "tenderflow_mcp";
GRANT SELECT ON "public"."resoluciones_recurso" TO "tenderflow_mcp";
GRANT SELECT ON "public"."resultados_sin_adjudicar" TO "tenderflow_mcp";
GRANT SELECT ON "public"."source_ingestion_health" TO "tenderflow_mcp";
GRANT SELECT ON "public"."acta_extracciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."acta_puntuaciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."documento_chunks" TO "tenderflow_mcp";
GRANT SELECT ON "public"."documento_pages" TO "tenderflow_mcp";
GRANT SELECT ON "public"."documento_vectores" TO "tenderflow_mcp";
GRANT SELECT ON "public"."documentos" TO "tenderflow_mcp";
GRANT SELECT ON "public"."tender_fact_sheets" TO "tenderflow_mcp";
GRANT SELECT ON "public"."certificados_ens" TO "tenderflow_mcp";
GRANT SELECT ON "public"."empresa_aliases" TO "tenderflow_mcp";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "nif", "candidato_empresa_id", "score", "status", "created_at", "resolved_at", "empresa_resuelta_id") ON "public"."empresa_review_queue" TO "tenderflow_mcp";
GRANT SELECT ON "public"."empresas" TO "tenderflow_mcp";
GRANT SELECT ON "public"."grupos_empresariales" TO "tenderflow_mcp";
GRANT SELECT ON "public"."organo_adscripcion" TO "tenderflow_mcp";
GRANT SELECT ON "public"."organo_aliases" TO "tenderflow_mcp";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "dir3", "candidato_organo_id", "score", "status", "created_at", "resolved_at") ON "public"."organo_review_queue" TO "tenderflow_mcp";
GRANT SELECT ON "public"."organos" TO "tenderflow_mcp";
GRANT SELECT ON "public"."pago_administraciones" TO "tenderflow_mcp";
GRANT SELECT ON "public"."ute_miembros" TO "tenderflow_mcp";
GRANT SELECT ON "public"."etiquetas_consenso" TO "tenderflow_mcp";
GRANT SELECT ON "public"."examen_nivel1" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitacion_tecnologia_pliego" TO "tenderflow_mcp";
GRANT SELECT ON "public"."licitacion_tecnologia_score" TO "tenderflow_mcp";
GRANT SELECT ON "public"."llm_modelos" TO "tenderflow_mcp";
GRANT SELECT ON "public"."model_versions" TO "tenderflow_mcp";
GRANT SELECT ON "public"."nivel1_sombra" TO "tenderflow_mcp";
GRANT SELECT ON "public"."ofertas_esperadas" TO "tenderflow_mcp";
GRANT SELECT ON "public"."predicciones_baja" TO "tenderflow_mcp";
GRANT SELECT ON "public"."predicciones_baja_sombra" TO "tenderflow_mcp";
GRANT SELECT ON "public"."predicciones_retencion" TO "tenderflow_mcp";
GRANT SELECT ON "public"."predicciones_retencion_historico" TO "tenderflow_mcp";
GRANT SELECT ON "public"."tasas_anulacion_organo" TO "tenderflow_mcp";
GRANT SELECT ("id", "tecnologia", "keyword", "activa", "origen", "created_at", "updated_at", "medida") ON "public"."tecnologias_keywords" TO "tenderflow_mcp";
GRANT SELECT ON "public"."gasto_ia_diario" TO "tenderflow_mcp";
GRANT SELECT ON "public"."job_locks" TO "tenderflow_mcp";
GRANT SELECT ON "public"."kpi_snapshots" TO "tenderflow_mcp";
GRANT SELECT ON "public"."registros_mantenimiento" TO "tenderflow_mcp";
GRANT SELECT ON "public"."uso_diario" TO "tenderflow_mcp";
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'gasto_ia_diario', 'job_locks', 'kpi_snapshots', 'registros_mantenimiento', 'uso_diario'] LOOP
        CONTINUE WHEN (SELECT relkind = 'v' FROM pg_class
            WHERE oid = to_regclass(format('%I.%I', 'public', t)));
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = t
              AND policyname = 'tenderflow_mcp_read' AND 'tenderflow_mcp' = ANY (roles)
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenderflow_mcp_read ON %I.%I FOR SELECT TO %I USING (true)',
                'public', t, 'tenderflow_mcp'
            );
        END IF;
    END LOOP;
END $$;
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_mcp_clientes') THEN CREATE ROLE "tenderflow_mcp_clientes" NOLOGIN; END IF; END $$;
DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = 'tenderflow_mcp_clientes') THEN RAISE EXCEPTION 'tenderflow_mcp_clientes no puede ser superusuario'; END IF; END $$;
ALTER ROLE "tenderflow_mcp_clientes" NOLOGIN NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
GRANT "tenderflow_mcp_clientes" TO "tenderflow_mcp" WITH INHERIT FALSE, SET TRUE;
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(t, ', ' ORDER BY t) INTO faltan
    FROM unnest(ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'contratos_cartera', 'cuenta_organos', 'cuentas_objetivo', 'etiquetas', 'etiquetas_aplicadas', 'go_no_go_scores', 'go_no_go_weights', 'organization_certifications', 'organization_invitations', 'organization_memberships', 'organization_nifs', 'organization_references', 'organization_report_schedules', 'organization_revenues', 'organization_team_profiles', 'organizations', 'plantillas_aplicadas', 'plantillas_organizacion', 'pursuit_attachments', 'pursuit_comment_mentions', 'pursuit_comments', 'pursuit_events', 'pursuit_tasks', 'pursuits', 'access_grants', 'access_log', 'api_key_tiers', 'audit_log', 'csp_violations', 'mcp_audit_log', 'solicitudes_acceso', 'users', 'follows', 'notification_preferences', 'notification_reads', 'pending_digests', 'radar_dismissals', 'saved_filters', 'user_event_prefs', 'user_notification_settings', 'user_notifications', 'user_profiles', 'watchlist_cpv', 'watchlist_empresas', 'watchlist_items', 'watchlist_rules', 'webhook_deliveries', 'webhooks', 'asistente_feedback', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'ml_feedback', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'client_errors', 'domain_event_dispatches', 'domain_events', 'feature_flags', 'gasto_ia_diario', 'job_locks', 'jobs', 'kpi_snapshots', 'ops_events', 'registros_mantenimiento', 'uso_diario']) AS t
    WHERE to_regclass(format('%I.%I', 'public', t)) IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION
            'tenderflow_mcp: faltan tablas visibles en public: %. '
            'Aplica antes `alembic upgrade head`.', faltan;
    END IF;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA "public" FROM "tenderflow_mcp_clientes";
REVOKE CREATE ON SCHEMA "public" FROM "tenderflow_mcp_clientes";
GRANT USAGE ON SCHEMA "public" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."adjudicaciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."contrato_eventos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."contrato_modificaciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."extracciones_retirada" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."extraction_runs" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."failed_extractions" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."ingestion_cursors" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitacion_criterios_adjudicacion" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitacion_garantias" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitacion_solvencia" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitaciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitaciones_duplicados" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitaciones_history" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitaciones_id_anterior" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitaciones_unicas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."lotes" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."relanzamientos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."resoluciones_recurso" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."resultados_sin_adjudicar" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."source_ingestion_health" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."acta_extracciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."acta_puntuaciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."documento_chunks" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."documento_pages" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."documento_vectores" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."documentos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."tender_fact_sheets" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."certificados_ens" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."empresa_aliases" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "nif", "candidato_empresa_id", "score", "status", "created_at", "resolved_at", "empresa_resuelta_id") ON "public"."empresa_review_queue" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."empresas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."grupos_empresariales" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organo_adscripcion" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organo_aliases" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "dir3", "candidato_organo_id", "score", "status", "created_at", "resolved_at") ON "public"."organo_review_queue" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pago_administraciones" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."ute_miembros" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."contratos_cartera" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."cuenta_organos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."cuentas_objetivo" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."etiquetas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."etiquetas_aplicadas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."go_no_go_scores" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."go_no_go_weights" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_certifications" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "organization_id", "email", "role", "invited_by_user_id", "created_at", "expires_at", "accepted_at", "accepted_user_id", "revoked_at", "revoked_by_user_id") ON "public"."organization_invitations" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_memberships" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_nifs" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_references" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_report_schedules" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_revenues" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organization_team_profiles" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."organizations" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."plantillas_aplicadas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."plantillas_organizacion" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "pursuit_id", "organization_id", "blob_key", "content_type", "size_bytes", "sha256", "uploaded_by_user_id", "indexable", "created_at", "deleted_at", "index_status", "index_embedding_version") ON "public"."pursuit_attachments" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pursuit_comment_mentions" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pursuit_comments" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pursuit_events" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pursuit_tasks" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pursuits" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."access_grants" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."access_log" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."api_key_tiers" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."audit_log" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."csp_violations" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."mcp_audit_log" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."solicitudes_acceso" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "email", "oauth_provider", "oauth_sub", "display_name", "cargo", "created_at", "is_admin", "deactivated_at", "admin_granted_by", "email_verified_at") ON "public"."users" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."follows" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."notification_preferences" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."notification_reads" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."pending_digests" TO "tenderflow_mcp_clientes";
GRANT SELECT ("user_key", "id_externo", "created_at", "score", "banda", "hasta", "accion", "organization_id", "user_id", "desglose", "id", "autor_id", "restaurado_por", "restaurado_at", "revisar_si", "foto", "equipo_id") ON "public"."radar_dismissals" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."saved_filters" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."user_event_prefs" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."user_notification_settings" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."user_notifications" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."user_profiles" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."watchlist_cpv" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."watchlist_empresas" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "user_key", "user_id", "id_externo", "created_at", "organization_id", "visibility") ON "public"."watchlist_items" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."watchlist_rules" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."webhook_deliveries" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "name", "event_types", "active", "created_at", "last_triggered_at", "last_status", "failure_count", "organization_id", "created_by", "formato") ON "public"."webhooks" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."asistente_feedback" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."etiquetas_consenso" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."examen_nivel1" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitacion_tecnologia_pliego" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."licitacion_tecnologia_score" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."llm_modelos" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."ml_feedback" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."model_versions" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."nivel1_sombra" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."ofertas_esperadas" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."predicciones_baja" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."predicciones_baja_sombra" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."predicciones_retencion" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."predicciones_retencion_historico" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."tasas_anulacion_organo" TO "tenderflow_mcp_clientes";
GRANT SELECT ("id", "tecnologia", "keyword", "activa", "origen", "created_at", "updated_at", "medida") ON "public"."tecnologias_keywords" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."client_errors" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."domain_event_dispatches" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."domain_events" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."feature_flags" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."gasto_ia_diario" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."job_locks" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."jobs" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."kpi_snapshots" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."ops_events" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."registros_mantenimiento" TO "tenderflow_mcp_clientes";
GRANT SELECT ON "public"."uso_diario" TO "tenderflow_mcp_clientes";
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'contratos_cartera', 'cuenta_organos', 'cuentas_objetivo', 'etiquetas', 'etiquetas_aplicadas', 'go_no_go_scores', 'go_no_go_weights', 'organization_certifications', 'organization_invitations', 'organization_memberships', 'organization_nifs', 'organization_references', 'organization_report_schedules', 'organization_revenues', 'organization_team_profiles', 'organizations', 'plantillas_aplicadas', 'plantillas_organizacion', 'pursuit_attachments', 'pursuit_comment_mentions', 'pursuit_comments', 'pursuit_events', 'pursuit_tasks', 'pursuits', 'access_grants', 'access_log', 'api_key_tiers', 'audit_log', 'csp_violations', 'mcp_audit_log', 'solicitudes_acceso', 'users', 'follows', 'notification_preferences', 'notification_reads', 'pending_digests', 'radar_dismissals', 'saved_filters', 'user_event_prefs', 'user_notification_settings', 'user_notifications', 'user_profiles', 'watchlist_cpv', 'watchlist_empresas', 'watchlist_items', 'watchlist_rules', 'webhook_deliveries', 'webhooks', 'asistente_feedback', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'ml_feedback', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'client_errors', 'domain_event_dispatches', 'domain_events', 'feature_flags', 'gasto_ia_diario', 'job_locks', 'jobs', 'kpi_snapshots', 'ops_events', 'registros_mantenimiento', 'uso_diario'] LOOP
        CONTINUE WHEN (SELECT relkind = 'v' FROM pg_class
            WHERE oid = to_regclass(format('%I.%I', 'public', t)));
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = t
              AND policyname = 'tenderflow_mcp_clientes_read' AND 'tenderflow_mcp_clientes' = ANY (roles)
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenderflow_mcp_clientes_read ON %I.%I FOR SELECT TO %I USING (true)',
                'public', t, 'tenderflow_mcp_clientes'
            );
        END IF;
    END LOOP;
END $$;

-- ── 4. Rol del proceso del MCP (su DATABASE_URL) ────────────────────────────
-- Nace sin login ni contraseña; lo activa el propietario a mano:
-- docs/runbooks/mcp-interno.md, «Rol propio para DATABASE_URL».
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_mcp_app') THEN CREATE ROLE "tenderflow_mcp_app" NOLOGIN; END IF; END $$;
DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = 'tenderflow_mcp_app') THEN RAISE EXCEPTION 'tenderflow_mcp_app no puede ser superusuario'; END IF; END $$;
ALTER ROLE "tenderflow_mcp_app" NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 10;
ALTER ROLE "tenderflow_mcp_app" SET search_path = pg_catalog, public;
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(t, ', ' ORDER BY t) INTO faltan
    FROM unnest(ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'contratos_cartera', 'cuenta_organos', 'cuentas_objetivo', 'etiquetas', 'etiquetas_aplicadas', 'go_no_go_scores', 'go_no_go_weights', 'organization_certifications', 'organization_invitations', 'organization_memberships', 'organization_nifs', 'organization_references', 'organization_report_schedules', 'organization_revenues', 'organization_team_profiles', 'organizations', 'plantillas_aplicadas', 'plantillas_organizacion', 'pursuit_attachments', 'pursuit_comment_mentions', 'pursuit_comments', 'pursuit_events', 'pursuit_tasks', 'pursuits', 'access_grants', 'access_log', 'api_key_tiers', 'audit_log', 'csp_violations', 'mcp_audit_log', 'solicitudes_acceso', 'users', 'follows', 'notification_preferences', 'notification_reads', 'pending_digests', 'radar_dismissals', 'saved_filters', 'user_event_prefs', 'user_notification_settings', 'user_notifications', 'user_profiles', 'watchlist_cpv', 'watchlist_empresas', 'watchlist_items', 'watchlist_rules', 'webhook_deliveries', 'webhooks', 'asistente_feedback', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'ml_feedback', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'client_errors', 'domain_event_dispatches', 'domain_events', 'feature_flags', 'gasto_ia_diario', 'job_locks', 'jobs', 'kpi_snapshots', 'ops_events', 'registros_mantenimiento', 'uso_diario', 'api_keys', 'audit_chain_state', 'mcp_oauth_clients', 'mcp_oauth_tokens', 'rate_limits', 'totp_recovery_codes', 'totp_secrets']) AS t
    WHERE to_regclass(format('%I.%I', 'public', t)) IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION
            'tenderflow_mcp: faltan tablas visibles en public: %. '
            'Aplica antes `alembic upgrade head`.', faltan;
    END IF;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA "public" FROM "tenderflow_mcp_app";
REVOKE CREATE ON SCHEMA "public" FROM "tenderflow_mcp_app";
GRANT USAGE ON SCHEMA "public" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."adjudicaciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."contrato_eventos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."contrato_modificaciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."extracciones_retirada" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."extraction_runs" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."failed_extractions" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."ingestion_cursors" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitacion_criterios_adjudicacion" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitacion_garantias" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitacion_solvencia" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitaciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitaciones_duplicados" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitaciones_history" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitaciones_id_anterior" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitaciones_unicas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."lotes" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."relanzamientos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."resoluciones_recurso" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."resultados_sin_adjudicar" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."source_ingestion_health" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."acta_extracciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."acta_puntuaciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."documento_chunks" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."documento_pages" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."documento_vectores" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."documentos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."tender_fact_sheets" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."certificados_ens" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."empresa_aliases" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "nif", "candidato_empresa_id", "score", "status", "created_at", "resolved_at", "empresa_resuelta_id") ON "public"."empresa_review_queue" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."empresas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."grupos_empresariales" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organo_adscripcion" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organo_aliases" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "nombre_original", "alias_normalizado", "dir3", "candidato_organo_id", "score", "status", "created_at", "resolved_at") ON "public"."organo_review_queue" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pago_administraciones" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."ute_miembros" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."contratos_cartera" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."cuenta_organos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."cuentas_objetivo" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."etiquetas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."etiquetas_aplicadas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."go_no_go_scores" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."go_no_go_weights" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_certifications" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "organization_id", "email", "role", "invited_by_user_id", "created_at", "expires_at", "accepted_at", "accepted_user_id", "revoked_at", "revoked_by_user_id") ON "public"."organization_invitations" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_memberships" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_nifs" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_references" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_report_schedules" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_revenues" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organization_team_profiles" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."organizations" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."plantillas_aplicadas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."plantillas_organizacion" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "pursuit_id", "organization_id", "blob_key", "content_type", "size_bytes", "sha256", "uploaded_by_user_id", "indexable", "created_at", "deleted_at", "index_status", "index_embedding_version") ON "public"."pursuit_attachments" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pursuit_comment_mentions" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pursuit_comments" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pursuit_events" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pursuit_tasks" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pursuits" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."access_grants" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."access_log" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."api_key_tiers" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."audit_log" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."csp_violations" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."mcp_audit_log" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."solicitudes_acceso" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "email", "oauth_provider", "oauth_sub", "display_name", "cargo", "created_at", "is_admin", "deactivated_at", "admin_granted_by", "email_verified_at") ON "public"."users" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."follows" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."notification_preferences" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."notification_reads" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."pending_digests" TO "tenderflow_mcp_app";
GRANT SELECT ("user_key", "id_externo", "created_at", "score", "banda", "hasta", "accion", "organization_id", "user_id", "desglose", "id", "autor_id", "restaurado_por", "restaurado_at", "revisar_si", "foto", "equipo_id") ON "public"."radar_dismissals" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."saved_filters" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."user_event_prefs" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."user_notification_settings" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."user_notifications" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."user_profiles" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."watchlist_cpv" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."watchlist_empresas" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "user_key", "user_id", "id_externo", "created_at", "organization_id", "visibility") ON "public"."watchlist_items" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."watchlist_rules" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."webhook_deliveries" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "name", "event_types", "active", "created_at", "last_triggered_at", "last_status", "failure_count", "organization_id", "created_by", "formato") ON "public"."webhooks" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."asistente_feedback" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."etiquetas_consenso" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."examen_nivel1" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitacion_tecnologia_pliego" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."licitacion_tecnologia_score" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."llm_modelos" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."ml_feedback" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."model_versions" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."nivel1_sombra" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."ofertas_esperadas" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."predicciones_baja" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."predicciones_baja_sombra" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."predicciones_retencion" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."predicciones_retencion_historico" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."tasas_anulacion_organo" TO "tenderflow_mcp_app";
GRANT SELECT ("id", "tecnologia", "keyword", "activa", "origen", "created_at", "updated_at", "medida") ON "public"."tecnologias_keywords" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."client_errors" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."domain_event_dispatches" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."domain_events" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."feature_flags" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."gasto_ia_diario" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."job_locks" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."jobs" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."kpi_snapshots" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."ops_events" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."registros_mantenimiento" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."uso_diario" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."api_keys" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."audit_chain_state" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."mcp_oauth_clients" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."mcp_oauth_tokens" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."rate_limits" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."totp_recovery_codes" TO "tenderflow_mcp_app";
GRANT SELECT ON "public"."totp_secrets" TO "tenderflow_mcp_app";
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['adjudicaciones', 'contrato_eventos', 'contrato_modificaciones', 'extracciones_retirada', 'extraction_runs', 'failed_extractions', 'ingestion_cursors', 'licitacion_criterios_adjudicacion', 'licitacion_garantias', 'licitacion_solvencia', 'licitaciones', 'licitaciones_duplicados', 'licitaciones_history', 'licitaciones_id_anterior', 'licitaciones_unicas', 'lotes', 'relanzamientos', 'resoluciones_recurso', 'resultados_sin_adjudicar', 'source_ingestion_health', 'acta_extracciones', 'acta_puntuaciones', 'documento_chunks', 'documento_pages', 'documento_vectores', 'documentos', 'tender_fact_sheets', 'certificados_ens', 'empresa_aliases', 'empresa_review_queue', 'empresas', 'grupos_empresariales', 'organo_adscripcion', 'organo_aliases', 'organo_review_queue', 'organos', 'pago_administraciones', 'ute_miembros', 'contratos_cartera', 'cuenta_organos', 'cuentas_objetivo', 'etiquetas', 'etiquetas_aplicadas', 'go_no_go_scores', 'go_no_go_weights', 'organization_certifications', 'organization_invitations', 'organization_memberships', 'organization_nifs', 'organization_references', 'organization_report_schedules', 'organization_revenues', 'organization_team_profiles', 'organizations', 'plantillas_aplicadas', 'plantillas_organizacion', 'pursuit_attachments', 'pursuit_comment_mentions', 'pursuit_comments', 'pursuit_events', 'pursuit_tasks', 'pursuits', 'access_grants', 'access_log', 'api_key_tiers', 'audit_log', 'csp_violations', 'mcp_audit_log', 'solicitudes_acceso', 'users', 'follows', 'notification_preferences', 'notification_reads', 'pending_digests', 'radar_dismissals', 'saved_filters', 'user_event_prefs', 'user_notification_settings', 'user_notifications', 'user_profiles', 'watchlist_cpv', 'watchlist_empresas', 'watchlist_items', 'watchlist_rules', 'webhook_deliveries', 'webhooks', 'asistente_feedback', 'etiquetas_consenso', 'examen_nivel1', 'licitacion_tecnologia_pliego', 'licitacion_tecnologia_score', 'llm_modelos', 'ml_feedback', 'model_versions', 'nivel1_sombra', 'ofertas_esperadas', 'predicciones_baja', 'predicciones_baja_sombra', 'predicciones_retencion', 'predicciones_retencion_historico', 'tasas_anulacion_organo', 'tecnologias_keywords', 'client_errors', 'domain_event_dispatches', 'domain_events', 'feature_flags', 'gasto_ia_diario', 'job_locks', 'jobs', 'kpi_snapshots', 'ops_events', 'registros_mantenimiento', 'uso_diario', 'api_keys', 'audit_chain_state', 'mcp_oauth_clients', 'mcp_oauth_tokens', 'rate_limits', 'totp_recovery_codes', 'totp_secrets'] LOOP
        CONTINUE WHEN (SELECT relkind = 'v' FROM pg_class
            WHERE oid = to_regclass(format('%I.%I', 'public', t)));
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = t
              AND policyname = 'tenderflow_mcp_app_read' AND 'tenderflow_mcp_app' = ANY (roles)
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenderflow_mcp_app_read ON %I.%I FOR SELECT TO %I USING (true)',
                'public', t, 'tenderflow_mcp_app'
            );
        END IF;
    END LOOP;
END $$;
GRANT INSERT, UPDATE ON "public"."audit_chain_state" TO "tenderflow_mcp_app";
GRANT INSERT ON "public"."audit_log" TO "tenderflow_mcp_app";
GRANT INSERT ON "public"."mcp_audit_log" TO "tenderflow_mcp_app";
GRANT INSERT ON "public"."ops_events" TO "tenderflow_mcp_app";
GRANT INSERT, UPDATE, DELETE ON "public"."mcp_oauth_clients" TO "tenderflow_mcp_app";
GRANT INSERT, UPDATE, DELETE ON "public"."mcp_oauth_tokens" TO "tenderflow_mcp_app";
GRANT INSERT, DELETE ON "public"."rate_limits" TO "tenderflow_mcp_app";
GRANT UPDATE ON "public"."totp_recovery_codes" TO "tenderflow_mcp_app";
GRANT UPDATE ON "public"."totp_secrets" TO "tenderflow_mcp_app";
GRANT USAGE ON ALL SEQUENCES IN SCHEMA "public" TO "tenderflow_mcp_app";
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['audit_chain_state', 'audit_log', 'mcp_audit_log', 'ops_events', 'mcp_oauth_clients', 'mcp_oauth_tokens', 'rate_limits', 'totp_recovery_codes', 'totp_secrets'] LOOP
        CONTINUE WHEN (SELECT relkind = 'v' FROM pg_class
            WHERE oid = to_regclass(format('%I.%I', 'public', t)));
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = t
              AND policyname = 'tenderflow_mcp_app_write' AND 'tenderflow_mcp_app' = ANY (roles)
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenderflow_mcp_app_write ON %I.%I FOR ALL TO %I USING (true) WITH CHECK (true)',
                'public', t, 'tenderflow_mcp_app'
            );
        END IF;
    END LOOP;
END $$;
