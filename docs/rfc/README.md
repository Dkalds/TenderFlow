# RFC Format — licitaciones-sap

Todos los RFCs siguen esta estructura.

> **Sobre los roles de agente (corregido el 2026-09-03).** Este README decía que
> «el agente **architect** es responsable de producirlos», y la plantilla de
> abajo sigue admitiendo `author: agent:architect`. Ese esquema multi-rol
> (orchestrator, architect, coder, test_engineer, reviewer, security_triage) se
> **retiró el 2026-07-30** junto con la denylist por rol que lo sostenía: hoy no
> hay roles, hay agentes que siguen `AGENTS.md`. El campo `author` se conserva
> por compatibilidad con los RFCs ya escritos —y porque `docs/archive/adr-discussions/`
> hay que leerlo con esa clave—, pero en un RFC nuevo se pone quién lo escribió
> de verdad. Quién produce un RFC y cuándo hace falta está en `AGENTS.md` §5, no
> aquí.

## Índice

<!-- BEGIN indice-rfc (generado por scripts/gen_rfc_index.py — no editar a mano) -->

**87 RFC**, de los cuales **24** siguen abiertos. `draft` 4 · `implemented` 53 · `obsolete` 8 · `partially-implemented` 19 · `review` 1 · `superseded` 2.

**Criterio de `implemented`: que el código exista en el árbol, no que el PR se haya mergeado.** Un RFC cuyo código está pero cuyo PR quedó abierto está implementado; uno cuyo PR se mergeó sin dejar código, no.

La columna «Evidencia» sale del frontmatter del propio RFC (`evidence:`, `implemented_evidence:` o `superseded_reason:`, el primero que traiga). Un RFC `implemented` sin evidencia declarada no falla el check, pero obliga a quien lo lea a buscarla: declarala.

Esta tabla se genera con `python scripts/gen_rfc_index.py`; CI la verifica con `--check`, y un RFC sin `status` —o con uno fuera del vocabulario— lo hace fallar.

| Estado | Significado |
|---|---|
| `approved` | Acordado; el código todavía no existe. |
| `draft` | Borrador, sin acordar. |
| `implemented` | El código existe en el árbol. |
| `obsolete` | Ya no aplica (la arquitectura que describe no existe). |
| `partially-implemented` | Parte del código existe; el RFC dice qué falta. |
| `rejected` | Descartado. |
| `review` | En revisión. |
| `superseded` | Sustituido por otro RFC o graduado a ADR. |

| RFC | Estado | Fecha | Evidencia |
|---|---|---|---|
| [Retirar `user_key` del payload del webhook `watchlist_rule.matched`](2026-09-18-rfc-retirar-user-key-payload-watchlist-rule-matched.md) | `draft` | 2026-09-18 | — |
| [Retirada de los endpoints antiguos de seguimiento (favoritos, empresas vigiladas y descartes) en favor de `/follows`](2026-09-19-rfc-retirada-endpoints-watchlist.md) | `draft` | 2026-09-19 | — |
| [Acotar el `offset` de `/publico` y paginar el sitemap por cursor](2026-11-06-rfc-offset-publico.md) | `draft` | 2026-11-06 | — |
| [Lo que la convención de la API dejó congelado: sobres de paginación, `type` de error por condición e idioma de las rutas](2026-11-08-rfc-convencion-api-lo-incompatible.md) | `draft` | 2026-11-08 | — |
| [Documentar la fachada db.database](001-documentar-facade-db-database.md) | `implemented` | 2026-05-24 | — |
| [Add PEP 561 py.typed marker to shared/ package](040-py-typed-marker-shared.md) | `implemented` | 2026-05-24 | — |
| [Fortalecer validación de secretos y contraseñas en arranque](042-rotar-secretos-fortalecer-passwords.md) | `implemented` | 2026-05-24 | — |
| [Cifrar secretos TOTP almacenados en texto plano](043-encrypt-totp-secrets.md) | `implemented` | 2026-05-24 | — |
| [GDPR get_user_id_from_key_id debe retornar None en lugar de fallback al primer usuario](044-gdpr-fallback-fix.md) | `implemented` | 2026-05-24 | — |
| [Fix silent DB initialization error in dev/staging](046-fix-silent-db-init-error.md) | `implemented` | 2026-05-24 | — |
| [Fix race condition en close_pool() — lock durante drain del pool](047-close-pool-race-condition.md) | `implemented` | 2026-05-24 | — |
| [Fix get_stored_hash silent exception swallowing enabling timing attacks](048-get-stored-hash-exception-handling.md) | `implemented` | 2026-05-24 | — |
| [Eliminar secretos de webhook en texto plano usando derivación HMAC](049-encrypt-webhook-secrets.md) | `implemented` | 2026-05-24 | — |
| [Fix IDOR en export jobs — validar ownership por key_hash](050-idor-export-jobs.md) | `implemented` | 2026-05-24 | — |
| [Uso consistente de _trusted_client_ip para prevenir IP spoofing](051-trusted-client-ip-consistency.md) | `implemented` | 2026-05-24 | — |
| [Alinear reset_timeout inicial del CircuitBreaker con BREAKER_BASE_TIMEOUT](052-circuit-breaker-dead-code.md) | `implemented` | 2026-05-24 | — |
| [Chunked upsert_licitaciones_with_history para liberar write lock](053-upsert-chunking.md) | `implemented` | 2026-05-24 | — |
| [Añadir rate limiting al endpoint /api/v1/ask (LLM)](058-rate-limit-ask-endpoint.md) | `implemented` | 2026-05-24 | — |
| [Dockerfile.api CMD: exec form para propagación correcta de señales](061-dockerfile-api-exec-form.md) | `implemented` | 2026-05-24 | — |
| [OAuth nonce store: fail-closed con fallback in-memory](062-oauth-nonce-fail-closed.md) | `implemented` | 2026-05-24 | — |
| [Migrar MaxBodyMiddleware de BaseHTTPMiddleware a raw ASGI](063-maxbody-raw-asgi-middleware.md) | `implemented` | 2026-05-24 | — |
| [Fix broken Make targets — heredoc indentation and stale type-ignore](085-fix-broken-verifications.md) | `implemented` | 2026-05-26 | — |
| [Enrutar violaciones de integridad del upsert a la DLQ (recuperabilidad)](2026-06-16-rfc-dlq-violaciones-integridad-upsert.md) | `implemented` | 2026-06-16 | — |
| [Normalización canónica de fechas ISO-8601 en el boundary de ingesta CODICE](2026-06-16-rfc-normalizacion-canonica-fechas-ingesta.md) | `implemented` | 2026-06-16 | — |
| [Observabilidad de pérdida de filas en el upsert de adjudicaciones (INSERT OR IGNORE)](2026-06-16-rfc-observabilidad-perdida-filas-upsert.md) | `implemented` | 2026-06-16 | — |
| [Soft-delete + anonimización de usuarios (preservar audit trail, GDPR Art.17)](2026-06-16-rfc-soft-delete-anonimizacion-usuarios.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Active Learning — cerrar el bucle (impacto en el modelo) y etiquetado multi-clase](2026-06-16-rfc-ux-active-learning.md) | `implemented` | 2026-06-16 | #1 y #3 el 2026-06-25; #2 (multi-clase) vía el RFC 2026-06-28-rfc-ux-active-learning-multi-tech: FeedbackRequest.tecnologia y tecnologias_secundarias en api/routes/feedback.py, consumidos por ops/_hooks/use-active-learning.ts (verificado 2026-09-19) |
| [UX · Administración — usuarios reales (no MOCK_USERS) y gestión funcional](2026-06-16-rfc-ux-administracion.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Clusters — guía de calidad para elegir K e interpretabilidad de clusters](2026-06-16-rfc-ux-clusters.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Ecosistema Partners — grafo de co-licitación real (UTE/co-adjudicación), no co-ocurrencia por CCAA](2026-06-16-rfc-ux-ecosistema-partners.md) | `implemented` | 2026-06-16 | — |
| [UX · Feature Flags — lista dirigida por backend (no hardcode), persistencia y auditoría](2026-06-16-rfc-ux-feature-flags.md) | `implemented` | 2026-06-16 | — |
| [UX/IA · Licitadores vs Competidores — eliminar redundancia (mismo endpoint) o diferenciar propósito](2026-06-16-rfc-ux-licitadores.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Mi Watchlist — persistir reglas en servidor y alertas reales (hoy localStorage)](2026-06-16-rfc-ux-mi-watchlist.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Observabilidad — URL de Grafana por config (no localhost), salud en vivo y rol vs calidad-datos](2026-06-16-rfc-ux-observabilidad.md) | `implemented` | 2026-06-16 | NEXT_PUBLIC_GRAFANA_URL en web/.env.example; getGrafanaUrl() en web/src/lib/runtime-config.ts, consumido por ops/_components/observabilidad/grafana-card.tsx (verificado 2026-09-19) |
| [UX/KPIs · Órganos — totales reales (no sobre el top-50) y drill-down al listado](2026-06-16-rfc-ux-organos.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Pipeline/Alertas — alertas reales suscribibles y clarificar IA vs renovaciones/calendario](2026-06-16-rfc-ux-pipeline-alertas.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Proyectos/Módulos — KPIs a nivel licitación (sin doble conteo multi-módulo) y drill-down](2026-06-16-rfc-ux-proyectos-modulos.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Red Órgano-Empresa — grafo de adjudicaciones reales (no aristas inventadas por CCAA)](2026-06-16-rfc-ux-red-organo-empresa.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · Tecnologías — cobertura del clasificador (sin_clasificar) accionable y bridge al listado](2026-06-16-rfc-ux-tecnologias.md) | `implemented` | 2026-06-16 | — |
| [UX/KPIs · UTEs — relaciones de co-licitación (quién se asocia con quién) y drill-down](2026-06-16-rfc-ux-utes.md) | `implemented` | 2026-06-16 | — |
| [Observabilidad de tokens y coste en el cliente LLM](2026-06-17-rfc-observabilidad-tokens-coste-llm.md) | `implemented` | 2026-06-17 | — |
| [UX · Active Learning — más contexto por item, etiquetado multi-tecnología y desglose de probabilidades por clase](2026-06-28-rfc-ux-active-learning-multi-tech.md) | `implemented` | 2026-06-28 | — |
| [UX · Grafos Red Órgano-Empresa y Ecosistema Partners — rehacer la capa de visualización (ForceGraph) y cerrar el drill-down](2026-06-28-rfc-ux-grafos-red-partners.md) | `implemented` | 2026-06-28 | — |
| [LLM como dependencia gestionada — presupuesto, circuit-breaker, fallback degradado y eval de RAG](2026-06-30-rfc-llm-dependencia-gestionada.md) | `implemented` | 2026-06-30 | — |
| [Retrofit del pipeline PLACSP sobre el contrato Connector (cerrar la bifurcación de ingesta)](2026-06-30-rfc-retrofit-pipeline-placsp-connector.md) | `implemented` | 2026-06-30 | `scraper/connectors/placsp.py` define `PlacspAtomConnector` y `PlacspBulkConnector` sobre el contrato de `scraper/connectors/base.py`, junto a los demás conectores del mismo paquete (TED, PSCP, Euskadi, Galicia, TACRC…). La bifurcación de ingesta que motivó el RFC ya no existe. Verificado contra el árbol el 2026-09-06 (O0.7b del plan de arquitectura v2): el criterio es que el código exista, no que el PR figure mergeado. |
| [Validación de la precisión del dedupe cross-fuente y linaje de datos como contrato testeable](2026-06-30-rfc-validacion-dedupe-linaje-datos.md) | `implemented` | 2026-06-30 | — |
| [Scoring de oportunidades genérico (sin tecnología hardcodeada)](2026-07-04-rfc-scoring-generico.md) | `implemented` | 2026-07-04 | — |
| [Enlaces firmados sin sesión para el calendario ICS y la baja de correos](2026-09-02-rfc-enlaces-firmados-sin-sesion.md) | `implemented` | 2026-09-02 | `shared/signing.py` firma con `kid` rotable; `api/routes/exports.py` sirve `GET /exports/calendario.ics` con enlace firmado (`_PREFIJO_FIRMA_CALENDARIO`) además de la cabecera, y `services/email_digest.py` firma el `user_key` del enlace de baja. Verificado contra el árbol el 2026-09-06 (O0.7b del plan de arquitectura v2): el criterio es que el código exista, no que el PR figure mergeado. |
| [Retirada de los tres endpoints de export asíncrono y de su almacén en memoria](2026-09-03-rfc-retirada-exports-asincronos.md) | `implemented` | 2026-09-03 | `api/routes/exports.py` ya no declara `POST /exports` ni `GET` o `DELETE /exports/{job_id}`, y `tests/test_export_openapi.py` fija que `/api/v1/exports` y `/api/v1/exports/{job_id}` no están en el esquema. El sustituto, `GET /exports/download?format=pdf`, anuncia `application/pdf` en su 200. Retirada entregada en #265 (`88d7c7c0`, 2026-09-04); deprecación previa en `9207bde9` (2026-07-28). |
| [Dos cambios incompatibles del contrato - el sobre de /me/keys y el tope universal de paginacion](2026-09-08-rfc-cambios-incompatibles-me-keys-y-max-page-limit.md) | `implemented` | 2026-09-08 | `api/routes/me.py::MyApiKeysResult` (sobre con `tier`), `shared/dto.py::MAX_PAGE_LIMIT` y su adopcion en `api/routes/admin_users.py` y `api/routes/competitive.py`. El detector de `scripts/check_api_breaking.py` los lista en la PR #288, que es donde esta RFC se enlaza con la etiqueta `api-breaking`. |
| [Sacar la inferencia de scikit-learn del proceso HTTP — destino de /explain y de /analytics/clusters](2026-09-18-rfc-explain-fuera-del-proceso-api.md) | `implemented` | 2026-09-18 | 2026-12-28: `/explain` y `/analytics/clusters` se retiraron; §1 y §3 no se implementan |
| [Quitar el segundo factor exige un código (`DELETE /auth/totp` con `code` requerido)](2026-10-15-rfc-baja-totp-con-codigo.md) | `implemented` | 2026-10-15 | api/routes/auth.py::remove_totp, tests/test_escenario_cuenta_y_acceso.py (CU-25) |
| [Alta con correo y contraseña para quien tiene el acceso concedido](2026-10-21-rfc-alta-con-contrasena-tras-concesion.md) | `implemented` | 2026-10-21 | Revisión `v154_verificacion_email`, `db/email_verification.py`, `services/email_verification.py`, `POST /auth/register` (modo cerrado), `POST /auth/verify-email` y la comprobación de `POST /auth/login` en `api/routes/auth.py`; página `web/src/app/verificar-correo/`. Criterios en `tests/test_auth_alta_cerrada.py` y el recorrido CU-31 en `tests/test_escenario_alta_tras_concesion.py`. Pendiente fuera del código: las credenciales de correo en Render (§7). Revisado el 2026-12-27: la contraseña se elige al abrir el enlace, no en el alta. |
| [Claves de API de la organización: una integración del equipo no depende de quien la montó](2026-12-26-rfc-claves-de-organizacion.md) | `implemented` | 2026-12-26 | api/routes/organization_api_keys.py, api/scopes.py (ScopeDeOrganizacion), shared/tenant_context.py (limitar_a_organizacion), db/repositories/api_keys.py (traspasar_claves_de_organizacion), tests/test_escenario_claves_de_organizacion.py |
| [La solicitud de un correo corporativo se concede sola, solo a esa dirección](2026-12-26-rfc-conceder-acceso-automatico.md) | `implemented` | 2026-12-26 | services/concesion_automatica.py, db/access_grants.py (resolver_por_regla), v216_access_grants_regla, tests/test_concesion_automatica.py, tests/test_escenario_acceso_automatico.py |
| [Conceder acceso OAuth desde el producto con auditoría](242-acceso-oauth-dinamico.md) | `implemented` | 2026-09-01 | Revisión `v95_access_grants` (tabla `access_grants`), `db/access_grants.py`, `services/access_grants.py`, las rutas de `api/routes/admin_solicitudes.py` (PATCH con `conceder`, `GET` y `DELETE /grants`) y el callback de `api/routes/auth.py` (`_oauth_access_allowed`). La evidencia son los tests citados junto a cada criterio de aceptación de este RFC; los de `tests/test_access_grants_integration.py` corren contra Postgres. Revisado el 2026-10-09, al cerrar los huecos que encontró la auditoría del issue. |
| [Recuperación segura de contraseña para cuentas locales](243-recuperacion-contrasena-local.md) | `implemented` | 2026-09-01 | Revisión `v96_password_reset_tokens`, `db/password_reset.py`, `services/password_reset.py` y las rutas `/password-reset/request` y `/password-reset/confirm` de `api/routes/auth.py`, con cuotas por IP y por hash del email (`_password_reset_rate_allowed`). Cada criterio de aceptación cita el test que lo prueba (`tests/test_password_reset.py`, `tests/test_password_reset_limites.py`). Revisado contra el código el 2026-10-09: la auditoría de ese día encontró cinco huecos (política de confirm distinta de la del alta, tokens hermanos vivos tras el cambio, cubo de cuota compartido, canal temporal en request y token en el log del backend `console`) y se cerraron con sus tests. |
| [Fix incorrect condition in tracing.py that allows spans without OpenTelemetry configured](056-fix-tracing-condition.md) | `obsolete` | 2026-05-24 | — |
| [Implementar CSRF tokens para sesiones del dashboard](057-csrf-tokens-dashboard.md) | `obsolete` | 2026-05-24 | — |
| [No cachear valores None en config/secrets.py](059-secrets-none-cache-retry.md) | `obsolete` | 2026-05-24 | — |
| [Añadir dashboard como scrape target de Prometheus](060-prometheus-dashboard-scrape.md) | `obsolete` | 2026-05-24 | — |
| [Linaje analítico canónico — manifest Parquet y orden de materialización](086-linaje-analitico-parquet-manifest.md) | `obsolete` | 2026-06-09 | — |
| [RFC de handoff humano: bloqueos por denylist](2026-05-28-implementacion-bloqueos-denylist.md) | `obsolete` | 2026-05-28 | — |
| [TTL en el cache de secrets — rotación de vault sin reiniciar el proceso](2026-06-16-rfc-ttl-cache-secrets.md) | `obsolete` | 2026-06-16 | — |
| [UX · Relaciones → Estructura de mercado: del hairball a vistas orientadas a preguntas (concentración, ego-network, drill-down de arista)](2026-07-21-rfc-relaciones-estructura-mercado.md) | `obsolete` | 2026-07-21 | — |
| [Plan integral ejecutable para 7 mejoras transversales (typing, CI tests, markers, migraciones, observabilidad, DX Windows, graphify)](2026-05-28-rfc-plan-integral-7-mejoras.md) | `partially-implemented` | 2026-05-28 | Fase 0 COMPLETADA (2026-06-28); typing strict en todo el código de producción (pyproject.toml, overrides solo para tests/scripts y deps sin stubs); SLIs en docs/sli-slo.md; make doctor; /graph-refresh y hooks de graphify. Falta el alerting de burn-rate de la Fase 4 (verificado 2026-09-19) |
| [Fase 5 — Conectores autonómicos (PSCP Catalunya primero) y resoluciones TACRC](2026-06-11-rfc-conectores-autonomicos-tacrc.md) | `partially-implemented` | 2026-06-11 | — |
| [Fase 6 — Modelos predictivos: baja ganadora y probabilidad de adjudicación](2026-06-11-rfc-modelos-predictivos.md) | `partially-implemented` | 2026-06-11 | — |
| [UX/KPIs · Calendario — datos diarios reales y reorientar a vencimientos accionables](2026-06-16-rfc-ux-calendario.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Calidad de Datos — integridad completa (drops de escritura, fechas, tendencia, DLQ accionable)](2026-06-16-rfc-ux-calidad-datos.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Competidores — trayectoria temporal, señales proactivas y coherencia de filtros](2026-06-16-rfc-ux-competidores.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Detalle — score inline alineado con la paginación (no merge con top-500 disjunto)](2026-06-16-rfc-ux-detalle.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Empresas — perfil con posicionamiento competitivo, trend temporal y drill-down](2026-06-16-rfc-ux-empresas.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Geografía — agregación de provincias en backend (no sample de 500) y drill-down](2026-06-16-rfc-ux-geografia.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Investigador — fidelidad de filtros en búsqueda y citas/feedback del RAG](2026-06-16-rfc-ux-investigador.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Renovaciones — priorizar por riesgo de cambio (modelo de retención), no solo importe](2026-06-16-rfc-ux-renovaciones.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Resumen — deltas consistentes, KPIs accionables y arreglo de CCAA cubiertas](2026-06-16-rfc-ux-resumen.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Tendencias CPV — forecast por CPV (no global) y drill-down](2026-06-16-rfc-ux-tendencias-cpv.md) | `partially-implemented` | 2026-06-16 | — |
| [UX/KPIs · Tendencias — heatmap real Mes×Estado, banda de forecast theme-safe, drill-down](2026-06-16-rfc-ux-tendencias.md) | `partially-implemented` | 2026-06-16 | — |
| [Retirada de tres endpoints de analítica sin consumidor y del listado por offset](2026-09-06-rfc-retirada-endpoints-analitica.md) | `partially-implemented` | 2026-09-06 | Fase 1 (deprecación) en el árbol (comprobado el 2026-11-01): [DEPRECADO 2027-01-15] con deprecated=True en api/routes/analytics.py y api/routes/licitaciones/listado.py, y tests/test_deprecacion_cabeceras.py. Falta la fase 2, borrar los cuatro handlers, a partir del 2027-01-15. |
| [Purga de las licitaciones de PSCP sin señal tecnológica y puerta de ingesta endurecida](2026-09-26-rfc-purga-pscp-sin-tecnologia.md) | `partially-implemented` | 2026-09-26 | Purga y reingesta ya ejecutadas: scripts/purgar_pscp_sin_tecnologia.py, .github/workflows/purga-pscp.yml y db/repositories/purga_licitaciones.py; según docs/IMPROVEMENT_BACKLOG.md, medido el 2026-10-25 por MCP de solo lectura, licitaciones pasó de ~870 MB a 89 MB. Falta el balance del paso 6 y pasar el RFC a implemented. |
| [Retirada de lo que la campana dejó de usar (campos de mercado de `GET /notifications`, `POST /notifications/read`), del stream SSE y de `forecast/retendering`](2026-10-23-rfc-retirada-campana-antigua-y-stream.md) | `partially-implemented` | 2026-10-23 | Fase 1 (anuncio) en el árbol (comprobado el 2026-11-01): [DEPRECADO 2027-02-01] en api/routes/notifications.py, api/routes/stream.py y api/routes/analytics.py (forecast/retendering). La fase 2, el borrado, es a partir del 2027-02-01. |
| [Identidad de las licitaciones de PLACSP: el expediente acotado por el órgano (`placsp:<ID_PLATAFORMA>:<ContractFolderID>`)](2026-10-24-rfc-identidad-placsp-organo-expediente.md) | `partially-implemented` | 2026-10-24 | Fases A y B en el árbol (comprobado el 2026-11-01): v163_identidad_placsp_fase_a, v164_identidad_placsp_rekey, shared/identidad_placsp.py (clave_placsp), su uso en scraper/codice_parser.py, docs/runbooks/rekey-placsp-organo.md y ADR-038. Aplicado en producción (comprobado el 2026-12-27: 0 filas sin órgano y todas las claves con la forma nueva); reingesta y limpieza de hijas hechas el 2026-11-01, y sus scripts y su workflow retirados. Falta retirar la resolución por alias en la API el 2027-04-30. |
| [De dónde sale la IP del cliente cuando la API está detrás de Vercel y del proxy de Render](2026-10-24-rfc-ip-del-cliente-tras-vercel-y-render.md) | `partially-implemented` | 2026-10-24 | Código en el árbol: cabecera x-tf-origin-secret en api/middleware.py, API_ORIGIN_SECRET en config/settings.py, web/src/lib/server-prefetch.ts, tests/test_unit_ip_cliente_origen.py y docs/runbooks/ip-del-cliente.md. Secreto puesto en Vercel y Render y verificado en el log de producción el 2026-11-07 (origen acreditado, IP pública y distinta por persona); api/diagnostico_proxy.py retirado ese día. Faltan los pasos 4-6 de la verificación de §7. |
| [El asistente del cliente: un segundo perfil del MCP, atado a una persona y una organización](2026-12-26-rfc-asistente-de-cliente-por-mcp.md) | `review` | 2026-12-26 | Código en el árbol y apagado (MCP_CLIENTES_ENABLED); falta la aprobación del propietario. mcp_server/perfiles.py, mcp_server/tools/organizacion.py, mcp_server/auth/proveedor.py, tests/test_mcp_perfil_cliente.py, tests/test_escenario_asistente_propio.py |
| [Meta-RFC · Integridad analítica del frontend — el frontend no fabrica datos; backend = única fuente de verdad analítica](2026-06-16-rfc-meta-integridad-analitica-frontend.md) | `superseded` | 2026-06-16 | El meta-RFC graduó: la decisión vive en `docs/adr/ADR-014-integridad-analitica-frontend.md` y su guardarraíl es `scripts/check_frontend_invariants.py --strict`, bloqueante en el job `static-analysis` de `.github/workflows/ci.yml` desde 2026-07-28. Un RFC en `draft` cuya decisión ya es un ADR ejecutable en CI solo confunde a quien lo lea. Verificado contra el árbol el 2026-09-06 (O0.7b del plan de arquitectura v2). |
| [Plan de migración de persistencia pre-cocido con disparador binario (SQLite/Turso → Postgres)](2026-06-30-rfc-plan-migracion-persistencia-pre-cocido.md) | `superseded` | 2026-06-30 | Decisión de migración tomada sin esperar tripwires (2026-07-05). El destino es Supabase + psycopg3. La ejecución está documentada en ADR-016 y el plan de fases en AGENTS.md §0. Este RFC escala a ejecución directa. |

<!-- END indice-rfc -->

---

## Nombre de archivo

`docs/rfc/NNN-slug-descriptivo.md`

Donde `NNN` es el número de issue de GitHub con padding a 3 dígitos (ej: `042-documentar-facade-db.md`).

---

## Plantilla

```markdown
---
rfc: NNN
title: <título descriptivo>
issue: <URL del issue de GitHub>
author: <agent:architect | human:nombre>
date: YYYY-MM-DD
status: draft | review | approved | rejected | superseded | implemented | partially-implemented | obsolete
supersedes: <RFC anterior si aplica>
---

## Contexto

<¿Por qué se necesita este cambio? ¿Qué problema resuelve? Referencias a ADRs relevantes.>

## Decisión

<La decisión técnica propuesta, descrita con precisión. Qué se hace, qué NO se hace.>

## Alternativas consideradas

| Alternativa | Pros | Contras | Motivo de descarte |
|---|---|---|---|
| ... | ... | ... | ... |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto | Mitigación |
|---|---|---|
| §3.1 Typing strict | Ninguno / Afecta módulo X | ... |
| §3.2 Upsert idempotente | Ninguno / Nueva operación Y | ... |
| §3.3 Migraciones append-only | Ninguno / Nueva migración Z | ... |
| §3.4 Auto-marking tests | Ninguno | — |
| §3.5 Pydantic v2 DTOs | Ninguno / Campo W cambia | ... |
| §3.6 HMAC/argon2 auth | Ninguno | — |

## Plan de implementación

1. <Paso 1 — archivo(s) afectados>
2. <Paso 2>
3. ...

**Archivos de partida**: `<lista de archivos relevantes>`
**Riesgo estimado**: bajo | medio | alto
**Tiempo estimado**: <N horas/días>

## Acceptance criteria

- [ ] <Criterio verificable 1>
- [ ] <Criterio verificable 2>
- [ ] `make lint && make typecheck && make test-unit` pasan en verde
- [ ] diff-cover ≥ 80% en líneas nuevas

## Notas de review

<Comentarios del reviewer y security_triage durante la etapa agent:rfc-review.
Formato: `YYYY-MM-DDTHH:MMZ agent:reviewer — <comentario>`>
```

---

## Estados del ciclo de vida

| Status | Label de issue | Significado |
|---|---|---|
| `draft` | `agent:rfc-draft` | Generado por architect, pendiente de review |
| `review` | `agent:rfc-review` | Bajo revisión de reviewer + test_engineer |
| `approved` | `agent:rfc-approved` | Listo para que el coder implemente |
| `rejected` | — | Descartado con justificación |
| `superseded` | — | La decisión se mudó a otro documento vivo —otro RFC o un ADR— que se cita en `superseded_by` |
| `implemented` | — | Implementado y verificado en código (todos los acceptance criteria cumplidos) |
| `partially-implemented` | — | Criterio/bug central implementado y verificado; criterios secundarios diferidos (ver notas de review) |
| `obsolete` | — | Ya no aplica (problema desaparecido o resuelto por otra vía) |

---

## Qué significa `implemented` (criterio explícito)

**Un RFC pasa a `implemented` cuando el código existe en el árbol, no cuando su
PR aparece mergeado.** Son cosas distintas y confundirlas es lo que dejó los RFC
de la tabla de abajo con el `status` que tenían el día que se escribieron, aunque
su código llevara semanas o meses en `master`: el retrofit de PLACSP entró el
2026-07-05 (`1b1a759`) y el guardarraíl del meta-RFC de integridad analítica pasó
a bloqueante el 2026-07-28 (`3ed8b7f`); los dos seguían en `accepted`/`draft` el
2026-09-06. El PR se mergea, se revierte a medias, se renombra el módulo o el
trabajo entra por otra rama, y el front matter se queda donde estaba porque nadie
lo mira al cerrar el PR.

En la práctica:

1. Se localiza en el árbol lo que el RFC prometía —el módulo, la revisión
   Alembic, la ruta, el guardarraíl de CI— con un comando que se pueda repetir.
2. Se anota en el front matter `implemented_on` (fecha de la comprobación) y
   `implemented_evidence` (qué se encontró y dónde). La evidencia es la parte que
   importa: sin ella, el estado vuelve a ser una afirmación sin respaldo.
3. Si lo prometido no está entero, el estado es `partially-implemented` y la
   evidencia dice qué falta. No hay estado intermedio optimista.

`obsolete` sigue el mismo criterio por el otro lado: se marca cuando se comprueba
que los ficheros o superficies que el RFC ataca **ya no existen**, con el comando
que lo demuestra en `obsolete_reason`. Y `superseded` cuando la decisión se mudó a
otro documento vivo (típicamente un ADR), citándolo en `superseded_by` como wikilink
entre comillas: `superseded_by: "[[ADR-016-destino-persistencia-supabase]]"`.

No hay índice de estados mantenido a mano en este README: el front matter de cada
fichero es la fuente. Para listar los que siguen abiertos:

```sh
grep -lE "^status: (draft|review|approved) *$" docs/rfc/*.md
```

El `$` no es cosmético: sin él la plantilla de este mismo README —cuya línea
`status:` enumera los ocho estados posibles— sale en la lista como si fuera un
RFC abierto.

---

## Reconciliación del 2026-09-06

Barrido del hecho 25 del [plan de arquitectura 2026-09 v2](../plans/2026-09-plan-arquitectura-v2.md)
(ítem O0.7b). Se comprobó en el árbol cada RFC antes de tocar su `status`; la
evidencia concreta está en el front matter de cada fichero.

| RFC | Estado | Comprobado en el código |
|---|---|---|
| [242-acceso-oauth-dinamico](242-acceso-oauth-dinamico.md) | `implemented` | `v95_access_grants`, `db/access_grants.py`, rutas `/grants` de `api/routes/admin_solicitudes.py` |
| [243-recuperacion-contrasena-local](243-recuperacion-contrasena-local.md) | `implemented` | `v96_password_reset_tokens`, `/password-reset/{request,confirm}` en `api/routes/auth.py` |
| [2026-09-02-rfc-enlaces-firmados-sin-sesion](2026-09-02-rfc-enlaces-firmados-sin-sesion.md) | `implemented` | `shared/signing.py` (con `kid`), enlace firmado del ICS en `api/routes/exports.py`, baja firmada en `services/email_digest.py` |
| [2026-06-30-rfc-retrofit-pipeline-placsp-connector](2026-06-30-rfc-retrofit-pipeline-placsp-connector.md) | `implemented` | `PlacspAtomConnector` y `PlacspBulkConnector` en `scraper/connectors/placsp.py` |
| [2026-06-16-rfc-meta-integridad-analitica-frontend](2026-06-16-rfc-meta-integridad-analitica-frontend.md) | `superseded` | Graduó a [ADR-014](../adr/ADR-014-integridad-analitica-frontend.md); el guardarraíl es `scripts/check_frontend_invariants.py --strict`, bloqueante en `ci.yml` |
| [2026-07-21-rfc-relaciones-estructura-mercado](2026-07-21-rfc-relaciones-estructura-mercado.md) | `obsolete` | Las tres superficies que rediseñaba ya no existen en `web/src` |
| [2026-09-06-rfc-retirada-endpoints-analitica](2026-09-06-rfc-retirada-endpoints-analitica.md) | `approved` | Retirada anunciada de D19; efectiva el 2026-12-04, movida al 2027-01-15 por la ventana de 90 días (addendum del 2026-10-23). Las cuatro operaciones ya salen `deprecated` en el OpenAPI |
