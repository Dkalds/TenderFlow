# Agenda, entrega 1: una sola Agenda — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agenda y Renovaciones en una sola pantalla con dos pestañas, sin contratos repetidos y sin dar por perdida una renovación anticipada. Con el aspecto de hoy.

**Architecture:** Primero la regla de lo anticipado, que se decide en SQL (`db/repositories/pursuits.py`) y se traduce en fecha y tramo en `services/pursuits_agenda.py`. Después se muda la vista de Renovaciones a `/mi-pipeline`, con sus redirecciones y sus enlaces en el mismo commit. Por último, Pendiente deja de pintar los contratos que aún no piden nada.

**Tech Stack:** Python, Postgres, pytest; Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-31-agenda-abanico-design.md` (§3.1, primer párrafo del §3.2, §4.1 y §5.1)

Las entregas 2 (abanico de días) y 3 (abanico de meses) tendrán su plan cuando la
anterior esté terminada.

## Global Constraints

- El slug `mi-pipeline` y la clave `vista=agenda` no cambian; la pestaña se llama **«Pendiente»** y la otra **«Renovaciones»** (`vista=renovaciones`).
- Ningún enlace guardado pierde sus filtros, y ninguna redirección vuelve a su punto de partida.
- La API de la agenda sigue devolviendo todos los contratos: el recorte es de la pantalla.
- Todo el SQL en `db/`; typing strict; sin `--no-verify`; sin PR hasta que el propietario lo pida.
- Skills antes de editar: `ponytail` (lite) para `.py`, `.ts` y `.tsx`; `supabase-postgres-best-practices` para `db/**/*.py`; `impeccable` para `web/src/**`.
- Tests de Python con `env -i PATH="$PATH" HOME="$HOME" ENV=dev python -m pytest …`; los de base usan el Postgres local.
- Antes de cada commit de `web/`, las dos pestañas a 1440, 1200 y 390 px, en claro y en oscuro.

## Decisiones que el diseño dejaba abiertas

- **El contrato tenía que seguir vivo al abrir la oportunidad.** Quien abre hoy una oportunidad sobre un contrato que acabó en 2024 no anticipa nada: se queda en «Por cerrar». Sin este corte subiría a lo más alto de la agenda con una ventana «abierta hace 900 días».
- **No cuenta en Go/No-Go ni en «Presentar en 7 días».** No hay pliego publicado: ni nada que decidir ni oferta que presentar. Su único contador es «sin próxima acción», que es el que nombra el diseño.
- **Tampoco recibe el aviso «Adjudicación publicada: cierra la oportunidad».** Agenda y aviso comparten la regla de qué adjudicación cierra una oportunidad (`_ADJUDICACION_DEL_PURSUIT_SQL`), y con dos reglas se contradirían.
- **Con la oferta presentada manda la oferta:** sigue en «Presentadas, a la espera».
- **La barra de ámbito, sin `?vista=`, ofrece los filtros de la vista que se abre**, no la unión del espacio: con la unión, `/mi-pipeline` pintaría búsqueda e importe sin usarlos.

## Review Focus

1. **Un enlace viejo de la campana con siete filtros** (`/mercado?vista=renovaciones&meses=12&tecnologia=SAP&…`): llega a la Agenda con los siete. → Task 2 y 3.
2. **`/mi-pipeline?vista=horizonte`**: ni bucle ni barra de ámbito equivocada. → Task 2.
3. **Dos lotes del mismo expediente**, uno ya adjudicado y otro no: abrir el vivo no es anticipar. → Task 1.
4. **Un contrato sin fecha de fin o ya terminado** al anticipar. → Task 1.
5. **Una organización cuyos contratos acaban todos dentro de años:** Pendiente vacía no puede decir que no tiene contratos. → Task 4.

---

### Task 1: Lo anticipado deja de parecer perdido

**Files:**
- Modify: `db/repositories/pursuits.py` (`_ADJUDICACION_DEL_PURSUIT_SQL`, `_AGENDA_COLUMNAS`, `_AGENDA_FROM`, `AgendaPursuitRow`, `open_with_award_rows`)
- Modify: `services/pursuits_agenda.py` (`_pursuit_item`, `_marcar`, `_agenda_kpis`)
- Modify: `shared/dto/agenda.py`, `api/routes/pursuits.py`, `mcp_server/tools/organizacion.py` (docstrings)
- Test: `tests/test_agenda_ambito_sql.py`, `tests/test_pursuits_agenda.py`

**Interfaces:**
- Produces: `AgendaPursuitRow` gana `anticipada: bool`, `contrato_fin: str | None`, `contrato_fin_origen: str | None`. Una fila `pursuit` anticipada sale con `due_kind="relicitacion"`, `due_date=relicitacion_desde`, `fecha_fin_efectiva`, `fecha_fin_origen`, `relicitacion_desde`, `relicitacion_hasta` y `expediente_cerrado=True`. La consola la reconoce por `kind === "pursuit" && due_kind === "relicitacion"`.

La regla, en SQL: existe una adjudicación de la oportunidad (`_ADJUDICACION_DEL_PURSUIT_SQL`) con `a.primera_extraccion <= p.identified_at` y con fin nulo o `>= LEFT(p.identified_at, 10)`. Un `LEFT JOIN LATERAL` trae la de fin más próximo; `open_with_award_rows` usa el mismo fragmento en un `NOT EXISTS`.

- [ ] **Step 1: Tests contra Postgres** en `tests/test_agenda_ambito_sql.py`, sobre `escenario`: `test_anticipar_es_abrir_la_oportunidad_con_el_contrato_ya_adjudicado`, parametrizado

| caso | adjudicación vista | fin del contrato | `anticipada` | aviso de cierre |
|---|---|---|---|---|
| `antes` | un día antes de abrir | dentro de 150 días | sí | ninguno |
| `despues` | un día después | dentro de 150 días | no | uno |
| `sin_fin` | un día antes | sin fecha | sí, `contrato_fin is None` | ninguno |
| `ya_terminado` | un día antes | hace 400 días | no | uno |
| `otro_lote` | un día antes, en el lote 1; se persigue el 2 | dentro de 150 días | no | ninguno |

- [ ] **Step 2: Tests puros** en `tests/test_pursuits_agenda.py`, clase `TestAnticipada` (HOY es 2026-08-13):
  - fin `2027-05-31` → `(banda, due_kind, due_date) == ("despues", "relicitacion", date(2026, 11, 30))` y `cuenta_en == ["sin_paso"]`;
  - fin `2026-12-31` → ventana abierta: `banda == "mes"` (se está a tiempo), `dias_restantes < 0`, `cuenta_en == ["sin_paso"]`;
  - sin fin → `banda == "sin_fecha"`, `due_date is None`;
  - `status="submitted"` → `banda == "en_resolucion"`, `due_kind == "plazo"`;
  - con ventana abierta, `kpis.vence_semana == 0`.
- [ ] **Step 3:** Correr los dos ficheros. Esperado: fallan por `anticipada` ausente y por `plazo_pasado`.
- [ ] **Step 4: Implementar.** `_marcar`: `plazo_semana` y `go_no_go` exigen `due_kind != "relicitacion"`. `_agenda_kpis`: `vence_semana` igual.
- [ ] **Step 5:** Los dos ficheros en verde, más `tests/test_unit_pursuit_awards.py` y `tests/test_escenario_plazos_del_pliego.py`; `make lint typecheck`.
- [ ] **Step 6:** `make check-api-contract` por los docstrings y commit `fix(agenda): una renovación anticipada no es un plazo perdido`.

### Task 2: Renovaciones se muda a la Agenda

**Files:**
- Modify: `web/src/lib/space-views.ts`, `web/next.config.ts`, `web/src/lib/navigation.ts`, `web/src/lib/console-spaces.ts`
- Modify: `web/src/app/(dashboard)/mi-pipeline/page.tsx`, `web/src/app/(dashboard)/mercado/page.tsx`
- Move (`git mv`), de `mercado/` a `mi-pipeline/`: `_components/renovaciones-view.tsx`, `_components/renovaciones/`, `_hooks/use-renovaciones.ts`, `_hooks/use-segmento-renovaciones.ts`, `_components/__tests__/renovaciones-view.test.tsx`
- Test: `web/src/lib/__tests__/{space-views,navigation,console-spaces}.test.ts`, `mi-pipeline/__tests__/page.test.tsx`, `mercado/__tests__/page.test.tsx`

**Interfaces:**
- Produces: `VISTAS_MUDADAS: readonly { de: string; vista: string; a: string }[]` y `redirectsDeVistasMudadas(): LegacyRedirect[]` en `space-views.ts`. Emite `{ source: "/mercado", has: [{type:"query", key:"vista", value:"renovaciones"}], destination: "/mi-pipeline?vista=renovaciones" }`.

- [ ] **Step 1: Tests.** `SPACE_VIEWS["mi-pipeline"]` son `agenda` («Pendiente») y `renovaciones`; `mercado` acaba en `organos`; `/renovaciones` → `/mi-pipeline?vista=renovaciones`; ningún destino de una vista mudada es origen de otra redirección con esa misma vista (el bucle). Página: `vista=renovaciones` monta su vista sin reenviar; `vista=horizonte&tecnologia=SAP` reescribe a `/mi-pipeline?vista=renovaciones&tecnologia=SAP`. Ámbito: `/mi-pipeline` sin vista ofrece `["tecnologia","ccaa"]`; con `renovaciones`, los siete de hoy.
- [ ] **Step 2:** Correrlos. Esperado: fallan los nuevos.
- [ ] **Step 3: Implementar.** La página de la Agenda conserva `VISTAS_REUBICADAS` y `horizonte` pasa a apuntar a su propia vista `renovaciones`; el calendario suscrito va solo en Pendiente. `absorbedPages` sin vista (o con una desconocida) usa la primera del espacio, que es la que abre `useSpaceView`. En `console-spaces.ts`, «renovaciones» pasa de los términos de Mercado a los de Agenda.
- [ ] **Step 4:** `make web-lint web-typecheck web-test`.
- [ ] **Step 5:** Con la web levantada, `curl -sI` de `/renovaciones?tecnologia=SAP`, `/mercado?vista=renovaciones&meses=12&provincia=Sevilla` y `/pipeline-alertas`: cada `location` conserva su query y no repite `vista`.
- [ ] **Step 6:** Mirar las dos pestañas y commit `feat(agenda): Renovaciones pasa a ser una pestaña de la Agenda`.

### Task 3: Los avisos y correos enlazan a la Agenda

**Files:**
- Modify: `services/segmento_renovaciones.py` (`Segmento.ruta` y sus dos comentarios)
- Test: `tests/test_unit_segmento_renovaciones.py`, `tests/test_unit_email_digest.py`, `tests/test_escenario_renovaciones_segmento.py`, `web/src/hooks/__tests__/use-avisos.test.ts`

- [ ] **Step 1:** Cambiar en los tests `/mercado?vista=renovaciones` por `/mi-pipeline?vista=renovaciones` y correrlos: fallan los de `ruta`.
- [ ] **Step 2:** `Segmento.ruta` devuelve `/mi-pipeline?…`. Los tests, en verde, incluido el escenario CU-43 contra Postgres.
- [ ] **Step 3:** Commit `feat(avisos): los vencimientos de un segmento abren la Agenda`.

### Task 4: Pendiente solo enseña lo que ya pide algo

**Files:**
- Modify: `mi-pipeline/_hooks/use-agenda.ts`, `mi-pipeline/_components/agenda/{agenda-meta.ts,agenda-texto.ts,agenda-lista.tsx,agenda-fechas.tsx,agenda-inspector.tsx}`
- Test: `mi-pipeline/__tests__/agenda-view.test.tsx`

**Interfaces:**
- Produces, en `agenda-meta.ts`: `aunNoPideNada(item): boolean` (`kind === "contrato"` y `bandaDe(item) === "despues"`) y `esAnticipada(item): boolean`. `useAgenda()` devuelve además `contratosLejanos: number`.

- [ ] **Step 1: Tests.** Un contrato en `despues` no sale ni cuenta en la pestaña, y al pie se lee «1 contrato tuyo aún no pide nada.» con el enlace «Toda tu cartera» a `/oportunidades?vista=cartera`; los de `vencida`, `mes` y `sin_fecha` sí salen; con solo contratos lejanos, el vacío lleva el mismo pie. Una anticipada con la ventana abierta dice «Ventana de relicitación abierta hace N d» y «lo tiene Indra», ofrece «Apuntar acción» y nunca «No nos presentamos»; con dos en «Por cerrar» y una anticipada, el botón es «Retirar las 2».
- [ ] **Step 2:** Correrlos: fallan.
- [ ] **Step 3: Implementar.** El inspector de una anticipada enseña la ventana de relicitación y el fin del contrato con su origen en vez de «Presentación».
- [ ] **Step 4:** `make web-lint web-typecheck web-test check-frontend-invariants`; mirar Pendiente con y sin contratos lejanos.
- [ ] **Step 5:** Commit `feat(agenda): los contratos que aún no piden nada se quedan en la cartera`.

### Task 5: Recorridos, casos de uso y cierre

**Files:**
- Modify: `web/e2e/{responsive,accessibility,navigation}.spec.ts`, `docs/casos-de-uso.md` (CU-08, CU-42 y CU-43), `docs/frontend-motion.md`, `docs/superpowers/specs/2026-12-31-agenda-abanico-design.md`
- Modify: comentarios que sitúan Renovaciones en Mercado (`git grep -n "Mercado › Renovaciones\|Renovaciones en Mercado\|Renovaciones de Mercado"`)

- [ ] **Step 1:** E2E: `/mercado?vista=renovaciones&tecnologia=SAP` acaba en la pestaña Renovaciones con el filtro puesto; `/mi-pipeline?vista=renovaciones` entra en la lista de accesibilidad y en la de móvil.
- [ ] **Step 2:** CU-08 dice que el contrato aparece en Agenda › Pendiente cuando su ventana está abierta o se abre en 30 días; CU-42, Agenda › Pendiente; CU-43, Agenda › Renovaciones, y que anticipar no la deja en «Por cerrar». `make casos-uso`.
- [ ] **Step 3:** `make lint typecheck test-unit gates check-casos-uso check-api-contract status diff-cover`, y los e2e tocados.
- [ ] **Step 4:** Commit y push a la rama. Sin PR.
