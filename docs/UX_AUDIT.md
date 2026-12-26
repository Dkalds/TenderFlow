# Auditoría UX/UI del frontend

Revisión crítica de `web/` (Next.js 16, App Router) hecha el 2026-08-01, repasada
el 2026-08-27. Prioriza por daño al usuario, no por esfuerzo. La **Ola 1** ya está
implementada; el resto está priorizado abajo y replicado en
[IMPROVEMENT_BACKLOG.md](IMPROVEMENT_BACKLOG.md).

**Alcance, y una corrección de 2026-09-03.** Hasta esa fecha este documento decía
auditar `web/` entero y sólo miraba la consola autenticada: los cinco problemas
estructurales, las tres olas y el continuo son todos del dashboard. La superficie
pública —la portada, los índices, las fichas y las páginas de evidencia— no había
pasado nunca por aquí, pese a ser lo único que ve alguien que no ha entrado. Su
revisión está al final, en «Superficie pública». Detrás va la tercera, del
2026-09-26, que no mira el flujo sino el aspecto: «Aspecto de plantilla en la
consola».

**Tamaño, medido el 2026-08-27:** 43 `page.tsx` y **57.438 líneas** de TS/TSX en
`web/src` excluyendo `src/generated/api.d.ts` (14.109 líneas más, generadas por
codegen: contarlas infla el número sin que nadie las escriba). El árbol de
navegación son **14 espacios de consola** (`lib/console-spaces.ts`), que absorben
como `?vista=` las rutas heredadas.

> Este documento ha citado tres juegos de cifras distintos —"28 rutas / ~27k LOC",
> luego "33 rutas / ~44,7k"— sin decir nunca qué se contaba. De ahí la nota de
> arriba: **una cifra sin su denominador envejece mal y no se puede reproducir**.
> Si una cifra no se puede volver a medir con un comando, se retira en vez de
> arrastrarla; es lo mismo que esta auditoría le exige al producto.

Documentos hermanos, que esta auditoría no repite:
[frontend-data-invariants.md](frontend-data-invariants.md) (ADR-014) y
[frontend-motion.md](frontend-motion.md).

---

## Punto de partida

La disciplina técnica del frontend está por encima de la media y está
documentada: tokens de diseño en `web/src/app/globals.css`, un manual de
movimiento con presupuestos de duración reales, invariantes de integridad
analítica **bloqueantes en CI**, `eslint-plugin-jsx-a11y` en `error`, overlays
sobre Radix con focus trap, y un registro único del árbol de navegación con un
contrato por página de qué filtros aplica de verdad.

El problema, **cuando se escribió esta auditoría**, no era falta de rigor: era
que el producto estaba a mitad de una migración de modelo mental y esa costura se
veía. El comentario de entonces en `lib/navigation.ts` lo decía —*"Legacy
analytical routes stay in SECTIONS beneath Mercado … during the gradual
migration"*— y mientras tanto convivían dos arquitecturas de información, dos
lenguajes visuales de página y varias fuentes de verdad para el mismo dato.

**Esa migración terminó el 2026-08-03** (punto 2 de abajo): hoy hay un solo
registro, `lib/console-spaces.ts`, y `lib/navigation.ts` queda como catálogo de
páginas y contratos de filtros. El diagnóstico de esta sección se conserva porque
explica de dónde vienen los cinco problemas de abajo, no porque siga vigente.

Eso importa más aquí que en otro producto: TenderFlow vende **confianza en el
dato**. Cada incoherencia de formato o de etiquetado se cobra en credibilidad,
no solo en estética.

---

## Los cinco problemas estructurales

Severidad: **P0** rompe una promesa del producto · **P1** daño diario ·
**P2** fricción acumulada.

### 1 · El Radar prometía una priorización que no existía — **P0** ✅ resuelto en Ola 1

Página insignia del modelo nuevo, con tres defectos encadenados.

`hooks/use-radar.ts` pedía `/api/v1/licitaciones?limit=24&sort=fecha_publicacion`
y decoraba cada fila con su score sin reordenar. Los items se renderizaban **en
orden cronológico**, mientras el `<h1>` decía *"Qué merece atención ahora."*,
cada tarjeta abría con un badge `Score N` y la descripción en `navigation.ts`
prometía *"señales priorizadas"*. Es el anti-patrón 1 de
[frontend-data-invariants.md](frontend-data-invariants.md) en su forma más sutil:
no se fabricaba el número, se fabricaba **el orden**.

Además el score llegaba después del primer render (la query de scoring estaba
`enabled` tras resolver el listado) y el hueco se rellenaba con `"Nueva señal"`,
que se lee como una categoría del dato y no como "todavía no lo sé".

Y el descarte vivía en `React.useState`: **no hay endpoint de dismiss en el
backend** (verificado: cero coincidencias en `api/`, `services/`, `db/`). El
usuario triaba 24 señales, recargaba, y volvían las 24. Ni siquiera llegaba a
`localStorage`, que el propio invariante 2 ya considera insuficiente.

**Hecho:** orden por el score del backend (los no puntuados al final), badge en
skeleton mientras el ranking está en vuelo, alcance declarado en la UI,
descarte con *undo* por ítem y copy que dice que es de sesión, y los
expedientes en estado terminal (RES/ADJ/ANUL) fuera de la bandeja vía
`solo_abiertas` en `GET /licitaciones` — el corte se aplica en backend para no
encoger las 24 filas que la página promete.

**Cerrado del todo (2026-08-07, commits `8eb7450` y `ad2574e`).** El ranking
real ya se consume: `ScoredOpportunity` incluye los campos que la tarjeta pinta
(`fecha_limite`, `tecnologia`, `cpv`, `ccaa`, `estado`, `url`…), así que
`hooks/use-radar.ts` usa `GET /analytics/scoring?limit=24` como fuente única —
el top-24 del corpus abierto, no una ventana cronológica reordenada. Y el
descarte es server-side (`/api/v1/radar/dismissals`, migración v76): recargar
conserva el triaje.

### 2 · Dos arquitecturas de información, tres componentes contando historias distintas — **P1** ✅ resuelto

`lib/navigation.ts` declara dos árboles: `PRODUCT_SPACES` (Radar / Oportunidades
/ Mercado) y `SECTIONS` (12 secciones analíticas). Los tres componentes de
navegación exponían cortes distintos del mismo árbol:

| Componente | Qué exponía |
|---|---|
| Sidebar | `PRODUCT_SPACES` + un enlace por sección al `pages[0]`. **~11 destinos para 28 páginas** |
| Breadcrumb | `Espacio › Página`, **saltándose el nivel Sección** — justo al que enlaza la sidebar |
| PageTabs | El nivel Sección, pero solo si tiene más de una página |

Lo más grave era que el breadcrumb **mentía**: `findProductSpace` devolvía
`Mercado` para cualquier ruta que no fuese radar/oportunidades, así que
anunciaba **"Mercado › Administración"** y **"Mercado › Calidad de Datos"**, con
enlace a `/resumen`. La sidebar iluminaba "Mercado" con el mismo criterio.

Y colapsar la sidebar **borraba** la navegación en vez de comprimirla:
`{!collapsed && marketSections.map(…)}` desmontaba 10 de 12 secciones, dejando 3
destinos de 11.

**Hecho:** `NavSection.space` declara la pertenencia en vez de inferirla por
descarte; breadcrumb con los tres niveles reales, colapsando el nivel que
duplique a un vecino; sidebar colapsada como rail de iconos con Tooltip y nombre
accesible; preferencia de colapso persistida.

**Cerrado del todo (2026-08-03).** La unificación se hizo: `CONSOLE_SPACES` +
`SPACE_VIEWS` (`lib/console-spaces.ts`) son la única fuente, y el cromo heredado
—`top-nav`, `sidebar`, `global-filter-bar`, `breadcrumb`, `page-tabs`, `kpi-bar`
y `PRODUCT_SPACES`/`SECTIONS`— se demolió con sus tests. Ya no hay dos árboles,
así que "Mercado" ha dejado de estar dentro de sí mismo y el breadcrumb no tiene
ningún nivel que colapsar. Hoy son **14 espacios** que absorben las rutas
heredadas como `?vista=` (medido el 2026-08-27).

Antes de eso, tres rutas quedaban fuera de la navegación: `/licitadores`
(redirect deliberado) y `ecosistema-partners` / `red-organo-empresa`, dos páginas
completas a las que no se llegaba desde ninguna parte — rescatadas como vistas
experimentales en el commit `0f55f2c`.

### 3 · Cinco formateadores de moneda, y el más visible estaba mal — **P1** ✅ resuelto en Ola 1

`lib/utils.ts` ya exponía `formatCurrency`/`formatNumber`/`formatDate` sobre
`Intl`, y aun así había cuatro implementaciones locales que lo ignoraban
(`kpi-bar`, `pursuit-presenters`, `active-learning`, `mi-perfil`).

La del KPI bar —**la cifra más visible de la aplicación**— tenía dos bugs de
localización: emitía `"2.5B €"` para 2.500 millones, y en castellano **B se lee
billón (10¹²)**, así que presentaba un importe mil veces mayor del real. Y usaba
`.toFixed(1)`, que produce punto decimal (`1.5M €`) en la misma barra donde
`formatNumber` produce punto de millares (`1.234.567`): el mismo carácter con dos
significados opuestos a 40 píxeles de distancia.

En paralelo, **dos indicadores de frescura simultáneos** consultando endpoints
que miden cosas distintas: la sidebar leía `last_scrape_hours_ago` de
`/analytics/quality` (cuándo terminó el último *run*) y el TopNav
`/meta/last-extraction` (`MAX(fecha_extraccion)`, cuándo se selló el dato). Un
run que no encuentra nada nuevo mueve uno y no el otro, así que podían discrepar
en pantalla.

**Hecho:** `formatCompactCurrency` sobre `Intl`, los cuatro locales delegando,
marcador único de "sin dato" (`EMPTY`, `—` — antes convivían `-` y `—`), y
`useDataFreshness` como fuente única (de paso desaparece un sondeo de 60 s a un
endpoint de analytics en cada carga de página).

### 4 · El chrome se comía la pantalla y los controles que lo aliviaban no funcionaban — **P2** ✅ resuelto en Ola 1

Antes del `<h1>` de cualquier página: TopNav 60px sticky + KpiBar `min-h-11` +
GlobalFilterBar `min-h-13` sticky + Breadcrumb + PageTabs + cabecera. **~230px
fijos** en un layout cuyo contenido son tablas densas y grafos.

Los dos mecanismos que debían compensarlo estaban rotos o ausentes:

- **El toggle de densidad era un no-op.** Aplicaba
  `compact && "[&_.container]:px-2 …"`, y la clase `.container` tiene **cero
  usos** en todo `web/src`.
- **`PageHeader` era código muerto**: componente completo, con test propio, y
  **ningún fichero lo importaba**. De ahí la divergencia visual — `radar`,
  `oportunidades` y `login` con `tf-display` y secciones hero; el resto con
  `tf-h1` plano. Dos lenguajes por omisión, no por decisión. *(2026-09-26:
  `tf-display` y `tf-h1` ya no existen; el titular de espacio es `font-display
  text-tf-lede` y una clase retirada no pasa el lint. Ver «Aspecto de plantilla
  en la consola».)*
- **La GlobalFilterBar hacía `flex-wrap`** con hasta 8 controles más un chip por
  filtro activo, en una barra `sticky`.

**Hecho:** densidad vía `data-density` + `data-slot` en los primitivos; variante
`hero` en `PageHeader` y adopción en Radar/Oportunidades/Resumen; la barra de
filtros pasa a una fila con scroll horizontal al scrollear.

### 5 · Accesibilidad bien cimentada, mal rematada — **P1** ◐ parcialmente resuelto

Lo cimentado es real y poco común: `jsx-a11y` en `error`, `:focus-visible`
global, `prefers-reduced-motion` / `prefers-reduced-transparency` /
`prefers-contrast` tratados con matiz, overlays Radix. Los remates que faltaban
pesaban más de lo que parece:

| Hallazgo | Estado |
|---|---|
| **Un solo `aria-live` en toda la app** (`login/page.tsx`). Filtrar, pasar de skeleton a datos o ver el total saltar de 4.000 a 12 era silencioso — en un producto cuya interacción central es filtrar y leer el recuento | ✅ `components/live-region.tsx` + `useAnnounceOnChange` en `DataTable` y `GlobalFilterBar` |
| **`accessibilityLayer` de Recharts: 0 usos en 18 ficheros.** Es un prop; sin él cada gráfico es un SVG sin recorrido por teclado | ✅ 36 gráficos cartesianos; el sparkline queda `aria-hidden` por decorativo |
| **El skip link no movía el foco**: apuntaba a un `<div id="main">` sin `tabIndex={-1}`, y había un segundo enlace compitiendo. En `/login` apuntaba a un ancla inexistente | ✅ una sola ancla, `tabIndex={-1}`, landmark `main` en login |
| **`app/global-error.tsx` no existía**: un fallo en el layout raíz caía en la pantalla por defecto de Next, en inglés y sin marca | ✅ |
| **`<Toaster />` vivía en `(dashboard)/layout.tsx`**: todo `toast()` disparado en `/login` se descartaba en silencio | ✅ montado en `Providers`, que hoy cuelga de `(dashboard)/layout.tsx` **y** de `login/layout.tsx`. Pasó por el layout raíz, pero desde ahí lo heredaba también la superficie pública, que no dispara toasts y no debía cargar el runtime del dashboard. El invariante es el de siempre: un `toast()` en `/login` tiene que verse |
| **Atajos que secuestraban la escritura**: el guard solo excluía `input`/`textarea`, así que con el foco en un `contenteditable` o un listbox de Radix pulsar `1` te sacaba de la página. Y los 5 atajos apuntaban a páginas legacy, ninguno a Radar ni Oportunidades | ✅ guard ampliado, modificadores respetados, `1`–`6` incluyen los espacios primarios |
| **Atajos indescubribles**: solo ⌘K estaba anunciado | ✅ overlay `?`, derivado de `NUMBER_SHORTCUTS` para que no driftee |
| **192 `title=` nativos** frente a un `Tooltip` de Radix ya construido. El `title` nativo no se dispara con teclado | ◐ migrados los de la cabecera y los controles icon-only; **quedan 137** (medidos el 2026-08-27), sobre todo celdas de tabla y textos truncados. *Estado (2026-09-19):* ✅ **0** — los últimos 36 migrados a `Tooltip`/`Pista` en `fe4a28d5` (2026-09-18); `scripts/check_title_attrs.py` con techo 0 |
| **Ortografía castellana rota** en decenas de cadenas visibles, incluida la meta description del sitio | ◐ hechas las superficies de mayor visibilidad; el barrido completo queda pendiente. *Estado (2026-09-19):* ✅ barrido cerrado con gate — `scripts/check_ortografia_ui.py` da 0 hallazgos (C7.8 del plan complementario) |

---

## Hallazgos menores, no cubiertos por la Ola 1

Estado revisado contra el código el 2026-08-27. Los hallazgos que citaban
ficheros hoy inexistentes se han reescrito o retirado: un hallazgo que apunta a
un fichero borrado hace que quien lo coja empiece por un callejón sin salida.

| Hallazgo | Evidencia | Prioridad |
|---|---|---|
| ~~`e2e/responsive.spec.ts` es un test vacío~~ ✅ **resuelto** (`197df83`): tres casos reales de drawer móvil y rail de escritorio, sin `.or()` ni condicionales | `web/e2e/responsive.spec.ts` | — |
| ~~`vitest.config.ts` excluye `src/app/**` de cobertura~~ ✅ **corregido el 2026-08-10**: solo se excluyen `layout/loading/error/not-found`, y `src/app/**/_hooks/*.ts` se mide. Lo que sigue abierto es la cobertura en sí, no el denominador | `web/vitest.config.ts` | ver backlog |
| Páginas grandes sin descomponer. **Las tres que citaba esta fila ya bajaron** al extraer su lógica a `_hooks/`: `detalle` 929 (era 1.015), `mi-watchlist` 917 (1.044), `competidores` 867 (1.047). Siguientes por tamaño, aún sin `_hooks/`: `tecnologias` 734, `organos` 649, `radar` 635. *Estado (2026-09-19):* ✅ **resuelto** — ESLint aplica `max-lines: 300` a todo `src/app/**` sin allowlist (`web/eslint.config.mjs`, vacía desde el 2026-09-08, S7.1 del plan v2); hoy ningún fichero de `src/app` pasa de 300 | medido 2026-08-27 | — |
| ~~`radar/page.tsx` y `oportunidades/page.tsx` en estilo comprimido~~ — retirado: `oportunidades` son hoy 245 líneas y `radar` 635, ambas reescritas desde entonces. La afirmación sobre su legibilidad no se ha vuelto a comprobar, así que se retira en vez de repetirse | — | — |
| ~~El selector de organización es un `<select>` nativo estilado, mientras el resto de controles son Radix~~ ✅ **resuelto** (*Estado 2026-09-19*): usa el `Select` de Radix con `aria-label="Organización activa"` | `layout/console-rail.tsx:138` | — |
| ~~Los filtros de CCAA / tecnología / estado son `<select>` nativos~~ ✅ resuelto 2026-08-07 (`352db1b`): `ui/multi-select.tsx` con Popover, búsqueda que ignora tildes (`foldText`) y quitar desde el propio control | `layout/scope-bar.tsx` | — |
| Por debajo de `md` el rail de espacios es `hidden` y ~~el drawer es la única navegación~~ la navegación es la barra inferior (2026-11-23, «Móvil» al final de este documento). **Decisión 2026-09-01:** móvil cubre consulta y triaje (Radar, ficha, watchlist y agenda), no la edición completa de matrices analíticas. `responsive.spec.ts` fija que esos cuatro flujos no desborden el documento; las tablas bidimensionales pueden conservar scroll interno. *Estado (2026-09-19):* sin `fixme` en `responsive.spec.ts` y los rojos móviles del E2E corregidos en `8a424967`; el ítem del backlog está cerrado | `layout/console-rail.tsx`, `e2e/responsive.spec.ts` | — |
| ~~Scroll fantasma: un `absolute` sin ancestro posicionado dentro de una caja con scroll (los `sr-only`, los `<select>` nativos ocultos de Radix) toma el viewport como bloque contenedor, no se recorta y alarga el documento~~ ✅ **resuelto el 2026-09-26**: medido con datos reales, la ficha de oportunidad daba 1356/768 a 1366×768, el Resumen 841/812 a 375×812 y el rail 605/600 a 1280×600. **Regla:** toda caja con scroll en flujo del dashboard lleva `relative` (los overlays `fixed` ya son bloque contenedor); `responsive.spec.ts` mide el alto del documento. **Otras dos causas del mismo síntoma, que no son absolutos:** la franja de primer uso del ámbito sumaba su alto (84 px a 1366) a pantallas que medían `100vh - var(--alto-cromo)`, ✅ **resuelta el 2026-09-26**: el marco mide la pantalla, `#main-content` es la caja con scroll y las pantallas miden `h-full`, así que el cromo, sea el que sea, se descuenta solo (1366×768 con la franja: 768/768 en Resumen, Radar y Detalle). La tercera, la del Radar desde `xl` (la fila de acciones del inspector pedía 445 px en una columna de 432), ✅ **resuelta**: las acciones van en dos filas y la de «Más tarde» se parte por grupos (`radar-inspector-acciones.tsx`); el E2E «Portátil (1366×768)» de `responsive.spec.ts` comprueba que cada control queda dentro de la columna con la etiqueta más ancha («En comparación»). Comprobado contra el código el 2026-11-16 | `layout/space-shell.tsx`, `layout/console-frame.tsx`, `radar/_components/radar-inspector-acciones.tsx`, `e2e/responsive.spec.ts` | — |
| ~~`next.config.ts` describe la CSP como Report-Only~~ ✅ **el comentario ya dice lo contrario** ("no Report-Only", `next.config.ts:11`) | `web/next.config.ts` | — |
| ~~`/licitadores` conserva `layout.tsx` y `loading.tsx`~~ ✅ **resuelto**: el directorio solo contiene `page.tsx` | `app/(dashboard)/licitadores/` | — |
| ~~**Ficha de la oportunidad** (crítica del 2026-09-25): la primera pantalla funcionaba, pero debajo seguía el formulario antiguo apilado (4,2 pantallas a 1366×768); lo que faltaba para salir de la fase no se podía completar donde se veía; el importe de licitación no estaba en el Resumen; «Todos los campos» ofrecía un NO-GO y un cierre que el backend rechaza; el contraste contaba como requisitos los avisos de familia vacía; el historial pintaba `kit_item_marcado`~~ ✅ **resuelto el 2026-09-26**: cada paso pendiente lleva a su control (`lugar` en `_lib/salida-fase.ts`); oferta y responsable se editan en su celda; importe de licitación (o del lote) en la rejilla; columna de datos fija, también en «Pliego» y «Precio»; «Editar todos los campos» plegado y filtrado por fase (`decisionesPermitidas`); `requisitos_extraidos` y `sin_hechos` en el contrato del checklist; «Usar como oferta prevista» en los escenarios; pestañas con `aria-controls`, `tabpanel` y flechas. Lo fijan `datos-y-decision.test.tsx`, `salida-fase.test.ts`, `pursuit-editor.test.tsx` y `checklist-go-no-go.test.tsx`. El tamaño de letra (`cn()` y la escala `tf-*`) y el móvil van aparte, en #349 y #354 | `app/(dashboard)/oportunidades/[id]/` | — |

**Corrección respecto a una lectura inicial:** `/licitadores` **no** es una ruta
huérfana. Es un *redirect* deliberado a `/competidores` (consolidación
documentada en su RFC) que existe para no romper deep-links guardados; su
ausencia del registro de navegación es correcta.

---

## Decisiones de producto

**1. ¿El producto es español-only? — DECIDIDA: sí, y ejecutada.** La capa de i18n
vestigial ya no existe: `lib/i18n.ts` y `public/locales/` están **borrados** del
árbol, y la retirada quedó documentada donde deja huella, en `web/src/proxy.ts`
("`/locales` salió con la retirada de i18n (el producto es español-only): era una
ruta exenta del control de sesión sin nada detrás"). Se ejecutó en `b070c0e`
(PR #154, 2026-08-08), o sea que esta auditoría llevaba **casi tres semanas
listando como pregunta abierta algo que ya tenía respuesta en el código**.

Consecuencia para el trabajo futuro, que es lo único que esta sección tiene que
decir ahora: **no se añaden `t()` ni ficheros de locale ad hoc**. Si alguna vez
se quiere un segundo idioma, es una decisión nueva y empieza por extraer las
cadenas, no por reintroducir media capa.

**2. ¿Se unifican los dos árboles de navegación, y cuándo? — DECIDIDA y
ejecutada.** `CONSOLE_SPACES` + `SPACE_VIEWS` son hoy la única fuente y
`PRODUCT_SPACES`/`SECTIONS` desaparecieron (ver _Cerrados_ del backlog,
2026-08-03). Se conserva el párrafo de abajo porque explica por qué el breadcrumb
de entonces tenía que colapsar niveles, no porque siga habiendo nada que decidir.

Mientras estuvo abierta, cualquier arreglo de navegación fue contención: el
breadcrumb tenía que colapsar niveles duplicados porque "Mercado" era a la vez
espacio y sección, y la sidebar mantenía dos listas con criterios distintos.

**Las decisiones que sí siguen abiertas hoy no son de UI**, y viven en el
backlog con su coste declarado: el `plan: free` de la API frente al SLO del 99 %,
y si la allowlist de acceso deja de ser una variable de entorno editada a mano
(esa además necesita RFC: toca auth y migración).

---

## Roadmap

**Ola 1 — hecha.** Los cuatro ejes de arriba, en cuatro commits temáticos.

**Ola 2 — hecha del todo.** Sus tres puntos están cerrados y verificados en el
código el 2026-08-27:
1. Dismiss del Radar server-side y `GET /analytics/scoring?limit=24` como fuente
   única (commits `8eb7450`/`ad2574e`, squash `b070c0e`) — ver el punto 1 arriba.
2. `e2e/responsive.spec.ts` es un test real: tres casos a 375×812 y 1440×900 que
   exigen el drawer, un destino concreto (`/radar`) y su cierre, **sin `.or()`,
   sin `if`, sin `.catch()`**. Cae si se elimina el drawer (`197df83`).
3. `ui/multi-select.tsx` sustituye a los `<select>` nativos de los filtros
   (`352db1b`, squash `b070c0e`). Queda **uno** sin migrar, el de organización
   del rail (`console-rail.tsx:125`); está en el backlog con la experiencia móvil.
   *Estado (2026-09-19):* migrado a Radix `Select` (`console-rail.tsx:138`); el
   ítem de experiencia móvil está cerrado.

**Ola 3 — hecha.** La unificación de árboles se ejecutó el 2026-08-03: hoy hay un
solo registro (`CONSOLE_SPACES`/`SPACE_VIEWS`) y el cromo heredado se demolió.

**Continuo:** migración de los `title=` restantes a `Tooltip` (**137** hoy, desde
los 192 del original), barrido de ortografía, y descomposición de las páginas
grandes — la vía que funcionó es extraer a `_hooks/`, hecha en `detalle`,
`mi-watchlist` y `competidores`.
*Estado (2026-09-19):* los tres frentes están cerrados — `title=` en **0**
(`fe4a28d5`), páginas grandes bajo `max-lines: 300` en todo `src/app/**` sin
excepciones, y ortografía con gate propio (`scripts/check_ortografia_ui.py`,
0 hallazgos; C7.8 del plan complementario).

---

## Superficie pública

Revisada el 2026-09-03, por primera vez. La portada estaba bien construida por
dentro —Server Component, ISR, sin JavaScript salvo un beacon, cifras reales del
backend, formulario nativo, motion dentro del presupuesto— y aun así fallaba en
tres frentes que ninguna comprobación técnica veía.

### Roto en producción, no en el código

1. **El aviso legal publicaba un valor de relleno como responsable del
   tratamiento.** El guard del build sólo comprobaba que las variables
   `NEXT_PUBLIC_LEGAL_*` no estuvieran vacías. Cerrado: `lib/legal-placeholder.ts`
   rechaza también los valores de relleno, en el build y en render. El
   2026-12-02 volvió a salir («NIF X0000000N», «Domicilio de pruebas»): las
   marcas no casaban, así que el NIF ahora se valida por su letra de control
   (`esNifValido`) y «de pruebas» es marca.
2. **Tres páginas publicadas y muertas.** `/cobertura`, `/metodologia` y
   `/seguridad` respondían 307 a `/login`: la misma decisión —«esta página es
   pública»— estaba escrita en cuatro listas independientes. Cerrado:
   `lib/rutas-publicas.ts` es la única, y `src/__tests__/rutas-publicas.test.ts`
   enumera los `page.tsx` del grupo para que la siguiente no nazca huérfana.
3. **El 404 público mandaba al dashboard**, o sea a `/login` para quien venía de
   un buscador. Cerrado con `(publico)/not-found.tsx`.

### Por qué se leía como una plantilla

El esqueleto era el de cualquier landing generada: píldora con icono, titular
centrado, captura con cromo de ventana de tres puntos, tarjetas con icono en
cuadrado tintado y numerales `01/02/03`, retícula de fondo con máscara radial,
resplandor en el cierre. La tipografía lo remataba —Space Grotesk sobre Geist, las
dos fuentes por defecto del sector—. Y la captura del hero enseñaba el producto
**degradado**: aviso de score degradado, identificadores del backend en crudo y
la etiqueta interna «ADR-014 · backend».

Cerrado en el mismo cambio: composición editorial (filetes en vez de tarjetas,
alineación a la izquierda, sin ornamento de fondo), Fraunces como fuente de
titulares **sólo** en la superficie pública —el dashboard conserva la suya, ver
`(publico)/layout.tsx`—, `lib/riesgos.ts` traduce los avisos que se pintaban en
snake_case, y `e2e/capturas-landing.spec.ts` regenera las imágenes desde el seed
en vez de tomarlas a mano.

*Estado (2026-09-26):* la consola dejó Space Grotesk y Fraunces pasó a ser la
fuente de titulares de toda la aplicación, declarada una vez en
`lib/tipografia.ts`. La frontera ya no es la superficie sino el tamaño:
`font-display` solo a partir de 15 px (D1 en «Aspecto de plantilla en la
consola»).

### El cambio de fondo

El hero enseñaba una **foto** del producto con datos de demostración. Ahora
enseña cinco expedientes reales del corpus público, servidos por la API
(`_components/ultimos-publicados.tsx`). Un producto cuyo argumento es la calidad
del dato no puede abrir con una imagen de datos inventados.

El copy pasó de 1.697 palabras visibles a 1.119, y el titular de 88 caracteres a
56. Lo que salió fue jerga —HHI, p10/p50/p90, CODICE, embeddings— que ahora vive
en las tres páginas de evidencia, enlazadas desde el cuerpo y desde el pie.

### Lo que queda abierto

- **La franja y el hero (a verificar en producción).** La cifra sale de
  `licitaciones_canonicas`, que desde v98 se acota al universo tecnológico, y
  v158 ya está aplicada en producción (la cadena es lineal, así que v98 también).
  No hay cambio de código pendiente: falta comprobar que la cifra publicada bajó
  de los 417.182 del censo PSCP.
- ~~**La variante clara de las capturas.**~~ ✅ **Resuelto el 2026-11-16**:
  `CapturaProducto` sirve las cuatro capturas (ancha y estrecha, clara y
  oscura) por `prefers-color-scheme`. Se regeneraron todas con el producto
  actual: las publicadas eran de una interfaz anterior y enseñaban
  identificadores en crudo y «ADR-014 · backend». El spec se tuvo que
  actualizar (el clic en el título ya no abre el inspector, y «Desglose de
  score» ya no vive en `/detalle`), y se toma contra `npm run build && npm run
  start`, porque `next dev` pinta su insignia encima.
- **Identidad publicada.** Razón social, NIF, domicilio y un buzón de contacto
  del dominio son variables de entorno que sólo el responsable puede rellenar.
- **Dominio propio.** El sitio se sirve desde `*.vercel.app`.

---

## Aspecto de plantilla en la consola (2026-09-26)

La tercera revisión, y la primera que no mira el flujo sino el aspecto: si la
consola se lee como UI generada por plantilla («vibecodeada»). Se hizo con
capturas de cada espacio en claro y en oscuro, contrastadas con las skills de
diseño del repo (`frontend-design`, `emil-design-eng`, `apple-design`,
`ui-ux-pro-max`, `web-design-guidelines` y `accessibility`): **55 hallazgos**
(F01–F55) en ocho temas —identidad, tipografía, ornamento, color y forma,
primitivos, voz, movimiento y puerta de entrada—, cada uno verificado después
contra el código. Se implementó el 2026-09-26/27 en la rama
`claude/app-appearance-improvement-5c04d4`: primero tokens, fuente, primitivos y
cromo (`46b6ab10`), después las pantallas, área por área.

**Denominador de las cifras de esta sección:** los `.ts`/`.tsx` de `web/src`
sin tests ni `src/generated/`, 679 ficheros en `28a624f8` (la base, antes de la
rama) y 697 hoy. Se cuentan con `git grep` sobre el ref y sobre el árbol, con
el bloque de comandos de «Qué se hizo». El grep también cuenta comentarios:
donde «hoy» no es cero por eso, se dice.

### Diagnóstico

TenderFlow no parecía vibecodeado por sus valores de base. El papel cálido, la
tinta y el naranja quemado estaban fijados por contraste y con test, la escala
`tf-*` bien pensada, los paneles planos y el movimiento con tokens. Lo que lo
delataba es que **nadie hacía cumplir esas decisiones**. La superficie pública
ya se había rediseñado con intención (sección anterior); sesión adentro, la
consola seguía con los valores del andamiaje:

- **La misma pieza, dibujada de 2 a 6 maneras**: vacío, error, KPI, conmutador
  de vista, chip y rótulo. El `Card` de shadcn —deprecado en un comentario que
  prometía una regla de lint nunca escrita— estaba en 106 ficheros, frente a 56
  con `Panel`; el vacío con baldosa tintada (`EmptyState`), en 28; el KPI con
  icono (`KpiCard`), en 14.
- **Una escala tipográfica que no mandaba**: 451 tamaños escritos a mano en 18
  valores (`text-[8.5px]`, `text-[10.5px]`…), 53 rótulos con la receta «mono +
  versal» a 8-10 px, la mono en cifras, fechas y palabras (216 usos), Space
  Grotesk de titular y el `h1` del espacio a 13 px, por debajo del botón
  «Exportar».
- **Color y forma ajustados sitio a sitio**: 29 opacidades distintas del
  naranja, 171 clases de la paleta cruda de Tailwind al margen de los tokens
  medidos por contraste, 19 radios fuera de escala más 90 `rounded` de 4 px, y
  44 paneles translúcidos (`bg-card/70`) sobre un fondo plano.
- **Los adornos que la portada ya había retirado**: el halo con ✨ del
  copiloto y Sparkles como comodín para «IA», «nuevo» y «buscar» (7 ficheros);
  un punto verde con `animate-ping` «en vivo» junto a datos de hace horas;
  emojis como iconos en la ficha de órgano; códigos de rail de tres letras en
  inglés; un login con red de partículas, retícula y tarjeta de cristal;
  NProgress; y los toasts con la paleta de demostración de Sonner.
- **Una voz sin dueño**: la interfaz narraba su arquitectura («calculada en
  backend», «sale de otro endpoint», «no se pinta»: 36 veces en 28 ficheros de
  la consola), los errores enseñaban rutas de API (19 `PanelError` con el
  `error.message` crudo) y convivían tuteo, voseo y vosotros (31 formas en 12
  ficheros), a veces en la misma frase.

### Decisiones del dueño (2026-09-26)

| # | Tema | Decisión |
|---|---|---|
| D1 | Titulares | Fraunces como `--font-display` de toda la aplicación, declarada una vez en `lib/tipografia.ts`, y **solo a 15 px o más**; por debajo, sans. Space Grotesk, fuera |
| D2 | Rótulos de dato | Sans, en frase, a 11 px (`ROTULO_DATO`), sin mono, sin versal y sin tracking. La versal queda solo en las cabeceras de columna (`CABECERA_COLUMNA`) |
| D3 | Rail | Palabra completa en castellano bajo cada icono, rail de ~72 px, un icono distinto por espacio |
| D4 | Puerta | Login, restablecer contraseña y 404 en el lenguaje de la portada: composición editorial a la izquierda y el formulario en un panel sólido; sin partículas, retícula, halo, cristal ni sombra. **Revisada el 2026-10-04:** la red de partículas vuelve, solo a `/login`, detrás de esta misma composición y con botón de pausa (`docs/frontend-motion.md`); lo demás sigue igual. **Revisada el 2026-12-05:** la red se retira otra vez, por decisión del dueño («Un acento, una tinta», abajo) |
| D5 | IA | Sparkles, fuera de todo el código: la IA se nombra, no se adorna |
| D6 | Errores | Mensaje humano, «Detalle técnico» plegado y Reintentar. **Un solo aviso por fallo**: lo que se pinta en línea no lanza además un toast |
| D7 | Cifra KPI | 20 px en sans con cifras tabulares; `StatStrip`/`StatCell` es el KPI canónico |
| D8 | Vocabulario | Se quedan «Score», «Pipeline», «Watchlist» y «Go/No-Go»; se traducen sync, win rate, dashboard, owner/admin, lead time, secret y API keys |

Y cuatro menores: la cabecera de cada espacio conserva su descripción, reescrita
como el trabajo que resuelve (F15); «ir a» es `EnlaceIr`, con hover solo de
color, porque lo que se ve decenas de veces al día no se desplaza (F35); el
rótulo público es uno, `KICKER` (F46); y NProgress se retira (F52). **No** se
hizo la portada del día (F27) ni se eligió el naranja de marca (F19).

### Las reglas de la casa

Lo que se aplicó a cada fichero, y lo que una pantalla nueva tiene que cumplir.
Los trinquetes de abajo y los comentarios de `web/eslint.config.mjs` citan estos
números.

1. **Tamaños**: la escala de `globals.css` y nada de `text-[Npx]`. De 8 a 11 px
   → `text-tf-micro`; 11,5-12 → `text-tf-meta`; 12,5-13,5 → `text-tf-body`; 14 →
   `text-sm`; 15 → `text-tf-lede`; 16-22 → `text-tf-title`; 24 o más →
   `text-tf-hero` o `text-tf-title`, según el papel.
2. **Mono** solo para identificadores y código: expediente, CPV, id externo,
   claves, hashes, `<code>`, `<kbd>` y atajos. Cifras, importes, fechas y
   palabras, en sans (las cifras tabulares ya son globales).
3. **Rótulos** con `ROTULO_DATO`, `SectionTitle`, `Fact` o `StatCell` de
   `console/panel`, y `CABECERA_COLUMNA` de `ui/table`; nada de recetas a mano.
4. **Titulares**: `font-display` solo a 15 px o más; títulos de panel
   `text-tf-body font-semibold`; en frase, sin Title Case inglés, y el título
   dice lo que se ve, no el tipo de gráfico.
5. **Superficies**: paneles en `bg-card` opaco; sin degradados decorativos;
   sombra solo en lo que flota (`shadow-md` en popover y menú, `shadow-lg` en
   modal, `shadow-sm` en piezas dentro de un control), sin `shadow` a secas ni
   `shadow-xl`; `tf-glass` solo donde de verdad pasa contenido por debajo.
6. **Tintes**: `primary` con nombre (globals.css, F10): `primary-hover` (5 %),
   `primary-selected` (10 %: seleccionado, chip, fila activa) y `primary-soft`
   (15 %, énfasis; nunca más de 16 % detrás de texto del mismo color, lo mide
   `contraste-tokens.test.ts` leyendo esas alfas); bordes tintados en
   `primary-line` (30 %) o `primary-line-strong` (50 %); hover del botón sólido
   `primary-solid-hover`; intensidad de dato `primary-ramp-1…4`. Bordes neutros:
   `border-border` en controles, `border-divider` y `border-divider-subtle` en
   lo demás. Ninguna opacidad suelta de `primary` ni de borde. Los tonos
   semánticos siguen en /5, /10 y /15. Nada de la paleta cruda de Tailwind.
7. **Radios**: `rounded-md` en controles, chips y badges; `rounded-xl` en
   paneles; `rounded-sm` en lo que va dentro de un control (opción de menú,
   tecla, código en línea); `rounded-full` en puntos y avatares. Nada de
   `rounded-lg`, `rounded-2xl`, `rounded-[Npx]` ni `rounded` a secas.
8. **Iconos**: solo lucide, a `h-3`, `h-3.5` o `h-4`; sin icono decorativo
   delante de un título; nunca Sparkles, emojis ni un dólar para euros; un
   icono, un concepto (`lib/iconos.ts`).
9. **«Ir a»**: `EnlaceIr`; `ArrowUpRight`/`ExternalLink` solo para salir de
   TenderFlow; filas enlazadas enteras, sin flecha; «→» solo para rangos y
   cambios, y «›» para rutas («Mercado › Órganos»).
10. **Vacíos**: `PanelEmpty` con título y pista concretos; sin baldosa de icono
    ni caja de borde discontinuo.
11. **Errores**: `PanelError` con `error`; nunca rutas de API, códigos HTTP ni
    `error.message` crudos a la vista; y la consulta cuyo error se pinta en
    línea no lanza además un toast (`META_ERROR_EN_LINEA`).
12. **Avisos**: `Aviso` para las bandas info, warning, danger y success.
13. **Botones y conmutadores**: `Button` (`size="sm"` en la consola;
    `size="xs"` con `variant="quiet"` o `"tinted"` para el chip pulsable), `Kbd`
    para las teclas y `Badge`;
    `PanelTabs` si hay panel, `Segmented` si es un filtro o un modo.
14. **Movimiento**: nada de stagger ni fundidos de entrada en lo que se
    consulta a diario; hover de filas y celdas solo de color; barras de
    puntuación sin transición; ≤ 200 ms en la UI operativa; sin pulsos
    infinitos decorativos.
15. **Voz**: castellano peninsular con tuteo, y la interfaz no narra su
    implementación. La honestidad de ADR-014 se dice en lenguaje de usuario
    («estimación», «parcial: solo las N primeras», «sin datos suficientes»),
    mejor en el pie o en una pista que en cada título.

### Qué se hizo

| Métrica | `28a624f8` | Hoy |
|---|---|---|
| Tamaños de letra a mano | **451**, en 18 valores | **0** |
| Rótulos «mono + versal» (líneas) | **53** | **0** |
| `uppercase` | 76 | 4: `CABECERA_COLUMNA`, el `KICKER` público y las dos imágenes OG |
| `font-mono` | 216 | 73, identificadores y código |
| Ficheros que importan `ui/card` · `ui/empty-state` · `charts/kpi-card` | 106 · 28 · 14 | **0 · 0 · 0** |
| Ficheros que importan `console/panel` | 56 | 246 |
| Ficheros con Sparkles | 7 | 0 (el grep da 1: un comentario de `lib/iconos.ts`) |
| Clases de la paleta cruda de Tailwind | 171 | 0 (el grep da 2: un comentario que cuenta cuáles se quitaron) |
| Opacidades distintas de `primary` | 29, en 181 usos | 0: los 185 usos (13 valores, contando `fill-` y `ring-`) pasaron a la escala con nombre de F10 (2026-10-25). El grep da 1: un comentario de `ui/badge.tsx` que cita el Badge de shadcn |
| `border-border/N` (y `divide-`, `bg-`, `fill-`) | 344 usos en 189 ficheros, 7 valores | 0: `border` · `divider` · `divider-subtle` |
| `rounded-2xl`, `-3xl` o `-[Npx]` · `rounded` desnudo | 19 · 90 | 0 · 0 |
| Paneles translúcidos `bg-card/N` | 44 | 1: el aviso de reconexión, una capa `fixed` sobre contenido, justificada en su línea |
| `transition-[…transform…]`, que en Tailwind v4 no anima `scale-*` | 23 | 0 (el grep da 1: un comentario) |
| `animate-ping` · emojis | 1 · 6 | 0 · 0 |
| `PanelError` con `detail={….message}` | 19 | 1: el límite de error de los gráficos, plegado en «Detalle técnico» |
| Voseo o vosotros en texto visible · narración de la implementación en la consola | 31 en 12 ficheros · 36 en 28 | 0 · 0 |
| Rutas del dashboard con `loading.tsx` propio | 9 | 17: los 16 espacios y la ficha de oportunidad. El genérico solo cubre ya `/licitadores`, que es una redirección |

En la consola —`app/(dashboard)`, `components` y `app/login`— los tamaños
pasaron de `text-xs` ×372, `text-sm` ×362, `text-base` ×83 y `text-lg` a
`text-3xl` ×34, junto a 174 pasos `tf-*`, a 914 pasos `tf-*`, 20 `text-xs` o
`text-sm` y ningún `text-base` o mayor. Los primitivos ganaron el terreno que
dejaron las copias a mano: `PanelEmpty` en 94 ficheros (eran 16), `PanelError`
en 91 (23), con `META_ERROR_EN_LINEA` en 69 para no avisar dos veces, `Aviso` en
37, `Field` en 27, `StatStrip` en 26 (8), `CABECERA_COLUMNA` en 24, `EnlaceIr`
en 17, `Segmented` en 14 y `ChipBanda` —un solo chip de banda de puntuación— en
3.

Para volver a medirlo (bash, desde la raíz del repo; cada línea imprime
`antes -> hoy`):

```sh
# Denominador: 679 -> 697
git ls-tree -r --name-only 28a624f8 web/src | grep -E '\.tsx?$' | grep -vE '__tests__|\.test\.|/generated/' | wc -l
git ls-files --cached --others --exclude-standard web/src | grep -E '\.tsx?$' | grep -vE '__tests__|\.test\.|/generated/' | wc -l

P=(-- 'web/src/*.ts' 'web/src/*.tsx' ':(exclude)web/src/**/__tests__/**' ':(exclude)web/src/**/*.test.*' ':(exclude)web/src/generated/**')
n() { echo "$(git grep -ohE "$1" 28a624f8 "${P[@]}" | wc -l) -> $(git grep --untracked -ohE "$1" "${P[@]}" | wc -l)"; }  # apariciones
f() { echo "$(git grep -lE "$1" 28a624f8 "${P[@]}" | wc -l) -> $(git grep --untracked -lE "$1" "${P[@]}" | wc -l)"; }    # ficheros
n 'text-\[[0-9.][^]]*\]'
n 'font-mono[^"`]*uppercase|uppercase[^"`]*font-mono'
n '(^|[^a-z-])uppercase([^a-z-]|$)'
n 'font-mono'
f 'from "@/components/ui/card"'        # ídem ui/empty-state, charts/kpi-card, console/panel
f '(^|[^A-Za-z])Sparkles([^A-Za-z]|$)'
n '(bg|text|border|ring|fill|stroke|from|via|to|divide|outline)-(red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-[0-9]{2,3}'
n '(bg|border|text|ring|from|via|to)-primary/([0-9]+|\[[^]]*\])'   # | sed 's|.*/||' | sort -u, para los valores distintos
n 'rounded-(2xl|3xl|\[)'
n '(^|[ "`:])rounded([ "`]|$)'
n 'bg-card/[0-9]'
n 'transition-\[[^]]*transform'
n 'animate-ping'
n 'detail=\{[^}]*\.message'
git grep -ohP '[\x{1F300}-\x{1FAFF}]' 28a624f8 "${P[@]}" | wc -l      # emojis
```

La voz no se cuenta con grep, porque un comentario que cita el texto antiguo
también casa: sale del escáner del test de voz (abajo), y la cifra de
`28a624f8` es ese mismo test con `SRC` apuntando a un `git archive 28a624f8
web/src`.

Lo que no cabe en una cifra:

- **Tipografía**: Geist, Geist Mono y Fraunces con eje óptico en
  `lib/tipografia.ts`. `text-tf-lede`, `-title` y `-hero` traen su peso y su
  tracking en el token, y salieron las utilidades muertas (`tf-display`,
  `tf-h1`, `tf-h2`, `tf-kpi`, `tf-caption`, `tf-card-shadow`,
  `tf-sidebar-surface`, `tf-hero-grid` y `tf-fill-enter`).
- **Cromo**: rail con palabras e iconos del mapa de `lib/iconos.ts` (un icono,
  un concepto); `h1` de espacio en `font-display text-tf-lede`; la frescura dice
  «Actualizado hace…», sin punto que late; barras sólidas.
- **Marca**: `lib/marca.ts` con el trazo TF y los hex actuales, del que beben el
  logo, las dos OG y `global-error`; el logo, sin halo.
- **Puerta** (D4): login, restablecer y 404 editoriales, y `/login` con la
  sesión abierta ofrece continuar (F55).
- **Movimiento**: duración y curva por defecto en `@theme`, `tf-pressable` que
  de verdad anima la escala, pulsación con tinte instantáneo en filas y tarjetas
  (F53), barras de puntuación sin transición (F37), y fuera el stagger de los
  KPIs, NProgress y `richColors` (`docs/frontend-motion.md`).
- **Errores y vacíos**: mensaje por estado en castellano (`lib/query-feedback.ts`),
  «Detalle técnico» plegado con la ruta para soporte, y vacíos con título y pista
  concretos.

### Trinquetes

Que lo conseguido se quede no puede depender de la revisión: la regla que
`ui/card.tsx` prometía desde su comentario nunca se escribió, y mientras tanto
la deuda de tamaños creció el doble de rápido que su migración. Cuatro
controles, los cuatro en el job `frontend` de CI (`npm run lint` y
`npm run test:coverage`) y en local con `npm run lint` y `npm run test`:

| Trinquete | Dónde | Qué impide | Allowlist |
|---|---|---|---|
| Primitivos retirados | `web/eslint.config.mjs`, `no-restricted-imports` (`importacionesRetiradas`) | Importar `ui/card`, `ui/empty-state` o `charts/kpi-card` fuera de sus tests | `deudaCard`: vacía desde que se escribió; solo encoge |
| Iconos retirados | La misma regla, con `importNames` de `lucide-react` | Sparkles y las varitas (D5); `DollarSign` y `CircleDollarSign` en un producto en euros; `AlertTriangle`, el nombre viejo de `TriangleAlert` | Ninguna |
| Aspecto | `web/eslint.config.mjs`, `no-restricted-syntax` (`restriccionesDeAspecto`), en todo `src` menos los tests, `src/lib` incluido | Tamaños a mano; la receta «mono + versal»; las clases retiradas de `globals.css`; la paleta cruda; opacidades sueltas de `primary` y de borde (`bg-primary/10`, `border-border/60`, también sobre un token con nombre); radios fuera de escala; `bg-card/N`; `transition-[…transform…]`; `animate-ping` y `animate-bounce`; emojis y glifos (✓ ✕ ● ○) como iconos | Ninguna. Un caso legítimo se justifica en su línea (`eslint-disable-next-line no-restricted-syntax -- motivo`), como el aviso de reconexión |
| Voz | `web/src/__tests__/voz-de-la-interfaz.test.ts` (vitest, con el AST de TypeScript) | Voseo y vosotros en todo `src`; en la consola —todo menos `lib/` y `app/(publico)/`— «backend», «frontend», «endpoint», «servidor», «corpus», «fixture», «payload», «se pinta», «denominador», «renderiza»… | `EXCEPCIONES`: vacía; el test falla si una entrada deja de hacer falta |

Por qué así:

- **Solo miran lo que se pinta.** Las reglas de ESLint leen cadenas,
  plantillas y texto JSX; el test de voz, los nodos que pueden llegar a pantalla,
  sin comentarios, rutas de import, tipos, claves de objeto ni lo que va a
  `console.*`. Un comentario que cita la clase retirada para explicar por qué se
  fue no cuenta; el grep de la tabla de arriba sí, y por eso algunas cifras de
  «hoy» no son cero.
- **ESLint para clases e imports, un test para el texto.** ESLint se ve en el
  editor y en `npx eslint <fichero>`, que es como se verifica un cambio suelto.
  La voz necesita más: el voseo vivía también en toasts de hooks `.ts` y en
  texto JSX de varias líneas, que `scripts/check_ortografia_ui.py` —una regex por
  línea, sobre los `.tsx`— no ve; y la narración solo se prohíbe en la consola.
  Fuera quedan, a propósito, `lib/` (el contrato de mensajes de error dice «Error
  del servidor. Vuelve a intentarlo…», y `"corpus"` es el nombre de un ámbito
  que no se enseña) y `(publico)`, donde el aviso legal y la página de seguridad
  hablan del servidor porque es el dato exacto que tienen que dar.
- **En flat config, el último bloque que declara una regla la gana entera.**
  `restriccionesDeAspecto` se repite por referencia en los dos bloques de
  `no-restricted-syntax` que ya había y en uno nuevo para `src/lib`: añadir una
  restricción es añadirla a la constante.
- **Cada control se probó con un positivo conocido.** El test de voz empieza
  por una muestra con infracciones sabidas y comprueba que las encuentra, en la
  línea exacta (un escáner que no ve nada pasa siempre). Las reglas de ESLint se
  comprobaron igual, con un fichero de muestra por `--stdin` en
  `src/components`, `src/lib`, `app/(dashboard)` y un test (que queda fuera).
- **Lo que no se hizo trinquete, y por qué.** `role="tablist"` escrito a mano
  (F12): los tres que quedan son `PanelTabs`, la cabecera de espacio y el login,
  que comparten `useTeclasPestanas`, y el defecto de F12 eran conmutadores que
  *parecían* pestañas sin serlo, que una regla sobre el atributo no ve.
  `text-base` o mayor en la consola: hoy 0, pero la superficie pública los usa y
  la regla pediría un bloque por superficie. (Las opacidades y los bordes de
  F10 sí lo son desde el 2026-10-25, cuando la escala tuvo nombre.)

Comandos: `cd web && npm run lint` (0 errores) y `npx vitest run
src/__tests__/voz-de-la-interfaz.test.ts` (6 casos).

### Lo que queda

**Deuda medida:**

- ~~**Borrar los primitivos retirados.**~~ ✅ `ui/card.tsx`, `ui/empty-state.tsx` y
  `charts/kpi-card.tsx` ya no existían en master; se retiraron además
  `ExportPopover.className` y `NavPage.icon` / `NavSection.icon`.
- ~~**Una escala de tintes con nombre (F10).**~~ ✅ **Cerrado el 2026-10-25.**
  Tokens en `globals.css`: `primary-hover|selected|soft` (5 · 10 · 15 %),
  `primary-line|line-strong` (30 · 50 %), `primary-solid-hover` (90 %) y
  `primary-ramp-1…4` (20 · 35 · 55 · 90 %, intensidad de dato); y `--divider`
  (el /60 de antes) y `--divider-subtle` (el /40), el mismo tono que `--border`
  con la alfa multiplicada. Entraron con todos los usos a la vez: 185 de
  `primary` en 13 valores y 344 de borde en 7 valores (189 ficheros), hoy 0 y
  0. Al consolidar, /9 → 10 %, /40 de borde tintado → 30 %, /50 y /70 de borde
  neutro → `divider`, /25 y /30 → `divider-subtle`, /80 → `border`, y en las
  rampas de dato /30 → 35 %, /50 y /60 → 55 %, /80 → 90 %.
  `contraste-tokens.test.ts` lee ahora las alfas de los tintes del CSS (la fila
  activa del Radar pasa de 9 a 10 % y sigue sobre 4,5:1). El trinquete es una
  restricción más de `restriccionesDeAspecto`, sin allowlist. Fuera, a
  propósito: los mapas de calor de escala continua, que calculan `hsl(var(--primary) / α)`
  por valor y los `fillOpacity` de SVG, que son escala de dato, no tinte.
  **Sin verificar a ojo**: no se levantó el dev server en la rama; la
  comprobación fue de tests y lint.
- ~~**D6 en las mutaciones.**~~ ✅ **Cerrado el 2026-10-25.** El global manda:
  `toast.error` en `web/src` (sin tests) pasó de 100 a 23, y los 23 que quedan
  no son de una mutación (validación previa, descargas y `fetch` directos,
  portapapeles, los dos avisos de `query-feedback`) salvo el resumen de la
  retirada en lote de la Agenda, que silencia su mutación (`{ silent: true }`)
  para dar un único aviso agregado. Las mutaciones llevan su título en
  `meta.errorTitle` (82 hoy, 5 antes), y `meta.errorDescription` cubre los
  casos con frase propia (un 404 o un 409 que en esa acción significan algo;
  `descripcionDeConflicto` es la del `expected_version`). Los hooks
  compartidos (`useCreatePursuit`, `useUpdatePursuit`, `useMoverPursuit`,
  `useCrearTarea`, `useActualizarTarea`) aceptan el `meta` de quien llama.
  `useOrganizationMembers` no se silencia entera: la silencian solo
  `MiembrosCard` y `CicloOrganizacion`, que pintan el fallo
  (`{ errorEnLinea: true }`); los selectores conservan el toast. Los tests usan
  `crearQueryClientDePrueba` (`src/test/query-client.ts`), con la misma
  `MutationCache` que la aplicación (`crearMutationCache`, en
  `lib/query-feedback.ts`). `motivo()` de `use-seguir-cuenta.ts`, que enseñaba
  el `error.message` crudo de título, se fue con ellos.
- ~~**Ortografía de reserva.**~~ ✅ `ccaaLabel` (`watchlist-rule-options.ts`)
  mapea valor → etiqueta («Andalucia» → «Andalucía»); el valor sigue viajando
  sin tilde al filtro.
- ~~**El gate de tildes lee texto JSX de una sola línea.**~~ ✅ **Cerrado el 2026-11-30.**
  `scripts/check_ortografia_ui.py` captura ahora texto JSX multilínea con número de
  línea exacto y excluye código TS/JS (`tests/test_unit_check_ortografia_ui.py`).
- `animate-pulse` queda en un sitio, a propósito: el cursor que parpadea
  mientras se emite una respuesta (`chat-thread.tsx`; el de `licitacion-ai.tsx`
  se fue con el asistente único, 2026-10), `motion-safe` y `aria-hidden`. Y ▲/▼ en Ops › Etiquetado es el signo de
  una tendencia junto a su cifra, no un icono.

**Hallazgos no hechos, o a medias:**

- **F27, la portada del día.** No se hizo, por decisión: `text-tf-hero` tiene 0
  usos en la consola y el Resumen sigue sin un titular del día.
- **F19, el naranja de marca.** Sin elegir entre `#E8823E` (el del favicon),
  `#F39349` (el del tema oscuro y la OG) y `#9A4513` (el óxido del tema claro). Está
  hecha la parte que no depende de él: `lib/marca.ts`, el logo sin halo y la OG
  con los textos de su fuente. Faltan los tokens `--brand`/`--brand-ink`, iguales
  en los dos temas y medidos por contraste, el favicon y un lockup con Fraunces
  local para Satori.
- ~~**F24, el sello de puntuación.**~~ ✅ 2026-12-21: cifra, banda y huella
  (`HuellaScore`, una barra por dimensión contra su máximo, `ScoredOpportunity.pesos`)
  caben en la columna del Radar sin tocar la rejilla.
- **D8, «Ops y Admin»** (`lib/console-spaces.ts`, `ops/layout.tsx` y
  `ops/__tests__/views-shared.test.tsx`). El rail acabó en 84 px, no en ~72: a
  76 «Oportunidades» (77 px a 11 px) salía «Oportunidad…», y a 84 quedan 81 px
  de nombre. «Administración» cabría; «Ops y administración», no. Pendiente del
  dueño; si cambia, en los tres sitios a la vez.
- ~~**El Radar a 768 px desborda `#main-content` en horizontal.**~~ ✅
  **Resuelto el 2026-09-27.** La rejilla de la tabla (`RADAR_GRID`) suma ~766 px
  fijos antes del título y, con el rail de 84, a 768 px quedan 684: había 133 px
  de scroll lateral dentro de `main` (ya pasaba en master con el rail de 56). La
  tabla empieza ahora en `lg` (1024 px, donde al título le quedan ~164 px,
  descontada la barra de la lista); entre `md` y `lg` el Radar usa la ficha de
  móvil, con «Ver ficha» y el inspector como `Sheet`, y «Abrir» a su ancho de
  contenido. El umbral de JS (`MQ_TABLA_RADAR`, del que sale el `inert` de las
  acciones ocultas) es el mismo que el prefijo de Tailwind **y en su unidad**:
  los tres umbrales de `use-media-query.ts` pasaron de px a rem, porque el rem
  de una media query sigue la letra del navegador y, con la «Grande» de Chrome,
  `lg` son 1280 px; en px quedaban fichas visibles con las acciones `inert`.
  **Y a 1280 px el título medía 0.** Desde `xl` el inspector va anclado con
  432 px: con el rail de 84, a la tabla le quedan 764 y las siete columnas
  piden ~766 antes del título (con el rail de 56 ya estaba en ~16 px). Lo cazó
  el E2E de navegación, que corre a 1280. Desde `xl` la tabla no lleva columna
  de Tecnología —va en la línea secundaria del título, como en la ficha, y el
  inspector la repite— y Órgano cede 20 px: el título tiene ~150 px a 1280 y
  ~235 a 1366. `radar-grid.test.ts` hace esa cuenta con el rail y el inspector. Lo fijan `radar-grid.test.ts` (la cuenta a
  768 y a 1024), `page.test.tsx` y el E2E «Tableta vertical (768×1024)» de
  `responsive.spec.ts`. Detalle no cambia.
- `equipo/_components/anadir-miembro-form.tsx` conserva una caja de borde
  discontinuo. La regla 10 de la casa solo lo prohíbe en los vacíos; queda a
  criterio del dueño.

**Sin verificar en la rama** (hacen falta una build o un backend sembrado):

- `next build` y `scripts/check_bundle_budget.py`.
- Los E2E: `accessibility` (toasts en `/ops?vista=webhooks` y en `/login`),
  `visual` (cambió la máscara de la franja de cifras), `responsive` (el rail a
  1280, 1366 y 1440 px con sesión de administración; y la fila del Radar ya no
  anima al pulsar J/K, así que la espera de `getAnimations` sobra), `login`,
  `seo`, `admin-guard`, `ajustes` y `pagina-cita`.
- Las capturas `.webp` de la portada (`npm run capturas:landing`), tomadas con
  la consola aún en Space Grotesk.
- `/graph-refresh`: se borraron `components/motion.tsx`, `route-progress.tsx`,
  `layout/particle-field.tsx` y `radar-inspector-piezas.tsx`, y se añadieron
  `lib/tipografia.ts`, `lib/marca.ts`, `lib/iconos.ts`, `ui/field.tsx` y
  `console/chip-banda.tsx`.

---

## Menos espacios, un sitio por dato y un solo asistente (2026-10-12)

Cuatro duplicidades de la consola: dos espacios para la misma empresa, la
misma previsión pintada en dos sitios, una vista de mercado que solo entendía
SAP y tres entradas de IA con tres estados. La regla de siempre manda en las
cuatro: **consolidar no elimina funcionalidad**, y lo que se mueve sigue
entrando por su enlace viejo.

### Empresas es una vista de Competencia

Empresas (identidad: maestro canónico, alias y cola de coincidencias dudosas)
y Competencia (rendimiento: cuota, rivales, UTE) hablaban de la misma empresa
desde dos espacios, y la ficha de uno enlazaba al otro. El rail pierde la
entrada de Empresas y Competencia gana dos pestañas, **Empresas** (el maestro
con su ficha) y **Revisión** (la cola):

- `/empresas` redirige a `/competencia?vista=empresas` por el `from` de la
  vista, como cualquier ruta absorbida. El `?vista=` viejo necesitaba algo más:
  Next fusiona la query de la petición con la del destino y **gana la del
  destino**, así que `/empresas?vista=revision` habría acabado en el maestro.
  `ESPACIOS_ABSORBIDOS` (`lib/space-views.ts`) emite un redirect por vista
  vieja, condicionado a esa query (`has`), que `next.config.ts` pone delante
  del genérico.
- El control de administrador no cambia: la pestaña Revisión se ve para todos,
  con su contador, y a quien no administra le dice que la cola es de
  administradores en lugar de pintar el 403 como un fallo; la API sigue siendo
  quien lo impone. El contador de la pestaña va ahora en **todas** las vistas
  del espacio, no solo en las de identidad: quien mira Competidores también
  tiene que saber que hay coincidencias esperando, y son las que mueven sus
  cuotas.
- La línea de contexto del maestro (canónicas, importe resuelto, vigiladas,
  revisiones) va en la cabecera solo en Empresas y Revisión, que van a sangre
  como iban; en Competidores y UTEs la cabecera es la de siempre.
- Los enlaces que salían de Competencia hacia Empresas («Buscarla en
  Empresas», «Ver en el maestro», el aviso de cuotas aproximadas) apuntan a la
  vista del mismo espacio. ⌘K encuentra la vista por «maestro», «NIF» o
  «alias», que pasan a los términos de Competencia.
- El contrato de filtros de la barra de ámbito pasa a ser **de la vista**
  cuando la vista tiene página propia (`lib/navigation.ts`): era la unión del
  espacio, y Empresas habría heredado el ámbito de Competidores aunque el
  maestro no lo lee (en `/empresas` la barra decía que no aplicaba, y lo sigue
  diciendo). La cola toma el contrato del espacio que fue, por
  `ESPACIOS_ABSORBIDOS`. De paso se cierra la misma costura en Mercado ›
  Renovaciones, que ofrecía seis controles y aplica uno, tecnología.

### La previsión por trimestre, en un solo sitio

El reparto por trimestre del valor ponderado (`PrevisionTrimestral`, con sus
supuestos por etapa) se pintaba en Oportunidades › Rendimiento y en Dirección
› Resultado, con el mismo cálculo en el backend (`_valor_ponderado` de los dos
endpoints). Se queda en **Rendimiento** y Dirección enlaza allí:

- **Por quién lo ve.** Rendimiento lo ve cualquier miembro; Dirección, solo un
  owner o un admin (`GET /pursuits/direccion` da 403 a un `member`). Dejarlo
  solo en Dirección quitaba el dato a quien mueve las oportunidades, que es
  quien puede corregir una fecha o una etapa que lo desvía.
- **Es la misma cifra.** La tarjeta «Valor ponderado del pipeline» de
  Dirección es una foto de hoy, y Rendimiento entra en el histórico: el enlace
  («Reparto por trimestre en Rendimiento») va sin `periodo`, así que aterriza
  en el mismo universo de oportunidades abiertas.
- Dirección › Resultado se reordena sin el panel «Lo que viene»: las cifras,
  el objetivo del año, dónde ganamos, por qué perdemos y nos retiramos junto a
  si aciertan el Radar y las probabilidades por etapa, y lo que falta por
  registrar. Sin base en el histórico, la tarjeta del pipeline lleva
  el mismo enlace.
- `prevision_trimestral` sigue viajando en `CuadroDireccion`: retirarlo es un
  cambio de contrato que esta pantalla no necesita para dejar de pintarlo.

### Proyectos y módulos, por familias tecnológicas

Mercado › Proyectos y módulos (vista experimental) solo entendía módulos SAP
sobre un corpus que ya clasifica ERP, CRM, cloud, ciberseguridad, datos e IA,
desarrollo, GIS, sanidad digital, administración electrónica, RRHH, gestión
documental y puesto de trabajo. Decisión del dueño: agrupar por esas
categorías y dejar los módulos SAP como desglose de ERP.

- **Familia = categoría + fabricantes de una sola línea.** Las familias son las
  categorías de `config/keywords.py` en su orden; SAP, Unit4, Sage e Infor
  cuentan en ERP, Salesforce en CRM, Workday y Meta4 en RRHH y nómina y
  OpenText en gestión documental, por la columna «Motivo» de
  `docs/taxonomia-tecnologica.md`. Oracle, Microsoft, IBM, ServiceNow y Sopra
  venden en varias familias: no cuentan en ninguna y la vista lo dice debajo
  de la tabla, en vez de inflar una familia por intuición.
- **Sin doble conteo.** Una licitación de dos familias cuenta en las dos
  (barras, treemap y tabla), pero «Licitaciones con familia», el importe medio
  y el porcentaje del ámbito la cuentan una vez, y llegan hechos del backend.
- **El desglose es de ERP.** Los módulos SAP se buscan solo en lo etiquetado
  como SAP: «financiero» es keyword de SAP FI y casaba con cualquier
  asesoramiento financiero. El porcentaje con módulo divide por las
  licitaciones SAP, no por el ámbito; desaparece «Encaje con tu portfolio»,
  que medía qué parte de todo lo licitado nombraba un módulo SAP.
- Sigue detrás de `mercado_proyectos_modulos` y marcada como experimental: la
  agrupación es nueva y no se ha validado con uso.

### Un solo asistente, con el contexto de la pantalla

Había tres entradas de IA con tres estados para la misma llamada (`POST /ask`
con o sin expedientes): el copiloto global (un panel lateral), el chat del
Investigador junto a los resultados marcados y la pestaña IA de la ficha, con
su resumen. Más una cuarta que nadie contaba: el chat propio del diálogo de
comparación de la bandeja. Cada una guardaba su conversación, y una pregunta
hecha en la ficha no estaba en ningún otro sitio.

**El diseño elegido, el más simple que cubre los tres**: un componente
(`components/asistente/asistente-panel.tsx`), montado una vez en el layout del
dashboard, y un almacén (`lib/asistente-store.ts`) con tres cosas: si está
abierto, el contexto (los expedientes, hasta tres, y de qué pantalla vienen)
con los ajustes de esa pantalla, y lo que se pidió al abrirlo (una pregunta o
el resumen). La conversación es la del `useChat` de ese único componente, que
no se desmonta al cerrarse. Se descartaron dos alternativas: llevar también la
conversación al almacén (duplicaba `useChat` sin ganar nada, porque solo hay
un sitio que la pinta) y pintar el mismo componente incrustado en el
Investigador además de en el panel (dos sitios para un estado, y la duda de
cuál manda cuando están los dos).

Lo que hace cada entrada:

| Entrada | Abre el asistente con |
|---|---|
| «Preguntar a la IA» de la ficha (inspector y ficha completa) | el expediente |
| «Preguntar a la IA» de la oportunidad (nueva) | el expediente de la oportunidad |
| Investigador: «Preguntar por este» y la barra del asistente | los marcados (hasta 3) o todas, con modelo, contexto, ámbito y «tal cual» |
| Investigador: una pregunta en la caja | las licitaciones del ámbito (todas si no hay), en conversación nueva |
| Bandeja de comparación | sus expedientes (cierra el diálogo, que es modal) |
| Barra del Resumen y ⌘K | todas las licitaciones / el contexto que tuviera |

Decisiones que lo sostienen:

- **El contexto es de cada pregunta**, como ya lo era en el Investigador:
  abrirlo desde otra ficha cambia sobre qué va la siguiente pregunta y no
  borra las anteriores; cada turno recuerda sobre qué se preguntó (y el hilo
  avisa si la respuesta no pudo usar el expediente pedido). Los expedientes se
  quitan desde el propio panel. «Nueva conversación» empieza de cero.
- **No es modal.** El Investigador había decidido que resultados y asistente
  conviven; un panel modal habría tapado la lista. El panel deja usar la
  pantalla de detrás (pulsar fuera no lo cierra, Escape sí), en el
  Investigador se marca con él abierto y la siguiente pregunta ya va sobre lo
  marcado, y en pantalla ancha el Investigador le deja su hueco a la derecha.
- **El resumen del expediente es un turno más** («Resumir el expediente», con
  uno solo en el contexto): conserva lo que enseñaba la pestaña —el aviso sin
  pliego con el estado de cada documento, «guardado de una generación
  anterior», «Regenerar» (rehace ese turno forzando al proveedor) y sus
  pulgares como `resumen`— y además queda en el historial de las preguntas que
  vienen después.
- **Nada se pierde**: streaming, citas validadas y fuentes del pliego, el aviso
  de comparación incompleta, el modo degradado, los pulgares y el historial
  siguen siendo los de `ChatThread`. Lo que cambia de sitio: la pestaña IA del
  inspector y el panel «Asistente IA» de la ficha completa desaparecen (su
  botón de cabecera abre el asistente), el panel lateral del Investigador pasa
  a ser una barra que dice el alcance y abre el asistente, y el chat del
  diálogo de comparación, un botón.
- Se llama «Asistente» en todas partes: era «Copiloto» en el panel, «Asistente
  IA» en la ficha y «Asistente» en el Investigador. ⌘K lo sigue encontrando por
  «copiloto».

---

## Uso por espacio y por vista (2026-10-25)

Criterio del ítem de backlog «La telemetría de producto»: tras 30 días, una
tabla con el uso de cada espacio y de cada vista, y una decisión escrita —se
queda, se fusiona o se retira— por cada uno que quede **por debajo del 2 %**.
La misma pregunta para la API: qué operaciones no han recibido ninguna llamada
en 30 días, como candidatas a encoger `api/superficie_congelada.txt`.

**Estado: sin cifras, a propósito.** Las dos fuentes están fuera del repo y
ninguna se puede leer sin credenciales del propietario:

- **Espacios y vistas** — el evento `espacio_abierto` de
  `web/src/lib/analytics.ts` va a Vercel Web Analytics (`track` de
  `@vercel/analytics`). Ni el repo ni ningún endpoint público lo devuelven.
- **API** — `http_requests_total` por `method`/`handler`
  (`prometheus-fastapi-instrumentator`, `api/app.py`) lo guarda
  `tenderflow-prometheus`, un `pserv` privado de Render con retención de 30
  días. El `GET /metrics` de la API exige en producción una clave con scope
  `metrics:read`, y además solo cuenta desde el último arranque del proceso.

`make inventario-uso` (`scripts/inventario_uso.py`) produce las dos tablas en
cuanto tiene los datos; sin ellos imprime el catálogo con «pendiente de
exportar», que es lo que hay abajo. No se ha escrito ninguna cifra estimada.

### Qué mide y qué no

- `espacio_abierto` cuenta **navegaciones desde el rail** (y, en móvil,
  `barra_inferior` y `rail_movil`). **Discontinuidad del 2026-11-23:** hasta
  ese día `rail_movil` contaba toda la navegación móvil (la hamburguesa);
  desde entonces solo la hoja «Más», y los cuatro espacios fijos van a
  `barra_inferior`. La serie de `rail_movil` cae ese día sin que caiga el uso:
  se suman las dos. No cuenta
  visitas totales: entrar por URL, por la paleta o por un enlace de otra
  pantalla no emite. Las vistas solo se cuentan al **cambiar** de vista con el
  conmutador (`origen: conmutador`), así que la vista por defecto de cada
  espacio sale infravalorada; por eso el % de una vista se calcula sobre las
  aperturas de vista de su espacio, no sobre el total.
- La cifra que se pide al panel es **visitantes** del evento, que se parece
  más a «sesiones» que el total de eventos. El script usa la primera columna
  que encuentre de `visitantes`/`visitors`, `sesiones`, `eventos`/`events`/
  `total`/`count`, y la nombra en la cabecera de la tabla.
- La dimensión `vista` viaja desde 2026-09-02, así que la ventana de 30 días
  ya cabe; el catálogo completo de emisores se auditó el 2026-10-23
  (`web/src/lib/__tests__/analytics-emisores.test.ts`).

### Pasos para el propietario

**0. Comprobar que los eventos llegan.** Los eventos personalizados de Vercel
Web Analytics son función del plan Pro. En el proyecto de Vercel → Analytics →
Events, `espacio_abierto` tiene que aparecer con cifras; si no aparece, no hay
nada que exportar y el resto de pasos espera a cambiar de plan (es la
verificación contra producción que el backlog dejó pendiente el 2026-08-30,
al arreglar `/_vercel` en el proxy de borde).

**1. Espacios y vistas.** En Analytics → Events, periodo «Last 30 days»,
evento `espacio_abierto`:

1. Propiedad `espacio`: anotar los **visitantes** de cada valor. Cada uno es
   una fila con la columna `vista` vacía.
2. Para cada espacio con vistas (`mercado`, `competencia`, `oportunidades`,
   `cuentas`, `direccion`, `ajustes`, `ops`, `mi-pipeline`): filtrar
   `espacio = <ese>` y mirar la propiedad `vista`. Cada valor es una fila con
   las dos columnas.
3. Guardar como CSV (UTF-8) con la cabecera `espacio,vista,visitors`:

   ```csv
   espacio,vista,visitors
   radar,,<n>
   mercado,,<n>
   mercado,tiempo,<n>
   ```

4. `make inventario-uso ARGS="espacios --csv ruta/al/export.csv"` y pegar la
   tabla aquí, sustituyendo la de abajo. Las filas marcadas «**sí** (< umbral)»
   necesitan su decisión escrita en la columna correspondiente; las «fuera del
   catálogo» son claves que ya no existen (por ejemplo `empresas`, absorbido
   por Competencia el 2026-10-12) y no cuentan como espacio vivo.

Quien tenga el conector de Vercel en Claude puede sacar las mismas cifras con
su agregación de eventos en vez de copiarlas del panel; el CSV de entrada es el
mismo.

**2. API.** En Render → `tenderflow-prometheus` → Shell:

```sh
wget -qO- 'http://localhost:9090/api/v1/query?query=sum+by+%28method%2C+handler%29+%28increase%28http_requests_total%7Bjob%3D%22tenderflow-api%22%7D%5B30d%5D%29%29'
```

Pegar la respuesta en un fichero local y ejecutar
`make inventario-uso ARGS="api --prom-json ruta/respuesta.json"`. Antes,
comprobar que hay 30 días de serie: si Prometheus se recreó hace menos (su
disco es `prometheus-data`) o el scrape no tenía el secret file
`/etc/secrets/metrics_token` (ver `observability/prometheus.render.yml`), la
ventana real es más corta y una operación «sin llamadas» puede ser solo una
operación que no se llamó en esos días. Desde dentro de la red privada de
Render, `--prometheus http://tenderflow-prometheus:9090` hace la consulta
directamente. La lista que salga se copia como bloque de comentario al final
de `api/superficie_congelada.txt` (el script de la superficie ignora las
líneas `#`) y cada candidata se decide aparte: sin llamadas en 30 días no es
lo mismo que sin consumidor —hay operaciones de uso mensual o solo de
administración—, igual que en la retirada de analítica de
`docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md`.

### Tabla de espacios y vistas

Catálogo de `web/src/lib/console-spaces.ts` y `web/src/lib/space-views.ts` a
2026-10-25. `ops` solo lo ven administradores: su porcentaje bajo no es
señal de sobra por sí solo.

| Espacio | Vista | Visitantes 30 d | % | Decisión |
|---|---|---:|---:|---|
| `resumen` | — | pendiente de exportar | — | — |
| `radar` | — | pendiente de exportar | — | — |
| `detalle` | — | pendiente de exportar | — | — |
| `oportunidades` | — | pendiente de exportar | — | — |
| `oportunidades` | `tablero` | pendiente de exportar | — | — |
| `oportunidades` | `cartera` | pendiente de exportar | — | — |
| `oportunidades` | `rendimiento` | pendiente de exportar | — | — |
| `mercado` | — | pendiente de exportar | — | — |
| `mercado` | `tiempo` | pendiente de exportar | — | — |
| `mercado` | `cpv` | pendiente de exportar | — | — |
| `mercado` | `calendario` | pendiente de exportar | — | — |
| `mercado` | `geografia` | pendiente de exportar | — | — |
| `mercado` | `tecnologias` | pendiente de exportar | — | — |
| `mercado` | `organos` | pendiente de exportar | — | — |
| `mercado` | `clusters` | pendiente de exportar | — | — |
| `mercado` | `proyectos` | pendiente de exportar | — | — |
| `mercado` | `renovaciones` | pendiente de exportar | — | — |
| `cuentas` | — | pendiente de exportar | — | — |
| `cuentas` | `seguidas` | pendiente de exportar | — | — |
| `cuentas` | `mercado` | pendiente de exportar | — | — |
| `direccion` | — | pendiente de exportar | — | — |
| `direccion` | `resultado` | pendiente de exportar | — | — |
| `direccion` | `carga` | pendiente de exportar | — | — |
| `direccion` | `actividad` | pendiente de exportar | — | — |
| `competencia` | — | pendiente de exportar | — | — |
| `competencia` | `competidores` | pendiente de exportar | — | — |
| `competencia` | `utes` | pendiente de exportar | — | — |
| `competencia` | `empresas` | pendiente de exportar | — | — |
| `competencia` | `revision` | pendiente de exportar | — | — |
| `investigador` | — | pendiente de exportar | — | — |
| `mi-pipeline` | — | pendiente de exportar | — | — |
| `mi-pipeline` | `agenda` | pendiente de exportar | — | — |
| `mi-watchlist` | — | pendiente de exportar | — | — |
| `mi-perfil` | — | pendiente de exportar | — | — |
| `ajustes` | — | pendiente de exportar | — | — |
| `ajustes` | `sesiones` | pendiente de exportar | — | — |
| `ajustes` | `seguridad` | pendiente de exportar | — | — |
| `ajustes` | `claves` | pendiente de exportar | — | — |
| `ajustes` | `notificaciones` | pendiente de exportar | — | — |
| `ajustes` | `cuenta` | pendiente de exportar | — | — |
| `equipo` | — | pendiente de exportar | — | — |
| `ops` | — | pendiente de exportar | — | — |
| `ops` | `observabilidad` | pendiente de exportar | — | — |
| `ops` | `ejecuciones` | pendiente de exportar | — | — |
| `ops` | `calidad` | pendiente de exportar | — | — |
| `ops` | `etiquetado` | pendiente de exportar | — | — |
| `ops` | `administracion` | pendiente de exportar | — | — |

### Operaciones de la API sin llamadas en 30 días

Catálogo: las operaciones de `api/superficie_congelada.txt` más las `NUEVAS`
justificadas de `scripts/check_api_surface.py`. Llamadas por operación:
**pendiente de exportar** (paso 2). Ninguna operación se ha marcado todavía
como candidata.

## Uso real por ruta (pageviews de Vercel, 2026-09-25 a 2026-10-25)

Primera medición con datos reales, tomada el 2026-10-25 desde Vercel Web
Analytics por ruta de Next.js. **No son los eventos de producto**: el proyecto
está en el plan Hobby y los eventos personalizados exigen Pro (la API responde
`402`), así que el catálogo `EventosProducto` se emite y se pierde. Las
pageviews sí se guardan, y una ruta equivale a un espacio o a una vista.

| Ruta | Visitantes | Pageviews |
|---|---:|---:|
| `/resumen` | 61 | 235 |
| `/detalle` | 47 | 146 |
| `/login` | 40 | 80 |
| `/oportunidades` | 27 | 48 |
| `/mercado` | 24 | 56 |
| `/oportunidades/[id]` | 21 | 35 |
| `/radar` | 21 | 38 |
| `/investigador` | 18 | 30 |
| `/cuentas` | 17 | 26 |
| `/ops` | 16 | 22 |
| `/direccion` | 15 | 26 |
| `/competencia` | 14 | 31 |
| `/` (portada) | 13 | 17 |
| `/mi-pipeline` | 13 | 22 |
| `/equipo` | 12 | 15 |
| `/mi-perfil` | 10 | 18 |
| `/mi-watchlist` | 10 | 14 |
| `/ajustes` | 9 | 14 |
| `/cuentas/[id]` | 8 | 10 |
| `/competencia/empresa/[empresaId]` | 7 | 10 |
| `/empresas` | 7 | 11 |
| `/restablecer-contrasena` | 6 | 10 |
| `/licitaciones/[ccaa]/[slug]/[ref]` | 3 | 5 |
| `/cpv/[codigo]` | 2 | 3 |
| `/licitaciones` | 2 | 2 |
| `/solicitud-recibida` | 2 | 2 |
| `/cpv` | 1 | 2 |
| `/licitaciones/[ccaa]` | 1 | 2 |
| `/metodologia` | 1 | 1 |
| `/verificar-correo` | 1 | 1 |

Total: 61 visitantes únicos y 934 pageviews en 30 días. El umbral del 2 % del
ítem de telemetría son 19 pageviews.

**Lo que dice el dato, y lo que no.** Con este volumen ningún espacio de la
consola está muerto: el que menos, Ajustes, tiene 9 visitantes. Lo que sí está
por debajo del umbral es toda la **superficie pública** (`/licitaciones`,
`/cpv`, `/metodologia`: 10 pageviews entre las tres), que existe para SEO y
hoy no recibe tráfico orgánico; y `/empresas`, que ya se fusionó en
Competencia el 2026-10-12 y sigue recibiendo visitas por enlaces viejos. Las
decisiones por fila que pide el ítem no se pueden tomar con 61 visitantes y
sin eventos de acción: la tabla fija la línea base, no cierra el ítem.

## Operaciones de la API sin consumidor en el repo (2026-12-01)

La mitad de R1/R2 (plan 2026-10, Ola 3) que no necesita producción: quién, **en
el repo**, llama a cada una de las 316 operaciones (`api/superficie_congelada.txt`
más las `NUEVAS` de `scripts/check_api_surface.py`). La otra mitad, las llamadas
de 30 días de `http_requests_total`, sigue sin lectura (sección anterior).

Se regenera con:

```bash
make inventario-uso ARGS=consumidores
```

y el bloque de candidatas del final de `api/superficie_congelada.txt` con
`make inventario-uso ARGS="consumidores --bloque"`.

**Cómo se cuenta.** `scripts/inventario_uso.py` extrae cada ruta `/api/v1/…`
citada en las cinco fuentes del plan —`web/src` (sin tests, mocks ni el
cliente generado), `mcp_server/`, `docs/integraciones/`, los E2E de `web/e2e/`
y los tests de escenario— con el método que se ve en la llamada
(`apiMutate("POST", …)`, `fetch(…, {method})`, `cliente.post(…)`, `PATCH /…` en
un doc) y la casa con el catálogo; la ruta literal gana a la parametrizada, como
en el enrutador. Dos fuentes más solo sirven para no proponer lo que sí se usa:
`enlaces` (las URLs que reparte el backend: la baja de un correo, el enlace del
calendario, una descarga firmada) e `infra` (sondeos de Render, compose y CI).
Los terceros que ningún grep encuentra (el callback de OAuth, GitHub Secret
Scanning, el «un clic» de `List-Unsubscribe`) están declarados con su motivo en
`CONSUMIDORES_FUERA_DEL_REPO`. El router sale del AST de `api/routes/` y lo
público de `api/contrato_publico.py`.

**Cuándo la ruta se arma lejos de la llamada.** Si la ruta vive en una
variable (`const url = …`, `ajustes = f"…"`) o la devuelve un helper
(`kitUrl(id, "/responsable")`, `pedir("/hubs")`), cuenta donde se usa, con el
método de esa llamada y el sufijo literal que reciba; dos literales unidos con
`+` se leen como uno. Si en la llamada no se ve el método, se toma GET (el de
`fetch`), o el único que tenga la ruta; con varios y sin GET no se adivina y
la referencia queda listada al final del informe, sin contar (hoy, ninguna).

**Límites.** Una variable vale hasta que otra asignación reutiliza su nombre,
sin ámbito de bloque: un `url` homónimo en otra función que no lo reasigne
heredaría la ruta. Un helper exportado y llamado desde otro fichero cuenta
donde se define, como GET. Un sufijo que no sea literal (`kitUrl(id, sufijo)`)
se pierde. Un consumidor fuera del repo que no esté declarado (un integrador
con su clave, un script del propietario) no se ve: para eso es la mitad de
Prometheus. `mcp_server/` no llama a la API, lee la base directamente: su
columna es 0 por construcción. El 2026-12-01 una revisión independiente
encontró cinco falsos positivos de la primera versión (ruta en variable, en un
helper con sufijo y unida con `+`); los fija `tests/test_unit_inventario_uso.py`.

**Lo que dicen `audit_log` y `access_log` (MCP de solo lectura, 30 días al
2026-12-01).** Las cifras salen de estas consultas:

```sql
-- audit_log: acciones de 30 días (detail no se lee salvo para el origen de api_key.revoked)
SELECT action, count(*), count(DISTINCT coalesce(user_id::text, user_key))
FROM audit_log WHERE created_at >= to_char(now() - interval '30 days', 'YYYY-MM-DD')
GROUP BY action ORDER BY 2 DESC;
-- access_log: inicios de sesión por método
SELECT auth_method, count(*), count(DISTINCT user_id)
FROM access_log WHERE logged_in_at >= to_char(now() - interval '30 days', 'YYYY-MM-DD')
GROUP BY auth_method;
```

`access_log` solo guarda inicios de sesión: 42 (34 por Google, 8 por
contraseña). `audit_log` solo lo escriben unas 50 operaciones, todas de
escritura: 48 cuyo handler de `api/routes/` nombra una constante de
`shared/audit_events.py` (leído por AST, como `leer_routers`), más las que la
escriben desde un helper, como `POST /feedback`. **Ninguna lectura deja
rastro**, así que no confirma ni descarta ninguna de las 23 candidatas que son
GET. En la ventana, 1.342 de las 1.459 filas (92 %) son `mcp.*`, del servidor
MCP; las de la API son `api_key.revoked` (89, todas con `origen=administracion`
en `detail`, es decir `DELETE /admin/api-keys/{key_id}`, el 2026-12-01),
`auth.login_success` (8), `feedback.submitted` (8),
`export.calendar_link_created` (4), `auth.logout` (3), `user.admin_changed`
(2), `user.deactivate` y `user.reactivate` (1 y 1) y `dedupe.review_resolved`
(1). Cuatro candidatas auditan su éxito y no tienen ninguna fila en 30 días:
`POST /auth/logout-all` (`auth.logout_all`), `POST`/`DELETE
…/plantillas-miembro` (`org.settings_updated`, que no aparece por ninguna vía)
y `POST /tecnologias/keywords/sembrar` (`tecnologias_keyword.seeded`).

Operaciones en el catálogo: 316. De `/api/v1` sin consumidor en web, mcp, docs, e2e, escenario: 48; de ellas, **sin ningún consumidor en el repo: 36** (2 del contrato público, 34 internas). Las demás las llama un enlace que reparte el backend, la infraestructura o un tercero (columna «Otro consumidor»).

Operaciones con consumidor, por fuente: web 257, mcp 0, docs 6, e2e 20, escenario 139, enlaces 11, infra 2.

### Contrato público (retirarlas pide RFC, `docs/api-design.md`): 3

| Router (`api/routes/`) | Operación | Otro consumidor |
|---|---|---|
| `exports` | `GET /api/v1/exports/calendario.ics` | enlaces |
| `licitaciones/adjudicaciones` | `GET /api/v1/adjudicaciones` | — |
| `licitaciones/listado` | `POST /api/v1/licitaciones/bulk-get` | — |

### Internas: 45

| Router (`api/routes/`) | Operación | Otro consumidor |
|---|---|---|
| `admin_users` | `GET /api/v1/admin/users/{user_id}` | — |
| `analytics` | `GET /api/v1/analytics/compare-periods` | — |
| `analytics` | `GET /api/v1/analytics/forecast/estacionalidad` | — |
| `analytics` | `GET /api/v1/analytics/forecast/retendering` | — |
| `analytics` | `GET /api/v1/analytics/pipeline` | — |
| `analytics` | `GET /api/v1/analytics/resumen/sankey` | — |
| `analytics` | `GET /api/v1/analytics/resumen/top` | — |
| `auth/oauth` | `GET /api/v1/auth/oauth/google/authorize` | el botón de acceso pide `/auth/oauth/{provider}/authorize`; con google la sirve esta ruta literal, declarada antes |
| `auth/oauth` | `GET /api/v1/auth/oauth/google/callback` | Google redirige aquí (`OAUTH_REDIRECT_URI`) |
| `auth/oauth` | `GET /api/v1/auth/oauth/{provider}/callback` | el proveedor OAuth redirige aquí (`_provider_redirect_uri`) |
| `cuentas` | `DELETE /api/v1/etiquetas/{etiqueta_id}` | — |
| `eventos` | `GET /api/v1/eventos` | — |
| `exports` | `GET /api/v1/exports/descargas/{job_id}` | enlaces |
| `feedback` | `GET /api/v1/feedback/asistente/peores` | — |
| `feedback` | `GET /api/v1/feedback/asistente/resumen` | — |
| `health` | `GET /api/v1/health/live` | — |
| `health` | `GET /api/v1/health/ready` | infra |
| `jobs` | `GET /api/v1/jobs/{job_id}` | — |
| `licitaciones/analitica` | `GET /api/v1/licitaciones/{id_externo:path}/explain` | — |
| `licitaciones/analitica` | `GET /api/v1/licitaciones/{id_externo:path}/tech-scores` | — |
| `licitaciones/pliegos` | `POST /api/v1/licitaciones/{id_externo:path}/embeddings-async` | — |
| `licitaciones/pliegos` | `POST /api/v1/licitaciones/{id_externo:path}/ficha-pliego/extract` | — |
| `me` | `POST /api/v1/auth/logout-all` | — |
| `models` | `GET /api/v1/models/{name}` | — |
| `models` | `POST /api/v1/models/{name}/activate/{version}` | — |
| `models` | `GET /api/v1/models/{name}/versions` | — |
| `notifications` | `GET /api/v1/notifications/baja` | enlaces |
| `notifications` | `POST /api/v1/notifications/baja` | el cliente de correo, con el «un clic» de `List-Unsubscribe` (RFC 8058) |
| `notifications` | `POST /api/v1/notifications/read` | — |
| `organization_settings` | `GET /api/v1/organizations/{organization_id}/plantillas-miembro` | — |
| `organization_settings` | `POST /api/v1/organizations/{organization_id}/plantillas-miembro` | — |
| `organization_settings` | `DELETE /api/v1/organizations/{organization_id}/plantillas-miembro/{plantilla_id}` | — |
| `organizations` | `GET /api/v1/organizations/active` | — |
| `pursuits` | `GET /api/v1/pursuits/adjuntos/{attachment_id}/descargar` | enlaces |
| `pursuits` | `DELETE /api/v1/pursuits/{pursuit_id}/tasks/{task_id}` | — |
| `security` | `GET /api/v1/security/audit/verify` | — |
| `security` | `POST /api/v1/security/leaked-key` | GitHub Secret Scanning |
| `stream` | `GET /api/v1/licitaciones/stream` | — |
| `tecnologias_keywords` | `DELETE /api/v1/tecnologias/keywords` | — |
| `tecnologias_keywords` | `GET /api/v1/tecnologias/keywords` | — |
| `tecnologias_keywords` | `PUT /api/v1/tecnologias/keywords` | — |
| `tecnologias_keywords` | `GET /api/v1/tecnologias/keywords/impacto` | — |
| `tecnologias_keywords` | `POST /api/v1/tecnologias/keywords/sembrar` | — |
| `watchlist_rules` | `GET /api/v1/watchlist/rules/baja` | enlaces |
| `watchlist_rules` | `POST /api/v1/watchlist/rules/baja` | el cliente de correo, con el «un clic» de `List-Unsubscribe` (RFC 8058) |

Ninguna se retira aquí: cada fila «—» es candidata, no decisión (R2 es del
propietario, y antes de borrar pide el dato de llamadas y el caso de uso
actualizado).

## Móvil (2026-11-23)

Revisión de la consola a 375 × 812, 320 × 640 y 812 × 375 con la BD sembrada
del E2E. Ninguna pantalla desbordaba el documento (lo fija
`responsive.spec.ts` desde 2026-09), pero el contenido seguía siendo de
escritorio:

- **La campana y «Buscar» no se veían**: vivían al final de la barra de
  ámbito, que en móvil se desplaza en horizontal, a ~450 px de scroll.
- **Cientos de textos a 11 px** (74 en el Resumen, 177 en /detalle).
- **/detalle era una tabla de 860 px**: el importe, el plazo y el score, a dos
  pantallazos del título.
- **Filas que estrujaban el texto**: el selector de organización desbordaba
  Equipo; «Primeros pasos», los avisos con acción, las cifras (`StatCell`) y
  varias filas de la ficha de oportunidad cortaban o partían el texto en
  columnas de dos palabras.
- **Campos a 12-13 px** en una veintena de sitios: zoom al enfocar en iOS.
- **La barra de ámbito medía ~830 px** a 375: se desplazaba en horizontal con
  los chips, «Vistas» y «Exportar» fuera de la pantalla. Ahora es una fila de
  resumen que abre el editor en una hoja inferior.

Decisiones del dueño (2026-11-23): barra inferior en vez de hamburguesa; la
escala tipográfica sube un escalón por debajo de `md`; el alcance es toda la
consola, con el triaje pulido a fondo. Lo que se hizo, y dónde vive, está en
DESIGN.md («Layout», «Typography», «Navigation», «Dianas táctiles»).

Fuera a propósito en móvil: en las pantallas que no aplican el ámbito, la
barra de ámbito no se pinta y con ella «Exportar» (exporta el ámbito, que esa
pantalla no aplica; en las que sí, está en la hoja del ámbito); en /detalle, la
cabecera de columnas (el orden se elige en «Ordenar por»).

Cerrado el 2026-11-30: lo que la cabecera de /detalle daba en móvil se reparte.
Cada celda de dato de la tarjeta lleva el nombre de su columna para el lector
(`RotuloMovil`, `sr-only md:hidden`: «Importe: 942.990 €»), salvo «Estado» con
valor, que ya se nombra en la chapa con un `aria-label` (lo lee Chromium; si
VoiceOver o TalkBack lo ignoran sobre un `span`, no está comprobado), y el
título, que es el nombre de la fila. Al vaciar la selección desde la barra, el
foco pasa a la fila del cursor en vez de caer a `body`. Se descartó
dejar la cabecera oculta solo a la vista: sus botones de orden y su casilla
serían paradas de foco invisibles, y con la tabla en `display: block` cada motor
decide si conserva la semántica de tabla. «Seleccionar todas las filas de la
página» va en la barra de selección, solo por debajo de `md`; para que se viera,
la barra pasa a dos líneas en móvil (medía 556 px y a 375 se salía 90 px por
cada lado) y la tabla reserva su alto al final mientras hay selección. Límite:
la casilla aparece con la barra, así que hay que marcar una fila antes. Lo
comprobado es el árbol de accesibilidad de Chromium a 375 × 812 (y el escritorio,
igual que antes) más los tests de `detalle-fila`, `detalle-seleccion` y
`accessibility.spec.ts`; sin VoiceOver ni TalkBack reales, no la experiencia de
quien los usa.

Lo que queda: el móvil apaisado ya mide `md` de ancho y recibe el diseño de
escritorio con 375 px de alto (se quitó la franja de primer uso con poco alto,
pero el Radar sigue enseñando pocas filas). Probado con Chromium emulando un
teléfono táctil; sin dispositivo real ni Safari.

Cerrado el 2026-11-26: las hojas laterales se apartan de la muesca y del
indicador de inicio con bordes transparentes del ancho de cada `safe-area-inset`
(`ui/sheet.tsx`; un relleno lo anularía el `p-0` de los inspectores), y la
bandeja de comparación, los toasts y la barra de selección de /detalle suman el
indicador también donde no hay barra inferior (`--alto-barra-inferior`). Con
inset cero, la hoja y la bandeja miden lo mismo que antes a 812×375; con muesca
real no se ha visto, porque Chromium no la emula. Y la celda «Activas» de
/resumen ya no rehace su HTML al hidratar: la barra de ámbito, en el layout,
creaba la clave de `/analytics/overview` antes que el `HydrationBoundary` de la
página, y TanStack solo hidrata una clave existente en un efecto, que en el
servidor no corre (`analyticsKeys.overview` en `lib/query-keys.ts`).

## Un acento, una tinta (2026-12-05)

Una auditoría de «aspecto de IA» sobre las pantallas renderizadas con datos
sembrados (Resumen, Mercado, Competencia, Mi perfil, Oportunidades, Detalle en
oscuro y login) encontró que la consola seguía pintando de color cosas que no
avisaban de nada. El dueño pidió implementarla entera. Lo que cambió:

- **Bandas de score con un solo acento.** Caliente es el único naranja
  (`--score-hot`); Atractiva va en tinta (`--score-warm`) y Tibia y Descarte en
  gris (`--score-cold`, `--score-skip`). Antes eran cuatro colores que
  competían con el botón principal. `--urgency-low` pasa también a gris: lo que
  no es urgente no lleva color. `ChipBanda` conserva el relleno en los dos
  temas para todas las bandas (lo fija su test de contraste), y la imagen
  Open Graph usa los mismos tonos.
- **Gráficos sobrios.** Una serie es el naranja (`SERIE_PRINCIPAL`); varias
  siguen naranja, tinta y gris (`SERIES_SOBRIAS`, `getSerieSobria`) y «el
  resto» va en `SERIE_RESTO`. La rejilla es continua y del color de
  `--divider`, sin línea de eje ni marcas, y los ticks van en `tf-micro`
  con cifras tabulares, todo desde `globals.css` en vez de prop a prop. Los
  meses del eje X salen cortos (`formatMonth(p, true)`) y las barras tienen
  un ancho máximo.
- **Un cero no lleva tono.** Las cifras de `StatCell` solo se pintan de
  aviso o de éxito cuando hay algo que avisar (`tablero-metricas.tsx`). La
  variación interanual de `tendencias-kpis.tsx` va sin tono: compara las
  mismas fuentes los dos años, y que se licite más no es bueno ni malo.
- **Resumen de arriba abajo.** Sin nada que cierre en 48 h, «Cierran en
  48 h» es una línea encima de «Tu día» y no un panel con un 0 de titular;
  «Tu día» sin nada pendiente es una frase con su enlace al Radar, sin
  cifras a cero ni tira de días. El panel de cobertura de Tecnologías solo
  sale cuando avisa de algo. Las filas usan mitades iguales.
- **Espaciado en pasos enteros.** Por encima de 2 no hay medios pasos de
  `gap`/`space` (regla 16 de `restriccionesDeAspecto`); se aplicó en 46
  ficheros.
- **Login sin partículas.** La red animada (D4, revisada el 2026-10-04) se
  retira: la puerta es la composición editorial y el formulario, sin fondo en
  movimiento. Sus tests se borraron con ella y `login/page.test.tsx` fija que
  no vuelva un `canvas`.

## Más dato dibujado, el mismo color (2026-12-21)

El dueño pidió una aplicación «mucho más visual». La regla de «Un acento, una
tinta» sigue: lo que crece es el dato dibujado, no la paleta.

- **Mapa por comunidades propio** (`web/src/components/charts/mapa-espana.tsx`),
  en Mercado, en la portada y en el índice público, con los contornos generados
  por `web/scripts/gen-contornos-ccaa.mjs`. Sustituye al mapa de Leaflet.
- **Radar y ficha dibujan** la puntuación, el plazo y el reparto de ofertas con
  los primitivos de `web/src/components/console/dibujos.tsx`. Una barra nueva
  sale de ahí, sin atributo `style` (la CSP no lo permite).
- **Oportunidades se lee como embudo**, y retirar una pide su propia causa.
- **Cada vista de Mercado empieza por su conclusión**, compuesta con las cifras
  que ya da la API. Clusters y proyectos, experimentales, siguen sin titular.
- **Vista de presentación de la oportunidad** (CU-40): una pantalla para el
  comité, con la decisión en el pie. No tiene datos propios; lo que falta dice
  por qué falta. Va en un `next/dynamic`, fuera del First Load de la ficha.
- **Aviso de fuente parada** en la consola: si una fuente deja de publicar, se
  dice en vez de enseñar una lista que parece al día.

Se deja como estaba: los `<select>` nativos y la tira de cierres del Radar.

## Retrabajar antes que añadir (2026-12-25)

El dueño preguntó si tocaba retrabajar lo que hay o hacer cosas nuevas. La
respuesta fue retrabajar, sin rediseño ni pantallas nuevas.

- **«Detalle» se llama «Licitaciones».** El nombre no decía que ahí están todas,
  frente al Radar, que trae las que encajan. Las dos pantallas se enlazan entre
  sí. La ruta `/detalle`, la clave del espacio y el código conservan el nombre
  antiguo: cambiarlos rompería enlaces y la serie de `espacio_abierto`.
- **No se unieron Radar y Licitaciones.** Una ordena por encaje y se recorre
  descartando; la otra filtra, compara y exporta sobre el conjunto entero.
- **Menú en dos bloques.** Agenda y Watchlist suben con el trabajo diario;
  perfil, ajustes y organización van al pie (`GRUPOS_AL_PIE`).
- **Resumen de una cuenta nueva.** Sin ninguna oportunidad, «Para ti» pasa
  delante de lo de hoy y «Tus oportunidades» es una línea, no seis fases a cero.
- **Licitaciones entra en el sistema:** título en la display y `h1`, y los chips
  y el punto de novedad pasan del azul a los neutros.
- **Mapa de competidores:** la burbuja mayor ya no sale cortada ni encima del
  rótulo de su cuadrante.
