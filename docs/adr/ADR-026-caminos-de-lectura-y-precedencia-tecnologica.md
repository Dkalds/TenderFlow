---
id: ADR-026
title: "Caminos de lectura analítica y precedencia de la señal tecnológica"
status: accepted
date: 2026-09-03
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-023-computo-en-vivo-agregacion-sql]]"
  - "[[ADR-013-jerarquia-materializaciones-analiticas]]"
  - "[[ADR-017-camino-lectura-analitico]]"
  - "[[ADR-022-frontera-de-persistencia]]"
  - "[[ADR-024-services-biblioteca-no-frontera]]"
tags: [adr]
---

# ADR-026 — Caminos de lectura analítica y precedencia de la señal tecnológica

- **Estado:** aceptado
- **Fecha:** 2026-09-03
- **Supersede parcialmente:** [ADR-023](ADR-023-computo-en-vivo-agregacion-sql.md)
  (solo su diagrama de caminos de lectura, que quedó incompleto)
- **Relacionado:** [ADR-013](ADR-013-jerarquia-materializaciones-analiticas.md),
  [ADR-017](ADR-017-camino-lectura-analitico.md) (ambos ya superados),
  [ADR-022](ADR-022-frontera-de-persistencia.md),
  [ADR-024](ADR-024-services-biblioteca-no-frontera.md)

---

## Contexto

La revisión de arquitectura del 2026-09-02 encontró dos mapas equivocados, y
ambos tenían la misma consecuencia: alguien que lee la documentación para
decidir dónde tocar, toca donde no es.

**1. El diagrama canónico de caminos de lectura dibuja tres, y hay seis.**
ADR-023 §«camino canónico» describe `mat_clusters`, `kpi_snapshots` y el cómputo
en vivo. No menciona `licitaciones_canonicas`, la vista materializada que
alimenta toda la superficie pública indexable, creada en `v94` y redefinida en
`v98`. Un `grep` de `mv_licitaciones_canonicas` o `MATERIALIZED` sobre `docs/`
no devolvía nada. Es, además, el camino más frágil de los seis: su ausencia de
índice tumbó la superficie pública entera el 2026-08-28, y su contrato de
frescura (4 h) vivía **solo** en un comentario de
`db/repositories/publico.py`.

**2. La señal tecnológica tiene cinco productores y ninguna precedencia
escrita.** `licitaciones.tecnologia` —la columna que decide qué entra en el
universo publicable— la escriben **únicamente** los parsers, desde el regex de
`config/keywords.py`. El clasificador SAP, el multi-etiqueta, el etiquetado por
LLM y la señal extraída de pliegos escriben en un juego de columnas paralelo
(`ml_tecnologias`, `ml_proba_max`, `ml_tech_principal`). Consecuencia medible:
un expediente que el LLM etiqueta con confianza como tecnológico seguía fuera
del universo porque `tecnologia IS NULL`. Había precedencia documentada para las
columnas `ml_*` (en `scheduler/pipeline_runs.py`), pero era la del carril
sombra, no la del dato que gobierna la visibilidad.

---

## Decisión

### A. Los seis caminos de lectura, con su dueño y su contrato de frescura

| # | Camino | Implementación | Frescura | Cuándo usarlo |
|---|---|---|---|---|
| 1 | **SQL en vivo** | `db/repositories/aggregates/` → `services/analytics/*` → `/api/v1/analytics/*` | tiempo real | Por defecto. Cualquier agregado con filtros del usuario. |
| 2 | **SQL acotado + pandas** | `db/repositories/adjudicaciones.py::load_*` → `services/analytics/competitors.py` | tiempo real; sin filtros, por el camino 3 | **Solo** cuando la transformación no es expresable en SQL (resolución de identidad de empresa por componentes conexos). Obligatorio `LIMIT` en la query y alcance declarado en el resultado. |
| 3 | **Snapshot `kpi_snapshots`** | `scheduler/kpi_precompute.py` → `db/repositories/kpi_snapshots.py` y `services/precalculo.py` | por ejecución del cierre (≤ 4 h) y tras el scoring de ML; caduca a las 12 h y entonces se calcula en vivo | Lo que una pantalla enseña **sin filtros** y no depende de quién mira: el overview y, desde el 2026-12-26, las piezas de `scheduler/kpi_precompute.py::_filas_de_servicios` (Mercado, Competidores, Renovaciones, Precio, consolas de dato). Con cualquier filtro, camino 1 o 2. Es también la señal de frescura que lee `scheduler/healthcheck.py`. |
| 4 | ~~**Tabla materializada `mat_clusters`**~~ | Retirado el 2026-11-08 (ver addendum): ya no se calcula ni se sirve | — | — |
| 5 | **Vista materializada `licitaciones_canonicas`** | `v94` → `v98` → `v99`; refresco en `db/repositories/publico.py` | ≤ 4 h, vigilada por `canonicas_frescas` / `canonicas_tamano` en `ops_events` | **Toda** la superficie pública indexable: fichas, hubs, sitemap, portada. |
| 6 | ~~**DuckDB → Parquet**~~ | Retirado el 2026-12-27 (ver addendum): nunca llegó a exportar en producción | — | — |

**Regla que gobierna a los cuatro vivos:** una request HTTP usa 1, 2, 3 o 5.
Ningún camino nuevo se añade sin actualizar esta tabla.

**Consecuencia operativa que hay que recordar:** una vista materializada
**congela su consulta en el momento de crearse**; `REFRESH` no relee el código.
Por eso cualquier cambio del predicado que la define (`_publicable_sql`,
`universo_tecnologico_sql`) exige una **revisión Alembic nueva** que la
reconstruya, y la reconstrucción se hace construyendo la vista nueva al lado y
permutando con `DROP` + `RENAME` —milisegundos— en vez de tirarla y dejar la
superficie pública sin vista durante la reconstrucción.

### B. Precedencia de la señal tecnológica

Cuando varias fuentes opinan sobre la tecnología de un expediente, el orden es:

1. **Keyword** (`licitaciones.tecnologia`, escrito por los parsers desde
   `config/keywords.py`). Es la señal más conservadora y la única que existe en
   el momento de la ingesta.
2. **Modelo multi-etiqueta** (`ml_tecnologias`, `ml_proba_max`), por encima de
   su umbral de decisión.
3. **Etiquetado por LLM** (`licitacion_tecnologia_pliego`, `method='llm'`),
   fundido hacia `ml_tecnologias`.
4. **Señal extraída del pliego** (`licitacion_tecnologia_score`, por encima de
   `PLIEGO_TECH_MIN_SCORE`).

Reglas derivadas, todas ellas verificables en test:

- **El merge nunca borra** una tecnología ya predicha: solo añade. Una fuente
  posterior puede subir el score de una etiqueta, no retirarla.
- **`ml_*` pertenece al plano de ML**, no a la ingesta. El upsert las escribe en
  `INSERT` y no las sobreescribe en re-ingesta; de lo contrario cada pasada del
  scraper revierte el trabajo de los cuatro productores de arriba y hace falta
  un barrido de reparación tras cada pasada para deshacer el daño.
- **El universo publicable admite las cuatro señales**, no solo la primera
  (revisión `v99`). El criterio deja de ser «el regex encontró una palabra» y
  pasa a ser «alguna fuente con umbral declarado dice que esto es tecnología».
- Una tecnología presente en `ml_tecnologias` **sin fila de score** vale `0.0`,
  no es un error: las dos columnas viven en tablas distintas y nada garantiza
  que la primera esté contenida en la segunda.

### C. Un predicado, un dueño

Los predicados que definen el universo (`universo_tecnologico_sql`,
`TECHNOLOGY_OBSERVED_SQL`), la exclusión de duplicados
(`exclude_duplicados_sql`), la ventana de expediente abierto
(`shared/estados.py::abierta_sql`) y la clave canónica viven en **un solo
sitio** y se importan. No se copian.

El motivo no es estético. `db/sql_fragments.py` documenta que la cadena del
predicado de universo debe ser **byte-idéntica** para que Postgres use el índice
parcial de `v84`; una copia que normalice un espacio deja de usar el índice sin
que falle nada. Y una copia que se quede atrás produce lo que se midió el
2026-09-02: `kpi_snapshots` calculado sobre un universo más estrecho que el de
la superficie pública, es decir, dos respuestas distintas a la misma pregunta
según por qué endpoint entres.

Un test escanea el árbol y falla si el literal reaparece fuera de su dueño.

---

## Alternativas descartadas

- **Dejar que cada consumidor elija su universo.** Es el estado que produjo el
  desajuste; la flexibilidad no la pedía nadie.
- **Unificar los seis caminos en uno.** Tienen razones de existir distintas y
  medidas: el anti-join canónico agrupado costaba 9,1 s frente a ~200 s sin
  agrupar, y el clustering no cabe en una request. Lo que faltaba era el mapa,
  no la unificación.
- **Que el LLM escriba directamente `licitaciones.tecnologia`.** Mezcla la
  señal más barata de revertir con la columna que gobierna la visibilidad
  pública y el linaje de ingesta. El carril `ml_*` con precedencia declarada
  conserva la trazabilidad de quién dijo qué.

## Consecuencias

- La superficie pública crece al admitir señal de ML: **es el objetivo**, y hay
  que medir el delta contra BD real tras aplicar `v99`, no darlo por bueno.
- `kpi_snapshots` cambia de cifras al pasar al universo ancho. Es una corrección,
  no una regresión, pero se anuncia: series anteriores y posteriores no son
  comparables sin declararlo.
- Cualquier ADR futuro que añada un camino de lectura actualiza la tabla de §A
  en el mismo cambio.

---

## Addendum 2026-09-06 — Qué se hace con una republicación (D23)

Lo pedía el plan complementario (C4.2): `detect_republicaciones` marcaba
**siempre** `pending` y ADR-026 no decía qué hacer con esas filas, así que cada
superficie hacía una cosa distinta sin haberlo decidido.

### El hecho, medido

Un contrato reemitido produce varias filas: TED acuña un `publication-number`
por anuncio —uno por corrigendo, otro por la adjudicación— y el conector de
PSCP cae al `id` de la fila cuando el registro no trae `codi_expedient`.
`detect_republicaciones` las empareja por órgano + CPV4 + año-mes + título.

Antes de este addendum:

| Superficie | Qué hacía con una republicación |
|---|---|
| Superficie pública | La colapsaba, pero **por otro camino**: `fila_canonica_sql` agrupa por `clave_canonica_sql`, que es la misma clave que `republicacion_key`. Correcto por coincidencia, no por decisión. |
| Radar | La mostraba **N veces**: `scoring_candidates` no excluía ningún duplicado, ni siquiera los `confirmed`. |
| Analítica competitiva | La contaba (solo excluye `confirmed`), y así debe seguir. |
| Ficha de detalle | La servía sin decir que lo era. |

### La regla

**Presentación esconde; métrica cuenta; la ficha avisa.**

| Superficie | Regla | Implementación |
|---|---|---|
| Radar, listados | Esconde `pending` **y** `confirmed` | `exclude_duplicados_presentacion_sql` |
| Superficie pública | Colapsa por clave canónica | `fila_canonica_sql` (sin cambios) |
| Cuota, HHI, bajas | Esconde **solo** `confirmed` | `exclude_duplicados_sql` (sin cambios) |
| Ficha de detalle | La sirve **y lo dice** | `LicitacionDetail.republicacion_de` |

*Nota del 2026-10-17.* La fila «listados» tardó en cumplirse: el Radar aplicó la
regla desde este addendum, pero `GET /licitaciones` —paginado, cursor, export,
la rama de texto libre y el feed SSE— siguió enseñando las republicaciones hasta
esa fecha, y con las marcas de TED del 2026-09-24 el Radar escondía la copia del
DOUE que el listado aún mostraba. Desde entonces la exclusión la emite siempre
`LicitacionRepository._base_filters` (y la rama FTS, que monta su `WHERE` a
mano), y `build_licitaciones_where` la emite **solo con `presentacion=True`**,
que es como la piden las superficies que encabezan o abren una lista: el
overview y sus tarjetas, el Resumen, el calendario de vencimientos y el Radar
(que hasta entonces la añadía a mano). El snapshot de KPIs
(`db/repositories/kpi_snapshots.py`) y `count_total_activas` siguen la misma regla, de modo
que lista, KPIs, Radar y snapshot cuentan lo mismo. Las agregaciones de Mercado
—tendencias, geografía, órganos, tecnologías, CPV, forecast, tipos— y sus
drill-downs llaman al constructor sin el flag y siguen contando sobre el ámbito
entero: son la fila «métrica» de la tabla, y además leen de `idx_lic_analitica`
(v144) por Index Only Scan, cosa que el anti-join sobre `id_externo` —columna
que el índice no incluye— rompería. Las métricas competitivas (`mercado`,
`competitive`) no pasan por esos constructores y siguen con
`exclude_duplicados_sql`. Lo fijan `tests/test_listado_esconde_duplicados.py`
(Postgres) y `tests/test_republicaciones_regla.py` (quién pide qué).

*Nota del 2026-11-07.* Hasta esa fecha `detect_republicaciones` no corría en
producción: solo lo llamaban los tests. Las marcas `pending` venían de otros
detectores y la fila «listados» escondía únicamente esas; una reemisión sin otra
referencia (el aviso TED 622630-2026 de NASERTIC frente a su fila de PLACSP
agregadas) se enseñaba dos veces. Desde entonces corre en el cierre de cada
pasada de conector (`scraper/connectors/base.py`, `_post_ingestion`), antes del
dedupe por referencia. En una fuente sin cursor arranca en el inicio de la
pasada y no en el corpus entero, que habría encolado unas 9.300 marcas de golpe.

*Nota del 2026-12-25.* Desde `v199`, `idx_lic_analitica` incluye `id_externo`,
así que esconder duplicados ya no obliga a leer la tabla. La razón física de
arriba deja de valer; la regla no cambia, porque se apoya en la semántica
(«presentación esconde; métrica cuenta»).

*Nota del 2026-12-28.* La nota del 2026-10-17 no era cierta del todo: el P75 y
los plazos vivos del precálculo, la rama rápida de «para hoy» y los percentiles
de importe del Radar seguían contando las republicaciones, así que el Resumen
sin filtros daba una cifra que su listado no enseñaba. Desde esa fecha aplican
la misma exclusión; lo fija `tests/test_overview_snapshot_paridad.py`.

*Nota del 2026-12-28 (métricas).* Tampoco la fila «Cuota, HHI, bajas» se cumplía
entera: los indicadores de adjudicación del Resumen (HHI, oferta única, plazo
medio, pymes), la señal de competencia del Radar y las ofertas de la competencia
esperada contaban también los `confirmed`. Desde esa fecha los excluyen, y los
`pending` siguen contando. Lo mismo hacen los contratos y el importe por empresa
de `/empresas`, y con `v221` la vista `empresas_agregados` que los ordena.

### Por qué esta asimetría y no una regla única

Porque los dos errores no cuestan lo mismo.

- **Esconder de más en el Radar** cuesta que un expediente aparezca una vez en
  vez de tres. El original sigue publicado y la ficha del duplicado sigue
  respondiendo.
- **Esconder de más en una métrica competitiva** retira un contrato de la cuota
  de mercado de una empresa. Si el par resulta ser un falso positivo —dos lotes
  de un acuerdo marco comparten órgano, CPV4, mes y título con facilidad— la
  métrica queda mal para siempre y nadie se entera.

Esa diferencia es la razón por la que `detect_republicaciones` no puede marcar
`confirmed` y a la vez sí puede gobernar lo que se enseña. Dos preguntas
distintas, dos umbrales de evidencia distintos.

### Por qué la ficha no devuelve 404

Un enlace guardado, un resultado de Google o un favorito no pueden romperse
porque un job nocturno decidiera que esa fila es un duplicado —sobre todo
tratándose de `pending`, que por definición nadie ha confirmado—. La ficha
responde, y `republicacion_de` le da al usuario el id de la canónica para que
juzgue por sí mismo.

---

## Addendum 2026-09-18 — El resumen `ml_*` se deriva (T3, `v136`)

§B decía que el LLM y el pliego «se funden hacia `ml_tecnologias`». Desde
`v136_tecnologia_verdad_unica` ese «fundir» ya no es un `UPDATE`: todos los
productores escriben filas de `licitacion_tecnologia_score` y el trigger
`trg_lts_derivar_ml` deriva `ml_tecnologias`, `ml_tech_principal` y
`ml_proba_max` (predicha = `probabilidad >= threshold_aplicado`). La precedencia
de §B no cambia, y tampoco la regla «el merge nunca borra»: una etiqueta del
CSV sin fila de score se **adopta** con umbral igual a su score antes de que el
trigger pueda perderla.

`licitaciones.tecnologia` queda **fuera** de la derivación: es la señal 1 de
§B y no nace de esta tabla. Ni §A ni §C cambian — la columna que lee
`universo_tecnologico_sql` es la misma, así que la vista materializada no se
reconstruye.

**2027-01-02: por lotes se deriva una vez (`v244`).** El trigger recalcula el resumen por cada
fila: 21 veces por licitación en el clasificador. `tecnologia_pliego.guardar_scores` lo calla en
su transacción (`SET LOCAL app.lts_en_lote`) y llama a `lts_derivar_ml` con el lote entero. Quien
escriba la tabla de otra forma sigue teniendo el trigger.

**2027-01-01: lo que solo dice el pliego pesa menos en el resumen.** Un pliego largo nombra
varias tecnologías a score 1,0 y `ml_tech_principal` salía por orden alfabético en 255 de 587
licitaciones abiertas. Al fundirlas (`services.tech_signal._peso_en_el_resumen`), las palabras
del pliego y lo que cita la ficha entran entre `PLIEGO_TECH_MIN_SCORE` (0,5) y 0,7: el pliego
prueba que algo aparece, no que sea lo que se compra. Lo que el LLM leyó en el anuncio y lo que
ve el clasificador conservan su score, casi siempre mayor; si es menor, sigue ganando el pliego.
Cambia el orden de `ml_tecnologias`, la principal, `ml_proba_max` y lo que pasa el filtro
`min_proba_tech` de la API; no qué etiquetas hay. `licitacion_tecnologia_pliego.score` sigue
igual. Una fila ya fundida conserva su peso: el merge nunca lo baja, solo
`precompute_ml_tecnologias(force=True)`, y no en lo que confirmó una persona.

---

## Addendum 2026-09-24 — TED frente a la plataforma del comprador

### El hecho, medido

El mismo contrato salía dos veces: la fila de PLACSP (o PSCP) y la de TED que lo
republica en el DOUE. Ninguno de los dos detectores de D23 podía verlo:

- `detect_duplicates` empareja por expediente natural, y el de una fila TED es su
  `publication-number`, no el expediente del comprador.
- La clave de reemisión —y con ella `fila_canonica_sql` y la vista
  `licitaciones_canonicas`— compara el título, y el de TED se guardaba como
  «España – {etiqueta del CPV} – {título}». Ese prefijo lo compone TED, no el
  comprador: estaba en el 100 % de 300 avisos medidos.

Medido el 2026-09-24 sobre los 99 expedientes de PLACSP del 2026-09-08 que se
publicaron también en el DOUE: el BT-22 del aviso TED es el `ContractFolderID` de
PLACSP en 98 de ellos, pero BT-22 **no es único** («01/2026» lo comparten decenas
de órganos). El `idEvl` del deeplink de PLACSP sí lo es: en los 157 pares que lo
traían, cada discrepancia de `idEvl` era un falso positivo de BT-22.

### La regla

| Referencia que publica el aviso TED | Condición | Marca |
|---|---|---|
| `idEvl` del deeplink de PLACSP (BT-15) | basta | `confirmed` |
| BT-22 = expediente natural de otra fuente | y mismo órgano **o** mismo título | `confirmed` |
| BT-22 solo | — | ninguna |

En esos pares **la canónica es siempre la otra fuente** —PLACSP antes que las
demás, contando `bulk_YYYYMM` como PLACSP—: TED republica, no origina, y lo hace
con menos detalle (sin lotes ni pliegos). Es `confirmed` y no `pending` porque la
evidencia es un identificador y no una clave heurística, y porque el aviso de
adjudicación de TED trae su propia adjudicación: sin la marca, la cuota de
mercado contaba el contrato dos veces.

La canónica tiene que seguir visible: solo es candidata una fila publicable y
sin marca previa de duplicado, para que esconder la de TED no se lleve nunca el
contrato entero ni cierre un ciclo de dos filas escondiéndose mutuamente.

Implementación: `services.dedupe.detect_duplicados_por_referencia`, alimentado por
`TedConnector.referencias_cruzadas()` desde `scraper/connectors/base.py`.

### Lo que queda fuera

- **El orden de la vista canónica.** `_criterios_canonicos_sql`, congelado en
  `v102`, era «`fuente = 'placsp'` primero, luego la más antigua»: un par sin
  referencia explícita que colapsara por clave podía elegir la fila TED si era
  la más antigua, y `bulk_YYYYMM` no contaba como PLACSP. **Resuelto en `v157`
  (2026-10-23)**: el primer criterio pasa a ser `rango_de_fuente_sql` (PLACSP
  con el bulk → resto → TED), el mismo que esta regla aplica por referencia, y
  su gemelo `services.dedupe._rango_canonico` cambia con él. Medido ese día en
  producción antes de aplicar: 32 de 40.545 contratos publicables cambian de
  fila canónica (29 de TED a PLACSP; 3 entre dos filas de PLACSP).
- **BT-22 y el `idEvl` no son columnas.** El emparejamiento ocurre mientras el
  conector re-lee su ventana de 14 días; pasada la ventana, un backfill
  (`python -m scraper.connectors.ted --desde YYYYMMDD`) re-lee y empareja.
- **La ficha pública de la fila TED marcada responde 404**, porque su predicado
  (`_publicable_sql`) excluye los duplicados `confirmed`. Es la regla que ya
  regía para cualquier duplicado confirmado; una redirección 301 a la canónica
  conservaría mejor lo ya indexado.

## Addendum 2026-10-31 — El universo del producto suma lo que entra por su CPV

### El hecho, medido

Desde 2026-09 la ingesta guarda un aviso aunque el título no case con el
diccionario si su CPV es de una división del universo (48 y 72; la 32 desde el
2026-10-30), y lo marca `inclusion_reason = 'cpv_ti_universe'`. Ninguna de las
cuatro señales de B lo admitía: sin `tecnologia` ni `ml_tecnologias`, una fila
de PSCP (`pscp_observed`) quedaba fuera de todo. Y el listado ni siquiera usaba
`universo_tecnologico_sql`: exigía `tecnologia` informada. Medido en producción
el 2026-10-31 sobre las filas publicadas desde 2025: el listado enseñaba 15.359
de 67.572, la superficie pública admitía 39.668, y de las 13.079 de la CPV 32
eran 528 y 7.311.

### La regla

Un quinto camino de entrada, en su propio predicado y con un solo dueño (C):
`universo_producto_sql` = `universo_tecnologico_sql` **o** `inclusion_reason =
'cpv_ti_universe'`. Lo usan el listado, la búsqueda de texto y el calendario de
vencimientos (PR #614) y, desde `v168`, la vista `licitaciones_canonicas`
(superficie pública, sitemap y hubs), los KPIs del radar (`db/kpi_precompute.py`)
y la cobertura. Las filas publicables (sustancia y sin duplicado confirmado)
pasan de 51.324 a 107.047, 16.567 de ellas por la CPV 32.

`universo_tecnologico_sql` sigue existiendo con su significado: «alguna señal
dice que esto es tecnología». La población del clasificador y las métricas que
usan `technology_observed_sql` no cambian.

### Lo que queda fuera

- **La etiqueta.** Una fila que entra solo por su CPV no tiene tecnología que
  enseñar; el listado pinta la del clasificador como estimada si la hay, y si
  no, una raya junto al CPV de la propia fila.
- **El ruido de la división 32.** Trae cámaras y megafonía, que es justo lo que
  `CPV_PREFIXES_TI` deja fuera de la corroboración de keywords. El filtro de
  tecnología del listado sigue sirviendo a quien solo quiera lo etiquetado.

## Addendum 2026-11-08 — `mat_clusters` deja de calcularse

El camino 4 no tenía lector: `AggregateRepository.load_mat_clusters` ya no
existía y ninguna request, informe ni modelo leía la tabla. Lo único que la
exponía era el catálogo MCP, que servía a `consultar_sql` unos clústeres que
nadie usaba para decidir. El cierre pagaba aun así un KMeans por ejecución.

- `scheduler/aggregates_precompute.py` ya no la recalcula; el paso refresca
  `licitaciones_canonicas` y las tasas de anulación por órgano.
- La tabla queda **congelada** y **oculta** en el catálogo MCP
  (`mcp_server/catalogo.py`), para que nadie lea clústeres viejos como vigentes.
- Borrarla es una migración aparte, reversible, cuando se confirme que no
  vuelve a hacer falta. Hasta entonces la regla de §A sigue valiendo: son cinco
  caminos vivos, y uno nuevo no se añade sin actualizar la tabla.

## Addendum 2026-12-26 — Los `pending` se deciden solos

### El hecho, medido

1.365 pares en `pending` y cuatro decididos por una persona desde que existe la
cola. Un par sin decidir está escondido de los listados y cuenta en las métricas:
la peor combinación, si resulta ser un falso positivo.

### La regla

El paso `duplicados_revision` del cierre (`services/dedupe_revision.py`) compara lo
que publican las dos filas. **Dos señales independientes** (expediente, importe en
la misma base, adjudicatario, fecha límite y, si la clave no los usó ya, título,
CPV y fecha de publicación; entre dos plataformas distintas, el CPV y la fecha
cuentan siempre) **y ninguna contradicción** confirman. Una
contradicción (otro expediente, otro adjudicatario, otro importe, un
relanzamiento) descarta. Sin datos bastantes también se descarta, con la regla
`sin_evidencia`: esconder una licitación cuesta más que repetirla.

- Cada decisión queda como `resolved_by = 'auto:<regla>'` y se vuelve a evaluar
  cuando la fuente relee alguna de las dos filas.
- Si la única adjudicación está en la fila que se escondería, el par no se confirma:
  se queda `pending` con la regla `adjudicada_solo_la_duplicada`, porque
  `confirmed` la sacaría de cuota y competidores y nada la traslada a la canónica.
  Se confirma cuando la fuente de la canónica la publica.
- Un par TED separado con `sin_evidencia` sigue sin contar dos veces el vencimiento
  en Renovaciones si repite adjudicatario (`exclude_ted_pendiente_sql`).
- Lo que decidió una persona no lo toca ninguna regla. En Administración › Datos
  se llega a cualquier decisión (búsqueda, filtro y páginas), se ve su motivo y se
  cambia.
- Una referencia explícita (`idEvl`, BT-22) sigue promoviendo un par que una regla
  descartó, porque se descartó sin verla.
- `detect_republicaciones` sigue sin poder marcar `confirmed`: lo que confirma son
  señales que la clave no mira.

Sobre la cola de ese día, unos 290 pares pasan de dos señales (una veintena espera a
la adjudicación de la canónica) y unos 1.070 se separan. Los
confirmados salen también de las métricas; los separados vuelven a los listados.
Las cifras por fuente están en el docstring del módulo. `DEDUPE_REVISION_BUDGET_S`
acota la pasada (60 s) y a 0 la apaga.

## Addendum 2026-12-27 — se retira el export a Parquet

El camino 6 no exportaba. `duckdb` y `pyarrow` no están en ningún
`requirements*.txt` ni los instala ningún workflow o imagen, así que el paso
`analytics_export` del cierre contaba filas, escribía un `_manifest.json` en el
disco del runner y terminaba en verde. Tampoco había quien leyera ese fichero.

- Se borran `db/analytics.py`, `shared/parquet_manifest.py`, el paso
  `analytics_export`, `kpi_precompute --export-parquet` y el extra `[analytics]`.
- Los KPI que calcula `scheduler/kpi_precompute.py` no cambian: son el camino 3.
- Queda sin efecto la regla 4 de
  [ADR-017](ADR-017-camino-lectura-analitico.md), que
  [ADR-023](ADR-023-computo-en-vivo-agregacion-sql.md) mantenía, y el
  RFC-086 pasa a obsoleto. Lo
  que se aplica es la regla 2 de ADR-017: sin consumidor no se materializa.
- Son cuatro caminos vivos: 1, 2, 3 y 5.

## Addendum 2026-12-28 — se borra `mat_clusters`

Es la migración que dejaba pendiente el addendum del 2026-11-08. En producción
nadie la lee desde el 2026-11-09 (`pg_stat_user_tables`) y ningún otro objeto de
la base depende de ella.

- `v220` la borra con sus filas (unas 22.500, derivadas y congeladas). El
  `downgrade` la recrea vacía: no hay código que la vuelva a llenar.
- No lleva RFC: las filas se calculaban a partir de `licitaciones`, así que con
  ellas no se pierde ningún dato de origen ni de usuario.
- Sale del catálogo MCP. Los caminos vivos no cambian.

## Addendum 2026-12-30 — una convocatoria TED rectificada es la última versión

TED publica cada rectificación como un anuncio entero con otro número. La clave de
reemisión de D23 solo juntaba las del mismo mes, y se quedaba con la **más antigua**.
Medido ese día con la consulta del conector: 245 procedimientos con más de una
convocatoria desde junio, y en `licitaciones_unicas` la selección de factorías de
inteligencia artificial de EuroHPC (10.000 M€) contaba tres veces.

- La referencia es BT-04 (`procedure-identifier`), que comparten todas las versiones.
  En 2 de los 245 cambia el título o el órgano, así que comparar textos no basta.
- **La canónica es la última publicada**, al revés que en D23: es la que trae el
  plazo y el importe vigentes. Si alguna versión ya está detrás del expediente de
  otra fuente, todas van detrás de él.
- Las anteriores quedan `confirmed`, y con cada rectificación cambian de canónica.
  Un procedimiento en el que una persona ya decidió sobre dos versiones se queda como
  está, y también si la última no se publica (sin importe ni descripción) y otra sí.
- Cuando la vigente se empareja más tarde con otra fuente, las anteriores van con ella.
- Solo convocatorias. El aviso de adjudicación comparte BT-04 y no se marca: trae
  sus propias adjudicaciones.
- La ficha pública de una versión sustituida responde 404, como la de cualquier
  duplicado `confirmed`. La vista de canónicas ya los excluye: no hay migración.
  Una oportunidad abierta sobre ella pasa a leer los pliegos y la ficha de la vigente,
  y se queda sin hitos hasta que se extraiga esa ficha.
- El reproceso no va por la reparación protegida de [ADR-043](ADR-043-reparaciones-sin-ok-previo.md):
  solo escribe marcas deducidas de BT-04, sin tocar ni borrar licitaciones.
- BT-04 sigue sin guardarse. La pasada pide a la API las versiones de los
  procedimientos que acaba de leer, y el reproceso `rectificaciones-ted` recorre una
  vez lo que ya estaba en la base.

Implementación: `services.dedupe.emparejar_rectificaciones_ted` y
`TedConnector.emparejar_rectificaciones`.

## Addendum 2026-12-31 — Las cifras de un órgano salen de lo que enseña el producto

Cuentas y sus avisos contaban con `technology_observed_sql`, para no sumar el censo
catalán entero que guardaba PSCP. Ese censo ya se purgó: de las 90.529 filas de
`pscp_observed`, todas menos una entran hoy en `universo_producto_sql`. El filtro
estrecho solo servía ya para que un órgano catalán dijera una cifra en el listado y
otra, menor, en su cuenta.

- `universo_organos_sql` es el universo de la lista de órganos, la ficha, el resumen y
  los avisos: `universo_producto_sql` sin el estado `AGR`.
- `AGR` queda fuera porque son listas de contratos ya celebrados (69.701 filas), no
  licitaciones: con ellas, nueve de los diez órganos que más publican serían catalanes,
  y el primero, la CCMA, con 4.608 de sus 5.163 filas en ese estado.
- **Efecto:** quien sigue a un órgano catalán ve más licitaciones y recibe avisos de
  sus publicaciones, que antes no le llegaban.

## Addendum 2026-12-31 — Renovaciones usa ese mismo universo

`CON_FECHA_FIN_SQL`, el filtro del listado de Renovaciones, sus totales, la agenda y sus
avisos, exigía `technology_observed`: ningún contrato de la PSCP salía, tuviera o no
fecha de fin. Era el resto del filtro que el addendum anterior quitó a órganos y cuentas.

- Pasa a `universo_organos_sql`. `AGR` queda fuera también aquí: son listas de
  contratos menores, sin licitación detrás que vaya a repetirse, y sus 1.878 contratos
  con fecha de fin por venir serían más del doble que los otros 789 de la PSCP.
- Entra también lo demás que enseña el listado (RSS de Galicia y Euskadi, empresas
  vigiladas con etiqueta): hoy, un contrato.
- **Efecto:** a un año, de 6.720 a 7.155 contratos. Con la fecha que añade
  `relectura-pscp` entrarán unos 1.900 más.
- **Avisos:** los de segmento van agrupados, uno por regla cada siete días como mucho,
  y los de una empresa vigilada van en un correo por persona. Ese correo cuenta lo que
  cruza los 90 días y las adjudicaciones recién vistas, y la relectura hace pasar por
  recién vistas las que reciben su lote por primera vez. Lo demás que ya estaba dentro
  de los 90 días entra sin avisar.
- **Coste:** el predicado repite la exclusión de `AGR` como rangos de `estado` para
  entrar por `idx_estado`. La consulta de un año tarda 585 ms en producción (711 antes);
  sin los rangos, 892.

## Addendum 2026-12-31 — Un aviso TED casa también por su valor estimado

Medido ese día: de las 331 convocatorias TED abiertas, 42 no enseñaban ningún pliego y
35 no tenían pareja. Al menos seis ya estaban en la base por su plataforma, con otro
número: Galicia publica `PcPG/2026/829809` y en el DOUE `AMT-2027-0020`; los hospitales
de Madrid, `PA SUM 47/2025 (A/SUM-045308/2025)`; Navarra no pone número en el aviso.

Amplía la regla del addendum del 2026-09-24, cuando ni el `idEvl`, ni BT-04 ni BT-22
encuentran pareja. El mismo valor estimado, redondeado al euro, y entre 45 días antes y
30 después del aviso, más una de estas tres pruebas, es `confirmed`:

- El número de uno aparece dentro del número o del título del otro. Dos números sueltos
  («01/2026») no cuentan.
- El mismo título, salvo que se conozcan los dos plazos y difieran, y el órgano también.
- Si el aviso no trae número, el mismo órgano y el mismo plazo.

Un aviso abierto no se esconde detrás de una fila cerrada con otro plazo: suele ser su
relanzamiento. Con dos candidatas válidas no se elige ninguna. El valor solo no basta: de
80 parejas con una única fila de su mismo valor, revisadas una a una, 8 eran otro
contrato. La regla recupera 57 de las 72 buenas mientras la gemela sigue abierta, y
ninguna de las 8 malas.

**No es definitiva.** Es la referencia más débil: cada pasada vuelve a mirar los avisos
abiertos emparejados así, y si llega una fila con su `idEvl`, BT-04 o BT-22, esa pasa a
ser la canónica. Si la pareja deja de cumplir las pruebas (se anula, o cambia de plazo)
con el aviso aún en plazo, la marca se retira y el aviso vuelve a verse. Las
rectificaciones de un mismo procedimiento siguen a la pareja por valor de la última
versión, nunca a la de una anterior. Tampoco levanta el rechazo de ese mismo par ni toca
lo que decidió una persona.

Implementación: `services.dedupe._gemela_por_valor` y
`db.repositories.dedupe.CLAVE_POR_VALOR`.

## Addendum 2026-12-31 — Entre dos fuentes, la clave propone y las señales confirman

El nombre del órgano se repite entre entidades («Alcaldía», «Junta de Gobierno») y el
número del expediente lo pone cada una. Por eso la clave de `detect_duplicates` propone el
par, y confirmarlo exige una señal del contrato.

- Entre varias candidatas con el mismo órgano y expediente, la marca va a la que comparte más
  señales del contrato, aunque llegue después de otra que se rechazó. Lo que decidió una
  persona no cambia.
- La marca nace siempre `pending`. La decide la regla del addendum del 2026-12-26, que
  corre también justo después del dedupe de cada conector: el contrato que llega por dos
  fuentes queda confirmado en ese mismo cierre y las métricas no lo cuentan dos veces.
- Con la clave del expediente, una de las dos señales tiene que ser del contrato: título,
  importe, fecha límite o adjudicatario. El CPV y el día de publicación no bastan entre sí.
- Dos filas de PLACSP (`placsp` y `bulk_*`) con identificadores de órgano distintos son
  expedientes distintos ([ADR-038](ADR-038-clave-de-placsp-acotada-por-organo.md)). No vale
  para las agregadas, que identifican al órgano con otro código.
- **Efecto sobre lo legítimo:** de los 600 pares PSCP↔agregadas confirmados que se midieron
  el 2026-12-26, 595 tienen tres señales o más, y tres incluyen siempre una del contrato.
  Uno cuya única adjudicación está en la fila que se escondería pasa a esperar en
  `pending`, como ya hacían los demás.
- Con `DEDUPE_REVISION_BUDGET_S=0` estos pares esperan a una persona, y mientras tanto
  cuentan dos veces en las métricas.

## Addendum 2027-01-01 — Competencia cuenta con un solo universo, sin listas de menores

El ranking de competidores no filtraba por universo y el análisis de una empresa exigía
`technology_observed`. Con el rediseño las dos cifras se leen seguidas y no cuadraban: en
2026, para SAP, Microsoft, ciberseguridad y nube, el resumen de Orange decía 69 contratos
y su análisis, 41.

- `universo_competencia_sql` es el universo de las dos pantallas: `universo_organos_sql`
  sin los contratos menores de PLACSP, que el ranking ya quitaba.
- `AGR` queda fuera por lo mismo que en los dos addendums anteriores sobre este universo:
  son los contratos menores de la PSCP, con una mediana de unos 1.000 €. Eran 12.433 de las
  33.070 adjudicaciones de 2026, y 37 de las 39 de la cuarta empresa con más contratos.
- **Efecto:** Orange tiene 48 contratos en las dos. El análisis suma los de la PSCP que no
  son menores; la posición en el mercado y la cuota se calculan sobre ese mismo total.
- Siguen sin cuadrar en dos casos. El ranking cuenta las adjudicaciones sin enlazar al
  maestro y el análisis no: eran 4 de las 33.070 de 2026. Y el ranking admite filtrar por
  estado; el análisis, no.
- La clave `technology_observed` del servicio se conserva: nombra este universo, no la
  columna `analysis_universe`.
- Cambian con él otros dos consumidores. El perfil que se propone a una organización
  (`services/perfil/propuesta.py`) suma los contratos de la PSCP que no son menores, y los
  socios para una UTE (`/competitive/partners`) salen de este universo.
- **Coste:** la posición en el mercado con un periodo y sin tecnología pasa de 0,3 a unos
  3 s en producción, porque recorre `licitaciones` entera. Con tecnologías tarda 0,2 s, y
  sin filtros sale precalculada.
- La pestaña UTE queda fuera: cuenta todo lo adjudicado menos los menores de PLACSP.
- `cuota_mercado`, `concentracion_hhi` y las bajas por segmento siguen con el predicado
  estrecho. La pantalla anterior al rediseño las enseña junto al ranking; la nueva, no.
- La comunidad del ranking pasa a ser la del contrato. `adjudicaciones.ccaa` es la sede de
  quien gana: filtrar por Andalucía daba las empresas andaluzas, no quién gana allí. Vale
  también para `/competitive/partners`; la pestaña UTE sigue filtrando por la sede.

## Addendum 2027-01-02 — Un CPV principal de otro sector pesa más que una palabra

Los dos mayores adjudicatarios de 2026 eran Airbus Defence and Space (1.438 M€) y Airbus
Helicopters (830 M€): «desarrollo evolutivo de plataformas aéreas» casa con una keyword
firme, y una firme bastaba con cualquier CPV. TED dejaba entrar además todo aviso con un
CPV 48/72/32 en cualquier posición: los autobuses de Santiago (119 M€).

- `es_de_otro_sector` (`scraper/puerta_tecnologica.py`) descarta el aviso cuyo CPV
  **principal** es de una división ajena (`CPV_PREFIXES_OTRO_SECTOR`), salvo que el título
  (en TED, también la descripción) diga que se compra informática. Lo dicen la palabra
  «software», «programari» o «SW», aunque no sea una keyword; un trabajo en SAP
  («implantación de SAP», no «Cod SAP 17301001»); y cualquier keyword que no sea ambigua ni
  nombre otra cosa con ese CPV. Esas últimas están en `_NOMBRAN_OTRA_COSA`: el «sistema de
  almacenamiento» es de combustible y el centro de datos se climatiza con cualquiera de
  estos CPV; la ciberseguridad es un edificio en una obra y lo asegurado en un seguro; los
  equipos informáticos se mudan en un transporte. Ante la duda, no se descarta. Que esta
  regla no lo descarte no lo admite: en PLACSP, un aviso que solo dice «software» y no lleva
  ningún CPV de TI sigue sin pasar la puerta tecnológica, porque no es una keyword.
- Las divisiones mixtas no están en la lista: 30 a 32, 33 salvo la 336, 35, 38, 44, 50 en
  parte, 51, 635, 64, 71, 73, 75, 79, 80, 92 y 98.
- Lo preguntan PLACSP, sus agregadas y consultas, y TED. PSCP y los contratos menores no:
  allí el CPV no es fiable.
- **En PLACSP y sus consultas basta con que otro CPV del proyecto sea 48 o 72.** La fila solo
  guarda el principal, así que entra con `inclusion_reason = 'otro_cpv_ti'` y el reproceso lo
  respeta. En TED no: su consulta pide justo esos CPV, y los lleva casi cualquier aviso.
  Volverían 192 de los 267 que salen, con los autobuses y la zona azul de Zaragoza (949 M€).
  El principal es el primero de la lista en 276 de 276 avisos preguntados a su API.
- **Si TED y PLACSP no dicen el mismo CPV, manda el de TED.** El expediente de un aviso TED
  que no es de otro sector entra y se queda aunque su propio CPV lo sea: el aviso está
  escondido detrás y sin él no quedaría ninguno de los dos. Vale para cualquier fila del
  radar escondida detrás de otra, sea de TED, de Euskadi o de otro perfil. Si los dos son de
  otro sector, fuera los dos, aunque el expediente hubiera entrado por `referencia_ted`. Si
  solo lo es el aviso y el expediente ya está en el radar, se quedan los dos: el que entró
  por su aviso solo se refresca mientras este siga.
- **Lo que una persona tiene entre manos no sale:** lo que se sigue, lo que es una
  oportunidad, lo que ya se le notificó a un cliente y lo que alguien revisó como
  tecnología. Fuera del radar dejaría de actualizarse sin avisar. Tampoco sale el aviso TED
  escondido detrás ni, en TED, otra versión de la misma convocatoria (BT-04): cada
  rectificación llega con otro número. La ingesta lo pregunta solo cuando la regla va a
  descartar, y si no puede saberlo el aviso va a la DLQ. Los contratos de los órganos de una
  cuenta (`cuenta_organos`) no se protegen: lo de otro sector sale también para ella.
- Lo guardado sale del radar con el reproceso protegido `otro-sector`, sin borrarse, con
  `analysis_universe = 'cpv_otro_sector'`: ensayo la primera noche y el resto la segunda.
  Son como mucho 738 filas y 4.309 M€. Es lo medido en producción con la regla anterior, que
  salvaba menos, y sin restar lo que alguien tiene entre manos; con la actual no se ha
  medido. Lo de PLACSP que lleve otro CPV 48 o 72 sale también, porque no consta, y vuelve
  cuando la fuente lo publique de nuevo.
- **Efecto sobre lo legítimo:** se pierden sobre todo una plataforma tarifaria de 4 M€, una
  de reservas y CRM de 0,35 M€, cuyos títulos no llevan ninguna keyword firme, y el
  mantenimiento de los CPD, que casi siempre es de climatización o SAI. A cambio se queda
  ruido: teleconsultas médicas, TPV con «sede electrónica», obras con cableado dentro (la
  Escuela Judicial, 5,6 M€) y compras de organismos con «inteligencia artificial» o
  «ciberseguridad» en el nombre.
- No cubre los transformadores y celdas que entran por «GIS» (subestaciones aisladas en
  gas) con un CPV de la división 31: dos contratos, 10,4 M€.

## Addendum 2027-01-02 — El mismo contrato en varios perfiles de PLACSP cuenta una vez

Cada compra que pasa por la central de contratación del Estado sale en PLACSP dos veces: en
el perfil de la central, con un expediente `CEA…` propio, y en el del organismo que la paga.
Y cuando un órgano sustituye a otro, sus expedientes vivos salen en los dos. La clave de
PLACSP va acotada por órgano ([ADR-038](ADR-038-clave-de-placsp-acotada-por-organo.md)), así
que ningún detector los juntaba.

- `detect_contratos_en_varios_perfiles` exige la adjudicación entera igual (los mismos NIF,
  importes al céntimo y fechas, sin que falte ninguno), el mismo presupuesto base y la
  misma división CPV. Y
  además una razón para que salga en dos perfiles: el mismo número de expediente, o que uno
  sea la central. Sin esa razón son contratos distintos: tres casinos del mismo grupo
  adjudican el mismo día tres contratos idénticos.
- Con dos compras iguales el mismo día en la central no se marca ninguna: no se sabe cuál
  es cuál. Si la segunda llega después de emparejar la primera, se marca solo la primera.
  El 2027-01-02 no había ningún caso.
- La canónica es la del organismo que compra. Marca `confirmed` sin pasar por la cola,
  que rechaza dos filas de PLACSP con órgano distinto. El aviso TED que enlace por `idEvl`
  el perfil escondido va también a la canónica.
- **Medido el 2027-01-02:** 299 contratos, 305 filas de más y 297 M€ contados de más, 260
  de ellos en 2026. Se leyeron unas 130 parejas, empezando por las de título menos
  parecido y las de más importe, y ninguna era de dos contratos.
- No ve los que difieren en la fecha o en un céntimo, ni los del mismo órgano.
