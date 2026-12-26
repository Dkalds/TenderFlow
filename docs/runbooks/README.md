# Runbook operativo

Punto de entrada único para operación, on-call y respuesta a incidentes.
Los procedimientos detallados son los ficheros de este directorio (`docs/runbooks/`).

## Resumen de servicios

Producción no corre sobre Docker: la API vive en Render, el frontend en Vercel y
la BD es Supabase Postgres ([ADR-016](../adr/ADR-016-destino-persistencia-supabase.md);
SQLite se retiró en [ADR-021](../adr/ADR-021-retirada-sqlite.md)). El scheduler no es un
servicio desplegado — son workflows de GitHub Actions
(`SCHEDULER_PLANE=actions`, [ADR-012](../adr/ADR-012-plano-unico-orquestacion.md)).

| Servicio | Dónde corre | Health | Logs |
| --- | --- | --- | --- |
| API REST | Render, blueprint `tenderflow-api` | `GET /api/v1/health` | Render → *Logs* |
| Web frontend | Vercel, proyecto `tenderflow` | `GET /` | Vercel → *Runtime Logs* |
| Scheduler / scraper | GitHub Actions — `scrape-daily.yml`, cada 4 h | `scheduler/healthcheck.py`; `healthcheck.yml` cada 6 h | `gh run list --workflow=<wf>.yml`, luego `gh run view <id> --log` |
| DB | Supabase Postgres | `python scripts/doctor.py` | Supabase → *Logs* |
| MCP interno (solo lectura) | Render, blueprint `tenderflow-mcp` | `GET /healthz` | Render → *Logs* |
| Prometheus | Render, blueprint `tenderflow-prometheus` (pserv) | — | Render → *Logs* |
| Alertmanager | Render, blueprint `tenderflow-alertmanager` (pserv) | — | Render → *Logs*; ver [observability-alerts.md](observability-alerts.md) |
| Grafana | Render, blueprint `tenderflow-grafana` | `GET /api/health` | Render → *Logs* |

> **El host real de la API es `https://tenderflow-jrtr.onrender.com`.**
> `tenderflow-api` es el nombre lógico del blueprint, no el hostname;
> `tenderflow-api.onrender.com` resuelve pero no responde. Verificado el
> 2026-08-28 contra la API de Render.

> **Una migración que no es aditiva no llega sola a la BD.**
> `entrega.yml` aplica las aditivas y despliega tras CI
> ([ADR-042](../adr/ADR-042-entrega-automatica-tras-ci.md)); con cualquier otra se
> para y avisa por correo. Mientras no se migra a mano, `deploy.yml` no despliega
> y la ingesta y el scoring corren el último commit de `master` compatible con la BD
> ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md);
> anotación «Migración pendiente» en sus runs). Comprobalo con
> `gh run list --workflow=migrate.yml` y leé el `alembic current` del step
> "Estado actual del schema"; qué hacer, en
> [disaster-recovery.md §5](disaster-recovery.md).

**Desarrollo local.** `docker-compose.yml` levanta `tenderflow-api`,
`tenderflow-web` y `tenderflow-postgres`; el resto va por perfiles: `redis`
(`tenderflow-redis`), `monitoring` (`tenderflow-prometheus` y
`tenderflow-grafana`) y `scheduler` (`docker compose --profile scheduler up`,
declara `SCHEDULER_PLANE=docker`). Ahí
sí valen `docker logs tenderflow-api` y los `docker compose` de más abajo.

## Playbooks (orden recomendado de consulta)

1. **DLQ replay**        — [dlq-replay.md](dlq-replay.md)
2. **Rate-limit reset**  — [rate-limit-reset.md](rate-limit-reset.md)
3. **Model rollback**    — [model-rollback.md](model-rollback.md)
4. **Disaster recovery** (incluye restaurar desde los backups de Supabase) — [disaster-recovery.md](disaster-recovery.md)
5. **Incidentes**        — [incident-playbooks.md](incident-playbooks.md)

### Operación y procedimientos puntuales

- **Fuentes opcionales** (encender PSCP, TACRC completo, agregadas y contratos menores de PLACSP; respaldo ZIP del ATOM) — [fuentes-opcionales.md](fuentes-opcionales.md)
- **Reprocesos nocturnos** (una regla mejorada se aplica sola a lo guardado) — [reprocesos.md](reprocesos.md)
- **Reencolar documentos** cuyo formato ya se lee (`unsupported` → `pending`; automático al subir su versión) — [documentos-reencolar.md](documentos-reencolar.md)
- **Empresas dudosas** (qué regla une o separa, cómo se deshace, y la separación de fichas mezcladas, que lanza una vez el propietario) — [empresas-dudosas.md](empresas-dudosas.md)
- **Conceder acceso** a quien lo solicita — [conceder-acceso.md](conceder-acceso.md)
- **Etiquetado humano de «¿es TI?»** (muestra estratificada, instrucciones, volcado al golden) — [etiquetado-ti.md](etiquetado-ti.md)
- **MCP interno** (alta, revocación, rotación del rol, diagnóstico, auditoría; ADR-036) — [mcp-interno.md](mcp-interno.md)
- **Correo transaccional** (ESP, dominio, rotación de clave) — [correo-transaccional.md](correo-transaccional.md)
- **IP del cliente tras Vercel y Render** (secreto de origen: alta, verificación con dos redes, rotación) — [ip-del-cliente.md](ip-del-cliente.md)
- **Alertas y receptor de guardia** — [observability-alerts.md](observability-alerts.md)
- **Despachador de eventos** (outbox, ADR-027) — [despachador-eventos.md](despachador-eventos.md)
- **Tripwires de persistencia** — [persistence-tripwires.md](persistence-tripwires.md)
- **Suite con schema por sesión** — [suite-schema-por-sesion.md](suite-schema-por-sesion.md)

### Ventanas pendientes de ejecutar (archivar tras correrlas)

- **Cron al worker** (ADR-033) — [cutover-cron-al-worker.md](cutover-cron-al-worker.md)
- **Seguimiento unificado** (ADR-031) — [cutover-follows.md](cutover-follows.md)
- **Núcleo tipado** (`importe_num`) — [nucleo-tipado-ventana.md](nucleo-tipado-ventana.md)
- **Fechas a `timestamptz`, fase 1** (sombras `*_ts`, v159/v160) — [fechas-ts-ventana.md](fechas-ts-ventana.md)
- **Re-key de `id_externo` PSCP** (v153; pausar la ingesta PSCP antes del merge) — [rekey-pscp-id-externo.md](rekey-pscp-id-externo.md)
- **Re-key de `id_externo` PLACSP a `placsp:<órgano>:<expediente>`** (relleno de `organo_ref_fuente`, v164; ingesta parada antes del merge; ADR-038) — [rekey-placsp-organo.md](rekey-placsp-organo.md)
- **Reingesta única de PLACSP** (fase 4 del RFC de identidad más importe, condiciones CODICE y arreglos del parser; `--backfill` ascendente, con el diario pausado) — [reingesta-unica-placsp.md](reingesta-unica-placsp.md)

Los runbooks ya ejecutados (p. ej. el cutover a Supabase) viven en
[../archive/runbooks/](../archive/runbooks/).

### Entorno de trabajo

- **Windows** (los controles corren en WSL) — [entorno-wsl.md](entorno-wsl.md)
- **Obsidian** (abrir `docs/` como vault sin romper cómo se ve en GitHub) — [obsidian.md](obsidian.md)

## SLOs vigentes

La fuente es [sli-slo.md](../sli-slo.md); estas son las cifras que hoy disparan alerta
(`observability/alert_rules.yml`):

* API `p99 < 500 ms` (`ApiLatencyP99High`) y 5xx `< 5 %` (`ApiErrorRateHigh`).
* Pipeline: `≥ 95 %` de runs exitosos en 30 días.
* Drift PSI `< 0.10` para `sap_classifier`; aviso a partir de 0.10, crítico ≥ 0.25.

## Rotaciones planificadas

* Secretos a 90 días: la edad se mide sola y llega un correo a los 80 y a los 90
  con el enlace al procedimiento de cada uno
  ([SECURITY.md](../SECURITY.md#edad-de-los-secretos)).
* `SMOKE_API_KEY`: se rota sola si se enciende
  ([SECURITY.md](../SECURITY.md#clave-del-smoke-smoke_api_key)).
* `SIGNING_KEYS_JSON`: **no** se rota por calendario, solo si se filtra: firma
  enlaces sin caducidad (calendario, baja de correos) y retirar la clave vieja los
  rompe ([incident-playbooks.md](incident-playbooks.md) §7).
* API keys de cliente: rotación a demanda (`scripts/rotate_api_keys.py`).

## Procedimientos exprés

Salvo el primero, todos son comandos **locales** (`docker compose`, `localhost`).
En producción el equivalente de un `exec scheduler` es lanzar el workflow de
Actions correspondiente con `gh workflow run <wf>.yml`.

### Reiniciar la API en producción
No hay `docker compose` en producción: la API es un servicio de Render. En su
dashboard, *Manual Deploy* → *Restart service*. Verificar:
```bash
curl -fsS https://tenderflow-jrtr.onrender.com/api/v1/health
```

### Recomputar los KPIs (local)
```bash
docker compose --profile scheduler exec scheduler python -m scheduler.kpi_precompute run
```

### Activar/Desactivar una versión de modelo
```bash
# Local; contra producción, sustituir el host por el de Render.
curl -fsS -X POST -H "X-API-Key: $API_KEY" \
  http://localhost:8080/api/v1/models/sap_classifier/activate/3
```

### Comprobar drift del clasificador (local)
```bash
docker compose exec scheduler python -c \
  "from scheduler.drift_monitor import run_once; print(run_once())"
```

## Escalado

* P1 (caída total / data loss): on-call → líder técnico.
* P2 (degradación SLO): canal `#ops`, investigar dentro de 30 min.
* P3 (alerta sostenida >24h sin impacto): backlog del siguiente sprint.

## Cambios recientes (mantenimiento)

* F0: pytest markers `unit|integration|e2e|property|load`. Ejecutar
  subconjuntos vía `make test-unit`, `make test-e2e`, etc.
* F1: clustering refactor (sklearn imports top-level, c-TF-IDF, stopwords
  externas en `shared/stopwords_es.txt`).
* F2: motor analítico DuckDB opcional en `db/analytics.py`.
* F3: `services/threshold_tuning.py` para tuning con coste asimétrico.
* F3: `scheduler/drift_monitor.py` orquesta detección + alertas; lo corre
  `run_drift_checks` desde el paso `drift_checks` de la pasada canónica
  (semanal, advisory).
* F4: `shared/signing.py` con rotación `kid`; backend Redis opcional en
  `services/rate_limit_redis.py`.
* F4: Trivy en `.github/workflows/security.yml` para imágenes Docker.
* F5: i18n del dashboard Streamlit (retirado con él).
* F5: Sentry opt-in en `observability/sentry.py`.
* F5: dashboard Grafana RED en `observability/grafana/dashboards/api_red.json`.
* F6: diagramas C4 en `docs/c4-architecture.md`. [ADR-005](../adr/ADR-005-clustering-ctfidf-minibatch.md) documenta el
  refactor de clustering.
* F7: capa `services/` como dominio compartido (ver [ADR-007](../adr/ADR-007-services-domain-layer.md)).
  `services/normalization.py` y `services/classification.py` concentran
  la lógica reutilizable consumida por API y frontend web.
* F7: `scripts/verify_audit_chain.py` valida íntegramente la cadena de
  `audit_log`: continuidad, HMAC por registro y cabecera final firmada.
* F7: `scripts/check_coverage_per_module.py` aplica umbrales de coverage
  diferenciados por capa (scraper 75 %, services 70 %, shared 80 %…; la tabla es
  `MODULE_THRESHOLDS` en el propio script, y no incluye `web/`).
* F7: PKCE (RFC 7636) + validación de Google ID token en
  `shared/auth_core.py` (`generate_pkce_pair`, `verify_pkce`,
  `verify_google_id_token`, que verifica firma y claims).
* F7: CI con Bandit (`pyproject.toml [tool.bandit]`) y Trivy
  (escaneo CRITICAL/HIGH sobre la imagen Docker, allowlist en
  `.trivyignore`).

## Verificaciones de salud manuales

### Cadena de auditoría íntegra
La API la verifica a diario y el healthcheck enseña el resultado
([SECURITY.md](../SECURITY.md#auditoría)). A mano, con `AUDIT_HMAC_KEY` en el
entorno:
```bash
python scripts/verify_audit_chain.py
# Salida esperada: "Estado: ÍNTEGRA"; exit-code 0
```

### Coverage por módulo bajo umbrales
```bash
pytest --cov --cov-report=json
python scripts/check_coverage_per_module.py
# Imprime tabla por prefijo; exit-code = nº de módulos por debajo del umbral
```
