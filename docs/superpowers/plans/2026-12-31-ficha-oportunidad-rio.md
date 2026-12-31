# La ficha de una oportunidad como un río: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** La ficha `/oportunidades/[id]` responde a cinco preguntas en cinco vistas, cada una con su frase, su dibujo y su detalle, sin perder nada de lo que hoy se puede hacer.

**Architecture:** La ficha guarda la vista en `?tab=` y reparte un contexto (`useFicha`). Una barra pegada arriba no se desmonta nunca; cada vista pinta `<Escena>` (frase, cifras y río) y su detalle. El río recuerda su última forma en el contexto, así que al cambiar de vista se transforma en vez de saltar. Los paneles de hoy se reutilizan dentro de su vista nueva.

**Tech Stack:** Next.js 16, React 19, Tailwind, React Query, nuqs, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-31-ficha-oportunidad-rio-design.md`

## Global Constraints

- `?tab=` acepta `resumen|encaje|precio|oferta|expediente`, y los de antes `pliego`, `adjuntos` y `conversacion`; `#tareas-oferta` sigue funcionando.
- Ninguna cifra calculada en el navegador; sin dato, se dice que falta.
- Sin `style` en el HTML del servidor (CSP): las posiciones van con `Sitio` o atributos SVG.
- Verde para lo que se puede hacer, azul para lo que puntúa, `sol` para lo que espera.
- `web/bundle-budget.json` no sube: las vistas que no son Resumen llegan con `next/dynamic`.
- Cada tarea acaba con las pantallas miradas a 1440, 1100 y 390 px, y en su propio commit.
- Sin PR hasta que el propietario lo pida.

## Review Focus

1. **Un pliego con 25 requisitos o con ninguno:** los puentes caben o el río dice que no hay nada que cruzar. → Task 2.
2. **Sin coste, sin histórico o con presupuesto con IVA:** la vista Precio no afirma margen ni baja. → Task 3.
3. **Plazo vencido, sin publicar o a 40 días:** los días de Oferta no se pisan ni inventan fecha. → Task 4.
4. **Un enlace de la campana a `?tab=conversacion` con la ficha ya abierta en Precio:** abre el panel, y al cerrarlo se vuelve a Precio. → Task 1.
5. **Título de 300 caracteres y órgano de 120:** la barra y la frase no se rompen ni tapan el río. → Task 1.

---

### Task 1: Cabecera, río de fases y Resumen; los paneles, en su vista

**Files:**
- Create: `[id]/_lib/vistas.ts`, `[id]/_lib/rio-ficha.ts`, `[id]/_lib/frase-fase.ts`, `[id]/_lib/lo-siguiente.ts`
- Create: `[id]/_components/ficha-contexto.tsx`, `barra-ficha.tsx`, `escena.tsx`, `vista-resumen.tsx`, `dibujo-fases.tsx`, `botones-fase.tsx`, `para-decidir.tsx`, `lo-siguiente.tsx`, `panel-conversacion.tsx`
- Modify: `ficha-view.tsx`, `secciones-diferidas.tsx`, `ficha-esqueleto.tsx`, `precarga-ficha.tsx`, `oportunidades/_lib/rio.ts`, `_hooks/use-anchos-animados.ts`
- Delete: `ficha-cabecera.tsx`, `path-fases.tsx`, `que-toca.tsx`, `columna-datos.tsx`, `salida-fase.tsx`, `ficha-datos.tsx`, `decision-comite.tsx`, `matriz-go-no-go.tsx`, `matriz-plegada.tsx`, `historial-ficha.tsx`, `campos-completos.tsx`, con sus tests, que se sustituyen
- Test: `[id]/_lib/__tests__/{vistas,rio-ficha,frase-fase,lo-siguiente}.test.ts`, `[id]/__tests__/{ficha-vistas,resumen,barra}.test.tsx`

**Interfaces (Produces):**
- `vistas.ts`: `VISTAS`, `type Vista`, `lugarDe(tab: string | null): { vista: Vista; conversacion: boolean }`.
- `rio-ficha.ts`: `LIENZO`, `eje(x)`, `type Perfil = readonly number[]`, `perfilDe(medio: (x: number) => number): Perfil`, `cauce(perfil, hondo?)`, `terreno(perfil, lejos)`.
- `frase-fase.ts`: `fraseDeFase(pursuit, contexto): { primera; segunda; espera }`.
- `lo-siguiente.ts`: `loSiguiente({ pursuit, tareas, pasos }): Paso[]`, con lo vencido y lo de hoy primero, luego lo que falta para salir de la fase y luego lo que tiene fecha.
- `useFicha(): { pursuit; vista; irA(vista); editando; setEditando; completar(lugar); abrirConversacion(); memoria }`.
- `<Escena frase botones perfil dibujo estrecho />`.

- [ ] Tests de `_lib` (tabla de `?tab=`; frase por cada estado; orden de «Lo siguiente»; el río no baja de su hilo y es simétrico respecto al eje salvo la onda).
- [ ] `_lib` hasta verde.
- [ ] Tests de pantalla: las cinco pestañas con su cifra; `?tab=pliego` abre Encaje; la conversación se abre sobre cualquier vista y al cerrarla se vuelve a ella; Go manda `status: preparing, decision: go`; la acción bloqueada dice por qué; una puntuación conserva su motivo.
- [ ] Componentes hasta verde. Los paneles de Pliego, Precio, Adjuntos y Expediente entran tal cual en su vista, bajo una escena con su frase.
- [ ] E2E (`recorrido-oportunidad.spec.ts`), CU-05, CU-06, CU-07 y CU-27. Mirar las pantallas. Commit.

### Task 2: Encaje

**Files:** Create `[id]/_lib/encaje.ts`, `[id]/_components/vista-encaje.tsx`, `dibujo-puentes.tsx`; Test `[id]/_lib/__tests__/encaje.test.ts`, `[id]/__tests__/encaje.test.tsx`

**Interfaces:** `requisitosDe(checklist): Requisito[]` (veredicto ya degradado con `veredictoDeItem`, clave estable, familia); `sitiosDePuentes(n): number[]`; con más de nueve, los rótulos son de la familia y no de cada puente.

- [ ] Tests: 0, 1, 9 y 25 requisitos; un «cumple» sin cita sale por comprobar; falta el dato propio → enlace a Equipo.
- [ ] Vista: tabla «Lo que piden | Lo que tenéis», panel del elegido con su página del pliego, socios de UTE si no se cumple, preguntas al órgano, y debajo el resto de lo que pide el pliego.
- [ ] Mirar, commit.

### Task 3: Precio

**Files:** Create `[id]/_lib/precio.ts`, `[id]/_components/vista-precio.tsx`, `dibujo-precio.tsx`; Test correspondientes

**Interfaces:** `perfilDeBajas(distribucion): (x) => number`; `paradasDe(coste, escenarios): Parada[]` (`{ origen, baja, precio_eur, margen_eur, margen_pct }` en orden de baja, sin repetidos); `masBarataQue(baja, distribucion): string` lee el percentil, no lo interpola.

- [ ] Tests: sin distribución, sin coste, con base distinta de `sin_iva`; dos paradas con la misma baja son una.
- [ ] Vista: grupo de opciones sobre el río (teclado, ratón y arrastre a la más cercana), «Guardar» con `offer_price_eur`, barra de composición, `CosteMargenPanel`, criterios, rivales, y plegado de dónde salen las bajas.
- [ ] Mirar, commit.

### Task 4: Oferta

**Files:** Create `[id]/_lib/dias-oferta.ts`, `[id]/_components/vista-oferta.tsx`, `dibujo-dias.tsx`; Test correspondientes

**Interfaces:** `columnasDe({ hoy, cierre, documentos }): Columna[]`, nueve como mucho; más días, columnas de varios días.

- [ ] Tests: 0, 8 y 40 días; vencido; sin fecha; documentos sin fecha en una sola pila.
- [ ] Vista: kit por sobre, oferta prevista, control de entrega, guion y archivos (`#ficha-entrega`, `#ficha-kit`).
- [ ] Mirar, commit.

### Task 5: Expediente

**Files:** Create `[id]/_lib/vida-contrato.ts`, `[id]/_components/vista-expediente.tsx`, `dibujo-vida.tsx`; Test correspondientes

**Interfaces:** `vidaDe({ licitacion, pursuit, hoy }): { hitos: Hito[]; anos: number | null }`.

- [ ] Tests: con duración en meses, en años y sin duración; adjudicación por hito y por estimación.
- [ ] Vista: el contrato, «Si lo ganáis» (niveles de servicio, penalizaciones y garantías de la ficha del pliego), documentos, cambios, cronología.
- [ ] Mirar, commit.

### Task 6: Cierre

- [ ] Móvil y tableta de las cinco vistas, claro y oscuro, teclado y movimiento reducido.
- [ ] DESIGN.md (el río de la ficha), CU-35 y CU-44, `first-load-diferido.test.ts`, `next build` y el presupuesto, `make web-lint web-typecheck web-test check-frontend-invariants check-casos-uso gates`.
- [ ] Commit y push. Decir al propietario qué quedó y preguntar por el PR.
