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
   Contar las filas de un conjunto que el endpoint entregó entero sí vale, con las
   condiciones de la última revisión del ADR-014. Si un valor es estimado, etiquétalo o ocúltalo — no lo presentes como real.
2. **El estado de usuario es server-side.** Reglas/alertas/destacados/vistas
   guardadas persisten en servidor; `localStorage` solo caché o migración one-shot.
3. **Sin hardcode que el backend/entorno deben proveer.** Listas (flags, usuarios),
   URLs y datos vienen de API/config. Prohibido `MOCK_*`/`LOCAL_*`/
   `localhost` en datos renderizados.

Verificado por `make check-frontend-invariants` (`scripts/check_frontend_invariants.py
--strict`). Es **bloqueante**, en local y en CI: un hallazgo nuevo
se corrige o se justifica en su línea con `fdi-allow:<categoria>`.

# Estado UX/UI

Las reglas de la interfaz, las decisiones que las fijan y lo que queda:
[`docs/UX_AUDIT.md`](../docs/UX_AUDIT.md). Antes de rediseñar navegación,
cabeceras o formato de datos, leelo — varias de esas piezas ya tienen una
decisión tomada y un test que la fija.

Antes de escribir UI de la consola, su apartado «Aspecto de plantilla en la
consola» trae las decisiones del dueño (D1–D8) y las reglas de la casa:
escala `tf-*` sin `text-[Npx]`, rótulos con `ROTULO_DATO`, primitivos de
`@/components/console/panel` (no `Card`, `EmptyState` ni `KpiCard`), sin
Sparkles ni emojis, tuteo y una interfaz que no narra su implementación. Lo
vigilan `npm run lint` (`importacionesRetiradas` y `restriccionesDeAspecto` en
`web/oxlint.config.ts`) y `web/src/__tests__/voz-de-la-interfaz.test.ts`.

# Peticiones a la API desde hooks

Un componente no importa `fetchWithAuth`, `apiGet`, `apiMutate` ni
`fetchBlobWithAuth` de `@/lib/api-client`: la petición vive en un hook
(`web/src/hooks/` o el `_hooks/` de la ruta) con su clave en `@/lib/query-keys`, y
el componente consume el hook. `ApiError`, `urlApi` y los tipos sí se importan
en cualquier sitio. Lo vigila `npm run lint` (`importacionApiCliente` en
`web/oxlint.config.ts`), sin excepciones por fichero.

# Motion (Emil Kowalski design engineering)

Tokens de easing, duraciones por tipo de elemento, primitivos enter/exit,
qué no animar nunca y por qué `motion`/Framer Motion salió del bundle:
[`docs/frontend-motion.md`](../docs/frontend-motion.md). Antes de tocar
cualquier animación, revisar ese documento y las skills `emil-design-eng` /
`improve-animations` (`review` para un diff) / `apple-design`.
Qué skill de diseño usar para cada tarea, y qué reglas suyas no aplican aquí:
el último apartado de [`DESIGN.md`](../DESIGN.md).

# Prefetch, providers y tamaño del bundle

Antes de tocar una `page.tsx` o un `layout.tsx`, un `_lib/prefetch`, un contexto
que envuelva pantallas o lo que importa la pantalla de login, leé
[`.claude/rules/web-render.md`](../.claude/rules/web-render.md). Claude Code la
carga sola al abrir los que enumera su cabecera; un contexto o un import nuevo en
otro sitio pide leerla a mano.

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->
