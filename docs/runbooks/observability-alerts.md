# Runbook: alertas de observabilidad

**Propósito**: saber qué alertas existen, por dónde sale cada una, y qué hacer
cuando llega —o cuando deja de llegar—.

**Responsable**: el mantenedor. (Este runbook decía «Equipo de Operaciones»;
no existe tal equipo y escribirlo así hacía que la alerta pareciera de alguien.)

**Última verificación contra el repositorio**: 2026-09-06 (O0.3 del plan de
arquitectura v2). Todo lo que sigue se contrastó leyendo
`observability/alert_rules.yml`, `observability/alertmanager.yml`,
`observability/prometheus.render.yml`, `observability/alerts.py`,
`docker/Dockerfile.alertmanager` y `render.yaml`. **No se contrastó contra
Render**: desde el repositorio no se puede ver qué servicios existen ni qué
correos salieron. Lo que dependa del dashboard va marcado como acción humana
pendiente y no se da por hecho.

---

## 1. Hay DOS planos de alerta

Es lo primero que hay que saber al recibir —o al no recibir— una alerta.

### Plano A — `ops_events` + email (el que siempre funcionó)

Lo emite Python: `observability/alerts.py::notify`. Sus llamantes están
repartidos por `scheduler/` y `services/` —`healthcheck.py`, `anomaly_alerts.py`,
`concept_drift.py`, `drift_monitor.py`, `dlq_retry.py`,
`loop.py` (timeout y fallo de job), `jobs/ml_predicciones.py`,
`services/ml/drift.py`, `services/ml/calibration.py`, el fallo de cualquier paso
canónico (`scheduler/pipeline_runs.py::_notify_step_failure`) y hasta dos
workflows que lo invocan en línea (`security.yml`, `mutation-sample.yml`)—, así
que esta enumeración envejece: la lista viva se saca con

```bash
grep -rn "observability.alerts import\|notify(" --include=*.py --include=*.yml .
```

Sale por SMTP a `ALERT_EMAIL_TO`, filtrado por `ALERT_MIN_LEVEL` (default
`warn`). Es el **único** plano de los planos efímeros (scraper, ML y pliegos en
GitHub Actions): esos procesos mueren al terminar el job y Prometheus no puede
scrapearlos.

Propiedad que hay que recordar: **`notify` nunca propaga**. Un buzón mal
configurado o un SMTP caído no tumban el job — pero tampoco se notaban. Desde
2026-09-03 cada camino de fallo incrementa `alert_delivery_failed_total`
(`observability/alerts.py::_contar_fallo_entrega`), así que deja rastro
agregable; ver §4, incluida su limitación.

**Deduplicación opcional (desde 2026-09-24).** `notify(..., dedup_key=...,
cooldown_s=...)` envía la primera alerta con esa clave y calla las repeticiones
durante `cooldown_s`. La ventana es un lock de `db.job_locks` llamado
`alert:<clave>`, con holder `observability.alerts`: el mismo truco que
`_run_periodic`, sin tabla nueva. La usan los monitores diarios de
`services/ml/drift.py` y `services/ml/calibration.py`, con siete días
(`COOLDOWN_MONITOR_DIARIO_S`) y una clave que incluye la severidad, así que
una escalada warn→crit avisa al momento. Antes mandaban el mismo correo cada
mañana: el de drift, un ERROR sobre un modelo que ni siquiera se servía.

**Avisos que se reevalúan en cada pasada (desde 2026-10-03).** Salen la primera
vez y, mientras sigan igual, una vez al día (`COOLDOWN_RECORDATORIO_DIARIO_S`,
22 h: con 24 justas la pasada del día siguiente llegaría minutos antes de que
caduque la ventana). Del 29/09 al 03/10 `ml_scoring` falló en catorce pasadas
seguidas y cada una mandó su correo, más el del healthcheck: una docena al día
diciendo lo mismo, y cuatro días sin que nadie abriera el que importaba.

| Aviso | Clave | Cuándo vuelve a salir antes de un día |
|---|---|---|
| `[pipeline] paso <paso> falló` | `pipeline_step:<paso>` | Si el paso termina `ok` y se rompe otra vez: el cierre de la pasada cierra la ventana de los pasos recuperados (`_cerrar_avisos_de_pasos_recuperados`, un solo `DELETE`). |
| `Healthcheck tenderflow` (degradado) | `healthcheck:degraded:<huella>` | Si cambia el conjunto de avisos. La huella ignora las cifras (`dlq_above_threshold:53` → `:57` no es noticia) y conserva los nombres (`fuente_atrasada:ted`). |
| `Ingesta: N fuente(s) sin datos frescos` | `ingesta_fuentes:<atrasadas>\|<sin registro>\|<sin datos nuevos>` | Si cambia qué fuentes están en cada lista. Hasta el 2026-12-01 salía en cada pasada: 57 correos iguales en dos semanas. |

El healthcheck **crítico no se deduplica**: sale siempre y deja el job en rojo.
Su asunto **nombra la causa** (`Crítico: migración pendiente, lanzá
migrate.yml`) y su cuerpo empieza por la acción; hasta el 2026-12-01 era
«Healthcheck tenderflow», el mismo que el degradado de cada día, y los 23
críticos de `schema_behind` del 2026-11-25 al 12-01 se perdieron entre ~9
correos de avisos diarios. Uno de sus críticos es `schema_behind` (o
`schema_ahead`): la base no está en la revisión de Alembic que exige el código
de `master`. Desde [ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)
`behind` ya no para la ingesta —corre el último commit compatible—, pero
congela el plano de datos en código viejo y bloquea `deploy.yml`
([disaster-recovery.md §5](disaster-recovery.md)). El correo trae `schema_revision` y
`schema_accion`.

**Fuera del correo.** El hook de arranque de sesión
(`.claude/hooks/session_start_contexto.py`) dice si la última pasada de
`scrape-daily.yml` o `ml-scoring.yml` falló, desde cuándo y con la anotación de
error del run, para que el agente se lo diga al usuario antes de empezar: en ese
incidente se mergearon una veintena de PR desde sesiones que no lo sabían. Si además una medición falla, por ejemplo por una columna que
la migración aún no creó, el aviso sale igual y el fallo va en
`medicion_error`. Con `behind`, `entrega.yml` no aplicó la migración sola: su último
run dice por qué; revisala y lanzá `migrate.yml` con `mode=apply`. Con `ahead`, migrar no lo arregla: revisá qué se desplegó o si hubo un rollback.

- **Si quieres que vuelva a avisar ya**: borra el lock con
  `db.job_locks.release("alert:<clave>", holder="observability.alerts")`. Los
  vigentes aparecen en el listado de locks de `scheduler/healthcheck.py`.
- **Si una alerta dedup no llega**: busca `alert_suppressed_cooldown` en el
  log del job. La ventana se abre después del filtro de `ALERT_MIN_LEVEL` y se
  suelta si el correo no llega a salir, así que ni un nivel filtrado ni un SMTP
  caído gastan la semana.
- **Si la tabla de locks falla**: la alerta sale igual (fail-open).

El drift del modelo de baja, además, **solo envía correo cuando lo que se sirve
es el modelo**. Con el baseline se mide y se loguea
(`ml_drift_detected_no_servido`) sin despertar a nadie.

### Plano B — Prometheus + Alertmanager

Lo emite `observability/alert_rules.yml`, evaluado cada 30 s por el Prometheus
de Render (ADR-019, `observability/prometheus.render.yml`).

**Hasta el 2026-09-03 este plano no llegaba a nadie**: `prometheus.render.yml`
no tenía bloque `alerting:` y no había Alertmanager en ningún sitio del repo,
así que las alertas se disparaban dentro de Prometheus y morían en su página
`/alerts`. Las etiquetas `severity: critical` de `ApiErrorRateHigh` y
`PgPoolHealthCheckFailed` decoraban un enrutado inexistente. Eso importa porque
`ApiErrorRateHigh` se escribió justo después del incidente del 2026-08-28 —la
superficie pública devolviendo 500 durante horas sin que se disparara nada—:
con la regla escrita y sin receptor, ese incidente habría vuelto a pasar igual.

**Estado a 2026-09-06.** En el repositorio el plano está entero:
`prometheus.render.yml` enruta a `tenderflow-alertmanager:9093`,
`observability/alertmanager.yml` define el enrutado y los receptores, y
`render.yaml` declara el `pserv`. Lo que **no** está verificado es que el
servicio exista en Render: el Blueprint todavía no está vinculado (checklist de
la cabecera de `render.yaml`), así que declarar el servicio ahí no lo crea. El
alta manual es el checklist de §5. **Mientras ese checklist no esté hecho, el
plano B sigue sin receptor.**

---

## 2. Las reglas y por dónde sale cada una

`observability/alert_rules.yml` define las reglas de la tabla, agrupadas como
dice la columna «Grupo». El enrutado sale de `observability/alertmanager.yml`: receptor por
defecto `email`; el `Watchdog` se desvía a `webhook` y corta (`continue:
false`); `severity = critical` casa dos rutas seguidas (`continue: true`), así
que va a los dos canales; y todo lo demás cae al receptor por defecto.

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

Las dos de `errores_capturados` cuentan los `except Exception` que
`db/connection.py` y `llm/client.py` capturan sin propagar
(`<modulo>_errores_total{paso}`, ver `observability/errores.py`): saltan cuando
el mismo paso suma 5 o más en una hora. Los mismos contadores de
`scraper/connectors/base.py`, `scheduler/pipeline_runs.py` y
`scheduler/jobs/documentos_embeddings.py` viven en procesos efímeros y no tienen
regla aquí; salen por el plano A, como aviso `errores_capturados:<modulo>:<paso>:<n>`
del healthcheck (check `ops_events_errores_capturados`), con el mismo umbral
sobre la ventana de 6 h de `ops_events`. El traceback está en el log del
proceso, con el evento del paso y `exc_info`.

Todas menos el `Watchdog` llegan al correo; el `Watchdog` no, y a
propósito (§3). Dos —las `critical`— llegan por los dos canales, que es lo que
hace que un incidente grave no dependa de un solo transporte.

Ritmo del correo (`route` de `alertmanager.yml`): agrupado por `alertname` +
`severity`, `group_wait` 30 s, `group_interval` 5 m y `repeat_interval` **4 h**
mientras la alerta siga viva. Una caída que dispara `ApiErrorRateHigh` y
`PgPoolHealthCheckFailed` a la vez manda dos correos, no veinte.

Silenciado por causa (`inhibit_rules`): con `PgPoolHealthCheckFailed` activa se
inhiben las demás `warning|critical` del mismo `env` (menos ella misma y el
`Watchdog`). Si la API no responde al scrape, la latencia y los 5xx son
consecuencia, no causa.

---

## 3. Comprobar que el `Watchdog` llega

`Watchdog` (`expr: vector(1)`, sin `for`) **dispara siempre, por diseño**. Su
valor no está en recibirla sino en **notar su ausencia**: si deja de llegar, lo
que falla es el canal —Prometheus, Alertmanager o el transporte— y por tanto
ninguna otra regla de este fichero podría llegar tampoco. Es la única
comprobación de salud del propio sistema de alertas.

Va al receptor `webhook` con `group_wait: 0s` y `repeat_interval: 1m`: una
notificación por minuto. Al correo no va —un Watchdog que llena el buzón cada 4
horas se filtra en dos días y con él se pierde la señal—.

Cómo comprobarlo, de menos a más externo:

1. **Logs del servicio** (Render → `tenderflow-alertmanager` → Logs). Con el
   webhook sin configurar, el entrypoint apunta el receptor a
   `http://127.0.0.1:9099/alertmanager-webhook-no-configurado` y el log muestra
   un fallo de entrega **de ese receptor** cada minuto. Eso ya demuestra media
   cadena: Prometheus evalúa la regla y Alertmanager la recibe y la enruta.
2. **Estado en Alertmanager**, desde otro servicio de la red privada de Render
   (el `pserv` no está expuesto a internet):

   ```bash
   curl -s http://tenderflow-alertmanager:9093/api/v2/alerts \
     | python -c "import json,sys; print([a['labels']['alertname'] for a in json.load(sys.stdin)])"
   ```

   `Watchdog` tiene que estar en la lista.
3. **Dead-man's-switch externo** (lo único que cierra la otra mitad). Con
   `ALERTMANAGER_WEBHOOK_URL` apuntando a healthchecks.io, Better Stack o
   Cronitor, su panel muestra un ping por minuto y **avisa cuando dejan de
   llegar**. Configurar el periodo de gracia por encima del minuto del
   `repeat_interval` para que un redeploy no dispare un falso positivo.

> **Acción humana pendiente (2026-09-06):** apuntar `ALERTMANAGER_WEBHOOK_URL` a
> un dead-man's-switch real. Sin eso, el Watchdog demuestra que Prometheus
> evalúa y que Alertmanager enruta, pero **nadie detecta el silencio**, que es
> justo la mitad que importa.

Criterio de aceptación de O0.3: el `Watchdog` llega al receptor en cada
intervalo durante **siete días seguidos**. Es una comprobación en producción, y
a fecha de este runbook no se ha hecho.

### 3.1 El otro silencio: el plano de cron

El `Watchdog` vigila Prometheus y Alertmanager. No dice nada de la ingesta: si
el cron deja de ejecutar el healthcheck (un workflow desactivado, el hilo de
cron del worker muerto) o el SMTP deja de entregar, tampoco llega ningún
correo, y ese silencio se lee como «todo bien».

Para eso está `HEALTHCHECK_HEARTBEAT_URL` (`scheduler/latido.py`, desde
2026-10-11): cada healthcheck con alertas —tras cada pasada diaria y cada seis
horas— hace un GET a esa URL al terminar. Con estado `critical` no late, así
que un crítico sostenido también dispara el interruptor, por un canal que no
depende del correo.

Alta, una sola vez (**acción humana pendiente**):

1. Crear un check en healthchecks.io (o equivalente) con periodo de **6 h** y
   gracia de **2 h**: el healthcheck programado corre cada seis horas y
   GitHub puede retrasar un `schedule` más de una hora.
2. Guardar su URL de ping como secret `HEALTHCHECK_HEARTBEAT_URL` del
   repositorio (lo leen `healthcheck.yml` y `scrape-daily.yml`). Si algún día
   el cron pasa a un worker (ADR-033, hoy sin efecto), también como variable
   de ese servicio.
3. Lanzar `healthcheck.yml` a mano y comprobar en el panel del servicio que
   llegó el ping; en el log del job aparece `latido_enviado`.

Es un check distinto del de `ALERTMANAGER_WEBHOOK_URL`: dos URL, dos cosas
vigiladas.

GitHub no solo retrasa los `schedule`: con carga los descarta. Medido el
2026-12-06, `scrape-daily.yml` recibía 2,32 de sus 6 pasadas diarias (hueco
máximo 35,9 h) y `healthcheck.yml` 2,06 de 4 (28,9 h). Desde ese día
`rescate-turnos.yml` corre cada hora (minuto 41), mira cuándo arrancó el
último run de cada uno y lo relanza por `workflow_dispatch` si pasa de 6 h
(`scrape-daily`) o de 8 h (`healthcheck`), con la anotación «Turno perdido
relanzado» (`scheduler/rescate_turnos.py`). Los mensuales
(`mantenimiento-mensual.yml` y los dos modelos de `ml-entrenar.yml`) se relanzan a
los 33 días de su último run, o de su alta en GitHub si nunca han corrido. Un
workflow deshabilitado en la pestaña Actions no se relanza.

### 3.2 El vigía de turnos

El rescate también es un `schedule`, y GitHub le descarta casi todas las horas. Por
eso hace lo mismo, cada 12 minutos, un hilo de la API de producción
(`scheduler/vigia_turnos.py`), con la misma lista de turnos: si a los 20 minutos de
su hora un turno no tiene run, lo encola. Un `schedule` de `scrape-daily` que llega
después ve que su turno está cubierto y termina sin repetir la pasada, salvo que la
encolada fallara: entonces hace de reintento.

**Puesta en marcha (una vez, el propietario).** Crear en GitHub un token fino solo
para este repositorio, con **Actions: Read and write** y ningún otro permiso, y
guardarlo en Render, en `tenderflow-api`, como `VIGIA_TURNOS_GITHUB_TOKEN`. Sin él,
la API lo dice una vez en el log al arrancar (`vigia_turnos_sin_token`) y manda el
rescate.

**Cómo se sabe que funciona.** El healthcheck lleva en `info.vigia_turnos` la hora
de la última ronda buena, y avisa con `vigia_turnos_parado:<horas>` si pasa de 2 h:
token caducado o revocado, GitHub sin responder o la API parada. Si está corriendo y
ninguna ronda le ha salido bien, avisa con `vigia_turnos_sin_ronda_buena`: el token
es de otro repositorio, no tiene el permiso o ya nació caducado. El informe mensual
cuenta los turnos relanzados y los que se quedaron sin ningún run.

**Apagarlo**: `VIGIA_TURNOS_MINUTOS=0` en Render. Para que no relance un workflow
concreto basta con deshabilitarlo en Actions.

---

## 4. `alert_delivery_failed_total`: dónde se mira

Counter de `observability/runtime_metrics.py`, con etiquetas `canal`
(`email`) y `motivo` (`not_configured` · `smtp` · `network`). Sube cada vez que
una alerta del **plano A** no consigue salir del proceso.

Dónde se ve, hoy: **en ninguna panel de Grafana**. Los tres dashboards del repo
(`api_red.json`, `slo.json`, `provisioning/dashboards/scraper.json`) no lo
pintan, comprobado el 2026-09-06. Hasta que exista un panel, se consulta en
Grafana → **Explore** → datasource Prometheus:

```promql
# ¿Ha fallado alguna entrega en las últimas 24 h?
increase(alert_delivery_failed_total[24h])

# Desglose por motivo, que es lo que dice qué arreglar
sum by (motivo) (increase(alert_delivery_failed_total[24h]))
```

O directamente sobre `/metrics` de la API — **sin** prefijo `/api/v1`, que es la
ruta que scrapea Prometheus (`api/app.py`), y con una API key de scope
`metrics:read`:

```bash
curl -s -H "X-API-Key: $SMOKE_API_KEY" "$SMOKE_BASE_URL/metrics" \
  | grep alert_delivery_failed_total
```

Interpretación de los motivos:

| `motivo` | Qué pasó | Qué hacer |
|---|---|---|
| `not_configured` | Falta `ALERT_EMAIL_TO`, `ALERT_SMTP_USER` o `ALERT_SMTP_PASSWORD` | Completar las variables en el entorno del proceso que alerta |
| `smtp` | El servidor rechazó el envío (credencial caducada, App Password revocada) | Regenerar el App Password (docs/SECURITY.md, rotación 90 días) |
| `network` | No se pudo abrir la conexión SMTP | Red o `ALERT_SMTP_HOST`/`ALERT_SMTP_PORT` |

**Limitación que hay que tener presente**: el counter solo es scrapeable en el
proceso de la API. Los planos efímeros (scraper, ML, pliegos, `healthcheck.yml`
en GitHub Actions) son justamente los que más alertas envían y **su contador
muere con el job**: ahí el único rastro es el log estructurado del run y la
tabla `ops_events`. Un cero en Grafana significa «la API no falló entregas», no
«todas las alertas del proyecto llegaron».

---

## 5. Alta del Alertmanager en Render (checklist humano)

Necesario solo mientras el Blueprint no esté vinculado; si se vincula (checklist
de la cabecera de `render.yaml`), el bloque `tenderflow-alertmanager` crea el
servicio y estos pasos se reducen a poner los secretos.

```
[ ] 1. Render → New → Private Service → Build from a Dockerfile, sobre este
       repositorio.
       - Dockerfile path: docker/Dockerfile.alertmanager
       - Docker build context: . (la raíz; el Dockerfile copia
         observability/alertmanager.yml)
       - Name: tenderflow-alertmanager   ← el nombre EXACTO que enruta
         observability/prometheus.render.yml
       - Region: frankfurt               ← la misma que tenderflow-prometheus,
         o la red privada no los une
       - Instance type: starter
[ ] 2. Disk: name `alertmanager-data`, mount path `/alertmanager`, 1 GB. Sin
       disco, cada redeploy reenvía todo lo que siga activo y borra los
       silencios puestos durante un incidente.
[ ] 3. Environment: crear estas variables (las cuatro primeras son las MISMAS
       que ya usa observability/alerts.py; no hay un segundo juego de
       credenciales SMTP).

       | Variable | Valor | ¿Obligatoria? |
       |---|---|---|
       | `PORT` | `9093` | sí — ver nota de abajo |
       | `ALERT_EMAIL_TO` | destinatario de alertas | sí |
       | `ALERT_SMTP_USER` | cuenta remitente | sí |
       | `ALERT_SMTP_PASSWORD` | App Password de 16 caracteres | sí |
       | `ALERT_SMTP_HOST` | `smtp.gmail.com` | no (default) |
       | `ALERT_SMTP_PORT` | `587` | no (default) |
       | `ALERTMANAGER_WEBHOOK_URL` | URL del dead-man's-switch | no, pero §3 |

       `PORT` es obligatoria porque el entrypoint arranca con
       `--web.listen-address=0.0.0.0:${PORT:-9093}` y Render inyecta su propio
       `PORT` (10000) si el servicio no lo trae: el Alertmanager escucharía en
       10000 y Prometheus enrutaría a 9093, donde no hay nadie. El fallo sería
       silencioso — exactamente lo que este servicio existe para terminar.
[ ] 4. Desplegar y leer los logs del arranque. Si faltan credenciales SMTP, el
       entrypoint lo grita: «ALERTMANAGER: faltan
       ALERT_EMAIL_TO/ALERT_SMTP_USER/ALERT_SMTP_PASSWORD».
[ ] 5. Redesplegar `tenderflow-prometheus` para que tome el bloque `alerting:`
       de observability/prometheus.render.yml (la config va horneada en la
       imagen, así que hace falta un build nuevo).
[ ] 6. Comprobar el `Watchdog` con los tres pasos de §3.
[ ] 7. Provocar un aviso real de prueba y confirmar que el correo llega:
       silenciar nada, esperar a la primera `warning` legítima, o —si hace
       falta forzarlo— bajar temporalmente el umbral de una regla en una rama y
       revertirlo. No hay endpoint de «enviar alerta de prueba».
[ ] 8. Anotar aquí la fecha en que el plano B quedó verificado en producción, y
       cambiar el «Estado a 2026-09-06» de §1.
```

---

## 6. Qué mirar según lo que recibas

| Lo que pasa | Plano | Dónde mirar primero |
|---|---|---|
| Llega un email `[TenderFlow] [ERROR] …` | A | La tabla de §7, por título de alerta |
| Llega un email `[TenderFlow] [CRITICAL] <alertname>` | B | `observability/alert_rules.yml`, la regla por `alertname`; la anotación `description` dice por dónde empezar |
| **Deja de llegar el `Watchdog`** | B | El canal entero está caído: Prometheus, Alertmanager o SMTP. Nada de este fichero es fiable hasta arreglarlo (§3) |
| No llega nada y sospechás igual | ambos | `alert_delivery_failed_total` (§4) y la tabla `ops_events` en la BD |

---

## 7. Alertas del plano A y su diagnóstico

| Alerta | Nivel | Fuente | Umbral |
|---|---|---|---|
| Ingesta: fuente(s) sin datos frescos | WARN | `scheduler/healthcheck.py` (`comprobar_frescura_fuentes`) | `max_lag_hours` de cada fuente en `REGISTERED_SOURCES` |
| Scheduler job timeout | ERROR | `scheduler/loop.py` | > 600s (configurable) |
| Scheduler job failure | ERROR | `scheduler/loop.py` | Excepción en ejecución |
| DB pool acquire timeout | ERROR | `db/connection.py` | > 10s sin conexión |

### 7.1 Ingesta: fuente(s) sin datos frescos

**Síntoma**: alerta «Ingesta: N fuente(s) sin datos frescos». El detalle por
fuente (umbral, lag, último éxito) está en el informe del healthcheck, en
`info.fuentes_frescura`; los avisos `fuente_atrasada:`,
`fuente_sin_registro:` y `fuente_sin_datos_nuevos:` dicen cuál falla y cómo.
`fuente_sin_datos_nuevos:` con `antiguedad_dato_hours: null` es la fuente que
termina bien y nunca ha dejado cursor: no ha leído ni un aviso de su feed
(`euskadi_rss` hasta el 2026-12-01, porque no sabía leer sus enlaces). Se
diagnostica pasando el feed real por el conector, no relanzando la pasada.

Hay dos casos que solo avisan durante las 24 h siguientes a que el healthcheck
los vea por primera vez (`VENTANA_AVISO_UNICO_HORAS`; la marca se guarda en
`job_locks`, con nombre `healthcheck:…`) y después pasan a
`info.fuentes_frescura`. El
primero es una fuente opcional atrasada, que queda en `atrasadas_ya_avisadas`:
se decide una vez si se arregla o se apaga (una fuente apagada escribe
`disabled` y no avisa). El segundo es `lote_interrumpido:bulk_YYYYMM`, un lote histórico
que lleva más de 12 h en `running`: la pasada murió y dejó el mes a medias; se
relanza el mes. Después queda en `lotes_interrumpidos_ya_avisados`. Una fuente
obligatoria atrasada avisa mientras dure.

Hasta el 2026-11-04 había además `check_daily_lag`,
`check_daily_consecutive_failures` y `check_ml_model_staleness` en
`observability/alerts.py`, pero nada los llamaba: se retiraron. La frescura por
fuente cubre el lag y los fallos seguidos del feed diario.

**Causas comunes**: el workflow `scrape-daily.yml` falló; el feed ATOM de PLACSP
no tiene datos nuevos (normal fuera de horario laboral); timeout de red al
descargar los ZIP.

**Acción**:

```bash
python -m scheduler.run_update

python -c "
from db.database import connect
with connect() as c:
    for r in c.execute(
        'SELECT fuente, status, created_at FROM extraction_runs '
        'ORDER BY created_at DESC LIMIT 5'
    ).fetchall():
        print(f'  {r[0]:20s} {r[1]:10s} {r[2]}')
"
```

Si el carril diario falla en cada run:

**Causas comunes**: PLACSP cambió la estructura del ATOM; error de parseo XML
(ver DLQ); timeout de red persistente.

```bash
# Errores en la DLQ
python -c "
from db.database import connect
with connect() as c:
    for r in c.execute(
        \"SELECT error_type, COUNT(*) AS n, payload_ref FROM dlq \"
        \"WHERE scope='parse' GROUP BY error_type, payload_ref ORDER BY n DESC LIMIT 10\"
    ).fetchall():
        print(f'  {r[0]:20s} n={r[1]:4d}  ref={r[2]}')
"

python -c "from scheduler.dlq_retry import retry_failed_extractions as r; print(r(include_bulk=False))"
```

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

**Síntoma**: `db_pool_acquire_timeout` en los logs, o la alerta
`PgPoolAcquireTimeoutHigh` del plano B.

Este apartado describía `PRAGMA journal_mode` y checkpoints del WAL: era el
diagnóstico de SQLite, motor que se retiró en ADR-021. El equivalente en
Postgres es mirar quién retiene las conexiones:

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

**Acción, por orden de coste**: (1) comprobar que el techo de conexiones de la
API cabe en el `Pool Size` del pooler de Supabase — el cálculo está comentado en
`render.yaml`, junto a `DB_POOL_SIZE`/`DB_READ_POOL_SIZE`, y el incidente del
2026-08-24 fue exactamente ese desajuste; (2) mover jobs de escritura fuera de la
ventana de ingesta; (3) el resto de mitigaciones, en
`docs/runbooks/persistence-tripwires.md`.

### 7.5 Aviso TED sin su expediente de PLACSP

Una convocatoria TED vigente enlaza su expediente de PLACSP (`idEvl` en `url`)
y lleva más de 72 h sin él como pareja, así que su ficha no tiene lotes ni
criterios (ni pliegos, salvo los que se copiaban a la fila TED antes del
2026-11-04). El expediente entra cuando el ATOM de PLACSP lo re-emite
(`EsperadasPorTed`). Hay dos avisos, con remedio distinto:

**`ted_esperando_placsp:<n>`: el expediente no está en la BD.** PLACSP lo
re-emitió antes de que existiera el aviso y el cursor ya lo dejó atrás: no
vuelve por el ATOM. **No hace falta lanzar nada**: la pasada nocturna de
[reprocesos](reprocesos.md) lo busca en los ZIP mensuales de los últimos seis
meses, como mucho una vez por semana. Si el aviso sigue pasada una semana, o no
querés esperar, `info.ted_esperando_placsp` lista los avisos e
`info.ted_esperando_placsp_reproceso` trae el comando con el rango de meses ya
calculado (del mes anterior al aviso más antiguo hasta el actual):

```bash
python -m scraper.reproceso_ted --desde <YYYY-MM> --hasta <YYYY-MM> --aplicar
```

Sin `--aplicar` solo cuenta. También se lanza desde el workflow
`operaciones-datos.yml` (job `reproceso_ted`). Si el ZIP tampoco lo trae, el
expediente no está en PLACSP o el enlace apunta a otro: el aviso se queda con el
PDF de TED y el healthcheck lo sigue contando hasta que vence su plazo. Ojo: la
huella del correo ignora la cifra, así que un caso nuevo mientras ese siga
abierto no manda otro correo; mirá la lista de `info`.

**`ted_placsp_sin_emparejar:<n>`: el expediente está y no se emparejó.** El
reproceso se lo saltaría. El emparejamiento por `idEvl` solo acepta como
canónica una fila publicable y sin marca de duplicado propia
(`iter_candidatas_por_referencia` en `db/repositories/dedupe.py`): mirá la
marca de la fila de PLACSP en `licitaciones_duplicados` y si pasa la superficie
pública.

### 7.6 Licitaciones escritas sin su fecha tipada

**`licitaciones_sin_sombra_fecha:<n>`**: en los últimos 7 días se escribieron
`n` licitaciones con `fecha_extraccion` y sin `fecha_extraccion_ts`.
`info.licitaciones_sin_sombra_fecha_ejemplo` da una.

En `licitaciones`, las sombras de `v133` y `v159` no las mantiene un trigger
sino la escritura dual de `db/upsert.py`. Una fila reciente sin sombra la
escribió otro camino: SQL a mano, un script de otra rama o un escritor nuevo
que no pasa por el upsert. Suele delatarlo el formato: el upsert escribe
`2026-11-22T01:32:07+00:00` y Postgres, si recibe un `timestamptz`, deja
`2026-11-22 01:32:07+00`. El 2026-11-22 fueron 701 filas de PLACSP, sin fila en
`licitaciones_history` y con `raw_keywords` y `tecnologia` a `NULL`: los
negativos que siembra el entrenamiento SAP (`db.semillas.insertar_negativos`,
desde `scheduler/jobs/ml_training_run.py`), que escribían `NOW()` sin sombras.
Desde el 2026-11-25 escriben la fecha en ISO y sus sombras como el upsert.

1. Busca el escritor: la hora de esas filas contra los runs de Actions y el
   historial de SQL de Supabase. Si es código del repo, que escriba las sombras
   como `db/upsert.py` (o pase por él).
2. Rellena las sombras con el backfill, que es idempotente:

```bash
python -m scripts.backfill_fechas_ts --tabla licitaciones
python -m scripts.backfill_fechas_ts --tabla licitaciones --verificar
```

Las sombras del núcleo tipado (`fecha_publicacion_ts`, `importe_num`…) las
rellena `scripts/backfill_nucleo_tipado.py`.

### 7.7 Pliegos que el buscador no ve

**`pliegos_sin_trocear:<n>`**: `n` documentos de expedientes con el plazo abierto
tienen el texto extraído desde hace más de 48 h y siguen sin fragmentos en
`documento_chunks`. El Investigador, `/ask` y el MCP buscan solo ahí, así que
para ellos esos pliegos no existen. Pasó del 28 de septiembre al 25 de diciembre
de 2026 con todas las pasadas en verde.

1. Mirá `chunk=` en `documentos_embeddings_job_done` del último run de
   `pliegos.yml`. Con `aplazados` alto, la fase no cabe en
   `PLIEGO_CHUNK_MAX_SECONDS`; con `error`, el motivo está en
   `documentos_embed_failed`.
2. Si el run no llegó a esa fase, el problema es el run: relanzá `pliegos.yml`.
   La fase es idempotente y empieza por lo abierto.

Los vectores (`embed=`) van aparte y más despacio: que falten no dispara este
aviso ni impide buscar por palabras.

### 7.8 Alertas que no llegan

**`reglas_sin_evaluar:<n>`** y **`resumenes_sin_enviar:<n>`**: `n` reglas de
watchlist activas sin evaluar, o `n` avisos encolados sin enviar, pasado el plazo
de su frecuencia (24 h las inmediatas, 40 h las diarias, 8 días las semanales).
Miden el resultado: valen igual para un error que para un cron que no llegó.

1. Mirá si `scrape-daily.yml` tuvo alguna pasada terminada entre las 6 y las 21,
   hora peninsular. Fuera de esa franja el resumen no sale: basta una pasada
   dentro.
2. Con pasadas dentro, buscá en `cierre_pasada_completado` el estado de
   `watchlist_notify`, `event_dispatch` y `digests`. Los dos primeros en `error`
   dejan `digests` en `skipped_por_dependencia`, y la pasada siguiente reintenta.
3. Con los tres en `ok`: `watchlist_rule_fallo` da la regla que lanza,
   `watchlist_rule_aviso_en_cola` la que espera al despachador, y
   `watchlist_digest_fallo` el correo que no sale
   ([correo-transaccional.md](correo-transaccional.md)).

Una regla que se reactiva tras semanas en pausa, o que pasa de semanal a diaria,
puede dar el aviso hasta que la evalúe la pasada siguiente.

---

## Notas generales

- El plano A envía por email solo si `ALERT_EMAIL_TO` y `ALERT_SMTP_*` están
  configurados; sin SMTP, las alertas se quedan en los logs estructurados y
  suman `alert_delivery_failed_total{motivo="not_configured"}`.
- `ALERT_MIN_LEVEL` (default `warn`) filtra el plano A. **No filtra el plano B**:
  el umbral de una regla de Prometheus vive en su `expr`.
- Para suprimir una alerta del plano A, ajustar el umbral en
  `observability/alerts.py` o su variable de entorno; para una del plano B, su
  regla en `observability/alert_rules.yml` (o un silencio temporal en el
  Alertmanager, que el disco conserva entre redeploys).

---

## 8. Receptor de guardia: que una `critical` despierte a alguien (2026-09-14)

Hasta hoy el único receptor con destinatario real era el correo (§5). Un
correo a las tres de la mañana no despierta a nadie, y el SLO de
disponibilidad no se puede firmar sobre un buzón. El receptor `webhook` de
`observability/alertmanager.yml` ya existe y recibe las `critical` y el
`Watchdog`: lo único que falta es apuntarlo a un servicio de guardia, y eso
es una variable de entorno, no código.

**Qué poner en `ALERTMANAGER_WEBHOOK_URL` (servicio `tenderflow-alertmanager`
en Render):**

| Servicio | Integración que acepta el webhook de Alertmanager tal cual | Plan gratuito |
|---|---|---|
| PagerDuty | «Prometheus» (Events API v2 con parser de Alertmanager) → URL de integración | sí, hasta 5 usuarios |
| Opsgenie | «Prometheus» → `https://api.opsgenie.com/v1/json/prometheus?apiKey=…` | sí, hasta 5 usuarios |
| Better Stack (Uptime) | «Alertmanager» → URL de la integración | sí, acotado |
| healthchecks.io / Cronitor | solo para el `Watchdog` (dead-man's-switch) | sí |

Los tres primeros escalan por teléfono y SMS y tienen rotación de guardia;
el último solo detecta que el `Watchdog` **dejó** de llegar, que es la otra
mitad del problema (§3).

**Pasos (acción humana, gate §6 por tocar secretos):**

```
[ ] 1. Crear la integración en el servicio elegido y copiar su URL.
[ ] 2. Render → tenderflow-alertmanager → Environment → ALERTMANAGER_WEBHOOK_URL.
[ ] 3. Redesplegar el servicio (la config se expande con envsubst al arrancar).
[ ] 4. Comprobar que el Watchdog llega al servicio cada minuto (§3) y que una
       critical de prueba abre un incidente: bajar temporalmente un umbral en
       una rama, esperar el aviso, revertir.
[ ] 5. Anotar aquí fecha, servicio y quién está en la rotación.
```

Mientras esta casilla esté vacía, `docs/sli-slo.md` no puede restituir el SLO
de disponibilidad: un objetivo sin nadie que se entere de que se incumple no
es un objetivo.

| Fecha | Servicio | Rotación | Verificado por |
|---|---|---|---|
| _(pendiente)_ | | | |
