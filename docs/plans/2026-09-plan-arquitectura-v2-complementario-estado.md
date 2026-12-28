---
tags: [plan, arquitectura, estado, generado-a-mano]
---

# Estado de ejecución del plan complementario 2026-09

Estado por ítem del [plan complementario](2026-09-plan-arquitectura-v2-complementario.md),
que se redactó como **PROPUESTO** y no lleva sección de seguimiento. Este
documento la aporta.

Existe porque su ausencia costó una sesión entera: el trabajo se repartió en dos
ramas —una con cinco streams commiteados, otra con un stream a medias y **sin
commitear**— y para saber qué faltaba hubo que leer los mensajes de commit uno a
uno y comprobar el árbol ítem por ítem. Lo que sigue es esa reconstrucción, ya
hecha.

**Última actualización: 2026-09-08 (cuarta pasada: el E2E, y las rutas sí se
prueban sin Postgres).**

> *Estado (2026-09-19):* el resumen y las métricas de abajo son del
> 2026-09-08; lo que ha cambiado desde entonces, comprobado en el árbol de
> `claude/backlog-ola2`: **C7 pasa a 7 hechos y 1 no hecho (C7.7)** — C7.1
> cerrado (las tres reglas axe restantes y los dos `fixme` de
> `responsive.spec.ts`, en código el 2026-09-18; los siete rojos que dio
> después el E2E, corregidos en `8a424967` y `0fd5082c`; hoy
> `web/e2e/accessibility.spec.ts` corre sin `disableRules` y no queda ningún
> `fixme` en `web/e2e/`), C7.3 hecho en código y C7.4 en **0** `title=`.
> Totales: 51 hechos, 4 parciales, 6 no hechos (en esta pasada solo se revisó
> C7; los demás streams conservan la cifra del 2026-09-08). La cabeza Alembic ya no es
> `v127` sino `v138` (ver la cabecera de
> [2026-09-plan-arquitectura-v2.md](2026-09-plan-arquitectura-v2.md)). El verde
> de CI del E2E tras esos dos commits no se comprobó al escribir esta nota.

## Resumen

«Parcial» significa que el ítem entrega valor pero **no** cumple todavía todos
sus criterios de aceptación, y la tabla de su stream dice cuál falta. Contarlo
como hecho sería la clase de optimismo que obligó a escribir este documento.

| Stream | Hecho | Parcial | No hecho | Total |
|---|---|---|---|---|
| C1 Datos maestros y semántica | 3 | 1 (C1.3, falta el golden) | 0 | 4 |
| C2 Cuentas y seguridad | 7 | 2 (C2.5 descarte, C2.8 medido y no aplicado) | 0 | 9 |
| C3 Plataforma y coste | 5 | 1 (C3.2 ratchet) | 1 (C3.5) | 7 |
| C4 Ingesta y calidad | 6 | 0 | 1 (C4.3) | 7 |
| C5 Conocimiento | 5 | 0 | 3 (C5.1, C5.2, C5.8) | 8 |
| C6 Colaboración y captura | **7** | 0 | **0** | 7 |
| C7 Frontend y accesibilidad | **7** (2026-09-19; eran 4) | 0 (eran 2: C7.1, C7.4) | **1** (C7.7; C7.3 hecho en código) | 8 |
| C8 API y contrato | 5 | 0 | 0 | 5 |
| C9 Documentación y proceso | 6 | 0 | 0 | 6 |
| **Total** | **51** (eran 48) | **4** (eran 6) | **6** (eran 7) | **61** |

## Tercera pasada (2026-09-08): la fusión sobre `master`

Las dos pasadas anteriores trabajaron sobre `17169ce9`. Mientras tanto `master`
mergeó #272 (plan de funcionalidades) y #274 (Ola 0 de v2 y seis streams de la
Ola 1), y ocupó `v103`–`v112`. Las catorce migraciones de este plan colgaban de
`v102`, así que el árbol fusionado tenía **dos cabezas Alembic** y dos ficheros
distintos llamados `v112_*`. Se renumeran a `v113`–`v126` y la cadena se engancha
a `v112_organization_capabilities`, que es lo que prescribe la nota de O0.5: el
número de un plan es indicativo y el real es el siguiente libre **en el momento
del merge**.

**Lo que la fusión desbloqueó.** C6.3 llevaba «no hecho» porque necesitaba el
almacén de objetos de v2 S8.1, y ese llegó con #274. Se implementa aquí, así que
C6 queda completo.

**Lo que la fusión rompió, y por qué ninguno era un test defectuoso.** Los 19
fallos que dejó eran sitios donde las dos ramas describían el mismo hecho de
forma distinta: `log_extraccion` retirada por C4.6 y todavía parcheada por tres
tests de `master`; un job nuevo (`webhook_reintentos`) que cambia el recuento del
registro; cinco `log_event` sobre el event loop; dos rutas resolviendo la
organización a mano contra una allowlist que está vacía a propósito; `/me/keys`
devolviendo un sobre donde el contrato esperaba un array; tres estilos inline y
cinco `title=` nuevos contra ratchets que solo bajan; una fixture `[{}]` que
dejó de cuadrar al volverse obligatorios los campos de `WebhookOut`; y el fake
del RAG sin el `embedding_version` de C5.7. Todos corregidos: la suite unitaria
queda en **3983 pasando, 0 fallando**.

**Lo que no se pudo verificar aquí**, y por qué —AGENTS.md §4: se reporta, no se
da por verde—: no hay Docker ni Postgres local en esta máquina, y la única
`DATABASE_URL` del entorno apunta a **producción**, que no se toca. Las
migraciones `v113`–`v127` y la suite de integración las verifica el job
`schema-migrations-postgres` de CI, que las **aplicó en verde**.

### Dos ítems que figuraban como hechos y devolvían 500

Y es la razón por la que este documento no dice «hecho» a la ligera. El fuzzing
de la API en CI encontró dos 5xx, y los dos eran bugs del propio plan:

1. **C2.2 apuntaba a una tabla que no existe.** La tabla se llama
   `organization_memberships` desde `v61`; seis sentencias del ciclo de vida de
   la organización escribían `organization_members`. `transfer-ownership` y
   `leave` devolvían **500** —solo cuando quien llamaba era realmente el owner,
   porque los demás recibían 403 antes de llegar al SQL— y el recuento de
   miembros del preview de borrado devolvía **-1 en silencio**, tapado por el
   `try/except` que está ahí para otra cosa.
2. **C2.1 pasaba una factoría de dependencia sin llamar.**
   `Depends(require_recent_session)` en vez de `require_recent_session()`:
   FastAPI inyectaba la función interna como contexto y
   `DELETE /me/sessions/{id}` daba 500 en **todas** sus llamadas.

Ninguno lo veían mypy ni ruff —uno vive dentro de una cadena SQL y el otro es
una función que se pasa donde cabe una función—, y los tests de esas rutas
mockean el repositorio. Los dos tienen ahora guardarraíl estructural
(`tests/test_tablas_citadas_existen.py` y
`tests/test_depends_factories_llamadas.py`), y el primero se verificó
reintroduciendo el typo para comprobar que lo detecta.

«El código existe» y «la ruta funciona» no son lo mismo, y este documento había
contado lo primero como lo segundo.

## Cuarta pasada (2026-09-08): el E2E, y una suposición que costó 333 líneas

Dos hallazgos, y los dos empezaron por mirar algo que ya estaba publicado y que
nadie había abierto.

### El E2E: la causa no era la que decía el commit que lo reactivó

«Seguir una licitación» llevaba en `fixme` desde que se escribió, con la
sospecha de que lo causaba el `nested-interactive` de la fila. C7.1 quitó esa
regla y lo reactivó — y siguió fallando. Subir el presupuesto de 30 s a 90 s
solo cambió cuánto tardaba en morir, que era la señal de que el problema no era
lentitud.

Lo resolvió el **log de la API del propio job**, que CI publica como artefacto
(`e2e-api-log`): los `GET /watchlist/items` responden **200 en 30 ms** y **no
hay ni un POST**. El clic nunca se enviaba. Y no se enviaba porque las acciones
de una fila **inactiva** son `inert` (`radar-acciones.tsx`,
`inerte = enTabla && !isActive`) y, a partir de `md`, además
`pointer-events-none`: `inert` las saca del árbol de accesibilidad, así que
`getByRole("button", {name: /^Seguir /})` no resolvía a nada y `click()` esperaba
**sin error** hasta agotar el presupuesto. Como el reloj se agotaba dentro del
`finally`, el fallo se reportaba en la limpieza y parecía otra cosa.

No es un defecto de la aplicación: revelar las acciones solo en la fila activa
está escrito en el docstring del componente —en táctil, revelarlas al
seleccionar convertiría descartar en dos toques—. Lo que faltaba era que el test
hiciera lo que hace una persona: seleccionar y después pulsar. Con eso el POST
aparece (201, 22 ms), y el fallo se movió a la segunda mitad por un motivo
distinto: el test localizaba la fila por su título, y **al seleccionar se abre el
inspector, que repite ese título**. Con la lista sin selección había una
coincidencia y `.first()` acertaba; tras el `reload()` —que restaura la
selección— hay dos, y la primera puede ser la del panel, cuyo ancestro no tiene
`data-active`.

Dos intentos de arreglar eso fallaron antes de dar con el bueno, y los dos
enseñan algo. El primero localizaba el botón por su **nombre accesible**
(`Seleccionar {título}`): falló rápido y con mensaje —«element(s) not found»—,
porque ese nombre lo compone el título del expediente y atarse a él hace que el
test dependa de que la cadena del seed no cambie ni un carácter. El segundo
acotaba la búsqueda al contenedor `[data-slot="radar-lista"]`, y falló por lo
que viene abajo. Lo que acabó funcionando es localizar la fila por
`[data-active]` —lo que la **define**, y que en esa pantalla no emite nada más—
y pulsar `[data-slot="radar-fila-seleccion"]`.

Y un tercer motivo, este de producto y no del test: **#289 cambió el Radar bajo
él**. `use-radar-consola.ts` filtra ahora el segmento `bandeja` con
`!followedIds.has(...)`, o sea que **seguir un expediente lo saca de la lista** y
lo manda a «Siguiendo»; el test buscaba la fila recién seguida justo donde el
producto acababa de decidir que no estuviera; ahora cambia de segmento antes de
deshacerlo, que es lo que hace una persona. Ese mismo cambio añadió el segmento
«Próximas», y `RadarLista` y `RadarProximas` son **excluyentes** —cuando una está
montada la otra no existe en el DOM—: por eso acotar por contenedor tampoco
valía.

La lección, que es la misma que ya está escrita arriba con otras palabras: un
`click()` de Playwright sobre un locator que no resuelve **no falla, espera**.
Un test que muere por timeout no dice «esto está roto», dice «pregunta por qué».
Y un test E2E que lleva meses en `fixme` acumula varias causas a la vez: aquí
fueron cuatro —el `inert`, el presupuesto, el título duplicado y el filtro de la
bandeja—, y cada pasada de CI solo revela la primera.

### Las rutas sí se prueban sin Postgres

La tercera pasada cerró con «en este repo los tests de ruta levantan base» —la
fixture `client` cuelga de `api_db`— y de ahí concluyó que las 333 líneas sin
cubrir de `api/routes/**` estaban fuera del alcance de una sesión sin Postgres.
**Era falso para las rutas que son un envoltorio fino**, que aquí son la mayoría
de las que este plan añadió: con `app.dependency_overrides` para la
autenticación y `monkeypatch` sobre el servicio, se ejercita exactamente lo que
la ruta aporta —el mapeo de excepción a código HTTP— sin tocar una fila.

Y ese mapeo es justo lo que ningún test cubría: que salir siendo owner sea 409 y
no 403, que un destinatario que no es miembro sea 404 y no 400, que un estado de
tarea inválido sea 422, que un enlace de descarga caducado sea 403 y no 410. Un
`except` en el orden equivocado los intercambia sin que nada falle
—`AttachmentTooLarge` hereda de `AttachmentError`— y ni mypy ni el fuzzing lo
ven: el fuzzing encuentra el caso que **rompe**, no el que devuelve el código
equivocado.

`require_recent_session()` no se sustituye: se le da un contexto de sesión
reciente y se deja correr, así que su propia comprobación también se ejecuta.

### Lo que se cubrió, y por qué eran esos módulos

Los tests que ya existían para C1 y C6 estaban escritos casi enteros con
`inspect.getsource`: comprueban que el **texto** del módulo dice lo que debe
decir. Eso ata la redacción y no ejercita ni una línea, y es la misma clase de
agujero por el que pasaron los dos 5xx de la tercera pasada.

Medido: `pursuit_tasks` y `go_no_go_puntuacion` al 100 %, `organos` al 99 %,
`similares` al 94 %, y el ciclo de vida de la organización —el código donde
estaba el 5xx de `organization_members`— con sus nueve reglas ejecutadas.

### CI había dejado de disparar, y no por el código

Tres empujones seguidos se quedaron sin un solo check. El motivo: `master`
mergeó #289 y #290, la rama quedó `CONFLICTING`, y GitHub no puede calcular
`refs/pull/288/merge` de una rama en conflicto — sin esa ref, los workflows de
`pull_request` **no arrancan**. No hay aviso: la lista de checks simplemente
aparece vacía. Conviene saberlo porque el síntoma se parece a una cuota agotada.

La fusión y sus ocho choques están en el mensaje del merge. Tres cosas que
destapó y que merecen quedar aquí: el golden de S3.1 trataba `base` (C1.1) como
un campo nuevo cuando ya tenía mecanismo para campos aditivos; el ratchet de
estilos inline subió a 95 porque master añadió uno, y se resolvió **retirando la
duplicación que lo causaba** en vez de subir el techo; y la cobertura de
fixtures de contrato cayó al 79 % porque la unión de operaciones creció y las
fixtures no.

## Correcciones al plan, registradas

Un plan que no registra sus errores los repite (§0 del propio plan). Cuatro
afirmaciones suyas no sobrevivieron a la medición:

1. **«152 apariciones de `title=`» (hecho 24, C7.4).** El grep mezcla `title`
   como prop de componente —`<KpiCard title="…">`, que no genera atributo HTML y
   es la mayoría—, `title=` en tests, y `title=` sobre elemento nativo, que es el
   único caso del problema. Las «olas de ≥ 50» que pide el ítem no existen.

   **Y la corrección estaba mal (2026-09-08).** Decía «33 en 18 ficheros», y esa
   cifra también era corta: la regex del contador era `<tag[^>]*?title=`, y
   `[^>]` no puede cruzar el `>` de una flecha, así que un
   `<button onClick={() => …} title="…">` —la forma normal de un botón en este
   repo— no se contaba. ESLint sí los veía, porque mira el AST: el ratchet decía
   «verde» mientras `npm run lint` señalaba ficheros que el contador ni
   nombraba. Con el escaneo corregido —retroceder hasta el `<` saltando los
   bloques `{…}`— salían **39**; migrados los tres que escondía, quedan **36**.
   Una cifra que se mide con una herramienta distinta a la que la hace cumplir
   acaba divergiendo, y aquí divergió.
2. **C7.8 ya estaba hecho.** Medido: cero cadenas de UI sin tilde y cero `...`
   donde corresponde `…`. El backlog no se había actualizado tras la ola
   anterior. Lo que faltaba era el gate (`scripts/check_ortografia_ui.py`).
3. **C3.1: «≤ 60 % del tamaño actual» no es alcanzable** separando requirements.
   `scikit-learn` (+ scipy) lo necesita la API de verdad: `/licitaciones/{id}/explain`
   y la cola de `/feedback` cargan el clasificador en proceso. La palanca real es
   mover ese trabajo al worker de ADR-028.
4. **C4.5: el umbral anterior de `fecha_limite` (60 %) lo superaban todas las
   fuentes con volumen.** Un gate que no puede estar rojo no mide nada.

Y una del propio plan sobre v2, que él mismo registró: el README **sí** listaba
TED entre las fuentes activas.

## C1 — Datos maestros y semántica

| Ítem | Estado |
|---|---|
| C1.1 Importe con semántica (D21) | **Hecho** (`6b1490d`, v113). Tres columnas + `importe_tipo`; el histórico queda en `desconocido` y **no** se copia a `importe_base_sin_iva`. `bajas`/`pricing`/`escenarios-precio` declaran `base`. |
| C1.2 Maestro de órganos (D22) | **Hecho** (`048a0ea`, v114+v115). Patrón de `empresas`; DIR3 único parcial; lectura dual `clave_organo_sql`. **La migración no rellena**: el backfill de 706 k filas es una operación con ventana, no un `UPDATE` en migración. |
| C1.3 Predecesor y similares | **Hecho** (`efbb709`). `GET /licitaciones/{id}/similares`, `metodo ∈ {embedding, fts}` y `n`. Primer consumidor en pantalla (2026-10-04): el incumbente de la competencia esperada (`GET /licitaciones/{id}/competencia-esperada`, `services.similares.predecesor_de`). **Pendiente**: el golden de 30 pares con precisión ≥ 0,8 exige etiquetado humano — generarlo con la misma regla que se quiere medir sería circular. |
| C1.4 Lotes de primera clase | **Hecho** (`6b1490d`). `LoteOut`, `exports/download?por_lote=true`. |

## C2 — Cuentas y seguridad

Todo en `70b3c37` (v116–v119) salvo lo indicado.

| Ítem | Estado |
|---|---|
| C2.1 Sesiones visibles | **Hecho.** `list_active_sessions` existía y no la llamaba nadie. |
| C2.2 Ciclo de vida de la organización | **Hecho** (ADR-030 §D). La salida anonimiza la autoría y **no** borra el trabajo compartido. |
| C2.3 Claves con autoservicio y tiers (D25) | **Hecho.** `api_key_tiers` existía desde `v28` sin que ninguna ruta leyera la columna. |
| C2.4 Webhooks con reintento | **Hecho.** El criterio, el SQL y la ruta de re-entrega ya estaban escritos; **faltaba la puerta**: `trigger_event` no dejaba nada `pending` y ningún job leía la cola. |
| C2.5 Vulnerabilidades con plazo | **Política escrita y triaje hecho** (2026-09-08). `scripts/check_security_alerts.py` convierte la medición en un comando. Los tres avisos abiertos —dos altos, uno moderado— son **los tres fantasmas**: apuntan a `uv.lock`, que no está en el árbol, y el manifiesto vivo fija `cryptography==50.0.0` (el aviso se parchea en `49.0.0`) o no declara el paquete (`transformers`, solo transitiva del extra `[ml]`). **Falta**: descartarlos con motivo en la pestaña de seguridad — esta sesión no cierra avisos de seguridad por su cuenta. |
| C2.6 Errores de cliente con vista (D26) | **Hecho.** Tabla propia, sin SDK; retención de 30 días publicada. |
| C2.7 Preferencias de notificación | **Hecho.** |
| C2.8 CSP sin `unsafe-inline` | **Hecho el 2026-12-02 (en producción).** `style-src` lleva el nonce donde la página lo tiene y solo `'self'` en lo prerenderizado; en desarrollo conserva `'unsafe-inline'`. Antes se midió en el navegador qué bloqueaba: lo que React pinta en el cliente no viola (CSSOM); sí los atributos `style` del HTML del servidor y los `<style>` sin nonce. Todo lo propio que rompía una pantalla —la tabla de /detalle, la rejilla de KPI, el rail, el logo, los esqueletos, la ficha, next-themes en lo público y `global-error`— pasó a clases o a hojas importadas, y los toasts llevan `sonner/dist/styles.css`. Quedan violaciones sin efecto visible (el `<style>` que sonner sigue inyectando y atributos constantes de Radix y `next/image`), que llegan a `csp_violations`. `scripts/check_inline_styles.py` vigila que no entre un atributo `style` nuevo. |
| C2.9 Presupuesto por organización | **Hecho.** |

## C3 — Plataforma, coste y rendimiento

| Ítem | Estado |
|---|---|
| C3.1 Imagen de la API sin ML | **Hecho con el objetivo corregido** (`928d227`). Ver corrección 3. **Completado el 2026-09-18** (rama `worktree-agent-aa37c7b64b746caaa`): lockfiles compilados, Dockerfile en `requirements-api.txt`, sklearn/scipy/statsmodels/networkx/lxml fuera de la imagen de la API, CI construye las dos variantes y publica su tamaño. La corrección 3 se resolvió por la otra vía: `/explain` y `/analytics/clusters` responden 503 y su destino queda en la RFC `2026-09-18-rfc-explain-fuera-del-proceso-api` (`review`). El «≤ 60 %» se mide ahora en cada `docker-build`; no se midió aquí. |
| C3.2 Agregados sin pandas | **Parcial + ratchet.** 9 escaneos sin cota encontrados, 1 corregido, 8 en allowlist decreciente con su motivo. **2026-09-18: 8 → 7.** `adjudicaciones_para_forecast` sale: leía por `licitacion_id = ANY(%s)` y el detector no reconocía esa forma como lectura por identidad (sí `IN (…)`); su cota es la lista de ids de `retendering_universe`, que sigue declarada. Las siete que quedan no admiten el paso a SQL sin cambiar comportamiento: el scoring (Radar, pipeline, drill-down de órgano), el parseo de miembros de UTE y la fecha de fin del forecast son Python sobre cada fila, y el p50 de `predicciones_baja` se cachea entero a propósito. `load_por_organo` es la candidata siguiente —top de adjudicatarios, mediana del lead-time y lookup por ids caben en SQL—, pero la mediana resta fechas TEXT con y sin zona, y su paridad con `pd.to_datetime(utc=True)` solo la fija un test contra Postgres, que esta rama no pudo correr. Su camino es la cota con `truncado` declarado, que exige la suite de integración contra Postgres para validarse. **2026-09-19: 7 → 6** (`load_por_organo`, tres consultas agregadas). **2026-12-01: 6 → 5.** `baja_p50_con_origen` sale: el p50 ya no se cachea entero; el loader cuenta por origen en SQL y el scoring lee el p50 por ids del lote (`baja_p50_por_ids`), con test de paridad (`tests/test_margen_p50_por_ids_paridad.py`). **El mismo día, 5 → 4:** `pipeline_window` sale por la cota declarada (ADR-026, camino 2): lee como mucho `TOPE_VENTANA` = 5.000 filas, las de plazo más próximo (760 medidas en la ventana de 365 días), y `PipelineResult` declara `truncado` y `cubre_hasta` (`tests/test_pipeline_ventana_truncado.py`). **Y 4 → 3:** `licitaciones_por_organo` se parte en dos: KPIs (`organo_kpis`) y estacionalidad (`organo_publicaciones_por_mes`) agregados en SQL sobre el órgano entero, y el ranking sobre las `TOPE_RANKING` = 5.000 más recientes, con `ranking_truncado`/`ranking_corte` en la respuesta y una nota en «Mejor puntuadas» de Mercado (`tests/test_organo_detail_ranking_truncado.py`). Medido: el órgano más grande tiene 5.233 licitaciones. **Y 3 → 2:** `load_ute_rows` lee las `TOPE_SOCIOS` = 10.000 adjudicaciones a UTE más recientes (1.889 medidas en todo el histórico) y `UTEResult` declara `socios_truncado`/`socios_corte`, que la red de alianzas de Competencia dice al pie (`tests/test_utes_socios_truncado.py`). El corte por día vive en `services/analytics/corte.py`, compartido con el ranking de órgano. Las dos que quedan piden `truncado` en la respuesta (Radar) o retirar el forecast de re-licitación, deprecado y sin consumidor. |
| C3.3 Alertas de latencia | **Hecho.** `ApiLatencyP99High` y `PublicSurfaceSlow`, `for: 10m`. La latencia de navegador (SLO 3) la mide Speed Insights: alerta = acción humana en Vercel. |
| C3.4 Suite más rápida | **Hecho.** `truncate` es el default desde el 2026-11-19 (1.618 s → 508 s en local); `TF_TEST_SCHEMA_STRATEGY=schema` queda como vuelta atrás. Medición en [docs/runbooks/suite-schema-por-sesion.md](../runbooks/suite-schema-por-sesion.md). |
| C3.5 Preview por PR (D27) | **No hecho**, y el motivo es más concreto de lo que decía antes: el plan lo condiciona a «v2 O0.2 cerrado», y **O0.2 no está cerrado**. Su checklist humano vive en la cabecera de `render.yaml` con **seis casillas sin marcar**: el servicio se creó a mano por el dashboard y todavía no está vinculado al Blueprint, así que ese fichero describe el estado *deseado* y editarlo no cambia nada en Render. Escribir el workflow de preview contra un Blueprint sin vincular produciría configuración que nadie puede ejecutar y que puede chocar con el servicio manual. |
| C3.6 Hoja de costes | **Hecho** (`docs/COSTES.md`, entró con C9). |
| C3.7 Peso de `graphify-out/` | **Decidido y anotado** en AGENTS.md §1: se conserva, con disparador de revisión a los 50 MB. |

## C4 — Ingesta y calidad

| Ítem | Estado |
|---|---|
| C4.1 PSCP acotado (D24) | **Hecho** (`8d2f0b7`). 684 374 filas, 0,46 % con tecnología, el 96,9 % del corpus. Se iba a **marcar** (`analysis_universe='pscp_censo'`), pero el marcado no se aplicó nunca (0 filas el 2026-09-26). **Revisado el 2026-09-26** a petición del propietario: se **purga**, reevaluando cada fila con la puerta del conector, que además exige CPV 48/72 a las keywords ambiguas; el script de marcado sale del árbol. Ver [RFC 2026-09-26](../rfc/2026-09-26-rfc-purga-pscp-sin-tecnologia.md). |
| C4.2 Republicaciones (D23) | **Hecho.** Regla en ADR-026: presentación esconde, métrica cuenta, la ficha avisa. |
| C4.3 Euskadi y Galicia por API | **No hecho.** Exige integrar dos APIs vivas y validar cobertura contra una muestra manual de 50 expedientes por fuente. |
| C4.4 Fechas imposibles | **Hecho.** 50 adjudicaciones anteriores a 1990, la mayoría `1899-12-30` (cero de la epoch de Excel). |
| C4.5 Umbrales calibrados | **Hecho**, por fuente. Ver corrección 4. |
| C4.6 Cuatro tablas de salud a dos | **Hecho** (v125). Medido: `extracciones` era una tabla **sin lector** —`load_extracciones` no la llamaba ninguna ruta, job, script ni test— y `healthcheck.py` nunca la consultaba. Se retiran los cuatro escritores (`db/upsert.py`, dos en `pipeline_runs`, uno en el pipeline legacy) y v125 la renombra dejando una **vista** con el nombre antiguo: el histórico no se destruye y una consulta manual sigue funcionando, pero la vista no acepta `INSERT`, así que un escritor olvidado falla en voz alta. Queda el par `source_ingestion_health` + `ops_events`, con `extraction_runs` como detalle por pasada. |
| C4.7 Completitud por fuente | **Hecho.** PLACSP 100 % de `n_ofertas_recibidas`, PSCP 37 %, TED 0 %. |

## C5 — Conocimiento

Lo hecho, en `ccb6166` (v120, v121).

| Ítem | Estado |
|---|---|
| C5.1 Golden set de fichas | **No hecho.** Cuarenta pliegos con hechos esperados: etiquetado humano. |
| C5.2 Un solo selector de páginas | **No hecho.** Depende de C5.1: sin golden no hay forma de saber si la unificación empeora la ficha. |
| C5.3 Citas estructuradas (D29) | **Hecho.** Marcador `[doc:N p.M]` validado contra el contexto enviado; `sin_fuentes` se emite siempre; la respuesta **no** se reescribe. `page_number` se persiste al crear el chunk (v120). |
| C5.4 Feedback persistido | **Hecho** (v121). Hash con sal de servidor; texto solo con opt-in. |
| C5.5 Caché de respuestas | **Hecho.** Versión del prompt **derivada del prompt**, no un número a mano. |
| C5.6 Diccionario como dato (D28) | **Hecho** (v126). `tecnologias_keywords` manda y `config/keywords.py` queda como semilla y respaldo. `filter_version` sigue siendo el hash del **contenido vigente**, así que editar desde `/ops` cambia el linaje de las filas nuevas sin desplegar. Los patrones compilados dejan de congelarse al importar y se memoizan **por versión**, no por tiempo. Cada cambio se audita con su preview de impacto —expedientes que la keyword *añadiría*, no los que la mencionan— y con el `filter_version` de antes y de después. |
| C5.7 Versión de embeddings | **Hecho** (v120). Retrieval por versión vigente **con caída** a la anterior; nunca mezcla dos en la misma consulta. |
| C5.8 Clusters y proyectos | **No hecho.** Pide sesenta días de telemetría que aún no existen. |

## C6 — Colaboración y captura

El stream se dio por bloqueado «hasta v2 S3/S4» y **no lo estaba**: `pursuits`,
`pursuit_events` y `pursuit_comments` existen en este árbol desde v61/v83/v97.
Seis de siete, en v122–v124.

| Ítem | Estado |
|---|---|
| C6.1 Tareas de la oportunidad | **Hecho** (v122). `next_action` no se retira: se **deriva** de la tarea abierta más urgente, con un camino de escritura propio que no sube `version` ni escribe en el ledger — si lo hiciera, cerrar una tarea daría conflicto de concurrencia a quien editara la oportunidad en otra pestaña. **2026-09-18:** el evento `pursuit.task_due` entra al catálogo; lo escribe `services/pursuit_tasks.emitir_tareas_que_vencen` al principio de `event_dispatch.run()`, una vez por `(tarea, fecha)`, para el responsable de la tarea. El despachador respeta el interruptor `pursuit.task_due` de Ajustes (`notification_preferences`) en `in_app` y `email`. |
| C6.2 Menciones en comentarios | **Hecho** (v124). Se guardan los `user_id`, no el nombre resuelto. Un nombre ambiguo no resuelve a nadie: notificar a la persona equivocada es peor que un fallo visible. **2026-09-18:** la entrega va por el outbox. `add_comment` escribe `pursuit.mentioned` con los ids resueltos (sin el autor) y el despachador lo reparte según el interruptor `pursuit.mention` de Ajustes; `menciones_de_usuario` queda como la consulta del destinatario. **Salvedad que no es de C6:** `scheduler/jobs/event_dispatch.run()` no lo invoca hoy ningún plano (ni `pipeline_runs.py` ni el registro de jobs), así que ningún evento del outbox se entrega hasta que se cablee. |
| C6.3 Adjuntos propios | **Hecho** (2026-09-08, `v127`). Estuvo bloqueado hasta que la fusión trajo el almacén de objetos de v2 S8.1. Lista blanca de tipos —no lista negra, que es una carrera que se pierde— con concordancia obligatoria entre tipo y extensión; tope de 25 MiB por fichero, duplicado como `CHECK` para que una ruta nueva que olvide validar choque contra la base; enlace de descarga firmado con la caducidad **dentro** de lo firmado, que devuelve **403 y no 410** —el fichero sigue ahí, lo que caducó es el permiso— y que **no** sustituye a la sesión. La subida va por **cuerpo crudo** con `X-Filename` y no por `multipart`: esa vía exigiría `python-multipart`, que D31 no pre-autoriza, para parsear un formato que aquí transportaría un campo. El binario se escribe **antes** que la fila (al revés, un fallo del bucket deja una descarga rota; así lo peor es un objeto huérfano) y el borrado va al revés por el mismo motivo. El opt-in del RAG es **por adjunto** y nace apagado; hoy la garantía es estructural —ningún camino de indexación alcanza la tabla, y hay test— y la columna es lo que permitirá levantarlo por fichero sin volver a migrar. Borrar la organización purga sus objetos **antes** de borrar las filas, y la advertencia previa los cuenta. |
| C6.4 Plantilla go/no-go (D30) | **Hecho** (v123). Cinco criterios fijos, pesos por organización, `riesgo` invertido. Solo se promedian los criterios puntuados —contar los ausentes como cero haría que media ficha dijera siempre «no go»— y la plantilla **señala, no bloquea**. |
| C6.5 Mi baja frente al mercado | **Hecho.** Solo `importe_base_sin_iva` con `importe_tipo = 'sin_iva'` (C1.1): mezclar bases daría una baja del 21 % que es el IVA. Los segmentos con menos de cinco ofertas salen con `suficiente: false` **y su `n`**. |
| C6.6 Notas en seguimientos | **Hecho** (v124). La nota es personal aunque el favorito sea de la organización: el filtro es solo `user_key`. |
| C6.7 Exportar el pipeline | **Hecho.** `exports/download?recurso=pursuits`; organización y fecha como **columnas**, no como preámbulo que rompería el CSV. |

## C7 — Frontend y accesibilidad

| Ítem | Estado |
|---|---|
| C7.1 Remediación axe | **Parcial: una regla de cuatro y dos `fixme` de cuatro.** `nested-interactive` sale (la fila del Radar deja de ser un `role="button"` con cinco botones dentro; la selección pasa a un `<button>` hermano en capa) y con ella los dos `fixme` de `critical-workflows`. Quedan `color-contrast`, `scrollable-region-focusable` y `target-size`, que son la ola de UX/móvil y sí exigen pantalla; los dos `fixme` que restan describen funcionalidad que no existe (la watchlist desborda a 375 px, la agenda móvil no está). **Y la nota que dejó el ítem era falsa**: ver la cuarta pasada. **2026-09-18 (rama worktree-agent-a37b58d577faad267): las tres reglas restantes remediadas en código y fuera `disableRules` y los dos `fixme` de `responsive.spec.ts`; E2E no ejecutado en local, pendiente del verde de CI.** *Estado (2026-09-19): **hecho.*** El E2E destapó siete rojos más (nombres accesibles en `/mi-perfil` y `/equipo`, contraste de tokens y toasts, animación del hero, franja de primer uso y agenda en móvil), corregidos en `8a424967`, y seis de contraste/`target-size` del Radar, en `0fd5082c`; `contraste-tokens.test.ts` fija los tintes. `accessibility.spec.ts` sin `disableRules` y ningún `fixme` en `web/e2e/`. |
| C7.2 S5.8 | **Hecho** (2026-09-08). La ficha pública entra en el barrido axe, y el piso de `src/app/**` queda fijado **al valor medido**: 35.06 lines / 30.15 functions / 30.74 branches, con el buffer de ~3 puntos de siempre. El número no salió de esta máquina —el séptimo intento local murió como los seis anteriores— sino del `lcov` que publica el job `frontend` de CI, agregado por subárbol. La agregación se validó antes de fiarse de ella: el mismo método sobre `src/hooks/**` reproduce los 69.32 / 61.21 que vitest había reportado en ese run. `statements` se deja sin fijar a propósito: el `lcov` no lo lleva y derivarlo de `lines` sería inventarlo — en ese mismo run `hooks` lo tiene por encima de `lines` y el global por debajo. |
| C7.3 Primer uso | **Hecho en código (2026-09-18, rama worktree-agent-a37b58d577faad267).** Explicación de primer uso de la barra de ámbito, descartable y recordada, y cuatro estados vacíos que dicen qué hacer (Radar, Favoritos, Reglas, Resultados combinados). Sin verificación visual. |
| C7.4 `title=` a `Tooltip` | **Regla, ratchet corregido y ocho migrados; el resto no.** Ver corrección 1, que a su vez estaba mal: el contador subcontaba (2026-09-08). De 39 reales quedan **36**. Migrados: `space-shell` a `<abbr>` —que es donde `title` sí es semántico, y además va dentro de un `<button>`, así que un tooltip ahí sería `nested-interactive`—; `estado-global-row`, `mercado-strip`, `eventos-feed` y `pursuit-comments` a `<Tooltip>`; y los tres `<button title=>` de `empresa-perfil` y `review-queue`, que son el caso limpio porque un botón ya es focusable. **Sin `tabIndex`**: ESLint (`jsx-a11y/no-noninteractive-tabindex`) tiene razón en que un `<span>` focusable que no hace nada al pulsarlo es otra violación, no una mejora — cambiar `title` por eso sería mover el problema. Lo que sí entregan los tooltips es el **táctil**, que es la mitad del reproche del ratchet. Los 36 que quedan están casi todos en celdas de tabla y heatmaps: hacerlos focusables cambia el orden de tabulación de la rejilla entera y eso se decide mirando la pantalla. **2026-09-18 (rama worktree-agent-a37b58d577faad267): hecho, 36 → 0** — `<Pista>` resuelve el conflicto: disparador no focusable (hover, como el `title`), y lo que el teclado necesita va en el texto. |
| C7.5 Ajustes en un sitio | **Hecho.** El espacio nace con contenido real —por eso el plan lo puso detrás de C2—: sesiones, claves con su tier y preferencias no tenían pantalla ninguna. `/mi-cuenta` se absorbe como `?vista=cuenta` y **su `page.tsx` se retira**: el propio repo prohíbe dejar una página bajo un 308 (`titulos-de-pagina.test.ts`), porque se compila y no se ejecuta jamás. Su test cambia de sujeto al componente que sí se monta. Los tests de espacios pasan a **derivar** los recuentos en vez de fijarlos, que es lo que el ítem pedía. |
| C7.6 Presupuesto de bundle | **Hecho.** `@next/bundle-analyzer` + `scripts/check_bundle_budget.py` sobre `route-bundle-stats.json`, con `bundle-budget.json` sembrado con 31 rutas medidas. |
| C7.7 Captura clara en la portada | **No hecho.** Generar los `.webp` exige el stack levantado; el propio `capturas-landing.spec.ts` ya dejó escrito que el `<source>` y los ficheros van en el mismo cambio. |
| C7.8 Ortografía castellana | **Cerrado + gate.** Ver corrección 2. |

## C8 y C9

**Completos** (`f0a8752`, `31551da`, `a73deb4`). C8 dejó `deprecate_route()` con
`Sunset`, el detector de cambios incompatibles (`scripts/check_api_breaking.py`,
recursivo sobre `Paginated[T] → items[] → T`), 29 fixtures de contrato al 85 % de
cobertura, idempotencia en las cuatro escrituras que faltaban y `MAX_PAGE_LIMIT`
universal. C9 dejó los seis ADR (027–032), los docs que el código desmentía, la
retención publicada desde constantes, el registro de tratamientos y los dos
generadores con `--check` en CI.

## Métricas de cierre, medidas el 2026-09-08

La §4 del plan pide que estas cifras las reproduzca un comando y que **no** se
anoten a mano en aquel fichero. Aquí sí, con el comando al lado, porque un
documento de estado sin números es una opinión.

| Métrica | Objetivo | Hoy | Comando |
|---|---|---|---|
| `title=` nativo en `.tsx` | 0, por olas | **36** (eran 39 al corregir el escaneo). *2026-09-19: **0** en 0 ficheros, techo 0* | `restriccionTitleNativo` en `web/oxlint.config.ts` |
| Estilos inline en JSX | ratchet que solo baja | **94** (97 tras la fusión). *2026-09-25: **92** en 43 ficheros, techo 92. 2026-09-27: **76** en 38 ficheros, techo 76. 2026-12-01: **49** en 30 ficheros, con otra definición (sin las imágenes `next/og`, con `style={expr}`); ese día, **43** en 28 ficheros, con /detalle y `StatStrip` en clases, y **41** en 26 con el rail y el logo. 2026-12-02: **36** en 22, con los esqueletos y `--hitos`* | `python scripts/check_inline_styles.py` |
| Ortografía de la UI | 0 | **0** | `python scripts/check_ortografia_ui.py` |
| Operaciones de API opacas | 0 | **0** | `python scripts/check_openapi_contract.py` |
| Cobertura de fixtures de contrato | ≥ 80 % | **82 %** (31/38) | `python scripts/check_contract_fixtures.py` |
| Escaneos analíticos sin cota | 0 fuera de la allowlist | **0**, con 2 excepciones declaradas (8 hasta el 2026-09-18, 7 hasta el 2026-09-19, 6 → 2 el 2026-12-01) | `python scripts/check_analytics_unbounded.py` |
| Avisos de seguridad abiertos fuera de plazo | 0 | **0** — los 3 abiertos son fantasmas | `python scripts/check_security_alerts.py` |
| Cabezas Alembic | 1 | **1** (`v127_pursuit_attachments`). *2026-09-19: sigue siendo **1**, ahora `v138_notice_type_code` (leído de los `down_revision`, no con `alembic heads`)* | `alembic heads` |
| Suite unitaria de Python | verde | **3983 pasan, 0 fallan** (más los guardarraíles nuevos) | `pytest -m "unit and not slow"` |
| Typecheck de Python | limpio | **limpio** (929 ficheros) | `mypy .` |
| 5xx en el fuzzing de la API | 0 | **2 encontrados y corregidos** | job `API contract fuzzing` |
| Lint del frontend | 0 errores | **0** (7 avisos preexistentes) | `npm run lint` |
| Typecheck del frontend | limpio | **limpio** | `npm run typecheck` |
| Cobertura de `src/app/**` | piso medido | **35.06 / 30.15 / 30.74** (lines/funcs/branches), piso en 32/27/27 | `lcov` del job `frontend` |

Las que siguen sin poder medirse aquí —cobertura de `organo_id`, tamaño de la
imagen, duración de `test-integration`, `importe_tipo` nulo— necesitan Postgres o
el runner de CI, y están en la lista de bloqueos.

## El gate de cobertura del diff, ya cerrado

CI exige **≥ 80 % de cobertura sobre las líneas que la PR cambia**
(`diff-cover`, job `Tests (Postgres)`). En la tercera pasada iba al **65 %**:
1073 de 3127 líneas nuevas sin cubrir, con la suite de integración en verde
(6129 tests) y el resto de checks también.

Aquel reparto, y la conclusión que se sacó de él:

| Área | Líneas nuevas sin cubrir |
|---|---:|
| `db/repositories/**` | 378 |
| `api/routes/**` | 333 |
| `services/**` | 276 |
| `db/**` (resto) | 129 |
| otros | 25 |

Las 507 de repositorios y `db/` son SQL: en este repo se prueban contra
Postgres, y esta sesión no tiene ninguno. Escribirlas a ciegas es exactamente lo
que produjo los tres bugs que hubo que arreglar en esta misma pasada —una tabla
mal escrita, una columna inexistente y una dependencia sin llamar—, así que no
se hace.

Lo que sí se cubrió aquí, porque son decisiones y no consultas:

- `services/mi_baja.py` (C6.5): **0 % → 100 %**. Salió del stream sin un solo
  test; ahora fijan las cuatro cosas que el ítem pide —`base: sin_iva`, el `n`
  de cada segmento, que un segmento sin referencia de mercado salga igual, y
  que el tope corte por los de menos población—.
- `services/pursuit_attachments.py` (C6.3): **57.8 % → 79 %**, ejecutando el
  orden binario→fila, la limpieza del objeto huérfano cuando el pursuit no era
  de esa organización, y el rechazo sin bucket.
- `web/src/hooks/use-ajustes.ts` (C7.5): de 0 a ocho tests, que es lo que
  devolvió `src/hooks/**` por encima de su piso.

### La cuarta pasada: 65 % → 79 %, sin Postgres

~~**Para cerrarlo hace falta una sesión con Postgres.**~~ **La premisa era
falsa** (ver la cuarta pasada): «en este repo los tests de ruta levantan base»
vale para la fixture `client`, no para las rutas que este plan añadió, que son
envoltorios finos y se prueban con `dependency_overrides` y el servicio
inyectado. Con eso, y ejecutando los servicios que hasta ahora solo se
comprobaban por `inspect.getsource`, el gate pasa de **1073 líneas sin cubrir a
632** — del 65 % al **79 %**, medido por CI el 2026-09-08.

| Área | Sin cubrir (3.ª pasada) | Sin cubrir (4.ª) |
|---|---:|---:|
| `db/repositories/**` | 378 | 378 |
| `api/routes/**` | 333 | ~90 |
| `services/**` | 276 | ~35 |
| `db/**` (resto) | 129 | 129 |

Lo que **sigue** necesitando Postgres es lo que siempre lo necesitó: los
repositorios (378 líneas de SQL) y los `downgrade()` de las catorce migraciones,
que son la mayor parte de las 129 restantes de `db/**`. Escribir esos a ciegas
es lo que produjo los tres bugs de la tercera pasada, así que no se hace.

**Cerrado el 2026-09-08**: CI mide **622 líneas sin cubrir sobre 3127, el 80 %**,
y el job `Tests (Postgres)` pasa —6437 tests, 0 fallando—. El umbral son 625, así
que el margen es de tres líneas: quien añada código nuevo a este PR mire el
número antes de darlo por hecho.

## Lo que bloquea al resto

Cinco cosas, y ninguna es de código. Actualizado el 2026-09-08.

1. **Postgres.** Las migraciones v113–v127 no se han aplicado en ninguna sesión
   local; las aplicó en verde el job `schema-migrations-postgres` de CI. Todo lo
   que dependa de probar una migración o la suite de integración está bloqueado
   aquí: en esta máquina no hay Docker ni cluster local, y la única
   `DATABASE_URL` del entorno apunta a **producción**, que no se toca para correr
   tests que crean y borran schemas.

   `docs/database-schema.md` **sí** está al día, y por la misma vía que la
   cobertura del frontend: no hacía falta la base aquí, hacía falta la base en
   algún sitio. El job de CI que lo verifica imprime el diff completo entre lo
   commiteado y lo derivado de su Postgres ya migrado; aplicado, el documento
   queda en `v127_pursuit_attachments`. Editarlo a mano habría sido lo
   incorrecto —su cabecera dice «no editar a mano» y es el volcado de un
   catálogo, no una descripción—; aplicar el diff que produce el generador
   contra una base real no lo es.
2. **La aplicación corriendo.** C7.3 y C7.7 se verifican mirando la pantalla, y
   también las tres reglas axe que le quedan a C7.1 —contraste, regiones
   scrolleables y tamaño de target— que son la ola de UX/móvil. Sin API ni datos
   sembrados no hay pantalla.
   *Estado (2026-09-19):* las tres reglas axe de C7.1 ya no bloquean (ver su
   fila); de este punto queda C7.7, y la verificación visual de C7.3.

   Matiz que la cuarta pasada obliga a añadir: **no todo lo que parece necesitar
   pantalla la necesita**. El `nested-interactive` de C7.1 se resolvió leyendo el
   componente, y el E2E que lo verificaba se diagnosticó con el log de la API que
   CI ya publicaba. «Hace falta ver la aplicación» es cierto para lo visual —un
   contraste, un estado vacío— y se usaba también para lo que no lo era.
3. **Etiquetado humano.** C1.3 (30 pares), C5.1 (40 pliegos) y C5.8 (60 días de
   telemetría) piden dato que nadie ha producido todavía. C5.2 cuelga de C5.1:
   sin golden no hay forma de saber si unificar el selector empeora la ficha.
4. ~~**La cobertura del frontend, en esta máquina.**~~ **Resuelto por otra vía
   (2026-09-08).** El séptimo intento local murió como los seis anteriores, pero
   el número no tenía por qué salir de aquí: el job `frontend` de CI corre la
   cobertura entera y publica su `lcov` como artefacto. Descargado y agregado
   por subárbol da `src/app/**` en lines 35.06 / functions 30.15 / branches
   30.74, y la agregación se validó reproduciendo con el mismo método los
   69.32 / 61.21 de `src/hooks/**` que vitest había reportado en ese run.
   C7.2 queda cerrado. El `statements` de `src/app/**` sigue sin fijarse porque
   el `lcov` no lo lleva y derivarlo sería inventarlo — lo publicará vitest la
   primera vez que el umbral corra.
5. **O0.2 sin cerrar.** El Blueprint de Render no está vinculado al servicio: seis
   casillas sin marcar en la cabecera de `render.yaml`. C3.5 lo tiene como
   prerrequisito explícito.

Y una acción de un minuto que no es de código pero tampoco es un bloqueo:
**descartar los tres avisos fantasma** de la pestaña de seguridad (C2.5). El
triaje ya está hecho y publicado en `docs/SECURITY.md`.
