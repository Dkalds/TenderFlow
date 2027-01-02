# Runbook operativo

Punto de entrada único para operación, on-call y respuesta a incidentes.
Los procedimientos detallados son los ficheros de este directorio (`docs/runbooks/`).

## Resumen de servicios

La API vive en Render, el frontend en Vercel y la BD es Supabase Postgres
([ADR-016](../adr/ADR-016-destino-persistencia-supabase.md)). El scheduler no es un
servicio desplegado: son workflows de GitHub Actions
(`SCHEDULER_PLANE=actions`, [ADR-012](../adr/ADR-012-plano-unico-orquestacion.md)).

| Servicio | Dónde corre | Health | Logs |
| --- | --- | --- | --- |
| API REST | Render, blueprint `tenderflow-api` | `GET /api/v1/health` | Render → *Logs* |
| Web frontend | Vercel, proyecto `tenderflow` | `GET /` | Vercel → *Runtime Logs* |
| Scheduler / scraper | GitHub Actions — `scrape-daily.yml`, cada 4 h | `scheduler/healthcheck.py`; `healthcheck.yml` cada 6 h | `gh run list --workflow=<wf>.yml`, luego `gh run view <id> --log` |
| DB | Supabase Postgres | `python scripts/doctor.py` | Supabase → *Logs* |
| MCP interno (solo lectura) | Render, blueprint `tenderflow-mcp` | `GET /healthz` | Render → *Logs* |
| Prometheus | Render, blueprint `tenderflow-prometheus` (pserv) ¹ | — | Render → *Logs* |
| Alertmanager | Render, blueprint `tenderflow-alertmanager` (pserv) ¹ | — | Render → *Logs* |
| Grafana | Render, blueprint `tenderflow-grafana` ¹ | `GET /api/health` | Render → *Logs* |

¹ Declarados en `render.yaml` y sin crear en Render (visto el 2026-12-30):
[observability-alerts.md](observability-alerts.md) §1.

> **El host real de la API es `https://tenderflow-jrtr.onrender.com`.**
> `tenderflow-api` es el nombre lógico del blueprint, no el hostname;
> `tenderflow-api.onrender.com` resuelve pero no responde.

> **Una migración que no es aditiva no llega sola a la BD.** `entrega.yml` se para y
> avisa por correo ([ADR-042](../adr/ADR-042-entrega-automatica-tras-ci.md)). Hasta
> migrar a mano, `deploy.yml` no despliega y la ingesta y el scoring corren el último
> commit compatible, con la anotación «Migración pendiente»
> ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)).
> Comprobalo con `gh run list --workflow=migrate.yml` y el `alembic current` del step
> "Estado actual del schema"; qué hacer, en
> [disaster-recovery.md §5](disaster-recovery.md).

**Desarrollo local.** `docker-compose.yml` levanta `outvey-api`,
`outvey-web` y `outvey-postgres`; el resto va por perfiles: `redis`
(`outvey-redis`), `monitoring` (`outvey-prometheus` y
`outvey-grafana`) y `scheduler` (`docker compose --profile scheduler up`,
declara `SCHEDULER_PLANE=docker`).

## Playbooks (orden recomendado de consulta)

1. **DLQ replay**        — [dlq-replay.md](dlq-replay.md)
2. **Rate-limit reset**  — [rate-limit-reset.md](rate-limit-reset.md)
3. **Model rollback**    — [model-rollback.md](model-rollback.md)
4. **Disaster recovery** (incluye restaurar desde los backups de Supabase) — [disaster-recovery.md](disaster-recovery.md)
5. **Incidentes**        — [incident-playbooks.md](incident-playbooks.md)

### Operación y procedimientos puntuales

- **Rutina diaria** (qué mira, arregla y fusiona sola la sesión programada) — [rutina-diaria.md](rutina-diaria.md)
- **Fuentes opcionales** (encender PSCP, agregadas y contratos menores de PLACSP; respaldo ZIP del ATOM) — [fuentes-opcionales.md](fuentes-opcionales.md)
- **Reprocesos nocturnos** (una regla mejorada se aplica sola a lo guardado) — [reprocesos.md](reprocesos.md)
- **Modelos de IA** (cómo se prueban y se relevan solos, qué hacer si la pasada falla) — [modelos-ia.md](modelos-ia.md)
- **Clasificador de informática** (cómo se examina, se activa y se retira solo; cambiarlo o apagarlo a mano) — [clasificador-ti.md](clasificador-ti.md)
- **Reencolar documentos** cuyo formato ya se lee (`unsupported` → `pending`; automático al subir su versión) — [documentos-reencolar.md](documentos-reencolar.md)
- **Empresas dudosas** (qué regla une o separa, cómo se deshace, y la separación de fichas mezcladas, que lanza una vez el propietario) — [empresas-dudosas.md](empresas-dudosas.md)
- **Conceder acceso** a quien lo solicita — [conceder-acceso.md](conceder-acceso.md)
- **Versión menor de Postgres en Supabase** (parar, subir, comprobar, reindexar) — [postgres-version-menor.md](postgres-version-menor.md)
- **Etiquetado humano de «¿es TI?»** (opcional: muestra estratificada, instrucciones, volcado al golden) — [etiquetado-ti.md](etiquetado-ti.md)
- **MCP interno** (alta, revocación, rotación del rol, diagnóstico, auditoría; ADR-036) — [mcp-interno.md](mcp-interno.md)
- **Correo transaccional** (ESP, dominio, rotación de clave) — [correo-transaccional.md](correo-transaccional.md)
- **Avisos en el móvil y el escritorio** (clave VAPID, qué mirar si no llegan) — [avisos-push.md](avisos-push.md)
- **IP del cliente tras Vercel y Render** (secreto de origen: alta, verificación con dos redes, rotación) — [ip-del-cliente.md](ip-del-cliente.md)
- **Alertas y receptor de guardia** — [observability-alerts.md](observability-alerts.md)
- **Despachador de eventos** (outbox, ADR-027) — [despachador-eventos.md](despachador-eventos.md)
- **Tripwires de persistencia** — [persistence-tripwires.md](persistence-tripwires.md)
- **Suite con schema por sesión** — [suite-schema-por-sesion.md](suite-schema-por-sesion.md)
- **Reingesta del histórico de PLACSP** (`--backfill` ascendente, con el diario pausado; ejecutada el 2026-11-01, se repite cuando cambia el parser) — [reingesta-unica-placsp.md](reingesta-unica-placsp.md)
- **Re-key de `id_externo` PLACSP** (ejecutada; registro y lo que sigue vivo hasta el 2027-04-30; ADR-038) — [rekey-placsp-organo.md](rekey-placsp-organo.md)

### Ventanas pendientes de ejecutar (borrar tras correrlas)

- **Cron al worker** (ADR-033) — [cutover-cron-al-worker.md](cutover-cron-al-worker.md)
- **Seguimiento unificado** (ADR-031) — [cutover-follows.md](cutover-follows.md)
- **Núcleo tipado** (`importe_num`) — [nucleo-tipado-ventana.md](nucleo-tipado-ventana.md)
- **Fechas a `timestamptz`, fase 1** (sombras `*_ts`, v159/v160) — [fechas-ts-ventana.md](fechas-ts-ventana.md)

Un runbook de una sola vez se borra tras ejecutarlo; queda en el historial de git.

### Entorno de trabajo

- **Windows** (los controles corren en WSL) — [entorno-wsl.md](entorno-wsl.md)

## SLOs vigentes

La fuente es [sli-slo.md](../sli-slo.md). Las cifras que más se consultan:

* API `p99 < 500 ms` (`ApiLatencyP99High`) y 5xx `< 5 %` (`ApiErrorRateHigh`), en
  `observability/alert_rules.yml`.
* Pipeline: `≥ 95 %` de runs exitosos en 30 días.
* Drift PSI de los datos: aviso a partir de 0.10, crítico ≥ 0.25
  (`services/ml/thresholds.py`).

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

Salvo el primero, son comandos **locales**. En producción, el equivalente de un
`exec scheduler` es `gh workflow run <wf>.yml` con el workflow que corresponda.

### Reiniciar la API en producción
Render → servicio de la API → *Manual Deploy* → *Restart service*. Verificar:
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
  http://localhost:8080/api/v1/models/baja_model/activate/3
```

### Comprobar drift del clasificador (local)
```bash
docker compose --profile scheduler exec scheduler python -c \
  "from scheduler.drift_monitor import run_once; print(run_once())"
```

## Escalado

* P1 (caída total / data loss): on-call → líder técnico.
* P2 (degradación SLO): canal `#ops`, investigar dentro de 30 min.
* P3 (alerta sostenida >24h sin impacto): backlog del siguiente sprint.

## Verificaciones de salud manuales

### Cadena de auditoría íntegra
La API la verifica a diario ([SECURITY.md](../SECURITY.md#auditoría)). A mano, con
`AUDIT_HMAC_KEY` en el entorno:
```bash
python scripts/verify_audit_chain.py
# Salida esperada: "Estado: ÍNTEGRA"; exit-code 0
python scripts/verify_audit_chain.py --cadena mcp   # la del MCP, aparte
```

### Coverage por módulo bajo umbrales
```bash
pytest --cov --cov-report=json
python scripts/check_coverage_per_module.py
# Imprime tabla por prefijo; exit-code = nº de módulos por debajo del umbral
```
