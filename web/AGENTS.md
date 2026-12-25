<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

# Integridad analítica del frontend (ADR-014, extensión de §3.8)

**El frontend no fabrica datos. El backend es la única fuente de verdad
analítica.** Detalle completo, anti-patrones y checklist en
[`docs/frontend-data-invariants.md`](../docs/frontend-data-invariants.md).

1. **No fabriques analítica.** Cross-tabs, grafos, agregados, totales y series
   temporales se calculan en **backend** sobre el dataset completo. El frontend
   renderiza; nunca deriva granularidad/relaciones/totales que el endpoint no dio.
   Si un valor es estimado, etiquétalo o ocúltalo — no lo presentes como real.
2. **El estado de usuario es server-side.** Reglas/alertas/destacados/vistas
   guardadas persisten en servidor; `localStorage` solo caché o migración one-shot.
3. **Sin hardcode que el backend/entorno deben proveer.** Listas (flags, usuarios),
   URLs (Grafana) y datos vienen de API/config. Prohibido `MOCK_*`/`LOCAL_*`/
   `localhost` en datos renderizados.

Verificado por `make check-frontend-invariants` (`scripts/check_frontend_invariants.py
--strict`). Es **bloqueante**, en local y en CI: un hallazgo nuevo
se corrige o se justifica en su línea con `fdi-allow:<categoria>`.

# Estado UX/UI

Diagnóstico crítico del frontend, con lo ya corregido y el roadmap de lo que
queda: [`docs/UX_AUDIT.md`](../docs/UX_AUDIT.md). Antes de rediseñar navegación,
cabeceras o formato de datos, leelo — varias de esas piezas ya tienen una
decisión tomada y un test que la fija.

Antes de escribir UI de la consola, su apartado «Aspecto de plantilla en la
consola» trae las decisiones del dueño (D1–D8) y las reglas de la casa:
escala `tf-*` sin `text-[Npx]`, rótulos con `ROTULO_DATO`, primitivos de
`@/components/console/panel` (no `Card`, `EmptyState` ni `KpiCard`), sin
Sparkles ni emojis, tuteo y una interfaz que no narra su implementación. Lo
vigilan `npm run lint` (`importacionesRetiradas` y `restriccionesDeAspecto` en
`web/eslint.config.mjs`) y `web/src/__tests__/voz-de-la-interfaz.test.ts`.

# Peticiones a la API desde hooks

Un componente no importa `fetchWithAuth`, `apiGet`, `apiMutate` ni
`fetchBlobWithAuth` de `@/lib/api-client`: la petición vive en un hook
(`web/src/hooks/` o el `_hooks/` de la ruta) con su clave en `@/lib/query-keys`, y
el componente consume el hook. `ApiError`, `urlApi` y los tipos sí se importan
en cualquier sitio. Lo vigila `npm run lint` (`importacionApiCliente` en
`web/eslint.config.mjs`), sin excepciones por fichero: la deuda con la que
nació la regla se saldó el 2026-11-16.

# Motion (Emil Kowalski design engineering)

Tokens de easing, duraciones por tipo de elemento, primitivos enter/exit,
qué no animar nunca y por qué `motion`/Framer Motion salió del bundle:
[`docs/frontend-motion.md`](../docs/frontend-motion.md). Antes de tocar
cualquier animación, revisar ese documento y las skills `emil-design-eng` /
`review-animations` / `apple-design` (instaladas en los dos árboles: Claude Code
las carga de `.claude/skills/`, el resto de herramientas de `.agents/skills/`).
`review-animations` no se invoca sola: pedila por nombre o leé su `SKILL.md`.
Qué skill de diseño usar para cada tarea, y qué reglas suyas no aplican aquí:
el último apartado de [`DESIGN.md`](../DESIGN.md).

# Prefetch en servidor con hidratación (S7.1)

Las pantallas del dashboard son `"use client"`, pero su primer dato puede
pedirse en servidor y llegar hidratado al `QueryClient` del navegador. Patrón
de referencia: `resumen` (con el ámbito de la URL) y `radar` (sin él); lo
siguen también `detalle` (ámbito, ventana de cierre y `?lic=`) y
`oportunidades/[id]` (solo `GET /api/v1/organizations`: todo lo demás de la ficha depende
de la organización activa, regla 2). En todas, una `page.tsx` de servidor
envuelve la vista cliente. Piezas:
`web/src/lib/server-prefetch.ts` (reglas y límites),
`web/src/components/prefetch-servidor.tsx` y un módulo `_lib/prefetch` por ruta con
sus consultas.

1. **La clave sale de los mismos módulos puros que usa el hook**
   (`web/src/lib/filtered-query.ts`, `web/src/lib/filter-params.ts` y
   `web/src/lib/query-keys.ts`),
   nunca escrita a mano, y un test de paridad por ruta monta el hook real y
   comprueba que cachea bajo esa clave. Una clave distinta se paga dos veces.
2. **Nada que dependa de la organización activa**: vive en `localStorage` y el
   servidor no la ve. Prefetchearla daría un HTML distinto del primer render
   del cliente para quien eligió otra organización.
3. **El prefetch nunca rompe y retiene poco**: el render lo espera, así que
   cada consulta tiene un presupuesto corto (`PRESUPUESTO_PREFETCH_MS`, pensado
   para funciones en `fra1`, junto a la API), y lo que falla o no llega a tiempo
   no se hidrata: la pantalla cae al comportamiento de siempre y el hook lo pide
   desde el navegador. Las consultas pendientes no se deshidratan: con
   `useQuery` desajustarían la hidratación (el porqué, en `server-prefetch.ts`).
4. **Pocas consultas por ruta**: salen de la IP del servidor de Next y cuentan
   contra el rate-limit por IP de la API.
5. **Ningún contexto por encima de las pantallas cambia de valor al cargar.**
   El cuerpo de la vista llega en streaming después del esqueleto de
   `loading.tsx`, y React no lo revela en el acto: lo deja en cola (`$~`) hasta
   el siguiente frame o 300 ms después de la revelación anterior. Si en esa
   ventana cambia el valor de un proveedor que lo envuelve, React no puede
   hidratarlo: tira su HTML, lo pinta en el cliente y la copia del servidor
   queda oculta en un `<div hidden id="S:n">` hasta la revelación —la pantalla
   dos veces y sus IDs duplicados—. Le pasó a /resumen con `SessionProvider`,
   que metía en el contexto la respuesta de `/auth/me`. Lo que cambia tras
   hidratar va en un almacén que se lee con `useSyncExternalStore`, y el valor
   del contexto es estable (patrón y test: `web/src/lib/auth.tsx`,
   `web/src/lib/__tests__/auth-streaming.test.tsx`).

Para extenderlo a otra ruta: su módulo `_lib/prefetch`, la página envuelta en
`PrefetchServidor`, y su test de paridad. **En la página, no en el layout**,
aunque las consultas no dependan de la URL: el `loading.tsx` de un segmento
envuelve su página pero no su layout, así que un `await` en el layout deja la
navegación en el esqueleto genérico del padre; y si el segmento tiene
`loading.tsx`, cada prefetch de un `<Link>` —el rail enlaza todos los
espacios— ejecuta el layout y sus consultas.

Los providers, el `Toaster` y el nonce de la CSP de las superficies con
sesión (dashboard, login, restablecer contraseña y verificar correo) se montan en
`web/src/components/layout/superficie-privada.tsx`; ningún layout los monta a mano.
La excepción es `TooltipProvider`, que monta solo el layout del dashboard: es la
única superficie que pinta tooltips, y en la pila común cargaba el tooltip en el
First Load de las demás. Desde el 2026-12-01 el tooltip es propio
(`web/src/components/ui/tooltip.tsx`, sin Radix ni floating-ui): el porqué, lo que
garantiza y cómo se verificó están en
[`docs/frontend-motion.md`](../docs/frontend-motion.md#tooltip).

Lo que importa la pantalla de login viaja entero: un módulo de `web/src/` entra
completo en el bundle de quien use cualquiera de sus exports (medido: Turbopack
no recorta los que no se usan). Por eso lo que esa pantalla necesita de un
módulo compartido vive en uno propio y pequeño
(`web/src/lib/claves-raiz.ts`, `web/src/lib/organization-store.ts`,
`web/src/lib/forms/esquemas-acceso.ts`), y su techo en `web/bundle-budget.json`
es el que avisa cuando alguien vuelve a colgarle uno grande.

Lo mismo vale dentro del dashboard: importar `IndicadorOrden` de
`web/src/components/ui/data-table.tsx` metía TanStack Table entero en /resumen y /detalle, y por
eso vive en `web/src/components/ui/indicador-orden.tsx`. Lo que una pantalla carga solo al usarse
(`next/dynamic` o `React.lazy`: editores, selectores dentro de menús, cajones,
formularios poco usados) lo fija `web/src/__tests__/first-load-diferido.test.ts`,
que falla si un import estático lo devuelve al First Load; el techo y el
objetivo por ruta están en `web/bundle-budget.json`.

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->
