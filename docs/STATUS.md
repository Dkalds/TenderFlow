---
tags: [status, generado]
---

# Estado del proyecto (derivado del código)

<!-- generado por scripts/gen_status.py — no editar a mano -->

Generado: 2027-01-02

## Workflows de GitHub Actions: qué corre cuándo

Los horarios son UTC. El porqué, cuando lo hay, está en la cabecera del fichero.

| Workflow | Nombre en Actions | PR | Push | Programado | A mano | Encadenado |
|---|---|---|---|---|---|---|
| [`busqueda-semantica.yml`](../.github/workflows/busqueda-semantica.yml) | Medir la búsqueda por significado |  |  | `27 13 * * 0` | sí |  |
| [`ci.yml`](../.github/workflows/ci.yml) | CI | sí | master, main, develop |  |  |  |
| [`deploy.yml`](../.github/workflows/deploy.yml) | Deploy a producción (Render) |  |  |  | sí | lo llama `entrega.yml` |
| [`domain-truth.yml`](../.github/workflows/domain-truth.yml) | Domain truth audit |  |  | `30 7 * * *` | sí |  |
| [`entrega.yml`](../.github/workflows/entrega.yml) | Entrega continua (migrar y desplegar) |  |  |  |  | al terminar «CI» |
| [`etiquetas-tecnologia.yml`](../.github/workflows/etiquetas-tecnologia.yml) | Etiquetas de tecnología (medir / recalcular) |  |  |  | sí |  |
| [`fallos.yml`](../.github/workflows/fallos.yml) | Issues de fallos |  |  |  |  | al terminar «CI, Clasificador de informática (examinar, entrenar, activar), Deploy a producción (Render), Domain truth audit, Entrega continua (migrar y desplegar), Etiquetas de tecnología (medir / recalcular), Healthcheck, Mantenimiento mensual (simulacro e informe), Medir la búsqueda por significado, Apply DB migrations (alembic), Entrenar y publicar modelos ML, ML scoring predicciones, Modelos de IA (probar y relevar), Mutation sample, Operaciones manuales de datos, Pliegos (fetch + chunking + embeddings + fichas), Recuperar contraseña (prueba semanal), Relectura completa de PSCP (fin de semana), Reprocesos nocturnos (reglas nuevas sobre datos guardados), Rescate de turnos programados, Scrape PLACSP bulk (refresh de N meses — manual), Scrape PLACSP diario (ATOM live feed + conectores), Custodia de secretos, Security scans, Smoke sintético post-deploy» |
| [`healthcheck.yml`](../.github/workflows/healthcheck.yml) | Healthcheck |  |  | `47 */6 * * *` | sí |  |
| [`mantenimiento-mensual.yml`](../.github/workflows/mantenimiento-mensual.yml) | Mantenimiento mensual (simulacro e informe) |  |  | `41 2 2 * *` | sí |  |
| [`migrate.yml`](../.github/workflows/migrate.yml) | Apply DB migrations (alembic) |  | master, main |  | sí | lo llama `entrega.yml` |
| [`ml-entrenar.yml`](../.github/workflows/ml-entrenar.yml) | Entrenar y publicar modelos ML |  |  | `10 3 1 * *`, `10 11 1 * *` | sí |  |
| [`ml-scoring.yml`](../.github/workflows/ml-scoring.yml) | ML scoring predicciones |  |  | `13 7 * * *` | sí | al terminar «Scrape PLACSP diario (ATOM live feed + conectores)» |
| [`modelos-ia.yml`](../.github/workflows/modelos-ia.yml) | Modelos de IA (probar y relevar) |  |  | `43 5 * * *` | sí |  |
| [`mutation-sample.yml`](../.github/workflows/mutation-sample.yml) | Mutation sample |  |  | `0 4 * * 0` | sí |  |
| [`nivel1.yml`](../.github/workflows/nivel1.yml) | Clasificador de informática (examinar, entrenar, activar) |  |  | `8 2 * * *` | sí |  |
| [`operaciones-datos.yml`](../.github/workflows/operaciones-datos.yml) | Operaciones manuales de datos |  |  |  | sí |  |
| [`pliegos.yml`](../.github/workflows/pliegos.yml) | Pliegos (fetch + chunking + embeddings + fichas) |  |  | `37 9 * * *` | sí |  |
| [`pr-title.yml`](../.github/workflows/pr-title.yml) | PR title | sí |  |  |  |  |
| [`recuperacion-contrasena.yml`](../.github/workflows/recuperacion-contrasena.yml) | Recuperar contraseña (prueba semanal) |  |  | `19 10 * * 3` | sí |  |
| [`relectura-pscp.yml`](../.github/workflows/relectura-pscp.yml) | Relectura completa de PSCP (fin de semana) |  |  | `52 21 * * 6` | sí |  |
| [`reprocesos.yml`](../.github/workflows/reprocesos.yml) | Reprocesos nocturnos (reglas nuevas sobre datos guardados) |  |  | `52 1 * * *` | sí |  |
| [`rescate-turnos.yml`](../.github/workflows/rescate-turnos.yml) | Rescate de turnos programados |  |  | `41 * * * *` | sí |  |
| [`scrape-bulk.yml`](../.github/workflows/scrape-bulk.yml) | Scrape PLACSP bulk (refresh de N meses — manual) |  |  |  | sí |  |
| [`scrape-daily.yml`](../.github/workflows/scrape-daily.yml) | Scrape PLACSP diario (ATOM live feed + conectores) |  |  | `23 */4 * * *` | sí |  |
| [`secretos.yml`](../.github/workflows/secretos.yml) | Custodia de secretos |  |  | `17 6 * * *`, `37 6 * * 1` | sí |  |
| [`security.yml`](../.github/workflows/security.yml) | Security scans |  |  | `0 5 * * 1` | sí |  |
| [`smoke.yml`](../.github/workflows/smoke.yml) | Smoke sintético post-deploy |  |  | `*/15 * * * *` | sí |  |

## Paridad de planos de orquestación (ADR-012)

| Job | Plano | Cubierto por |
|---|---|---|
| `daily_atom` | actions | python -m scheduler.run_update |
| `recent_bulk` | manual | python -m scheduler.run_update (workflow_dispatch) |
| `retention_cleanup` | pipeline | CANONICAL_STEPS[retention_cleanup] |
| `ml_scoring_baja` | actions | python -m scheduler.jobs.ml_predicciones |
| `ml_retrain_baja` | actions | python -m scheduler.jobs.ml_predicciones |
| `documentos_embeddings` | actions | python -m scheduler.jobs.documentos_embeddings |
| `dlq_retry` | pipeline | CANONICAL_STEPS[dlq_retry] |
| `webhook_reintentos` | pipeline | CANONICAL_STEPS[webhook_reintentos] |
| `event_dispatch` | pipeline | CANONICAL_STEPS[event_dispatch] |
| `digest_daily` | pipeline | CANONICAL_STEPS[digests] |
| `watchlist_rules` | pipeline | CANONICAL_STEPS[watchlist_notify] |
| `llm_tech_labeling` | pipeline | CANONICAL_STEPS[llm_tech_labeling] |
| `llm_models_canary` | pipeline | CANONICAL_STEPS[llm_models_canary] |
| `anomaly_checks` | pipeline | CANONICAL_STEPS[anomaly_checks] |
| `drift_report` | pipeline | CANONICAL_STEPS[drift_checks] |
| `ficha_pliego` | cola | tenderflow-api (ADR-028 §G) |
| `export_pdf` | cola | tenderflow-api (ADR-028 §G) |
| `despacho_eventos` | cola | tenderflow-api (ADR-028 §G) |
| `puntuaciones_acta` | cola | tenderflow-api (ADR-028 §G) |
| `indexado_adjunto` | cola | tenderflow-api (ADR-028 §G) |
| `revision_documento` | cola | tenderflow-api (ADR-028 §G) |
| `solicitud_acceso` | cola | tenderflow-api (ADR-028 §G) |
| `acceso_invitado` | cola | tenderflow-api (ADR-028 §G) |
| `custodia` | cola | tenderflow-api (ADR-028 §G) |
| `emitir_clave_smoke` | cola | tenderflow-api (ADR-028 §G) |
| `cerrar_rotacion_smoke` | cola | tenderflow-api (ADR-028 §G) |
| `auditar_automaticas` | cola | tenderflow-api (ADR-028 §G) |
| `resumen_a_su_hora` | cola | tenderflow-api (ADR-028 §G) |
| `avisos_push` | cola | tenderflow-api (ADR-028 §G) |
| `paso_pipeline` | pipeline | cierre de la pasada (Actions) |

**30 jobs, todos con plano verificado.**

## Ratchet TID251 — acceso directo a BD fuera de repositories

**0 archivos** en whitelist (solo puede decrecer).

Último descenso: 2026-11-19 (desde 2)


## Ratchet `user_key` — identidad derivada del correo (D18, fase 1)

**26 ficheros** de producción usan `user_key` (lista congelada: 26; solo puede decrecer).

Último descenso: 2026-12-31 (desde 27)

`scripts/check_user_key_ratchet.py` falla ante un fichero nuevo que la use. Llega a cero con T4, que migra a `user_id` con columna doble y lectura dual; hasta entonces cambiar de correo pierde los datos que cuelgan de esa clave. No cuenta `tests/` ni `db/alembic/versions/`.

## Ratchet de capas — imports contra el orden de paquetes

**0 imports** van de una capa a otra superior (lista congelada; solo puede decrecer).

Último descenso: 2026-12-02 (desde 5)

`scripts/check_layers.py` falla ante uno nuevo, también si está dentro de una función. Orden, de abajo arriba: `config < observability < shared < llm < db < services < scraper < scheduler < api < mcp_server`.


## Motor de la suite de tests (ADR-018)

✅ la suite corre contra Postgres y el job es bloqueante

## Superficie de la API

**390 endpoints** expuestos.

Línea base congelada: **278** (solo puede decrecer). Añadidos después, cada uno con su motivo: **112** (`scripts/check_api_surface.py`).

<details><summary>Ver listado</summary>

| Método | Ruta |
|---|---|
| GET | `/` |
| GET | `/api/docs` |
| GET | `/api/openapi.json` |
| GET | `/api/redoc` |
| GET | `/api/v1/adjudicaciones` |
| GET | `/api/v1/admin/altas` |
| GET | `/api/v1/admin/api-keys` |
| DELETE | `/api/v1/admin/api-keys/{key_id}` |
| GET | `/api/v1/admin/auditoria` |
| GET | `/api/v1/admin/avisos` |
| GET | `/api/v1/admin/base-datos` |
| GET | `/api/v1/admin/correos` |
| GET | `/api/v1/admin/dlq` |
| POST | `/api/v1/admin/dlq/{failure_id}/descartar` |
| POST | `/api/v1/admin/dlq/{failure_id}/reintentar` |
| GET | `/api/v1/admin/ejecuciones` |
| GET | `/api/v1/admin/expedientes/{id_externo:path}` |
| GET | `/api/v1/admin/ia` |
| GET | `/api/v1/admin/organizaciones` |
| GET | `/api/v1/admin/pliegos` |
| GET | `/api/v1/admin/revision/duplicados` |
| POST | `/api/v1/admin/revision/duplicados/{id_externo:path}/resolver` |
| GET | `/api/v1/admin/revision/organos` |
| POST | `/api/v1/admin/revision/organos/{revision_id}/resolver` |
| GET | `/api/v1/admin/revision/reportes` |
| POST | `/api/v1/admin/revision/reportes/{reporte_id}/resolver` |
| GET | `/api/v1/admin/revision/verdad` |
| GET | `/api/v1/admin/solicitudes-acceso` |
| GET | `/api/v1/admin/solicitudes-acceso/grants` |
| POST | `/api/v1/admin/solicitudes-acceso/grants` |
| DELETE | `/api/v1/admin/solicitudes-acceso/grants/{grant_id}` |
| POST | `/api/v1/admin/solicitudes-acceso/grants/{grant_id}/aviso` |
| GET | `/api/v1/admin/solicitudes-acceso/invitados` |
| PATCH | `/api/v1/admin/solicitudes-acceso/{solicitud_id}` |
| GET | `/api/v1/admin/tareas` |
| POST | `/api/v1/admin/tareas/{workflow}/lanzar` |
| GET | `/api/v1/admin/users` |
| GET | `/api/v1/admin/users/{user_id}` |
| PUT | `/api/v1/admin/users/{user_id}/admin` |
| GET | `/api/v1/admin/users/{user_id}/aviso` |
| POST | `/api/v1/admin/users/{user_id}/deactivate` |
| GET | `/api/v1/analytics/calendario/vencimientos` |
| GET | `/api/v1/analytics/compare-periods` |
| GET | `/api/v1/analytics/competitors` |
| GET | `/api/v1/analytics/forecast/retendering` |
| GET | `/api/v1/analytics/forecast/volume` |
| GET | `/api/v1/analytics/geography` |
| GET | `/api/v1/analytics/mercado` |
| GET | `/api/v1/analytics/organos` |
| GET | `/api/v1/analytics/organos/{organo:path}` |
| GET | `/api/v1/analytics/overview` |
| GET | `/api/v1/analytics/quality` |
| GET | `/api/v1/analytics/resumen/desde-mi-ultima-visita` |
| POST | `/api/v1/analytics/resumen/desde-mi-ultima-visita/visto` |
| GET | `/api/v1/analytics/resumen/hoy` |
| GET | `/api/v1/analytics/resumen/novedades` |
| GET | `/api/v1/analytics/resumen/sankey` |
| GET | `/api/v1/analytics/resumen/timeline` |
| GET | `/api/v1/analytics/resumen/top` |
| GET | `/api/v1/analytics/scoring` |
| GET | `/api/v1/analytics/source-freshness` |
| GET | `/api/v1/analytics/tecnologias` |
| GET | `/api/v1/analytics/tecnologias/detail` |
| GET | `/api/v1/analytics/trends` |
| GET | `/api/v1/analytics/trends-cpv` |
| GET | `/api/v1/analytics/utes` |
| POST | `/api/v1/ask` |
| GET | `/api/v1/ask/models` |
| POST | `/api/v1/auth/dev-login` |
| POST | `/api/v1/auth/login` |
| POST | `/api/v1/auth/logout` |
| POST | `/api/v1/auth/logout-all` |
| GET | `/api/v1/auth/me` |
| GET | `/api/v1/auth/oauth/google/authorize` |
| GET | `/api/v1/auth/oauth/google/callback` |
| GET | `/api/v1/auth/oauth/{provider}/authorize` |
| GET | `/api/v1/auth/oauth/{provider}/callback` |
| POST | `/api/v1/auth/password-reset/confirm` |
| POST | `/api/v1/auth/password-reset/request` |
| POST | `/api/v1/auth/password/change` |
| POST | `/api/v1/auth/password/first` |
| POST | `/api/v1/auth/register` |
| DELETE | `/api/v1/auth/totp` |
| POST | `/api/v1/auth/totp/confirm` |
| POST | `/api/v1/auth/totp/recovery-codes` |
| POST | `/api/v1/auth/totp/setup` |
| POST | `/api/v1/auth/totp/verify` |
| POST | `/api/v1/auth/verify-email` |
| GET | `/api/v1/competitive/bajas` |
| GET | `/api/v1/competitive/bajas/referencia` |
| GET | `/api/v1/competitive/cuota` |
| GET | `/api/v1/competitive/empresas/{empresa_id}/adjudicaciones` |
| GET | `/api/v1/competitive/empresas/{empresa_id}/perfil` |
| GET | `/api/v1/competitive/empresas/{empresa_key}/contra-mi` |
| GET | `/api/v1/competitive/hhi` |
| GET | `/api/v1/competitive/partners` |
| GET | `/api/v1/competitive/renovaciones` |
| GET | `/api/v1/competitive/renovaciones/resumen` |
| GET | `/api/v1/competitive/watchlist` |
| POST | `/api/v1/competitive/watchlist` |
| GET | `/api/v1/competitive/watchlist/movimientos` |
| DELETE | `/api/v1/competitive/watchlist/{empresa_id}` |
| GET | `/api/v1/cuentas` |
| POST | `/api/v1/cuentas` |
| GET | `/api/v1/cuentas/buscar-organos` |
| DELETE | `/api/v1/cuentas/por-organo` |
| GET | `/api/v1/cuentas/resumen` |
| DELETE | `/api/v1/cuentas/{cuenta_id}` |
| GET | `/api/v1/cuentas/{cuenta_id}` |
| PATCH | `/api/v1/cuentas/{cuenta_id}` |
| POST | `/api/v1/cuentas/{cuenta_id}/organos` |
| DELETE | `/api/v1/cuentas/{cuenta_id}/organos/{cuenta_organo_id}` |
| GET | `/api/v1/empresas` |
| GET | `/api/v1/empresas/reviews` |
| POST | `/api/v1/empresas/reviews` |
| POST | `/api/v1/empresas/reviews/{review_id}` |
| GET | `/api/v1/empresas/stats` |
| GET | `/api/v1/empresas/{empresa_id}` |
| GET | `/api/v1/etiquetas` |
| POST | `/api/v1/etiquetas` |
| POST | `/api/v1/etiquetas/aplicar` |
| POST | `/api/v1/etiquetas/por-objeto` |
| POST | `/api/v1/etiquetas/quitar` |
| DELETE | `/api/v1/etiquetas/{etiqueta_id}` |
| GET | `/api/v1/exports/calendario.ics` |
| GET | `/api/v1/exports/calendario/enlace` |
| GET | `/api/v1/exports/crm` |
| GET | `/api/v1/exports/descargas/{job_id}` |
| GET | `/api/v1/exports/download` |
| GET | `/api/v1/feature-flags` |
| PUT | `/api/v1/feature-flags` |
| POST | `/api/v1/feedback` |
| POST | `/api/v1/feedback/asistente` |
| GET | `/api/v1/feedback/asistente/peores` |
| GET | `/api/v1/feedback/asistente/resumen` |
| GET | `/api/v1/feedback/model-info` |
| GET | `/api/v1/feedback/queue` |
| GET | `/api/v1/feedback/stats` |
| GET | `/api/v1/feedback/taxonomia` |
| GET | `/api/v1/follows` |
| POST | `/api/v1/follows` |
| DELETE | `/api/v1/follows/{target_type}/{target_id:path}` |
| GET | `/api/v1/health` |
| GET | `/api/v1/health/live` |
| GET | `/api/v1/health/ready` |
| POST | `/api/v1/investigador/criba` |
| POST | `/api/v1/investigador/exportar` |
| GET | `/api/v1/investigador/preguntar` |
| POST | `/api/v1/investigador/preguntar` |
| GET | `/api/v1/jobs/{job_id}` |
| GET | `/api/v1/licitaciones` |
| POST | `/api/v1/licitaciones/bulk-get` |
| POST | `/api/v1/licitaciones/comparar` |
| GET | `/api/v1/licitaciones/cursor` |
| GET | `/api/v1/licitaciones/en-plazo` |
| GET | `/api/v1/licitaciones/fuera-de-plazo` |
| GET | `/api/v1/licitaciones/ids` |
| POST | `/api/v1/licitaciones/search` |
| GET | `/api/v1/licitaciones/stream` |
| GET | `/api/v1/licitaciones/{id_externo:path}` |
| GET | `/api/v1/licitaciones/{id_externo:path}/cambios-pliego` |
| GET | `/api/v1/licitaciones/{id_externo:path}/checklist` |
| GET | `/api/v1/licitaciones/{id_externo:path}/competencia-esperada` |
| GET | `/api/v1/licitaciones/{id_externo:path}/condiciones-oficiales` |
| GET | `/api/v1/licitaciones/{id_externo:path}/documentos` |
| GET | `/api/v1/licitaciones/{id_externo:path}/documentos/{documento_id}/paginas/{page_number}` |
| GET | `/api/v1/licitaciones/{id_externo:path}/dossier.pdf` |
| GET | `/api/v1/licitaciones/{id_externo:path}/ficha-pliego` |
| GET | `/api/v1/licitaciones/{id_externo:path}/ficha-pliego/estado` |
| POST | `/api/v1/licitaciones/{id_externo:path}/ficha-pliego/extract-async` |
| POST | `/api/v1/licitaciones/{id_externo:path}/guion` |
| GET | `/api/v1/licitaciones/{id_externo:path}/guion.pdf` |
| GET | `/api/v1/licitaciones/{id_externo:path}/historial-propio` |
| GET | `/api/v1/licitaciones/{id_externo:path}/licitadores` |
| GET | `/api/v1/licitaciones/{id_externo:path}/marco` |
| GET | `/api/v1/licitaciones/{id_externo:path}/memoria.docx` |
| POST | `/api/v1/licitaciones/{id_externo:path}/reportes` |
| POST | `/api/v1/licitaciones/{id_externo:path}/resumen` |
| GET | `/api/v1/licitaciones/{id_externo:path}/similares` |
| GET | `/api/v1/licitaciones/{id_externo:path}/simulador` |
| GET | `/api/v1/licitaciones/{id_externo:path}/tecnologias` |
| POST | `/api/v1/licitaciones/{id_externo:path}/visita` |
| GET | `/api/v1/licitaciones/{licitacion_id:path}/escenarios-precio` |
| GET | `/api/v1/licitaciones/{licitacion_id:path}/eventos` |
| GET | `/api/v1/licitaciones/{licitacion_id:path}/prediccion-baja` |
| DELETE | `/api/v1/me` |
| GET | `/api/v1/me/account` |
| PATCH | `/api/v1/me/account` |
| GET | `/api/v1/me/consultas-recientes` |
| POST | `/api/v1/me/consultas-recientes` |
| GET | `/api/v1/me/data` |
| GET | `/api/v1/me/keys` |
| POST | `/api/v1/me/keys` |
| POST | `/api/v1/me/keys/rotate` |
| DELETE | `/api/v1/me/keys/{key_id}` |
| GET | `/api/v1/me/mcp-clients` |
| DELETE | `/api/v1/me/mcp-clients/{client_id}` |
| GET | `/api/v1/me/notification-preferences` |
| PUT | `/api/v1/me/notification-preferences` |
| PUT | `/api/v1/me/notification-preferences/entrega` |
| POST | `/api/v1/me/notification-preferences/prueba` |
| DELETE | `/api/v1/me/notification-preferences/push` |
| PUT | `/api/v1/me/notification-preferences/push` |
| POST | `/api/v1/me/notification-preferences/push/prueba` |
| GET | `/api/v1/me/notification-preferences/repaso` |
| DELETE | `/api/v1/me/profile` |
| GET | `/api/v1/me/profile` |
| PUT | `/api/v1/me/profile` |
| POST | `/api/v1/me/profile/encaje` |
| POST | `/api/v1/me/profile/preview` |
| GET | `/api/v1/me/profile/propuesta` |
| DELETE | `/api/v1/me/sessions` |
| GET | `/api/v1/me/sessions` |
| DELETE | `/api/v1/me/sessions/{session_id}` |
| GET | `/api/v1/meta/filters` |
| GET | `/api/v1/meta/last-extraction` |
| GET | `/api/v1/models/{name}` |
| POST | `/api/v1/models/{name}/activate/{version}` |
| GET | `/api/v1/models/{name}/versions` |
| GET | `/api/v1/notifications` |
| GET | `/api/v1/notifications/alerts` |
| POST | `/api/v1/notifications/alerts/read` |
| GET | `/api/v1/notifications/baja` |
| POST | `/api/v1/notifications/baja` |
| POST | `/api/v1/notifications/read` |
| GET | `/api/v1/organizations` |
| POST | `/api/v1/organizations` |
| POST | `/api/v1/organizations/go-no-go/efecto` |
| GET | `/api/v1/organizations/go-no-go/weights` |
| PUT | `/api/v1/organizations/go-no-go/weights` |
| POST | `/api/v1/organizations/invitations/accept` |
| GET | `/api/v1/organizations/{organization_id}/alcance` |
| GET | `/api/v1/organizations/{organization_id}/api-keys` |
| POST | `/api/v1/organizations/{organization_id}/api-keys` |
| DELETE | `/api/v1/organizations/{organization_id}/api-keys/{key_id}` |
| POST | `/api/v1/organizations/{organization_id}/api-keys/{key_id}/rotate` |
| GET | `/api/v1/organizations/{organization_id}/audit` |
| GET | `/api/v1/organizations/{organization_id}/capabilities` |
| PUT | `/api/v1/organizations/{organization_id}/capabilities` |
| POST | `/api/v1/organizations/{organization_id}/delete` |
| GET | `/api/v1/organizations/{organization_id}/deletion-preview` |
| GET | `/api/v1/organizations/{organization_id}/documentos` |
| POST | `/api/v1/organizations/{organization_id}/documentos` |
| POST | `/api/v1/organizations/{organization_id}/documentos/lectura` |
| DELETE | `/api/v1/organizations/{organization_id}/documentos/{documento_id}` |
| PATCH | `/api/v1/organizations/{organization_id}/documentos/{documento_id}` |
| GET | `/api/v1/organizations/{organization_id}/documentos/{documento_id}/descargar` |
| GET | `/api/v1/organizations/{organization_id}/documentos/{documento_id}/enlace` |
| GET | `/api/v1/organizations/{organization_id}/invitations` |
| DELETE | `/api/v1/organizations/{organization_id}/invitations/{invitation_id}` |
| POST | `/api/v1/organizations/{organization_id}/invitations/{invitation_id}/resend` |
| POST | `/api/v1/organizations/{organization_id}/leave` |
| GET | `/api/v1/organizations/{organization_id}/members` |
| POST | `/api/v1/organizations/{organization_id}/members` |
| PUT | `/api/v1/organizations/{organization_id}/members/{member_user_id}` |
| GET | `/api/v1/organizations/{organization_id}/nifs` |
| PUT | `/api/v1/organizations/{organization_id}/nifs` |
| GET | `/api/v1/organizations/{organization_id}/plantilla-tareas` |
| PUT | `/api/v1/organizations/{organization_id}/plantilla-tareas` |
| GET | `/api/v1/organizations/{organization_id}/report-schedule` |
| PUT | `/api/v1/organizations/{organization_id}/report-schedule` |
| GET | `/api/v1/organizations/{organization_id}/report-schedule/vista-previa` |
| GET | `/api/v1/organizations/{organization_id}/settings` |
| PUT | `/api/v1/organizations/{organization_id}/settings` |
| POST | `/api/v1/organizations/{organization_id}/transfer-ownership` |
| GET | `/api/v1/organos` |
| GET | `/api/v1/organos/ficha` |
| GET | `/api/v1/organos/reparto` |
| GET | `/api/v1/predicciones/calibracion` |
| GET | `/api/v1/publico/cobertura` |
| GET | `/api/v1/publico/hubs` |
| GET | `/api/v1/publico/licitaciones` |
| GET | `/api/v1/publico/licitaciones/{ref}` |
| GET | `/api/v1/publico/sitemap/entradas` |
| GET | `/api/v1/publico/sitemap/resumen` |
| POST | `/api/v1/publico/solicitudes-acceso` |
| GET | `/api/v1/pursuits` |
| POST | `/api/v1/pursuits` |
| GET | `/api/v1/pursuits/actividad` |
| GET | `/api/v1/pursuits/adjuntos/politica` |
| DELETE | `/api/v1/pursuits/adjuntos/{attachment_id}` |
| GET | `/api/v1/pursuits/adjuntos/{attachment_id}/descargar` |
| GET | `/api/v1/pursuits/adjuntos/{attachment_id}/enlace` |
| PUT | `/api/v1/pursuits/adjuntos/{attachment_id}/indexable` |
| POST | `/api/v1/pursuits/adjuntos/{attachment_id}/revision` |
| GET | `/api/v1/pursuits/agenda` |
| GET | `/api/v1/pursuits/cartera` |
| GET | `/api/v1/pursuits/cartera/resumen` |
| PATCH | `/api/v1/pursuits/cartera/{cartera_id}` |
| GET | `/api/v1/pursuits/cartera/{cartera_id}/eventos` |
| GET | `/api/v1/pursuits/cartera/{cartera_id}/obligaciones` |
| POST | `/api/v1/pursuits/cartera/{cartera_id}/obligaciones` |
| PATCH | `/api/v1/pursuits/cartera/{cartera_id}/obligaciones/{clave}` |
| POST | `/api/v1/pursuits/cartera/{cartera_id}/obligaciones/{clave}/revisiones` |
| POST | `/api/v1/pursuits/cartera/{cartera_id}/renovacion` |
| GET | `/api/v1/pursuits/compartido/{token}` |
| GET | `/api/v1/pursuits/direccion` |
| GET | `/api/v1/pursuits/direccion/carga` |
| PUT | `/api/v1/pursuits/direccion/carga` |
| POST | `/api/v1/pursuits/historico` |
| POST | `/api/v1/pursuits/historico/lectura` |
| GET | `/api/v1/pursuits/metrics` |
| GET | `/api/v1/pursuits/mi-baja` |
| GET | `/api/v1/pursuits/pulso` |
| GET | `/api/v1/pursuits/tasks/agenda` |
| GET | `/api/v1/pursuits/weights-proposal` |
| POST | `/api/v1/pursuits/weights-proposal/apply` |
| GET | `/api/v1/pursuits/{pursuit_id}` |
| PATCH | `/api/v1/pursuits/{pursuit_id}` |
| GET | `/api/v1/pursuits/{pursuit_id}/adjuntos` |
| POST | `/api/v1/pursuits/{pursuit_id}/adjuntos` |
| POST | `/api/v1/pursuits/{pursuit_id}/adjuntos/desde-biblioteca` |
| GET | `/api/v1/pursuits/{pursuit_id}/checklist` |
| GET | `/api/v1/pursuits/{pursuit_id}/comments` |
| POST | `/api/v1/pursuits/{pursuit_id}/comments` |
| DELETE | `/api/v1/pursuits/{pursuit_id}/comments/{comment_id}` |
| GET | `/api/v1/pursuits/{pursuit_id}/costes` |
| PUT | `/api/v1/pursuits/{pursuit_id}/costes` |
| GET | `/api/v1/pursuits/{pursuit_id}/enlaces-compartidos` |
| POST | `/api/v1/pursuits/{pursuit_id}/enlaces-compartidos` |
| DELETE | `/api/v1/pursuits/{pursuit_id}/enlaces-compartidos/{link_id}` |
| GET | `/api/v1/pursuits/{pursuit_id}/ficha.pdf` |
| GET | `/api/v1/pursuits/{pursuit_id}/go-no-go` |
| PUT | `/api/v1/pursuits/{pursuit_id}/go-no-go` |
| GET | `/api/v1/pursuits/{pursuit_id}/kit` |
| POST | `/api/v1/pursuits/{pursuit_id}/kit` |
| GET | `/api/v1/pursuits/{pursuit_id}/kit/control` |
| PUT | `/api/v1/pursuits/{pursuit_id}/kit/control` |
| GET | `/api/v1/pursuits/{pursuit_id}/kit/documentos/{plantilla}` |
| GET | `/api/v1/pursuits/{pursuit_id}/kit/documentos/{plantilla}.docx` |
| POST | `/api/v1/pursuits/{pursuit_id}/kit/responsable` |
| GET | `/api/v1/pursuits/{pursuit_id}/preguntas` |
| POST | `/api/v1/pursuits/{pursuit_id}/preguntas` |
| PATCH | `/api/v1/pursuits/{pursuit_id}/preguntas/{clave}` |
| GET | `/api/v1/pursuits/{pursuit_id}/tasks` |
| POST | `/api/v1/pursuits/{pursuit_id}/tasks` |
| DELETE | `/api/v1/pursuits/{pursuit_id}/tasks/{task_id}` |
| PATCH | `/api/v1/pursuits/{pursuit_id}/tasks/{task_id}` |
| GET | `/api/v1/radar/dismissals` |
| POST | `/api/v1/radar/dismissals` |
| DELETE | `/api/v1/radar/dismissals/{id_externo:path}` |
| GET | `/api/v1/radar/proximas` |
| GET | `/api/v1/radar/subcontratas` |
| GET | `/api/v1/resoluciones` |
| GET | `/api/v1/saved-filters` |
| POST | `/api/v1/saved-filters` |
| DELETE | `/api/v1/saved-filters/{filter_id}` |
| GET | `/api/v1/search/global` |
| POST | `/api/v1/search/semantic` |
| GET | `/api/v1/security/audit/verify` |
| POST | `/api/v1/security/client-error` |
| GET | `/api/v1/security/client-errors` |
| POST | `/api/v1/security/csp-report` |
| GET | `/api/v1/security/csp-violations` |
| POST | `/api/v1/security/leaked-key` |
| DELETE | `/api/v1/tecnologias/keywords` |
| GET | `/api/v1/tecnologias/keywords` |
| PUT | `/api/v1/tecnologias/keywords` |
| GET | `/api/v1/tecnologias/keywords/impacto` |
| POST | `/api/v1/tecnologias/keywords/sembrar` |
| POST | `/api/v1/telemetria/eventos` |
| GET | `/api/v1/watchlist/feed.xml` |
| GET | `/api/v1/watchlist/items` |
| POST | `/api/v1/watchlist/items` |
| DELETE | `/api/v1/watchlist/items/{id_externo:path}` |
| PUT | `/api/v1/watchlist/items/{id_externo:path}/nota` |
| GET | `/api/v1/watchlist/rules` |
| POST | `/api/v1/watchlist/rules` |
| GET | `/api/v1/watchlist/rules/baja` |
| POST | `/api/v1/watchlist/rules/baja` |
| POST | `/api/v1/watchlist/rules/preview` |
| GET | `/api/v1/watchlist/rules/vencimientos` |
| DELETE | `/api/v1/watchlist/rules/{rule_id}` |
| PUT | `/api/v1/watchlist/rules/{rule_id}` |
| PUT | `/api/v1/watchlist/rules/{rule_id}/equipo` |
| GET | `/api/v1/watchlist/rules/{rule_id}/matches` |
| GET | `/api/v1/webhooks` |
| POST | `/api/v1/webhooks` |
| POST | `/api/v1/webhooks/email/{proveedor}` |
| GET | `/api/v1/webhooks/event-types` |
| GET | `/api/v1/webhooks/global` |
| DELETE | `/api/v1/webhooks/{webhook_id}` |
| GET | `/api/v1/webhooks/{webhook_id}` |
| PATCH | `/api/v1/webhooks/{webhook_id}` |
| GET | `/api/v1/webhooks/{webhook_id}/deliveries` |
| POST | `/api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver` |
| POST | `/api/v1/webhooks/{webhook_id}/ping` |
| POST | `/api/v1/webhooks/{webhook_id}/rotate-secret` |
| GET | `/docs/oauth2-redirect` |
| GET | `/metrics` |

</details>
