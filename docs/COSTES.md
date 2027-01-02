# Coste de la plataforma

**Última revisión: 2026-09-06.** Se revisa cada mes junto a
[docs/sli-slo.md](sli-slo.md). Un coste sin fecha de medición no es un coste, es
un recuerdo.

Este documento existe porque hasta hoy no había ninguno: el backlog descartaba
staging «por coste» sin que nadie pudiera decir cuánto costaba lo que ya hay
(hecho 17 del plan complementario 2026-09).

---

## 1. Cómo leer esta tabla

- **Declarado** sale de la configuración commiteada (`render.yaml`,
  `config/settings.py`, los workflows). Es reproducible: el comando de la
  columna lo vuelve a sacar.
- **Facturado** sale del panel del proveedor. Lo que tiene API lo trae el
  informe mensual (§1.1); lo demás lo rellena el mantenedor **con fecha**.
- Un valor **por medir** es un valor que nadie ha mirado todavía. No se
  sustituye por una estimación: una cifra inventada es peor que un hueco.

### 1.1 El informe mensual

El día 2 de cada mes, `mantenimiento-mensual.yml` corre
`python -m scheduler.jobs.informe_mensual`: mide, compara con el mes anterior, marca
lo que está fuera de objetivo y lo envía a `ALERT_EMAIL_TO`. Las cifras quedan en
`registros_mantenimiento` (`tipo = 'informe_mensual'`), que es su histórico: no se
copian aquí.

| Lo mide el informe | Con qué | Si falta |
|---|---|---|
| Tamaño de la base y cuánto creció | la propia base | — |
| Gasto LLM del mes contra `LLM_BUDGET_USD_MONTHLY` | lo que consta en la base (`gasto_ia_diario`) o en Redis, lo mayor (§5) | «sin medir» |
| Reloj de los workflows programados | la API de Actions | «sin medir» |
| Factura de Vercel | secrets `VERCEL_TOKEN` y `VERCEL_TEAM_ID` | «sin medir» |

**Siguen a mano**: las facturas de Render y Supabase, que solo están en su panel. El
informe las lista cada mes como «sin medir».

---

## 2. Render — cómputo y observabilidad

| Servicio | Tipo | Plan declarado | Disco | Dónde se declara |
|---|---|---|---|---|
| `tenderflow-api` | `web` | `standard`, región `frankfurt` | — | `render.yaml` |
| `tenderflow-prometheus` | `pserv` | `starter`, `frankfurt` | 10 GB | `render.yaml` |
| `tenderflow-alertmanager` | `pserv` | `starter`, `frankfurt` | 1 GB | `render.yaml` |
| `tenderflow-grafana` | `web` | `starter`, `frankfurt` | 1 GB | `render.yaml` |
| `tenderflow-mcp` | `web` | `starter`, `frankfurt` — alta a mano | — | `render.yaml` |

En Render solo existen la API (con el nombre `TenderFlow`) y `tenderflow-mcp`: los otros
tres están declarados y sin crear, así que no cuestan (visto el 2026-12-30).

```bash
grep -n "name:\|type:\|plan:\|sizeGB:" render.yaml
```

**Facturado mensual: por medir** (a mano: panel de Render → Billing).

**Pendientes de coste conocido:**

- No hay servicio `worker` de [ADR-028](adr/ADR-028-cola-de-trabajo-y-worker.md):
  se retiró el 2026-10-19 y ya no se declara en `render.yaml`. El dueño decidió
  el 2026-11-10 no pagarlo y dejar el cron en GitHub Actions
  ([runbook del cutover](runbooks/cutover-cron-al-worker.md), estado revertido).

---

## 3. Supabase — Postgres

| Concepto | Declarado | Comando |
|---|---|---|
| Instancia | fuera del repositorio (`DATABASE_URL`) | `make check-env-parity` |
| Tamaño de la BD | 15 GB (2026-12-30, por el MCP; 12.610 MB el 12-26 y 8.584 el 12-25), de ellos 8,7 GB de `documento_chunks` con el atraso de pliegos ya troceado; desde enero, en el informe mensual; vaciar la cola de descarga entera, unos 30 GB (6–8 los pliegos con tecnología detectada), todo estimado | `SELECT pg_size_pretty(pg_database_size(current_database()))` |
| Almacén de objetos ([ADR-029](adr/ADR-029-almacen-de-objetos.md)) | aún no provisionado | `/analytics/quality` cuando exista |

**Facturado mensual: por medir** (a mano: panel de Supabase → Billing).

La retención es lo que mantiene esta cifra acotada, y está publicada en
[SECURITY.md](SECURITY.md#retención-de-datos): sin plazos, el coste de Postgres
crece de forma monótona por construcción.

---

## 4. Vercel — frontend

| Concepto | Declarado | Comando |
|---|---|---|
| Proyecto | fuera del repositorio | — |
| Presupuesto de bundle | umbrales por ruta versionados (C7.6) | job `bundle-budget` en `ci.yml` |

**Facturado mensual**: en el informe mensual, si están `VERCEL_TOKEN` y
`VERCEL_TEAM_ID`; sin ellos, por medir.

---

## 5. LLM

A diferencia de los anteriores, este coste **sí está acotado en código** y el
tope es exigible en tiempo de ejecución:

| Variable | Valor por defecto | Qué acota |
|---|---|---|
| `LLM_BUDGET_USD_DAILY` | 100,00 | Gasto diario de toda la plataforma |
| `LLM_BUDGET_USD_MONTHLY` | 1000,00 | Gasto mensual de toda la plataforma |
| `LLM_BUDGET_USD_DAILY_PER_USER` | 1,00 | Gasto diario por usuario |
| `LLM_BUDGET_USD_DAILY_PER_ORG` | 100,00 | Gasto diario por organización (C2.9) |
| `LLM_BUDGET_MODE` | `enforce` | `monitor` cuenta y avisa; `enforce`, además, devuelve 429 |

Un tope a 0 no apaga la IA: la deja sin tope. Con el del mes a 0, eso sí, se paran las fichas
de más y la relectura, que solo corren si hay un tope con el que comparar.

**Decisión del propietario (2027-01-02):** topes que no se prevea alcanzar, mientras el
modelo sea de NVIDIA y no facture. Antes eran 5 al día y 50 al mes, y como los trabajos
paran a la mitad, ese día el examen de modelos no probó ninguno y `pliegos.yml` dejó 20
relecturas sin hacer. El peor día previsto son de 15 a 20 USD nocionales: `pliegos.yml` dos
veces, el examen entero, el Radar y el clasificador, con las cotas de abajo; el etiquetado y
el asistente están sin medir. **Hay que bajarlos antes de poner una clave de OpenAI o de
Anthropic**: entonces serían dinero, hasta 1000 USD al mes. El 2027-01-02 no había ninguna
en Render ni en `pliegos.yml`.

```bash
make status   # imprime el presupuesto LLM configurado
```

**Avisa solo**, y es el único coste de esta página que lo hace: al pasar del 80 % de
un tope de la plataforma, y al agotarlo, sale un correo a `ALERT_EMAIL_TO`, uno de
cada por día o por mes (`llm/budget.py`). Los topes por usuario y por organización no
avisan. La regla `LLMBudgetExceeded` de `observability/alert_rules.yml` no manda nada
mientras Prometheus siga sin desplegar
([observability-alerts.md](runbooks/observability-alerts.md)).

El gasto de la plataforma consta en dos sitios, y manda el mayor: la tabla
`gasto_ia_diario` (una fila por día UTC) y el Redis de la API, que GitHub Actions no
alcanza. Con uno de los dos basta, así que suman y se paran también los trabajos de
Actions, incluidos el etiquetado y el consenso que corren al cerrar `scrape-daily`. Se
apunta aparte, sin que espere quien pregunta, y cada proceso relee lo de los demás como mucho
una vez por minuto: varios a la vez pueden pasarse del tope en lo que gasten en ese minuto.
Si Postgres no contesta en cinco minutos y tampoco hay Redis, el gasto deja de constar y cada
proceso cuenta solo lo suyo. El reparto por usuario y por organización sigue solo en Redis.
Empezó a constar en Postgres en enero de 2027: lo de antes no está. A quien topa, la API le
dice qué límite es y hasta cuándo, sin importes: esos van al log (`llm_budget_exceeded`).

**Verlo y apagarla**: Ops › Ejecuciones › «Inteligencia artificial» enseña lo gastado
hoy y este mes contra cada tope, quién gasta más hoy, cuánto de hoy es de trabajos
automáticos y qué modelo hace cada tarea, y tiene el botón que apaga la IA para todos.
Es la bandera `ia_apagada`: queda en la auditoría, corta también en `monitor`, y tarda como
mucho un minuto, sin desplegar. Mientras, los trabajos por lotes se saltan sin gastar los
intentos de ningún expediente, y siguen donde estaban al encenderla.

### 5.1 Ficha nocturna del pliego (D52 del plan 2026-10)

La fase de fichas de `pliegos.yml` (`scheduler/jobs/documentos_embeddings.py`,
`_run_facts_phase`) hace tres llamadas al LLM por expediente: la ficha general y dos
más cortas, a la vez: una para los criterios de adjudicación (`_extraer_criterios_aparte`,
desde el 2027-01-01) y otra para los documentos a presentar (`_extraer_documentos`, desde
`tender-facts-v7`). Ninguna de las dos se hace si no hay páginas que hablen de lo suyo.
Desde el 2026-12-30 hay una cuarta si algo quedó en duda, a otro modelo
(más abajo). Su gasto mensual es

> **gasto mensual ≈ fichas por noche × noches al mes × coste por ficha**

y cada factor sale de algo que el código ya mide o declara:

| Factor | De dónde sale | Cómo leerlo |
|---|---|---|
| Fichas por noche | Tope: `PLIEGO_FACTS_BATCH` (25), más `PLIEGO_FACTS_EXTRA` (75) si consta el gasto y no llega a la mitad del día ni del mes, y `PLIEGO_FACTS_MAX_SECONDS` (1800 s), una corrida al día (`cron: "37 9 * * *"`). Real: `counts["procesadas"]` del log del job, o la tabla | `SELECT left(updated_at::text, 10) AS dia, count(*) FROM tender_fact_sheets WHERE updated_at::text >= to_char(now() - interval '30 days', 'YYYY-MM-DD') GROUP BY 1 ORDER BY 1` |
| Coste por ficha | `llm/client.py::_record_usage`: tokens de entrada y salida × `_PRICE_PER_MTOK[modelo]`. Lo mismo alimenta `llm_cost_usd_total` y el acumulador del `BudgetGuard` | `SELECT dia, usd FROM gasto_ia_diario ORDER BY dia`: lo que sube durante la corrida, dividido entre `procesadas`. Es de toda la plataforma: a esa hora también pueden gastar la API y el etiquetado |
| Cota superior por ficha | `services/rag/fact_sheet.py`: `_MAX_CONTEXT_CHARS` (56 000) + la plantilla de extracción (≤ `MAX_INTERNAL_QUESTION_LEN`, 12 000) de entrada, ≤ `_MAX_OUTPUT_TOKENS` (8 000) de salida; más la pasada de documentos, `_DOC_MAX_CONTEXT_CHARS` (32 000), y la de criterios, `_CRITERIA_MAX_CONTEXT_CHARS` (24 000), cada una con ≤ `_DEDICADA_MAX_OUTPUT_TOKENS` (4 000) de salida | Con `nvidia/nemotron-3.5-super-vl-120b-a12b` a su precio **nocional** (0,20 / 0,80 USD por millón): ~20 000 tokens de entrada y 8 000 de salida dan ≤ 0,011 USD; las pasadas de documentos (~9 000 y 4 000) y de criterios (~8 000 y 4 000) suman ≤ 0,005 cada una: **≤ 0,021 USD por ficha** |

Medido el 2026-10-26 (MCP de solo lectura): del 2026-09-26 al 2026-10-19 salieron
25 fichas por noche, casi siempre el lote entero; del 20 al 26 de octubre, entre 1
y 17. Las 25 de siempre son ≤ 750 fichas al mes y, con la cota de arriba,
**≤ 16 USD nocionales al mes** (750 × 0,021); el extra va aparte, más abajo. Con el modelo anterior, retirado por
NVIDIA el 2026-12-20, la cota era de 56 USD. NVIDIA no factura el free tier, así que el
**facturado es 0 mientras se use un modelo suyo**; el nocional cuenta igual contra
`LLM_BUDGET_USD_MONTHLY`, compartido con `/ask` y el resto.

Desde el 2026-12-30 el modelo lo elige el examen semanal
([ADR-044](adr/ADR-044-modelos-de-ia-que-se-relevan-solos.md)), así que el precio puede
cambiar con él: el vigente está en `llm_modelos`. El examen también cuenta contra el
presupuesto: se estima en 0,10-0,20 USD nocionales por modelo y semana, sin medir aún, y se
para cuando el día lleva gastada la mitad de `LLM_BUDGET_USD_DAILY`. Con ese tope, y también
con la mitad de `LLM_BUDGET_USD_MONTHLY`, lee pliegos el examen del clasificador de informática ([ADR-045](adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md)):
160 lecturas una vez por pareja de lectores y hasta 120 por noche, cada una de una respuesta
corta, sin medir aún. Se acaba solo cuando no quedan pliegos reservados por leer.

El segundo lector ([ADR-046](adr/ADR-046-ficha-del-pliego-sin-a-revisar.md)) lee como
mucho lo mismo que la pasada general: ≤ 0,011 USD más por ficha al precio de arriba, **≤
0,032 en total**; con otro modelo cambia. Y cada noche se releen, además del lote, hasta
`PLIEGO_RELECTURA_BATCH` (20) fichas «a revisar» o fallidas en
`PLIEGO_RELECTURA_MAX_SECONDS` (1800 s): las 214 en plazo del 2026-12-30 (166 «a revisar» y
48 fallidas) son ≤ 7 USD nocionales por pasada. Con los dos lotes llenos todo el mes la cota
sería de 43 USD (45 × 30 × 0,032). La relectura para cuando el mes lleva gastada la
mitad de `LLM_BUDGET_USD_MONTHLY`, y no arranca sin un segundo lector examinado. El
log `fact_sheet_segundo_lector` dice cuántas fichas lo necesitan; sin medir aún.

**Medido el 2026-12-31** en los logs de ocho pasadas del 22 al 29 de diciembre (181 fichas,
tokens reales × precio nocional): **0,0093 USD por ficha**, sin segundo lector, y 75 s de
espera al modelo por ficha. Es de antes de la pasada de criterios, que va a la vez que la de
documentos para no alargar la ficha (7 s de media en 90 pliegos) y, estimado por el tamaño
del texto, suma unos 0,0024 USD por ficha. La tabla de abajo ya la cuenta (0,0117).

Desde ese día el lote suma hasta 75 fichas de licitaciones abiertas (`PLIEGO_FACTS_EXTRA`) y
lee 4 a la vez (`PLIEGO_FACTS_HILOS`), en los mismos 1800 s: caben unas 96 (de 67 a 141
según lo que tarde el modelo esa noche), frente a 25. Sin probar aún en producción.

| | Antes | Ahora, noche llena | Ahora, al día (31 abiertas de informática nuevas) |
|---|---|---|---|
| Fichas por noche | 17-25 | hasta 100 | 31 |
| USD nocionales por noche | 0,23 | 1,17 | 0,36 |
| USD nocionales en 30 noches | 7 | 35 | 11 |

El extra y la relectura paran con la mitad de `LLM_BUDGET_USD_DAILY` o de
`LLM_BUDGET_USD_MONTHLY` gastada, para no dejar sin asistente; las 25 de siempre siguen, como
se decidió el 2026-10-30. Con los topes del 2027-01-02 no llegan ahí ni a la cota de arriba
(0,032 por ficha): 3,84 USD una noche de 120 y 115 en 30. **Solo se activan si consta el gasto
del mes** (§5). Hasta enero de 2027 solo constaba en Redis, y el secret
`REDIS_URL` de GitHub lleva a `localhost`: se leían las 25, de una en una y sin relectura.
Si un día no consta ni en Postgres ni en Redis vuelve a pasar eso, y sale un aviso por semana.

**Para ponerse al día** (simulado el 2027-01-02 sobre producción, sin el reparto por
organización): 142 abiertas de informática con texto y sin leer, 18 de ellas por un fallo del
modelo retirado, y 29 fichas que rehacer, 28 por un documento leído después. Son 171 y unas 31
nuevas al día: las 142 se leen en dos noches llenas y lo demás en la tercera, por unos 3 USD
nocionales (0,0117 por ficha) y 8 como mucho (0,032). A 25 por noche no se alcanzaba nunca.

**Actas de la mesa.** Cada noche se leen además hasta `PLIEGO_ACTAS_BATCH` (25) actas de
contratos adjudicados, y `PLIEGO_ACTAS_EXTRA` (75) más con la misma condición que el extra de
las fichas. Es una llamada por acta, frente a las tres o cuatro de una ficha; lo que gasta
cada una está sin medir en producción. Los licitadores que la PSCP y Euskadi publican como
datos no gastan modelo.

**Decisión del propietario (2026-10-30):** el lote de 25 no para a medio presupuesto ni se
baja `PLIEGO_FACTS_BATCH`. Motivo: con NVIDIA el facturado es 0. La parte de no subir
`LLM_BUDGET_USD_MONTHLY` la sustituye la del 2027-01-02 (§5). Se revisa si se cambia a un
modelo que factura. El tope mensual propio de la ficha (D52) sigue por fijar.

Desde el 2026-10-26 el lote ordena oportunidad abierta → favorito → **abierta
con plazo que casa con alguna regla de vigilancia activa** → el resto
(`TenderFactSheetsRepository.list_pending_licitaciones`). Desde el 2026-11-07,
tras las reglas van la **abierta con plazo que encaja con las tecnologías de
alguna organización** y después cualquier otra abierta con plazo, antes que lo
cerrado; y una ficha `failed` solo vuelve al lote si su licitación sigue
abierta (o tiene oportunidad o favorito) y el fallo puede no repetirse: una vez
por versión del extractor, cuando cambian los documentos si el fallo era de
ellos, o cada `PLIEGO_FACTS_REINTENTO_DIAS` (3) si era del proveedor. Oportunidades,
favoritos y reglas se reparten por turnos de organización: en cada ronda, lo primero
de cada una. Cambia qué fichas se pagan, no cuántas.

Desde enero de 2027, entre lo abierto que nadie sigue va antes lo que cierra antes, y por
este orden: las de tecnología sin leer (también las que falló el proveedor), las de
tecnología que toca rehacer, las que no llevan ninguna y, al final, las que cierran hoy y las
repetidas de otro anuncio. Toca rehacerla también cuando se lee un documento nuevo que puede
darle algo ([ADR-046](adr/ADR-046-ficha-del-pliego-sin-a-revisar.md), revisión del
2027-01-02). Ese día eran 28 de las 433 abiertas de informática con ficha.

Desde el 2026-12-30 el cierre de cada pasada pide además la ficha de lo que
saldrá en el resumen diario y aún no la tiene
(`services/digest_pliego.py::pedir_fichas_que_faltan`), con un tope de
`MAX_FICHAS_POR_PASADA` (10) y fuera del lote nocturno. Entre el 1 de noviembre
y el 29 de diciembre casaron con una regla 42 licitaciones, 7 el día que más, sin
contar un alta de 141: a la cota de 0,021 USD, como mucho 0,15 USD nocionales
en uno de esos días y 1,26 con seis pasadas llenas, sin contar los reintentos de
la cola (hasta dos por ficha que falle). La hace la API, así que cuenta en su
`LLM_BUDGET_USD_MONTHLY`; `PLIEGO_FACTS_ENABLED` no la apaga.

Los huecos que el resumen deja en ese mismo cupo de 10 van a las 10 primeras del Radar
de cada persona (`services/fichas_del_radar.py`), repartidas por rondas. El máximo por
pasada no cambia, pero ahora se llena mientras quede alguna sin leer: con seis pasadas
son hasta 60 fichas al día, entre 1,26 USD nocionales (0,021 por ficha) y 1,92 (0,032,
con segundo lector), y de 38 a 58 al mes. Lo anticipado para cuando el mes lleva
gastada la mitad de `LLM_BUDGET_USD_MONTHLY`; lo del correo y lo que pide una
persona siguen. Sin medir aún: el log `radar_fichas_pedidas` dice cuántas pide cada
pasada y `ficha_anticipada_omitida`, las que se dejaron.

| Concepto | Valor |
|---|---|
| Coste por ficha medido (USD, con fecha) | 0,0093 sin segundo lector y antes de la pasada de criterios (2026-12-31, logs de `pliegos.yml`); con ellos, 0,013 (2027-01-02, 1,59 USD en 100 fichas y 20 relecturas, mismos logs) |
| Gasto mensual medido (USD, con fecha) | **por medir** |
| **Tope mensual acordado para la ficha nocturna** | **por fijar — lo decide el propietario (D52)** |
| Qué se hace al alcanzarlo | **por fijar** (bajar `PLIEGO_FACTS_EXTRA` o `PLIEGO_FACTS_BATCH`, o `PLIEGO_FACTS_ENABLED=false`) |

---

## 6. GitHub Actions

| Concepto | Declarado | Comando |
|---|---|---|
| Minutos consumidos | en el informe mensual, los de los workflows programados; no se facturan mientras el repositorio sea público | pestaña Actions → Usage |
| Workflows programados | ver el registry | `make job-parity` |

El plano de cron de producción es Actions
([ADR-012](adr/ADR-012-plano-unico-orquestacion.md)), así que estos minutos no
son gasto de CI: son gasto de operación. Conviene mirarlos aparte de los
minutos de PR.

---

## 7. Umbral de alerta

| Ámbito | Umbral | Qué se hace al superarlo |
|---|---|---|
| LLM, del día y del mes | 80 % de `LLM_BUDGET_USD_DAILY` y de `LLM_BUDGET_USD_MONTHLY` | un correo por ventana (§5); se decide si bajar trabajo o dejarlo llegar |
| LLM, del día y del mes | 100 % de cada uno | otro correo; con `enforce`, las peticiones nuevas reciben 429 y los lotes se paran hasta que cambia el día o el mes (UTC) |
| Total mensual de la plataforma | **por fijar** tras la primera medición | revisión del mantenedor en la revisión mensual |

El umbral total no se fija con una cifra inventada. Se fija en la primera
revisión que tenga las casillas «facturado» rellenas. Hasta entonces el informe
mensual (§1.1) marca lo que tiene objetivo propio: el gasto LLM y los SLO.
