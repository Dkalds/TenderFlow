# Agenda, entrega 2: el abanico de días — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pendiente se dibuja como un abanico de días que se abren al pulsarlos, y la lista de hoy queda detrás de «Ver en lista».

**Architecture:** Un módulo puro reparte lo que manda `GET /pursuits/agenda` en tiras y cinta, sin tocar la API. Encima van las piezas (marca, ficha, tira, cinta, pie) en `_components/abanico/`. `use-agenda.ts` sigue siendo el dueño de los datos, los filtros y las acciones: el abanico y la lista beben del mismo sitio, y `agenda-view.tsx` elige cuál se pinta.

**Tech Stack:** Next.js 16, React 19, Tailwind v4, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-31-agenda-abanico-design.md` (§3.2, §3.4, §3.5, §6). Lo visual, la maqueta que enlaza.

## Global Constraints

- La API no cambia. Sin campos nuevos, sin reordenar lo que cae el mismo día (ADR-014).
- «Atrasado» y «Más adelante» solo salen si tienen algo; «Sin fecha», igual. Hoy, los 15 días y 16–30, siempre.
- Rampa: día 1 `rgb(12,44,37)` → día 7 `rgb(9,103,78)`; día 8 `rgb(98,209,162)` → día 15 `rgb(196,236,218)`. En oscuro se invierte.
- Escala `tf-*`, radios `rounded-xl` (tira) y `rounded-md` (ficha), `Button size="sm"`, sin `title=` nativo, tuteo, 300 líneas por fichero.
- Movimiento: 200 ms como mucho; nada con teclado ni con movimiento reducido.
- Skills antes de editar: `ponytail` (lite) e `impeccable` (`reference/craft-floor.md`); `emil-design-eng` para el movimiento.
- Antes de cada commit con pantalla: 1440, 1200 y 390 px, en claro y en oscuro, con datos de sobra y sin datos.
- Sin `--no-verify`; sin PR hasta que el propietario lo pida.

## Decisiones que el diseño dejaba abiertas

- **Todo contrato con fecha va en la cinta**, también el que ya tiene la renovación preparada y acaba en 30 días: la cinta dura «hasta que acaba el contrato». La renovación anticipada sigue la misma regla: en la cinta si su ventana está abierta o se abre en 30 días, y en «Más adelante» si queda más.
- **La barra de la cinta empieza en la tira del día en que se abre la ventana** (o en Hoy) y llega a la del fin del contrato, o al borde.
- **«Atenuar» es quedarse sin rótulo, no bajar la opacidad del texto:** con un contador puesto, lo que no cuenta conserva su marca en tenue y pierde el rótulo, y en la tira abierta pasa a fila. Un texto al 40 % no se lee.
- **Las tiras se tumban por debajo de 64 rem de contenedor**, no de pantalla: es lo que ocupan ocho tiras con rótulo y una abierta. En la práctica, a menos de ~1.150 px de ventana.
- **Abrir anima el ancho 200 ms** (`grid-template-columns`): es un acordeón, la excepción que ya usa `chat-thread.tsx`. Solo con el puntero.
- **Siempre hay una tira abierta.** Pulsar la abierta no la cierra.
- **Con la lista abierta, «Compromisos» se queda en la lista:** cambiar de carril escribe `lista=1`, y a las tiras se vuelve con «Ver por días».

## Review Focus

1. **Quien solo tiene catorce oportunidades por cerrar** entra en Atrasado con «Retirar las 14», no en un Hoy vacío. → Task 1 y 4.
2. **Resolver lo último del día abierto:** la tira se vacía bajo los pies; se abre la siguiente que toque y no queda un hueco ni un foco perdido. → Task 4.
3. **`?filtro=sin_paso` cuando solo lo cumple una renovación anticipada:** está en la cinta, no en una tira; tiene que verse encendida y abierta. → Task 1 y 5.
4. **De madrugada o desde Canarias:** el número de cada tira es el día de Madrid, el mismo reloj que `dias_restantes`. → Task 3.
5. **Enlaces viejos `?carril=triaje` sin reglas activas y `?filtro=` que no existe:** abanico normal, sin lista vacía. → Task 5.

---

### Task 1: Repartir en tiras y cinta

**Files:**
- Create: `web/src/app/(dashboard)/mi-pipeline/_components/abanico/abanico-tiras.ts`
- Test: `web/src/app/(dashboard)/mi-pipeline/_components/abanico/__tests__/abanico-tiras.test.ts`

**Interfaces:**
- Produces:
  ```ts
  type ClaveTira = "atrasado" | "hoy" | `dia-${number}` | "quincena" | "despues" | "sin_fecha";
  interface Compromiso { item: PipelineAgendaItem; cuelgan: PipelineAgendaItem[] }
  interface Tira { clave: ClaveTira; dia: number | null; compromisos: Compromiso[]; segundo: Compromiso[] }
  interface Abanico { tiras: Tira[]; cinta: Compromiso[] }
  function repartir(items: readonly PipelineAgendaItem[]): Abanico
  function deLaTira(tira: Tira): Compromiso[]              // los dos bloques, seguidos
  function cuantos(compromisos: readonly Compromiso[]): number   // con lo que cuelga
  function cuentaEn(c: Compromiso, filtro: AgendaContador): boolean
  function tiraDeEntrada(abanico: Abanico, filtro: AgendaContador | null): ClaveTira
  ```
  `dia`: 0 en Hoy, 1–15 en su tira, `null` en las demás. `segundo` es «Por cerrar» en Atrasado y «Presentadas, a la espera» en Sin fecha.

Reglas, en este orden: `plazo_pasado` → Atrasado (segundo); `en_resolucion` → Sin fecha (segundo); sin `dias_restantes` → Sin fecha; contrato o anticipada a 30 días o menos → cinta; `vencida` o días negativos → Atrasado; 0 → Hoy; ≤ 15 → su día; ≤ 30 → 16–30; el resto → Más adelante.

Cuelga de su oportunidad (mismo `pursuit_id`) la tarea o el plazo que cae en la misma tira, el mismo día y el mismo tramo (`bandaDe`), y el plazo del pliego sin fecha esté donde esté su oportunidad. 16–30 y Más adelante se ordenan por `dias_restantes`: la API ordena por grupo, y al separar un grupo por días su orden deja de ser el de las fechas. La cinta, por `fecha_fin_efectiva`.

- [ ] **Step 1: Tests**
  - `it.each` de `kind` × `banda` (seis clases, ocho tramos, con días coherentes con el tramo): tras quitar `aunNoPideNada`, cada item sale exactamente una vez entre tiras y cinta.
  - Las tiras vacías: sin items hay 17 (Hoy, 15 días y 16–30), todas vacías, y la cinta también.
  - Doce cosas el mismo día: una tira con doce, en el orden de llegada.
  - Una oportunidad a 5 días con una tarea a 5 y otra a 2: la primera cuelga, la segunda va a `dia-2`.
  - Un plazo del pliego sin fecha cuelga de su oportunidad en `dia-5`, en 16–30, presentada y anticipada; sin su oportunidad delante, va a Sin fecha.
  - Tarea vencida y oportunidad por cerrar de la misma oportunidad: cada una en su bloque.
  - 16–30 con fechas [28, 18]: sale [18, 28]. Cinta con fines [2027-06, 2027-02, null]: 02, 06, null.
  - Contrato con ventana abierta, con ventana a 20 días y preparado que acaba en 10: cinta. Sin fecha de fin: Sin fecha. Anticipada a 20 días: cinta; a 90: Más adelante.
  - `tiraDeEntrada`: primer día con algo desde Hoy (también 16–30 y Más adelante); si no, Atrasado; si no, Hoy. Con filtro, la primera de izquierda a derecha que lo tenga, contando lo que cuelga; si solo está en la cinta, la de sin filtro.
- [ ] **Step 2:** `cd web && npx vitest run "abanico-tiras"`. Esperado: falla porque el módulo no existe.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** En verde; `make web-typecheck`. Commit.

### Task 2: Los colores de las tiras y el número gigante

**Files:**
- Modify: `web/src/app/globals.css`, `web/src/lib/cn.ts`, `DESIGN.md`
- Create: `web/src/app/(dashboard)/mi-pipeline/_components/abanico/abanico-color.ts`
- Test: `web/src/lib/__tests__/contraste-tokens.test.ts`, `web/src/app/(dashboard)/mi-pipeline/_components/abanico/__tests__/abanico-color.test.ts`

**Interfaces:**
- Produces: tokens `--dia-1`, `--dia-7`, `--dia-8`, `--dia-15`, `--dia-cerca-foreground` (1–7) y `--dia-lejos-foreground` (8 en adelante), en `:root` y `.dark`, expuestos como `--color-dia-*`. Tallas `--text-tf-dia` (13rem) y `--text-tf-dia-corto` (7.75rem).
  ```ts
  function mezclaDelDia(dia: number): { desde: string; hasta: string; pct: number }   // tokens y tanto por uno
  function fondoDelDia(dia: number): string   // color-mix(in srgb, …)
  ```

- [ ] **Step 1: Tests**
  - Para cada día de 1 a 15 y en los dos temas, el color mezclado (`mezcla` de `@/test/contraste` con `mezclaDelDia`) da 4,5:1 o más con su tinta.
  - Claro: la luminancia sube del día 1 al 15. Oscuro: baja. (Lo cercano es lo que más pesa.)
  - `destructive` sobre `destructive/10` sobre `background` da 4,5:1 en los dos temas: es la tira de Atrasado.
  - `fondoDelDia(1)` y `(7)` son sus tokens sin mezcla útil: `pct` 0 y 1.
- [ ] **Step 2:** Correr. Esperado: falla por token ausente.
- [ ] **Step 3:** Implementar tokens, tallas y función. `cn` declara las dos tallas (su test lo exige).
- [ ] **Step 4: `DESIGN.md`:** los tokens en la cabecera, con sus `-dark`; un apartado «Abanico (los días de la Agenda)»; la One Sun Rule y el párrafo de «Sol» ganan la excepción de la Agenda (Hoy, «Sin decidir» y riesgo de cambio); el número gigante en la escala. El comentario de `globals.css` que dice que el amarillo no sale en ningún otro sitio de la consola, igual.
- [ ] **Step 5:** Vitest de los tres ficheros y `pytest tests/test_unit_design_md_tokens.py`. Commit.

### Task 3: Lo que dice cada tira, su marca y su acción

**Files:**
- Create: `_components/abanico/abanico-texto.ts`, `_components/abanico/marca.tsx`, `_components/agenda/acciones-fila.ts` (en `web/src/app/(dashboard)/mi-pipeline/`)
- Modify: `_components/agenda/agenda-accion.tsx`, `_components/agenda/agenda-lista.tsx`, `_components/agenda/apuntar-accion.tsx`, `web/src/components/pursuits/decidir-go-no-go.tsx`, `web/src/app/(dashboard)/oportunidades/_components/preparar-renovacion.tsx`
- Test: `_components/abanico/__tests__/abanico-texto.test.ts`, `__tests__/agenda-view.test.tsx` (sin cambios: la lista se comporta igual)

**Interfaces:**
- Consumes: `Tira`, `Compromiso`, `cuantos` (Task 1).
- Produces:
  ```ts
  type Marca = "oferta" | "sin_decidir" | "tarea" | "presentada" | "renovar";
  function marcaDe(item: PipelineAgendaItem): Marca
  const NOMBRE_MARCA: Record<Marca, string>   // Oferta, Sin decidir, Tarea o plazo, Presentada, Contrato por renovar
  function rotuloDe(item): string             // oferta y contrato: órgano o título; tarea y plazo: lo que hay que hacer
  function diaDeMadrid(dias: number, ahora: Date): Date
  function nombreDeTira(tira: Tira, ahora: Date): { corto: string; numero: string | null; largo: string }
  function resumenDeTira(tira: Tira, ahora: Date, filtro: AgendaContador | null): string   // nombre accesible
  function cuandoDe(item, tira: Tira): string | null   // «hace 3 días», «mié 20 ene», «hasta las 14:00»; null si ya lo dice la tira
  function detalleDe(item): string[]          // línea bajo el título, sin repetir ni la fase ni el cuándo
  function finDeContrato(item): string        // «acaba el 12 de febrero», con el año si no es este
  <MarcaCompromiso item lado={number} />      // aria-hidden; el significado va en el nombre
  function accionesDe(agenda: Agenda, item, onEditarAccion: () => void): AccionesFila
  <AgendaAccion … variante?: "default" | "outline" | "quiet" />   // en una ficha: pisa el tinte y quita la flecha, que el título ya enlaza
  ```

- [ ] **Step 1: Tests** (con `ahora` = 2026-12-31T23:30Z, que en Madrid ya es 1 de enero)
  - `nombreDeTira` de `dia-1` da número `2`; de Hoy, `1`; 16–30 da `17–31 ene`; con el mes partido, `26 ene – 9 feb`.
  - `resumenDeTira`: `"Martes 5 de enero, en 4 días: tarea, Oferta económica"`; con cinco cosas acaba en `"y 2 más"`; con filtro dice cuántas cuentan.
  - `marcaDe`: anticipada y contrato `renovar`; `en_resolucion` `presentada`; go_no_go pendiente `sin_decidir`; plazo del pliego `tarea`.
  - `detalleDe`: el plazo calculado dice de qué sale; la oportunidad adjudicada a otro lo dice; la anticipada, quién lo tiene.
  - `finDeContrato` en el año en curso va sin año; en otro, con él.
- [ ] **Step 2:** Correr. Esperado: falla por módulos ausentes.
- [ ] **Step 3:** Implementar. `accionesDe` sale de `agenda-lista.tsx`, que pasa a usarla. `DecidirGoNoGo`, `ApuntarAccion` y `PrepararRenovacion` admiten la variante.
- [ ] **Step 4:** El test nuevo y toda `agenda-view.test.tsx` en verde. Commit.

### Task 4: La tira, la ficha y el abanico

**Files:**
- Create: `_components/abanico/ficha.tsx`, `_components/abanico/tira.tsx`, `_components/abanico/abanico.tsx`
- Test: `__tests__/abanico.test.tsx`

**Interfaces:**
- Consumes: Tasks 1–3 y `Agenda` (`use-agenda.ts`).
- Produces: `<Abanico agenda={agenda} />` con las tiras; `<Ficha compromiso cuando solida acciones />` y `<FilaCompromiso …/>`, que la cinta reutiliza.

Cada tira ocupada es un `<li>` con un `<button aria-expanded aria-controls>` que **no se desmonta al abrirse** (ahí está el foco) y, abierta, su contenido con scroll propio. Las vacías van sin botón y ocultas al lector. La abierta lleva `aria-disabled` y no se cierra. Flechas, Inicio y Fin mueven el foco entre botones. Tres fichas enteras por tira, contando los dos bloques; desde la cuarta, filas que al pulsarse se vuelven ficha y le pasan el foco. La primera ficha lleva el botón sólido.

Columnas en una variable (`--tiras`): abierta `minmax(19rem, 9.6fr)`, ocupada `minmax(4rem, 1.4fr)` (sin rótulos, `2rem`), vacía `minmax(1rem, .36fr)`, 16–30 vacía `minmax(1.75rem, .7fr)`. Más de ocho ocupadas: solo marcas.

- [ ] **Step 1: Tests**
  - Entra con la primera ocupada abierta; pulsar otra la abre, cierra la primera y el foco sigue en el botón.
  - Cada tira ocupada es un botón con su resumen; una vacía no lo es.
  - ArrowRight desde Hoy lleva el foco a la siguiente ocupada, saltando las vacías; End, a la última.
  - Doce cosas un día: «12 cosas este día», tres fichas y nueve filas; pulsar una fila la vuelve ficha con su acción y el foco en su título.
  - Nueve tiras ocupadas: ningún rótulo a la vista; el nombre accesible los sigue diciendo.
  - Solo por cerrar (catorce): Atrasado abierto y «Retirar las 14» pide la retirada de las catorce. Con una sola, no sale.
  - La tarea que cuelga va dentro de la ficha de su oferta, con «Completar».
  - Al desaparecer lo último de la tira abierta, se abre la que toque de entrada.
  - «Decidir» y «Completar» llaman a las mismas mutaciones que en la lista; un solo botón sólido por tira.
  - Sin nada: Hoy abierto, «Nada para hoy» y «Abrir el Radar». Con algo más adelante y Hoy abierto a mano: lo siguiente, que al pulsarlo se abre.
  - Cargando: las 17 tiras con Hoy abierto y sin ningún «Nada para hoy».
- [ ] **Step 2:** Correr. Esperado: falla por módulo ausente.
- [ ] **Step 3:** Leer `reference/craft-floor.md` e implementar.
- [ ] **Step 4:** En verde. Commit.

### Task 5: La pantalla

**Files:**
- Create: `_components/abanico/cinta.tsx`, `_components/abanico/pie.tsx`
- Modify: `_components/agenda-view.tsx`, `_hooks/use-agenda.ts`, `_components/agenda/agenda-contadores.tsx`, `_components/agenda/agenda-meta.ts` (`CONTADORES`), `_components/agenda/agenda-lista.tsx`, `web/src/components/pursuits/calendario-suscripcion.tsx`
- Test: `__tests__/abanico.test.tsx`, `__tests__/agenda-view.test.tsx` (entra con `?lista=1`)

**Interfaces:**
- Produces en `Agenda`: `compromisos: PipelineAgendaItem[]` (sin filtrar), `enLista: boolean`, `verLista(si: boolean): void`. `CONTADORES[n].frase: [uno, varios]`.

`enLista` es `lista=1` o el carril de triaje activo. El teclado de la lista (J/K/S/X/C) solo escucha con ella. Los contadores pasan a fichas de una línea, en los dos modos: «2 por presentar en 7 días 132,8 mil €», «1 acción vencida o de hoy», «2 por decidir», «2 sin próxima acción», «14 por cerrar».

- [ ] **Step 1: Tests**
  - `/mi-pipeline` pinta el abanico y no la lista; `?lista=1`, la lista y el inspector; `?carril=triaje`, la lista en Por triar; `?carril=triaje` sin reglas, el abanico.
  - «Ver en lista» y «Ver por días» cambian la URL sin navegar y conservan `filtro` y `mios`.
  - En el abanico, `C` y `S` no llaman a ninguna mutación.
  - Con `?filtro=go_no_go`: se abre la primera tira que lo tiene, y el número del contador es el de compromisos encendidos entre tiras y cinta. Lo mismo para los cinco contadores con una respuesta que los tenga todos. Un `?filtro=` inventado no enciende nada.
  - `?filtro=sin_paso` con solo una anticipada: su barra de la cinta sale abierta.
  - Cinta: cinco contratos, tres a la vista y «2 más»; pulsar uno enseña su ficha con «Preparar renovación»; el que acaba este año lo dice sin año.
  - Pie: leyenda, «Toda tu cartera», «Por triar 3», «Solo míos»; sin reglas, «Crea tu primera regla» en vez de «Por triar».
  - Agenda parcial y error con reintento, igual que hoy.
- [ ] **Step 2:** Correr. Esperado: fallan los nuevos.
- [ ] **Step 3:** Implementar. Mirar las pantallas (`ver.cjs`) y corregir.
- [ ] **Step 4:** Los dos ficheros, `page.test.tsx` y `tu-dia*.test.tsx` en verde. Commit.

### Task 6: Recorridos, casos de uso y pantallas

**Files:**
- Modify: `web/e2e/recorrido-oportunidad.spec.ts`, `web/e2e/responsive.spec.ts`, `web/e2e/accessibility.spec.ts`, `docs/casos-de-uso.md` (CU-08, CU-42, CU-43), `docs/superpowers/specs/2026-12-31-agenda-abanico-design.md` (Estado)

- [ ] **Step 1:** El recorrido de la oportunidad la encuentra en el abanico, abre su tira y ve su ficha antes de pasar a la lista (`?lista=1`) para la tarea. El de móvil mide el abanico y la lista. El de accesibilidad añade `?lista=1`.
- [ ] **Step 2:** Los tres casos de uso dicen «abanico», «cinta» y «Ver en lista» donde toca; `python scripts/check_casos_uso.py --write`.
- [ ] **Step 3:** Playwright local contra `agenda_e2e`: los tres ficheros. Esperado: verdes salvo `/cpv` en accesibilidad, que ya fallaba en local.
- [ ] **Step 4:** Commit.

## Cierre

- `make web-lint web-typecheck web-test check-frontend-invariants gates`, `make check-casos-uso`.
- Tamaño: `npm run build` y el presupuesto de `web/bundle-budget.json`, si el gate lo mide en local.
- `revisor` sobre el rango, con las cifras a contrastar: los ratios de la rampa y el recuento de cada contador. Una pasada de arreglos.
