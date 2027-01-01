# Runbook: alertas de observabilidad

**Propósito**: saber qué alertas existen, por dónde sale cada una, y qué hacer
cuando llega —o cuando deja de llegar—.

**Responsable**: el mantenedor.

---

## 1. Hay DOS planos de alerta

Es lo primero que hay que saber al recibir —o al no recibir— una alerta.

### Plano A — `ops_events` + email (el que siempre funcionó)

Lo emite Python con `observability/alerts.py::notify`, desde `scheduler/`,
`services/`, `scraper/` y algún workflow. La lista viva:

```bash
grep -rn "observability.alerts import\|notify(" --include=*.py --include=*.yml .
```

Sale por correo a `ALERT_EMAIL_TO` (SMTP por defecto; otros transportes con
`EMAIL_BACKEND`, ver [correo-transaccional.md](correo-transaccional.md)), filtrado
por `ALERT_MIN_LEVEL` (default `warn`). Es el **único** plano de los procesos
efímeros (scraper, ML y pliegos en GitHub Actions): mueren al terminar el job y
Prometheus no puede scrapearlos.

**`notify` nunca propaga**: un buzón mal configurado no tumba el job, solo suma en
`alert_delivery_failed_total` (§4).

**Deduplicación.** Con `dedup_key` y `cooldown_s`, sale la primera alerta de esa
clave y se callan las repeticiones durante la ventana, que es un lock de
`db.job_locks` llamado `alert:<clave>`, con holder `observability.alerts`. Los
monitores diarios (`services/ml/drift.py`, `services/ml/calibration.py`…) usan siete
días y una clave con la severidad, así que una escalada warn→crit avisa al momento.
Los avisos que se reevalúan en cada pasada salen una vez y luego una al día:

| Aviso | Clave | Cuándo vuelve a salir antes de un día |
|---|---|---|
| `[pipeline] paso <paso> falló` | `pipeline_step:<paso>` | Si el paso termina `ok` y se rompe otra vez |
| `Healthcheck Outvey` (degradado) | `healthcheck:degraded:<huella>` | Si cambia el conjunto de avisos. La huella ignora las cifras (`dlq_above_threshold:53` → `:57`) y conserva los nombres (`fuente_atrasada:ted`) |
| `Ingesta: N fuente(s) sin datos frescos` | `ingesta_fuentes:<atrasadas>\|<sin registro>\|<sin datos nuevos>` | Si cambia qué fuentes están en cada lista |

- **Para que vuelva a avisar ya**: borra el lock con
  `db.job_locks.release("alert:<clave>", holder="observability.alerts")`. Los
  vigentes salen en el listado de locks de `scheduler/healthcheck.py`.
- **Si una alerta con dedup no llega**: busca `alert_suppressed_cooldown` en el log
  del job. Ni un nivel filtrado ni un correo que no sale gastan la ventana.
- **Si la tabla de locks falla**, la alerta sale igual.

**El healthcheck crítico** sale siempre y deja el job en rojo; la única excepción es
una cadena de auditoría rota sin nada más, que recuerda a diario. Su asunto nombra la
causa (`Crítico: migración pendiente, lanzá migrate.yml`) y su cuerpo empieza por la
acción. Si la base no está en la revisión de Alembic que exige `master`, el correo trae
`schema_revision` y `schema_accion`; si además falló una medición, `medicion_error`:

- **`schema_behind`**: la ingesta corre el último commit compatible y `deploy.yml` no
  despliega ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)).
  `entrega.yml` no aplicó la migración sola: su último run dice por qué. Revisala y
  lanzá `migrate.yml` con `mode=apply` ([disaster-recovery.md §5](disaster-recovery.md)).
- **`schema_ahead`**: para la ingesta, y migrar no lo arregla. Revisá qué se desplegó
  o si hubo un rollback.

El drift del modelo de baja **solo envía correo cuando lo que se sirve es el modelo**;
con el baseline deja `ml_drift_detected_no_servido` en el log.

**Fuera del correo**, el hook de arranque de sesión
(`.claude/hooks/session_start_contexto.py`) dice si la última pasada de
`scrape-daily.yml`, `ml-scoring.yml` o `healthcheck.yml` falló, desde cuándo y por qué.
Y la consola (`/ops`, vista Hoy) enseña los avisos vivos del último healthcheck, en
claro, y lo avisado por correo en los últimos 7 días, sin su cuerpo. Los pasos de
GitHub Actions que corren sin acceso a la base (`entrega.yml`, `security.yml`,
`secretos.yml`, `mutation-sample.yml`) no dejan rastro: sus avisos solo están en el
correo y en su run.

### Plano B — Prometheus + Alertmanager

Reglas de `observability/alert_rules.yml`, evaluadas cada 30 s por el Prometheus de
Render ([ADR-019](../adr/ADR-019-observabilidad-desplegada.md),
`observability/prometheus.render.yml`), que las envía a
`tenderflow-alertmanager:9093`; el enrutado está en `observability/alertmanager.yml`.

> **Estado (2026-12-30): definido en el repositorio, sin desplegar.** En Render solo
> existen la API y `tenderflow-mcp`: ni Prometheus, ni Alertmanager, ni Grafana. El
> Blueprint no está vinculado (cabecera de `render.yaml`), así que declarar un servicio
> ahí no lo crea. Hasta completar el alta de §5, **el plano B no avisa a nadie** y las
> métricas de la API solo se ven en su `/metrics`, desde el último arranque.

---

## 2. Las reglas y por dónde sale cada una

Receptor por defecto, `email`; el `Watchdog` va solo a `webhook`, y las `critical` a
los dos canales, para que un incidente grave no dependa de un solo transporte.

| Regla | Grupo | `severity` | Email | Webhook |
|---|---|---|---|---|
| `Watchdog` | `meta` | `none` | no | **sí** |
| `ApiErrorRateHigh` | `api_availability` | `critical` | sí | sí |
| `PgPoolHealthCheckFailed` | `postgres_pool_alerts` | `critical` | sí | sí |
| `LLMBudgetExceeded` | `llm_budget` | `warning` | sí | no |
| `DedupeMatchRateHigh` | `dedupe_quality` | `warning` | sí | no |
| `DedupeConfirmedBurst` | `dedupe_quality` | `warning` | sí | no |
| `PgPoolAcquireTimeoutHigh` | `postgres_pool_alerts` | `warning` | sí | no |
| `PgWriteLatencyHigh` | `postgres_pool_alerts` | `warning` | sí | no |
| `PgReadLatencyHigh` | `postgres_pool_alerts` | `warning` | sí | no |
| `PgConcurrentWritersHigh` | `postgres_pool_alerts` | `warning` | sí | no |
| `DbConnectionErroresCapturados` | `errores_capturados` | `warning` | sí | no |
| `LlmClientErroresCapturados` | `errores_capturados` | `warning` | sí | no |
| `ApiLatencyP99High` | `api_latency` | `warning` | sí | no |
| `PublicSurfaceSlow` | `api_latency` | `warning` | sí | no |
| `DomainEventsBacklogHigh` | `domain_events` | `warning` | sí | no |
| `McpDown` | `mcp_interno` | `warning` | sí | no |
| `McpErrorRateHigh` | `mcp_interno` | `warning` | sí | no |
| `McpPoolSaturated` | `mcp_interno` | `warning` | sí | no |

**Errores capturados.** Las dos reglas de `errores_capturados` cuentan los `except
Exception` que `db/connection.py` y `llm/client.py` capturan sin propagar
(`<modulo>_errores_total{paso}`, `observability/errores.py`): saltan cuando el mismo
paso suma 5 o más en una hora. Los procesos efímeros (scraper, cierre de la pasada,
pliegos) salen por el plano A, como aviso `errores_capturados:<modulo>:<paso>:<n>` del
healthcheck (check `ops_events_errores_capturados`), con el mismo umbral en 6 h. El
traceback está en el log del proceso, con el evento del paso y `exc_info`.

**Gasto de IA.** `LLMBudgetExceeded` cuenta los cortes y tampoco sale sin Prometheus. El
correo del 80 % y el del tope agotado los manda `llm/budget.py` por el plano A, uno por día
o por mes. Cómo ver el gasto y apagar la IA: [COSTES.md §5](../COSTES.md#5-llm).

**Ritmo del correo**: agrupado por `alertname` + `severity`, `group_wait` 30 s,
`group_interval` 5 m y `repeat_interval` **4 h** mientras la alerta siga viva.

**Silenciado por causa** (`inhibit_rules`): con `PgPoolHealthCheckFailed` activa se
inhiben las demás `warning|critical` del mismo `env`, menos el `Watchdog`. Si la API no
responde al scrape, la latencia y los 5xx son consecuencia.

---

## 3. Comprobar que el `Watchdog` llega

`Watchdog` (`expr: vector(1)`, sin `for`) **dispara siempre, por diseño**: lo que
importa es **notar su ausencia**. Si deja de llegar, falla el canal —Prometheus,
Alertmanager o el transporte— y ninguna otra regla podría llegar tampoco. Va al
receptor `webhook` una vez por minuto, y no al correo, donde acabaría filtrado.

Cómo comprobarlo, de menos a más externo:

1. **Logs del servicio** (Render → `tenderflow-alertmanager` → Logs). Con el webhook
   sin configurar, el entrypoint apunta a
   `http://127.0.0.1:9099/alertmanager-webhook-no-configurado` y el log muestra un
   fallo de entrega **de ese receptor** cada minuto: Prometheus evalúa la regla y
   Alertmanager la enruta.
2. **Estado en Alertmanager**, desde otro servicio de la red privada de Render (el
   `pserv` no está expuesto a internet):

   ```bash
   curl -s http://tenderflow-alertmanager:9093/api/v2/alerts \
     | python -c "import json,sys; print([a['labels']['alertname'] for a in json.load(sys.stdin)])"
   ```

   `Watchdog` tiene que estar en la lista.
3. **Dead-man's-switch externo**, lo único que detecta el silencio. Con
   `ALERTMANAGER_WEBHOOK_URL` apuntando a healthchecks.io, Better Stack o Cronitor, su
   panel muestra un ping por minuto y **avisa cuando dejan de llegar**. El periodo de
   gracia, por encima del minuto, para que un redeploy no dé un falso positivo.

> **Acción humana pendiente:** apuntar `ALERTMANAGER_WEBHOOK_URL` a un
> dead-man's-switch real y ver llegar el `Watchdog` en cada intervalo durante **siete
> días seguidos** (criterio de aceptación).

### 3.1 El otro silencio: el plano de cron

El `Watchdog` no dice nada de la ingesta: si el cron deja de ejecutar el healthcheck o
el correo deja de salir, el silencio se lee como «todo bien». Para eso está
`HEALTHCHECK_HEARTBEAT_URL` (`scheduler/latido.py`): cada healthcheck con alertas —tras
cada pasada diaria y cada seis horas— hace un GET a esa URL. Con estado `critical` no
late, así que un crítico sostenido también dispara el interruptor.

Alta, una sola vez (**acción humana pendiente**):

1. Crear un check en healthchecks.io (o equivalente) con periodo de **6 h** y gracia de
   **2 h** (GitHub puede retrasar un `schedule` más de una hora). Es otro check que el
   de `ALERTMANAGER_WEBHOOK_URL`.
2. Guardar su URL de ping como secret `HEALTHCHECK_HEARTBEAT_URL` del repositorio (lo
   leen `healthcheck.yml` y `scrape-daily.yml`). Si algún día el cron pasa a un worker
   (ADR-033, hoy sin efecto), también como variable de ese servicio.
3. Lanzar `healthcheck.yml` a mano y comprobar el ping en el panel; en el log del job
   aparece `latido_enviado`.

**Turnos perdidos.** GitHub retrasa los `schedule` y, con carga, los descarta.
`rescate-turnos.yml` corre cada hora (minuto 41) y relanza por `workflow_dispatch`, con
la anotación «Turno perdido relanzado», lo que lleva demasiado sin un run
(`scheduler/rescate_turnos.py::TURNOS`): `scrape-daily.yml` a las 6 h, `healthcheck.yml`
a las 8 h, `modelos-ia.yml`, `pliegos.yml` y `reprocesos.yml` a las 26 h,
`relectura-pscp.yml` a los 9 días, y los mensuales (`mantenimiento-mensual.yml` y
los dos modelos de `ml-entrenar.yml`) a los 33 días. No relanza un run fallido ni un
workflow deshabilitado en la pestaña Actions.

### 3.2 El vigía de turnos

El rescate también es un `schedule` que GitHub descarta. Por eso hace lo mismo, cada 12
minutos y con la misma lista, un hilo de la API de producción
(`scheduler/vigia_turnos.py`): encola el turno que a los 20 minutos de su hora no tiene
run. `pliegos.yml` espera a que acabe `modelos-ia.yml` si está en marcha, y
`reprocesos.yml` y `relectura-pscp.yml`, a que no haya ingesta ni la haya al caer
([reprocesos.md](reprocesos.md#cuándo-corre)). Un `schedule` de `scrape-daily`, `pliegos`,
`modelos-ia`, `reprocesos` o `relectura-pscp` que llega después termina sin repetir la pasada,
salvo que la encolada fallara: entonces hace de reintento.

Entra en GitHub como una **GitHub App**: en cada ronda firma con su clave y pide un token
que vale una hora, solo para este repositorio y solo de Actions. La clave no caduca, pero
su edad se vigila como la de los demás secretos: a los 80 días avisa y a los 90 vuelve a
avisar, sin que el vigía deje de funcionar. Se rota como se dice abajo.
Mientras no esté la App usa, como hasta ahora, un token personal
(`VIGIA_TURNOS_GITHUB_TOKEN`), que caduca; sin ninguno de los dos la API deja
`vigia_turnos_sin_token` en el log al arrancar y solo queda el rescate.

**Puesta en marcha (una vez, el propietario).**

1. Abrir <https://github.com/settings/apps/new> con la cuenta dueña del repositorio.
2. Rellenar: *GitHub App name*, uno libre (p. ej. `outvey-turnos`); *Homepage URL*, la
   del repositorio; en *Webhook*, desmarcar **Active**.
3. En *Permissions → Repository permissions*, **Actions: Read and write**. Nada más:
   *Metadata: Read-only* se marca solo y es obligatorio.
4. En *Where can this GitHub App be installed?*, **Only on this account**. Crear.
5. En la página de la App, apuntar el **App ID** (un número). Más abajo, en *Private keys*,
   **Generate a private key**: descarga un fichero `.pem`.
6. En *Install App*, instalarla con **Only select repositories** → solo este.
7. En Render, servicio `TenderFlow` (la API) → *Environment*, añadir y guardar (redespliega):
   - `VIGIA_TURNOS_APP_ID`: el número del paso 5.
   - `VIGIA_TURNOS_APP_PRIVATE_KEY`: el contenido entero del `.pem`, con sus líneas
     `BEGIN` y `END`. Vale en varias líneas o en una con `\n`.
8. Comprobar en los logs `vigia_turnos_arrancado` con `credencial` a `app` y, pasados 12
   minutos, que `info.vigia_turnos` del healthcheck diga una ronda buena reciente.
9. Borrar el `.pem` del ordenador, y quitar de Render `VIGIA_TURNOS_GITHUB_TOKEN` si
   estaba y revocarlo en GitHub.

**Rotar la clave**: una App admite varias a la vez. Generar otra (paso 5), cambiarla en
Render, comprobar el paso 8 y borrar la vieja en la página de la App.

**Cómo se sabe que funciona.** `info.vigia_turnos` del healthcheck lleva la última ronda
buena. Avisos:

| Aviso | Causa |
|---|---|
| `vigia_turnos_parado:<horas>` | Más de 2 h sin ronda buena: App desinstalada, clave borrada, token personal caducado, GitHub sin responder o la API parada |
| `vigia_turnos_sin_ronda_buena` | Corre y ninguna ronda ha salido bien: la credencial no es de este repositorio, no tiene el permiso o está mal pegada |

Con la App, el log dice en qué paso falla (`github_app_token_fallido`, campo `paso`):
`firma` es la clave mal pegada; `instalacion`, que el App ID no es el suyo o no está
instalada en este repositorio; `token`, que le falta el permiso de Actions. No se cae
al token personal: taparía la avería hasta que ese caducara.

El informe mensual cuenta los turnos relanzados y los que se quedaron sin ningún run.

**Apagarlo**: `VIGIA_TURNOS_MINUTOS=0` en Render. Para que no relance un workflow
concreto, deshabilitarlo en Actions.

---

## 4. `alert_delivery_failed_total`: dónde se mira

Counter de `observability/runtime_metrics.py`, con etiquetas `canal` (`email`) y
`motivo`. Sube cada vez que una alerta del **plano A** no sale del proceso. Ningún
dashboard del repo lo pinta; se consulta en Grafana → **Explore** → datasource
Prometheus:

```promql
# ¿Ha fallado alguna entrega en las últimas 24 h, y por qué?
sum by (motivo) (increase(alert_delivery_failed_total[24h]))
```

O sobre `/metrics` de la API —**sin** prefijo `/api/v1`—, con una API key de scope
`metrics:read`:

```bash
curl -s -H "X-API-Key: $SMOKE_API_KEY" "$SMOKE_BASE_URL/metrics" \
  | grep alert_delivery_failed_total
```

| `motivo` | Qué pasó | Qué hacer |
|---|---|---|
| `not_configured` | Falta `ALERT_EMAIL_TO`, `ALERT_SMTP_USER` o `ALERT_SMTP_PASSWORD` (o la credencial del proveedor) | Completar las variables en el entorno del proceso que alerta |
| `smtp` | El servidor rechazó el envío (credencial caducada, App Password revocada) | Regenerar el App Password ([SECURITY.md](../SECURITY.md), rotación 90 días) |
| `network` | No se pudo abrir la conexión | Red, o `ALERT_SMTP_HOST`/`ALERT_SMTP_PORT` |
| `provider` · `recipient_rejected` · `invalid` | El proveedor HTTP dio error, el destinatario fue rechazado o el mensaje no era válido | [correo-transaccional.md](correo-transaccional.md) |

**Limitación**: el counter solo se ve en el proceso de la API. En los procesos efímeros,
que son los que más alertas envían, **muere con el job**: el único rastro es el log del
run y la tabla `ops_events`. Un cero en Grafana significa «la API no falló entregas», no
«todas las alertas llegaron».

---

## 5. Alta del Alertmanager en Render (checklist humano)

Necesario solo mientras el Blueprint no esté vinculado; si se vincula (checklist de la
cabecera de `render.yaml`), el bloque `tenderflow-alertmanager` crea el servicio y
quedan los secretos y los pasos 4 a 8.

```
[ ] 1. Render → New → Private Service → Build from a Dockerfile, sobre este
       repositorio.
       - Dockerfile path: docker/Dockerfile.alertmanager
       - Docker build context: . (la raíz)
       - Name: tenderflow-alertmanager   ← el nombre EXACTO que enruta
         observability/prometheus.render.yml
       - Region: frankfurt               ← la misma que tenderflow-prometheus,
         o la red privada no los une
       - Instance type: starter
[ ] 2. Disk: name `alertmanager-data`, mount path `/alertmanager`, 1 GB. Sin
       disco, cada redeploy reenvía lo que siga activo y borra los silencios.
[ ] 3. Environment: las variables de la tabla de abajo.
[ ] 4. Desplegar y leer los logs del arranque. Si faltan credenciales SMTP, el
       entrypoint lo dice: «ALERTMANAGER: faltan
       ALERT_EMAIL_TO/ALERT_SMTP_USER/ALERT_SMTP_PASSWORD».
[ ] 5. Redesplegar `tenderflow-prometheus` con un build nuevo: la config va
       horneada en la imagen. Si el servicio no existe, crearlo antes con los
       valores de render.yaml y el secret file /etc/secrets/metrics_token (una
       API key `metrics:read`); sin él el scrape recibe 401.
[ ] 6. Comprobar el `Watchdog` con los tres pasos de §3.
[ ] 7. Confirmar que un aviso real llega al correo: esperar a la primera
       `warning` legítima o bajar temporalmente el umbral de una regla en una
       rama y revertirlo. No hay endpoint de «enviar alerta de prueba».
[ ] 8. Anotar en el «Estado» de §1 la fecha en que el plano B quedó verificado.
```

Las `ALERT_*` son las mismas que usa `observability/alerts.py`; no hay un segundo juego de
credenciales SMTP.

| Variable | Valor | ¿Obligatoria? |
|---|---|---|
| `PORT` | `9093` | sí: sin ella Render inyecta 10000 y Prometheus enruta a 9093, donde no habría nadie, en silencio |
| `ALERT_EMAIL_TO` | destinatario de alertas | sí |
| `ALERT_SMTP_USER` | cuenta remitente | sí |
| `ALERT_SMTP_PASSWORD` | App Password de 16 caracteres | sí |
| `ALERT_SMTP_HOST` | `smtp.gmail.com` | no (default) |
| `ALERT_SMTP_PORT` | `587` | no (default) |
| `ALERTMANAGER_WEBHOOK_URL` | URL del dead-man's-switch (§3) o del servicio de guardia (§8) | no |

---

## 6. Qué mirar según lo que recibas

| Lo que pasa | Plano | Dónde mirar primero |
|---|---|---|
| Llega un email `[Outvey] [WARN] …`, `[ERROR] …` o `[CRITICAL] Ingesta: …` | A | §7, por título de alerta |
| Llega un email `[Outvey] [CRITICAL] <alertname>` | B | `observability/alert_rules.yml`, la regla por `alertname`; su `description` dice por dónde empezar |
| Llega un email `[Outvey] [CRITICAL] Crítico: …` | A | El healthcheck (§1): el asunto nombra la causa |
| **Deja de llegar el `Watchdog`** | B | El canal entero está caído: Prometheus, Alertmanager o el transporte (§3) |
| No llega nada y sospechás igual | ambos | `alert_delivery_failed_total` (§4) y la tabla `ops_events` en la BD |

---

## 7. Alertas del plano A y su diagnóstico

| Alerta | Nivel | Fuente | Umbral |
|---|---|---|---|
| `Ingesta: N fuente(s) sin datos frescos` | WARN; CRITICAL si es `placsp` | `scheduler/healthcheck.py` (`comprobar_frescura_fuentes`) | `max_lag_hours` de cada fuente en `REGISTERED_SOURCES` |
| `Scheduler job timeout: <job>` | ERROR | `scheduler/loop.py` | > 600 s (configurable) |
| `Scheduler job fallo: <job>` | ERROR | `scheduler/loop.py` | Excepción en ejecución |

### 7.1 Ingesta: fuente(s) sin datos frescos

El detalle por fuente (umbral, lag, último éxito) está en `info.fuentes_frescura`. Los
avisos del healthcheck dicen cuál falla y cómo:

| Aviso | Qué significa |
|---|---|
| `fuente_atrasada:<fuente>` | Su último run con éxito pasa de su umbral. Una fuente **opcional** avisa solo las primeras 24 h y queda en `atrasadas_ya_avisadas`: se arregla o se apaga (apagada escribe `disabled` y no avisa). Una obligatoria avisa mientras dure |
| `fuente_sin_registro:<fuente>` | Una fuente obligatoria que nunca ha corrido |
| `fuente_sin_datos_nuevos:<fuente>` | Los runs terminan bien y el dato no avanza. Con `antiguedad_dato_hours: null` nunca leyó un aviso: se diagnostica pasando el feed real por el conector, no relanzando la pasada. Con un valor negativo, el cursor guardado es posterior a hoy: la pasada siguiente lo corrige sola. Las fuentes de PLACSP releen desde cuatro días antes de lo último que guardaron (`desde` en el log `atom_live_cursor_futuro`), y TED, los últimos 30 días |
| `lote_interrumpido:bulk_YYYYMM` | Un lote histórico con más de 12 h en `running`: la pasada murió. Relanzar el mes. Avisa 24 h y queda en `lotes_interrumpidos_ya_avisados` |

**Causas comunes**: `scrape-daily.yml` falló; el feed ATOM de PLACSP no tiene datos
nuevos (normal fuera de horario laboral) o cambió de estructura; errores de parseo;
timeout de red.

```bash
# Última actividad por fuente
python -c "
from db.database import connect
with connect() as c:
    for r in c.execute(
        'SELECT source, status, last_success_at, errors FROM source_ingestion_health '
        'ORDER BY updated_at DESC LIMIT 20'
    ).fetchall():
        print(r[0], r[1], r[2], r[3])
"

# Relanzar la pasada y, si falla en cada run, reintentar la DLQ
python -m scheduler.run_update
python -c "from scheduler.dlq_retry import retry_failed_extractions as r; print(r(include_bulk=False))"
```

Qué hay en la DLQ y qué hacer con cada error: [dlq-replay.md](dlq-replay.md).

### 7.2 Scheduler job timeout

**Causas comunes**: job pesado (`daily_atom`, `recent_bulk`) por encima de 600 s;
proceso esperando un lock de BD; presión de memoria.

```bash
# Subir el presupuesto, o bajar el trabajo
export SCHEDULER_JOB_TIMEOUT_SECONDS=1200
export SCHEDULER_BULK_MONTHS=1
```

### 7.3 Scheduler job failure

```bash
docker compose logs scheduler --tail=50
docker compose logs scheduler 2>&1 | grep -i "error\|exception\|failed"

python -c "from scheduler.jobs import build_default_registry; \
    [j.fn() for j in build_default_registry() if j.name == 'NOMBRE_JOB']"
```

### 7.4 DB pool acquire timeout

**Síntoma**: `pg_pool_acquire_timeout` en los logs, o la alerta
`PgPoolAcquireTimeoutHigh` del plano B; no manda correo por el plano A. Se mira quién
retiene las conexiones:

```bash
# Conexiones abiertas y qué están haciendo
psql "$DATABASE_URL" -c "
SELECT state, count(*), max(now() - state_change) AS mas_antigua
FROM pg_stat_activity WHERE datname = current_database()
GROUP BY state ORDER BY count(*) DESC;"

# Consultas vivas de más de un minuto: candidatas a ser la causa
psql "$DATABASE_URL" -c "
SELECT pid, now() - query_start AS duracion, left(query, 80)
FROM pg_stat_activity
WHERE state = 'active' AND now() - query_start > interval '1 minute'
ORDER BY duracion DESC;"
```

**Acción, por orden de coste**: (1) comprobar que el techo de conexiones de la API cabe
en el `Pool Size` del pooler de Supabase (el cálculo está en `render.yaml`, junto a
`DB_POOL_SIZE`/`DB_READ_POOL_SIZE`); (2) mover jobs de escritura fuera de la ventana de
ingesta; (3) el resto de mitigaciones, en
[persistence-tripwires.md](persistence-tripwires.md).

### 7.5 Aviso TED sin su expediente de PLACSP

Una convocatoria TED vigente enlaza su expediente de PLACSP (`idEvl` en `url`) y lleva
más de 72 h sin él como pareja: su ficha solo enseña lo que trae el propio aviso TED. Hay
dos avisos, con remedio distinto:

**`ted_esperando_placsp:<n>`: el expediente no está en la BD.** El cursor del ATOM ya lo
dejó atrás y no vuelve por ahí. **No hace falta lanzar nada**: la pasada nocturna de
[reprocesos](reprocesos.md) lo busca en los ZIP mensuales de los últimos seis meses,
como mucho una vez por semana. Si sigue pasada una semana, o no querés esperar,
`info.ted_esperando_placsp` lista los avisos e `info.ted_esperando_placsp_reproceso` trae
el comando con el rango de meses ya calculado:

```bash
python -m scraper.reproceso_ted --desde <YYYY-MM> --hasta <YYYY-MM> --aplicar
```

Sin `--aplicar` solo cuenta. También se lanza desde `operaciones-datos.yml` (job
`reproceso_ted`). Si el ZIP tampoco lo trae, el expediente no está en PLACSP o el enlace
apunta a otro: el aviso se queda con el PDF de TED y sigue contando hasta que vence su
plazo. Ojo: un caso nuevo mientras ese siga abierto no manda otro correo; mirá la lista
de `info`.

**`ted_placsp_sin_emparejar:<n>`: el expediente está y no se emparejó.** El reproceso se
lo saltaría. El emparejamiento por `idEvl` solo acepta como canónica una fila publicable
y sin marca de duplicado propia (`iter_candidatas_por_referencia` en
`db/repositories/dedupe.py`): mirá la marca de la fila de PLACSP en
`licitaciones_duplicados` y si pasa la superficie pública.

### 7.6 Licitaciones escritas sin su fecha tipada

**`licitaciones_sin_sombra_fecha:<n>`**: en los últimos 7 días se escribieron `n`
licitaciones con `fecha_extraccion` y sin `fecha_extraccion_ts`.
`info.licitaciones_sin_sombra_fecha_ejemplo` da una.

En `licitaciones` las sombras no las mantiene un trigger sino la escritura dual de
`db/upsert.py`: esas filas las escribió otro camino (SQL a mano, un script de otra rama o
un escritor nuevo). Suele delatarlo el formato: el upsert escribe
`2026-11-22T01:32:07+00:00` y Postgres, si recibe un `timestamptz`, deja
`2026-11-22 01:32:07+00`.

1. Busca el escritor: la hora de esas filas contra los runs de Actions y el historial de
   SQL de Supabase. Si es código del repo, que escriba las sombras como `db/upsert.py`
   (o pase por él).
2. Las sombras las rellena solo el reproceso `fechas-ts`, como mucho una vez por semana
   ([reprocesos.md](reprocesos.md)). Si no puede esperar, el backfill es idempotente:

```bash
python -m scripts.backfill_fechas_ts --tabla licitaciones
python -m scripts.backfill_fechas_ts --tabla licitaciones --verificar
```

Las del núcleo tipado (`fecha_publicacion_ts`, `importe_num`…) las rellena igual el
reproceso `nucleo-tipado`, con `scripts/backfill_nucleo_tipado.py`.

### 7.7 Pliegos que el buscador no ve

**`pliegos_sin_trocear:<n>`**: `n` documentos de expedientes con el plazo abierto tienen
el texto extraído desde hace más de 48 h y siguen sin fragmentos en `documento_chunks`.
El Investigador, `/ask` y el MCP buscan solo ahí: para ellos esos pliegos no existen.

1. Mirá `chunk=` en `documentos_embeddings_job_done` del último run de `pliegos.yml`. Con
   `aplazados` alto, la fase no cabe en `PLIEGO_CHUNK_MAX_SECONDS`; con `error`, el
   motivo está en `documentos_embed_failed`.
2. Si el run no llegó a esa fase, el problema es el run: relanzá `pliegos.yml`. La fase es
   idempotente y empieza por lo abierto.

Los vectores (`embed=`) van aparte, en `documento_vectores`, y solo para los expedientes en
juego: que falten no dispara este aviso ni impide buscar por palabras.

### 7.8 Alertas que no llegan

**`reglas_sin_evaluar:<n>`** y **`resumenes_sin_enviar:<n>`**: `n` reglas de watchlist
activas sin evaluar, o `n` avisos encolados sin enviar, pasado el plazo de su frecuencia
(24 h las inmediatas, 40 h las diarias, 8 días las semanales). Valen igual para un error
que para un cron que no llegó.

1. Mirá si `scrape-daily.yml` tuvo alguna pasada terminada entre las 6 y las 21, hora
   peninsular: fuera de esa franja el resumen no sale.
2. Con pasadas dentro, buscá en `cierre_pasada_completado` el estado de
   `watchlist_notify`, `event_dispatch` y `digests`. Los dos primeros en `error` dejan
   `digests` en `skipped_por_dependencia`, y la pasada siguiente reintenta.
3. Con los tres en `ok`: `watchlist_rule_fallo` da la regla que lanza,
   `watchlist_rule_aviso_en_cola` la que espera al despachador, y `watchlist_digest_fallo`
   el correo que no sale ([correo-transaccional.md](correo-transaccional.md)).
   `watchlist_rules_sin_tiempo` dice en `sin_mirar` cuántas no cupieron en los 300 s de la
   pasada, y en `fallos` cuántas de las miradas fallaron. La siguiente sigue por la persona
   a la que le tocaba; si se repite es que las reglas cuestan más de lo previsto.

Una regla que se reactiva tras semanas en pausa, o que pasa de semanal a diaria, puede dar
el aviso hasta que la evalúe la pasada siguiente.

### 7.9 Auditoría de verdad del dato: cambios en los umbrales

Sale de `domain-truth.yml` **una vez por cambio**, no cada día: que mañana no llegue no
quiere decir que se haya arreglado. Lo que sigue fuera está en la consola (Revisión →
Verdad del dato) y en el informe mensual. Cada línea dice qué hace el sistema con ello
([ADR-049](../adr/ADR-049-cada-umbral-tiene-consecuencia.md)):

- **«Lo repara solo «…»»**: nada que hacer; esa relectura se repite una vez. Si acaba y no
  llega «de vuelta en rango», el dato no está en la fuente.
- **«Esas filas las deja fuera de la cifra…»**: la cifra que se enseña no las cuenta, pero
  hay código que las produce o las deja pasar. Se arregla ahí.
- **«Se vigila»**: el dato empeoró. Buscá qué cambió en la fuente o en su conector.
- **«límite ajustado … porque cambió el corpus»**: comprobá que las dos cifras cuadran con
  una purga conocida. Si no hubo ninguna, es un defecto: volvé a escribir el `medido` bueno
  en `services/verdad_dominio.py` con la fecha de hoy: manda sobre el guardado, también
  si el ajuste es de hoy mismo.
- **«no pudo medirse»**: esta sí llega cada día. Falló la consulta; el error va en la línea.

---

## Notas generales

- `ALERT_MIN_LEVEL` filtra el plano A y **no el plano B**: el umbral de una regla de
  Prometheus vive en su `expr`.
- Para suprimir una alerta del plano A, ajustar el umbral en el módulo que la emite o su
  variable de entorno; para una del plano B, su regla en `observability/alert_rules.yml`
  o un silencio temporal en el Alertmanager (el disco lo conserva entre redeploys).

---

## 8. Receptor de guardia: que una `critical` despierte a alguien (2026-09-14)

**Pendiente de configurar.** Un correo a las tres de la mañana no despierta a nadie. El
receptor `webhook` ya recibe las `critical` y el `Watchdog`; falta apuntar
`ALERTMANAGER_WEBHOOK_URL` (servicio `tenderflow-alertmanager`, §5) a un servicio de
guardia:

| Servicio | Integración que acepta el webhook de Alertmanager tal cual | Plan gratuito |
|---|---|---|
| PagerDuty | «Prometheus» (Events API v2 con parser de Alertmanager) → URL de integración | sí, hasta 5 usuarios |
| Opsgenie | «Prometheus» → `https://api.opsgenie.com/v1/json/prometheus?apiKey=…` | sí, hasta 5 usuarios |
| Better Stack (Uptime) | «Alertmanager» → URL de la integración | sí, acotado |
| healthchecks.io / Cronitor | solo para el `Watchdog` (dead-man's-switch, §3) | sí |

Los tres primeros escalan por teléfono y SMS y tienen rotación de guardia; el último solo
detecta que el `Watchdog` **dejó** de llegar.

**Pasos (acción humana, gate §6 por tocar secretos):**

```
[ ] 1. Crear la integración en el servicio elegido y copiar su URL.
[ ] 2. Render → tenderflow-alertmanager → Environment → ALERTMANAGER_WEBHOOK_URL.
[ ] 3. Redesplegar el servicio (la config se expande con envsubst al arrancar).
[ ] 4. Comprobar que el Watchdog llega cada minuto (§3) y que una critical de
       prueba abre un incidente: bajar temporalmente un umbral en una rama,
       esperar el aviso, revertir.
[ ] 5. Anotar aquí fecha, servicio y quién está en la rotación.
```

Mientras siga pendiente, `docs/sli-slo.md` no puede restituir el SLO de disponibilidad.

| Fecha | Servicio | Rotación | Verificado por |
|---|---|---|---|
| _(pendiente)_ | | | |
