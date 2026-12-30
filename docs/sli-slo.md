# SLI/SLO — TenderFlow

Definición de los indicadores de nivel de servicio (SLI) y objetivos (SLO) del sistema.

---

## Resumen ejecutivo

| Servicio | SLO | Periodo | Medido por |
|----------|-----|---------|------------|
| Disponibilidad API | Suspendido — la premisa que lo suspendió (plan free) no se sostiene: ver nota de 2026-09-03 | 30 días | `up{service="api"}` + smoke sintético |
| Frescura de datos | ≤ 36h sin scrape exitoso | 7 días | `scheduler/healthcheck.py` (cada 6h) |
| Latencia de carga del frontend web | P95 < 3 s | 7 días | Speed Insights RUM (navegador, sin alerta) + `PublicSurfaceSlow` (servidor, desde 2026-09-06) |
| Tasa de éxito del pipeline | ≥ 95% de runs | 30 días | `extraction_runs` vía healthcheck |
| Cobertura de datos (importe presente) | ≥ 80% | 30 días | `extraction_runs` vía healthcheck |
| Tiempo de respuesta API REST | P99 < 500 ms | 7 días | `http_request_duration_seconds` (Prometheus) + alerta `ApiLatencyP99High` desde 2026-09-06 |
| Búsqueda por significado (flag `busqueda_semantica`) | `fusion_ms` P95 ≤ 1,5 s; respuesta P95 ≤ 2,5 s; `semantica=error` < 1 % | 7 días | log `semantic_search.ok` (sin alerta: presupuesto para decidir la flag) |

### Nota sobre la medición real (2026-12-30)

La disponibilidad y la latencia de la API **siguen sin medirse en producción**: el
código expone `/metrics` y [ADR-019](adr/ADR-019-observabilidad-desplegada.md)
decidió desplegar Prometheus y Grafana en Render, pero esos servicios no existen allí.
Hasta crearlos ([observability-alerts.md §5](runbooks/observability-alerts.md)), el
error budget no es computable y las reglas de `observability/alert_rules.yml` no se
evalúan. Dos matices más:

- **Latencia del frontend web**: Prometheus no la ve, pero el layout raíz monta
  `@vercel/speed-insights` y ya emite RUM. Falta verificar en Vercel que el plan
  conserva la serie y configurar una alerta; instrumentado no significa
  operacionalizado. **Desde 2026-09-06** la mitad servidor de ese camino sí
  alerta (`PublicSurfaceSlow`), lo que no sustituye a la medición de navegador:
  una página lenta por su JavaScript no aparece en ninguna de estas reglas.
- **Disponibilidad de la API**: `render.yaml` declara `plan: free`, con
  spin-down. **Ese fichero no describe el servicio que corre** (ver su propia
  cabecera y la nota de 2026-09-03 más abajo). El 99 % queda como objetivo
  histórico, no como SLO vigente ni
  promesa contractual, hasta subir de plan y observar una ventana completa.
- **Planos efímeros** (scraper, ML y pliegos en GitHub Actions): no son
  scrapeables — el proceso muere al terminar el job y exponer un Pushgateway
  público sería superficie de ataque sin autenticación. Siguen reportando por
  la tabla `ops_events`, que lee `scheduler/healthcheck.py`. Ese canal estaba
  **roto desde el cutover a Postgres** (escribía con `libsql` a un fichero
  local del runner) y se corrigió junto con este cambio.

### Nota sobre el plan de Render (2026-09-03)

Este documento suspendió el SLO de disponibilidad apoyándose en una única
premisa: que `tenderflow-api` corre en el plan **free** de Render, con
spin-down. Esa premisa viene de `render.yaml`, y `render.yaml` **avisa en su
propia cabecera de que puede no gobernar nada**: el servicio de producción se
creó a mano por el dashboard y nunca se vinculó al Blueprint, así que sus
valores son una intención, no una configuración. Una observación del
2026-08-28 contra la API de Render encontró el servicio en plan `standard` y
con `autoDeploy` activo, es decir, lo contrario de dos líneas de ese fichero.

Mientras eso no se confirme, este SLO está suspendido **por desconocimiento**,
no por una limitación conocida de la plataforma, y esas dos cosas no son lo
mismo: la primera se arregla mirando un panel dos minutos, la segunda cuesta
dinero. La comprobación concreta (Blueprint vinculado o no, plan, `autoDeploy`,
`healthCheckPath`) está en la cabecera de `render.yaml`.

**Al confirmarlo hay que hacer las dos cosas**: anotar el resultado en
`render.yaml` con su fecha, y volver aquí a restituir o retirar el SLO. Un SLO
suspendido indefinidamente sin que nadie sepa por qué es indistinguible de no
tener SLO.

---

## SLI/SLO detallados

### 1. Disponibilidad de la API

| Campo | Valor |
|-------|-------|
| **SLI** | `(tiempo_total - tiempo_inaccesible) / tiempo_total × 100` |
| **SLO** | Suspendido desde 2026-09-01 por la premisa «plan free con spin-down», que está sin confirmar contra el servicio real (2026-09-03). Objetivo para un plan sin spin-down: ≥ 99% mensual |
| **Medición** | Chequeo sintético cada 15 min (`.github/workflows/smoke.yml`) + healthcheck cada 6 h (`healthcheck.yml` → `scheduler/healthcheck.py`) |
| **Alerta** | Email (`observability/alerts.py`) — no hay PagerDuty en este stack. El sondeo cada 15 min acota el tiempo de detección a ~7 min de media; con el cron de 6 h anterior eran ~3 h y este SLO no era computable |
| **Error budget** | No aplica mientras el SLO esté suspendido. A 99% serían 14,4 min/día y 7,2 h/mes |

### 2. Frescura de datos

| Campo | Valor |
|-------|-------|
| **SLI** | Horas transcurridas desde el último `extraction_run` con `status=ok` |
| **SLO** | Último run exitoso hace ≤ 36h en cualquier momento |
| **Medición** | `SELECT MAX(ended_at) FROM extraction_runs WHERE status='ok'` |
| **Alerta** | Notificación si `NOW() - MAX(ended_at) > 36h` (ver `scheduler/anomaly_alerts.py`) |
| **Mitigación** | Re-ejecutar scraper manual o via `make scrape` |

### 3. Latencia de carga del frontend web

| Campo | Valor |
|-------|-------|
| **SLI** | Tiempo de respuesta HTTP P50 / P95 / P99 de la ruta principal del frontend web |
| **SLO** | P95 < 3 s en cargas con caché caliente |
| **Medición** | RUM con `@vercel/speed-insights`, montado en `web/src/app/layout.tsx`. La retención efectiva y el panel de producción no se verifican desde el repo |
| **Alerta** | **Parcial desde 2026-09-06** (C3.3). La mitad **servidor** sí: `PublicSurfaceSlow` (`observability/alert_rules.yml`) dispara si el P95 de `/api/v1/publico/*` pasa de 1 s durante 10 min. La mitad **navegador** —que es la que fija el SLO— sigue sin alerta: Speed Insights no llega a Prometheus y configurarla es acción humana en el panel de Vercel |
| **Optimizaciones activas** | Caché caliente, agregados server-side y paginación server-side |

### 4. Tasa de éxito del pipeline de scraping

| Campo | Valor |
|-------|-------|
| **SLI** | `COUNT(status='ok') / COUNT(*) × 100` en `extraction_runs` últimos 30d |
| **SLO** | ≥ 95% de runs exitosos |
| **Medición** | Panel "Calidad de Datos" → KPI "Éxito pipeline 30d" |
| **Alerta** | Si tasa cae por debajo de 90% en ventana deslizante de 7 días |
| **Mitigación** | Revisar DLQ en Ops › Ejecuciones → reintentar fallos |

### 5. Cobertura de datos — importe presente

| Campo | Valor |
|-------|-------|
| **SLI** | `COUNT(importe IS NOT NULL) / COUNT(*) × 100` sobre licitaciones activas |
| **SLO** | ≥ 80% de licitaciones con importe presente |
| **Medición** | Query agregada sobre `licitaciones` para calcular `pct_importe` |
| **Alerta** | Email automático si baja de 75% (ver `scheduler/anomaly_alerts.py`) |

### 6. Tiempo de respuesta API REST

| Campo | Valor |
|-------|-------|
| **SLI** | Latencia HTTP de `GET /api/v1/licitaciones` P99 |
| **SLO** | P99 < 500 ms con datasets de hasta 10.000 licitaciones |
| **Medición** | Prometheus (`prometheus-fastapi-instrumentator`, ver `api/app.py`) |
| **Alerta** | **Implementada el 2026-09-06** (C3.3): `ApiLatencyP99High` en `observability/alert_rules.yml` dispara con P99 > 500 ms sostenido 10 min (dos ventanas de `rate` de 5 m). Excluye `/api/v1/health.*`, así que el healthcheck verde no diluye el percentil. Sigue existiendo `PgWriteLatencyHigh` para la escritura a BD, que suele dispararse con esta cuando la causa es Postgres |

---

### 7. Coste del OCR de pliegos escaneados

**Sin medir todavía.** El número que va aquí solo existe después del primer run
nocturno de `pliegos.yml` con OCR activo, y ese run aún no ha ocurrido: este
apartado deja el hueco abierto en vez de estimarlo, porque una cifra inventada
en un documento de SLO es peor que ninguna.

| Campo | Valor |
|-------|-------|
| **SLI** | Segundos de CPU del runner por página pasada por OCR (`ocrmypdf` + `tesseract`) |
| **SLO** | Por definir tras la primera medición |
| **Medición** | Duración del step de extracción de `.github/workflows/pliegos.yml` dividida entre las páginas con `documento_pages.ocr = true` de esa corrida |
| **Tope de gasto** | `MAX_DOCUMENT_PAGES` acota las páginas de un documento escaneado (el que ya trae texto se lee entero, con su tope de tiempo y de caracteres); sin ese tope, un escaneado de 400 páginas se come la ventana del job entero |
| **Alerta** | No aplica hasta tener línea base |

Qué hay que hacer cuando el run ocurra: anotar aquí segundos por página y coste
por corrida, y decidir si el tope de páginas es el adecuado. S8.3 del
plan 2026-09 v2 lo pide explícitamente,
y el riesgo que declara ese ítem —«medio, coste de OCR»— no se puede cerrar sin
este dato.

Lo que sí está fijado por test, sin necesidad del run: un PDF **con** texto no
pasa por OCR, así que el coste solo lo pagan los escaneados.

---

### 8. Búsqueda por significado (`POST /search/semantic` con la flag `busqueda_semantica`)

La fusión vectorial del Investigador se sirve detrás de la flag
`busqueda_semantica` (Ops › Accesos y claves → Feature flags), **apagada por defecto**
en el código. En producción está al 100 % desde el 2026-12-26, sin medir contra
este presupuesto.
Con la flag encendida, cada búsqueda con texto suma al motor de texto dos pasos:
codificar la consulta con el modelo ONNX (`services/embeddings_onnx.py`) y la
consulta HNSW sobre `documento_vectores`, que solo tiene los pliegos en juego
(plazo abierto, oportunidad activa o favorito). Este presupuesto dice cuánto pueden
costar esos dos pasos antes de que la flag se apague.

| Campo | Valor |
|-------|-------|
| **SLI** | `fusion_ms` del log `semantic_search.ok` (codificar + consulta vectorial + completar la lista) y su `elapsed_ms` total, solo en las peticiones con `semantica` en `servida`, `sin_aporte` o `error` |
| **SLO** | `fusion_ms` P95 ≤ 1.500 ms; `elapsed_ms` P95 ≤ 2.500 ms; `semantica=error` en menos del 1 % de las búsquedas con la flag encendida |
| **Excepción** | La **primera** búsqueda de cada proceso carga el modelo (perezosamente, ~470 MB): ≤ 10 s, fuera del percentil. El RSS de la API sube a ~470 MB más tras ella |
| **Medición** | Log estructurado `semantic_search.ok` (`semantica`, `fusion_ms`, `elapsed_ms`, `source`). No hay métrica Prometheus propia: `/search/semantic` cae en `http_request_duration_seconds` pero queda fuera del SLO 6, que es de `GET /api/v1/licitaciones` |
| **Alerta** | No hay. Es un presupuesto de decisión: si se incumple una semana, se apaga la flag (la búsqueda vuelve a ser la de texto, sin desplegar) y se anota aquí |

**Medido el 2026-10-25, antes de servirla** (rama `agente/busqueda-semantica-servida`):

- Codificar una consulta con el modelo ONNX (onnxruntime 1.31, revisión
  `e8f8c211` del repo de Hugging Face), en un portátil multinúcleo: carga del
  modelo 1,95 s; por consulta, P50 10,7 ms, P95 20,7 ms, máximo 29 ms (50
  consultas). Render con 1 vCPU será más lento; aun multiplicado por 5 queda
  muy por debajo del presupuesto.
- Paridad con lo guardado: los vectores ONNX de tres fragmentos de producción
  coinciden con los que el pipeline guardó con sentence-transformers (coseno
  1,00000 con cinco decimales, el `md5` del texto cotejado).
- Consulta HNSW de 50 vecinos sobre los fragmentos de producción, sin filtros,
  por el MCP de solo lectura: 0,9–1,6 s con el viaje del MCP incluido. Es el
  paso que se come el presupuesto; si `fusion_ms` lo supera, lo primero que
  mirar es `hnsw.ef_search` y el tope `HNSW_MAX_SCAN_TUPLES` de
  `db/connection.py`, que limita cuánto recorre el índice por los filtros.

**Medido el 2026-12-30: búsqueda iterativa del índice.** Solo la lista vectorial,
en producción (unos 535.000 fragmentos), ocho vectores por fila sin repetir zona
del índice, así que casi todo son lecturas de disco:

| Filtro | `iterative_scan` | Tope | Fragmentos (de 50) | Tiempo |
|---|---|---|---|---|
| Importe de 100.000 € a 5 M€ | `off` | — | 11–34 | 0,6–1,1 s |
| Importe de 100.000 € a 5 M€ | `strict_order` | 400 | 50 | 0,6–1,3 s |
| Importe ≥ 50 M€ | `off` | — | 0 | 0,3–1,1 s |
| Importe ≥ 50 M€ | `strict_order` | 400 | 0–5 | 1,1–3,3 s |
| Importe ≥ 50 M€ | `strict_order` | 2.000 | 0–8 | 3,1–5,6 s |
| Importe ≥ 50 M€ (un vector) | `strict_order` | 20.000 (defecto) | — | cancelada a los 25 s |

Se sirve la opción de 400. Con filtros que casi nada cumple, la lista sigue
saliendo corta y en frío puede pasar del presupuesto. Todo lo de arriba se midió
sobre el índice de `documento_chunks` (995 MB); hay que repetirlo con
`documento_vectores` lleno, que debería caber en memoria.

**La calidad de la lista se mide sola cada domingo** (`busqueda-semantica.yml`): si
con significado sale peor que solo con texto, la flag se apaga hasta que deje de
hacerlo. Primera medida, 2026-12-30, 19 consultas: MRR 0,758 y recall 0,816 con
significado; 0,947 y 0,947 solo con texto.

Pendiente tras encender la flag: P95 real de `fusion_ms` en Render y el RSS tras
la primera búsqueda.

---

## Error budgets

| SLO | Periodo | Budget total | Budget/día |
|-----|---------|-------------|------------|
| Disponibilidad 99% (suspendido, premisa sin confirmar) | 30 días | 7,2 h/mes | 14,4 min/día |
| Frescura ≤36h | Continuo | 0 (hard limit) | — |
| Éxito pipeline 95% | 30 días | 1.5 runs fallidos/30 | — |

---

## Proceso de revisión

- **Cadencia**: el día 2 de cada mes llega por correo el informe de
  `scheduler/jobs/informe_mensual.py` ([COSTES.md §1.1](COSTES.md#11-el-informe-mensual)):
  mide, compara con el mes anterior y marca lo que está fuera. Nadie rellena nada.
- **Lo que mide solo**: frescura en su peor momento (§2), éxito del pipeline (§4),
  importe presente (§5), sondeos de producción correctos, turnos de `scrape-daily` en
  los que no hubo ningún run (objetivo: ≤ 5 %), turnos relanzados por el vigía y el último
  [simulacro de restauración](runbooks/disaster-recovery.md#8-ensayo).
- **Lo que sigue a mano**: la latencia P99 de la API (§6), sin serie mientras no se despliegue
  Prometheus, y la de carga del navegador (§3), en Vercel.
- **Acción correctiva**: Si un SLO se incumple 2 meses consecutivos, revisar las causas raíz y ajustar el objetivo o implementar mejoras de resiliencia.

---

## Instrumentación disponible

| Señal | Fuente |
|-------|--------|
| Métricas de proceso | `observability/runtime_metrics.py` → `/metrics` de la API (el exportador por textfile del scheduler se retiró el 2026-09-28) |
| Métricas por run del pipeline | `services/extraction_runs.py` (`record_run`) → `extraction_runs` |
| Logs estructurados | `observability/logging.py` → structlog JSON |
| Alertas de anomalías | `scheduler/anomaly_alerts.py` → email |
| Healthcheck externo | `scheduler/healthcheck.py` |
