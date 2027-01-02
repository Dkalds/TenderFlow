# El alta con el NIF, entregas 1 y 2: filtros, pregunta y pantalla — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que quien entra escriba su NIF en Resumen, vea en una pantalla todo lo que se va a guardar y llegue a licitaciones que le encajan, sin que el alta le esconda ninguna.

**Architecture:** El alta guarda solo tecnologías como filtro. La propuesta la calcula el servidor ampliando `GET /api/v1/me/profile/propuesta`, que pasa a aceptar el NIF; la web deja de sacarla del historial. La pregunta de Resumen reutiliza el alta de Equipo › Empresa y le pasa el NIF en memoria.

**Tech Stack:** FastAPI, Pydantic v2, Postgres, Next.js, TanStack Query, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2027-01-02-alta-con-nif-design.md` (§4, §5 y entregas 1 y 2 del §7)

La Task 1 es la entrega 1 y las Tasks 2 a 7, la 2: dos PR. El registro del CCN va en
[el segundo plan](2027-01-02-alta-con-nif-2-registro-ccn.md), después de este.

## Global Constraints

- «Solo las tecnologías llegan marcadas como filtro», todas las que tenga, sin tope. Comunidades e importe se ofrecen sin marcar. Los CPV dejan de guardarse.
- «Nada se guarda sin que se haya visto» y sin confirmar.
- «El NIF no va en la dirección de la página ni en ningún evento de uso.»
- Si guardar falla a medias, se reintenta **lo confirmado** sin crear la empresa otra vez.
- Un apartado sin nada no sale, salvo «Qué vendes».
- Tuteo, escala `tf-*`, primitivos de `@/components/console/panel`. Los componentes no llaman a la API: van por hooks con clave en `@/lib/query-keys`.
- Contrato: solo se añade. Ni una operación nueva ni un campo retirado.
- Skills antes de editar: `ponytail` (lite) para `.py`, `.ts` y `.tsx`; `impeccable` para `web/src/**`; `supabase-postgres-best-practices` para `db/**/*.py`.
- Python: `env -i PATH="$PWD/.venv/bin:$PATH" HOME="$HOME" ENV=dev pytest …`. Web: `cd web && npx vitest run <fichero>`.
- Commits por ruta, sin `--no-verify`. Sin PR hasta que el propietario lo pida.

## Lo que se midió (2027-01-02) y fija el diseño

- `PUT /organizations/{id}/settings` mezcla por clave: basta mandar las que cambian. Rechaza el cuerpo entero si trae una tecnología que no está en el diccionario.
- Las 24 tecnologías que llevan los contratos están hoy en el diccionario.
- De 17.579 empresas con NIF y contratos, **10.940 no tienen ninguno de tecnología**: se reconocen por el nombre y hay que preguntarles qué venden.
- De 7.214 con contratos de tecnología, 2.712 dicen si son pyme y 399 se contradicen entre contratos: por eso manda el más reciente.
- `adjudicaciones.es_pyme` es `INTEGER` 0/1/nulo.

## Review Focus

1. **Una empresa con contratos, pero ninguno de tecnología:** se la reconoce, no se le dice que no ha ganado nada y elige qué vende. → Tasks 2 y 4.
2. **Más de cinco tecnologías marcadas:** la pantalla no promete correos de todas. → Task 4.
3. **Falla el guardado después de haber quitado casillas:** reintentar guarda lo que quedó marcado, no la propuesta entera. → Task 4.
4. **Quien ya trabaja en su espacio personal, o aún no se sabe:** no ve la pregunta, ni siquiera un instante. → Task 6.
5. **Todo desmarcado:** la empresa se crea con su nombre y su NIF, no se anuncia ninguna alerta y el último paso pide elegir tecnologías. → Tasks 4 y 5.

---

### Task 1: Que importar no esconda licitaciones (entrega 1)

**Files:**
- Modify: `web/src/app/(dashboard)/equipo/_hooks/use-importar-empresa.ts`, `_lib/primer-dia.ts`, `_components/primer-dia/calle.tsx`, `_components/importar-empresa-banda.tsx`, `_hooks/use-primer-dia.ts` (todo bajo `equipo/`)
- Modify: `docs/casos-de-uso.md` (CU-53)
- Test: `equipo/_hooks/__tests__/use-importar-empresa.test.tsx`, `_components/primer-dia/__tests__/primer-dia.test.tsx`, `_components/__tests__/importar-con-borrador.test.tsx`, `_lib/__tests__/primer-dia.test.ts`

**Interfaces:**
- Produces: `PropuestaImportacion = { nif: string | null; razon_social?: string | null; tecnologias: string[]; referencias: Schemas["OrganizationReferencia"][] }`. Desaparecen `cpvs` y `ccaas`.
- Produces: `torresDe(contratos)` devuelve todas; `Ganadas` enseña las cinco primeras.

- [ ] **Step 1: Ajustar los tests para que fallen**

```tsx
// use-importar-empresa.test.tsx
it("suma las tecnologías a las que había y no toca nada más del ámbito", async () => {
  expect(await importar({ tecnologias: ["ORACLE", "SAP"] })).toEqual([
    ["PUT", "/api/v1/organizations/7/settings", { tecnologias: ["SAP", "ORACLE"] }],
  ]);
});
it("sin tecnologías no dice que haya una alerta", async () => {
  await importar({ nif: "B87654321" }); // pragma: allowlist secret
  expect(vi.mocked(toast.success).mock.lastCall?.[1]?.description).not.toMatch(/alerta/);
});
```

En `construirPropuestaEmpresa`, siete contratos de siete tecnologías dan siete, y la
propuesta no tiene las claves `cpvs` ni `ccaas`. En `primer-dia.test.tsx`, el `PUT` de
`settings` pasa a ser exactamente `{ tecnologias: ["SAP", "ORACLE"] }`.

- [ ] **Step 2: Correrlos y ver que fallan** — `npx vitest run "src/app/(dashboard)/equipo"`. Expected: FAIL por las claves de más.
- [ ] **Step 3: Implementar.** El `PUT` de `settings` manda solo `tecnologias`, unidas a las guardadas y con el tope de 30 del servidor. La banda deja de nombrar los CPV, y «Perfil guardado y alerta diaria activada» se queda en «Perfil guardado» sin tecnologías. `TOPE_TORRES` se aplica en `Ganadas`.
- [ ] **Step 4: Correrlos y ver que pasan**, y con ellos `make web-lint web-typecheck check-frontend-invariants`.
- [ ] **Step 5: CU-53.** «…con sus tecnologías y sus referencias. Sus comunidades y sus CPV no se guardan: dejarían fuera licitaciones que podría ganar.»
- [ ] **Step 6: Commit** — `fix(alta): importar tu empresa solo filtra por tecnología`

---

### Task 2: El servidor propone desde un NIF

**Files:**
- Modify: `db/repositories/mercado.py` (`ContratoDeEmpresa`, `contratos_de_empresa`), `services/perfil/modelos.py`, `services/perfil/propuesta.py`, `api/routes/_me_profile.py`
- Modify: el cliente generado de `web/` (`make web-codegen`) y la propuesta de ejemplo de `web/src/app/(dashboard)/mi-perfil/__tests__/pagina-perfil.test.tsx`
- Test: Create módulo `test_propuesta_de_perfil` en `tests/`

**Interfaces:**
- Consumes: `BusquedaRepository().empresa_por_nif(nif)`, `nif_identificador(nif)`, `services.referencias_sugeridas.proponer(filas, declaradas)` (diez como mucho).
- Produces, en `services/perfil/propuesta.py`: `proponer(empresa_id: int) -> PropuestaDePerfil | None` y `proponer_por_nif(nif: str) -> PropuestaDePerfil | None`.
- Produces, en `PropuestaDePerfil`: `nif: str | None`, `tecnologias: list[TecnologiaDeContratos]` (`tecnologia: str`, `contratos: int`), `es_pyme: bool | None`, `referencias: list[OrganizationReferencia]`.
- Produces: `GET /api/v1/me/profile/propuesta` acepta `empresa_id` **o** `nif` (hasta 20 caracteres). Los dos o ninguno, 422. Un NIF que no está, 404.

- [ ] **Step 1: Escribir los tests que fallan**, con el Postgres local y `sembrar_licitacion` y `sembrar_adjudicacion`

```python
def test_por_nif_cuenta_todas_sus_tecnologias_de_mas_a_menos(client, auth): ...
    # Seis familias, SAP en dos contratos: SAP va primera y salen las seis.
def test_pyme_sale_del_contrato_mas_reciente_que_lo_diga(client, auth): ...
    # 2023 dice 1, 2025 dice 0, 2026 calla -> es_pyme is False. Si todos callan -> None.
def test_las_referencias_son_de_tecnologia_y_de_los_tres_ultimos_anios(client, auth): ...
    # Una de hace cuatro años y otra sin tecnología no salen. Sin importe publicado, importe_eur is None.
def test_una_empresa_sin_contratos_de_tecnologia_se_reconoce(client, auth): ...
    # 200, con su nombre, contratos == 0 y tecnologias == [].
def test_una_tecnologia_retirada_del_diccionario_no_se_propone(client, auth): ...
def test_el_nif_se_entiende_con_guiones_y_el_que_no_esta_da_404(client, auth): ...
def test_hay_que_dar_la_empresa_o_el_nif_y_no_los_dos(client, auth): ...  # 422 y 422
```

- [ ] **Step 2: Correrlos y ver que fallan** — `pytest tests/test_propuesta_de_perfil.py -v`. Expected: FAIL, 422 porque falta `empresa_id`.
- [ ] **Step 3: Ampliar la consulta.** `ContratoDeEmpresa` gana `id_externo: str`, `tecnologia: str | None` y `es_pyme: int | None`, este el de la adjudicación más reciente del expediente que lo diga: `(ARRAY_AGG(a.es_pyme ORDER BY a.fecha_adjudicacion DESC NULLS LAST) FILTER (WHERE a.es_pyme IS NOT NULL))[1]`.
- [ ] **Step 4: Implementar la propuesta.** Las referencias salen de esos mismos contratos, de más a menos importe, sin otra consulta; un `adjudicado` de 0 es «sin importe». Las tecnologías se cuentan una vez por contrato y solo si están en `TECHNOLOGY_KEYWORDS`.
- [ ] **Step 5: Correrlos y ver que pasan**, y con ellos `tests/test_me_profile_routes.py`, `make lint typecheck check-api-surface check-api-contract status` y `make web-codegen`.
- [ ] **Step 6: Commit** — `feat(perfil): la propuesta se pide con el NIF y trae tecnologías, pyme y referencias`

---

### Task 3: La web usa la propuesta del servidor

**Files:**
- Modify: `web/src/lib/query-keys.ts`, `web/src/app/(dashboard)/mi-perfil/_hooks/use-propuesta.ts`
- Modify (bajo `equipo/`): `_hooks/use-importar-empresa.ts`, `_hooks/use-primer-dia.ts`, `_lib/primer-dia.ts`, `_components/importar-empresa-banda.tsx`, `_components/descubrir.tsx`, `_components/primer-dia/{pasos,primer-dia,calle}.tsx`
- Test: los cuatro de la Task 1

**Interfaces:**
- Produces: `usePropuestaPorNif(nif: string | null)`; un 404 es `data: null`, no un error. Clave `perfilKeys.propuestaPorNif(nif)`.
- Produces: `deLaPropuesta(propuesta: Schemas["PropuestaDePerfil"]): PropuestaImportacion` en `use-importar-empresa.ts`. Sustituye a `construirPropuestaEmpresa`, que se borra con su test y con `torresDe` y `TOPE_CONTRATOS`.
- Produces: `usePrimerDia` devuelve `propuesta: Schemas["PropuestaDePerfil"] | null` en lugar de `empresa`, `contratos` e `historial`.
- Produces: `loGanado(contratos: number, importe: string)` habla de tecnología: «Has ganado 3 contratos de tecnología: 3 M €.», «Has ganado 1 contrato de tecnología: …» y, con 0, «No vemos contratos tuyos de tecnología.».

- [ ] **Step 1: Ajustar los tests para que fallen.** `primer-dia.test.tsx` dobla `GET /api/v1/me/profile/propuesta` en vez de `/empresas` y `/adjudicaciones`. Se conservan, con la petición nueva: el NIF que no cuadra no se busca; la búsqueda que falla se puede repetir; «No es» vuelve al NIF escrito; un 404 pide el nombre y guarda el NIF igual; el reintento no crea otra. Se borra «no deja crearla hasta tener sus contratos»: ya no hay dos respuestas que esperar. Nuevo:

```tsx
it("la banda importa lo que propone el servidor, no lo que se ve en la lista", async () => {
  // La lista trae 12 contratos de SAP; la propuesta, SAP y ORACLE.
  expect(escrituras(api)[0]).toEqual(["PUT", `${ORG}/settings`, { tecnologias: ["SAP", "ORACLE"] }]);
});
```

- [ ] **Step 2: Correrlos y ver que fallan.** Expected: FAIL, petición inesperada.
- [ ] **Step 3: Implementar.** La banda pide su propuesta con `usePropuesta(empresa.empresa_id)` y no sale hasta tenerla; `DesdeEmpresa` sigue pidiendo 12 adjudicaciones para sugerir criterios. `Ganadas` cuenta con `propuesta.tecnologias`, así que se va el «de los últimos 100».
- [ ] **Step 4: Correrlos y ver que pasan**, y con ellos `make web-lint web-typecheck check-frontend-invariants`.
- [ ] **Step 5: Commit** — `refactor(alta): la propuesta de tu empresa la calcula el servidor`

---

### Task 4: La pantalla «¿Es esta tu empresa?»

**Files:**
- Create: `equipo/_lib/confirmar.ts`, `equipo/_components/primer-dia/paso-empresa.tsx`, `equipo/_components/casillas-tecnologia.tsx`
- Modify: `equipo/_components/primer-dia/pasos.tsx`, `equipo/_components/empresa/editor-ambito.tsx`, `equipo/_hooks/{use-primer-dia,use-importar-empresa}.ts`, `docs/casos-de-uso.md` (CU-53)
- Test: Create `equipo/_lib/__tests__/confirmar.test.ts`; Modify `primer-dia.test.tsx`, `use-importar-empresa.test.tsx`

**Interfaces:**
- Consumes: `PropuestaDePerfil` (Task 2), `PropuestaImportacion` (Task 1), `useOrganizationSettings(organizacion.id).data.tecnologias_disponibles`.
- Produces: `CasillasTecnologia({ familias: readonly { tecnologia: string; contratos?: number }[]; elegidas: string[]; onElegir: (t: string[]) => void; disabled?: boolean })`, sacada de `editor-ambito.tsx`.
- Produces, en `_lib/confirmar.ts`:

```ts
export interface Marcas {
  tecnologias: string[];
  comunidades: boolean;
  importe: boolean;
  referencias: boolean;
  pyme: boolean;
}
export function marcasDe(propuesta: Propuesta | null): Marcas;
export function loConfirmado(nif: string | null, nombre: string, propuesta: Propuesta | null, marcas: Marcas): PropuestaImportacion;
export function textoAlerta(tecnologias: number): string | null;
```

- Produces: `PropuestaImportacion` gana `ccaas?: string[]`, `importe_min?: number` y `datos_licitador?: { pyme: boolean }`. Un solo `PUT` de `settings` lleva las claves presentes.
- Produces: `dia.empezar(nombre: string, marcas: Marcas)`. Lo confirmado es lo que guarda `porTraer` y lo que reintenta.

- [ ] **Step 1: Escribir los tests que fallan**

```ts
// confirmar.test.ts
it("llegan marcadas las tecnologías, las referencias y pyme; las comunidades y el importe no", () => {
  expect(marcasDe(PROPUESTA)).toEqual({
    tecnologias: ["SAP", "ORACLE"], comunidades: false, importe: false, referencias: true, pyme: true,
  });
});
it("solo lleva lo marcado", () => {
  const sinNada = { tecnologias: [], comunidades: false, importe: false, referencias: false, pyme: false };
  expect(loConfirmado(NIF, "Acme", PROPUESTA, sinNada)).toEqual({
    nif: NIF, razon_social: "ACME SERVICIOS SL", tecnologias: [], referencias: [],
  });
});
it("las comunidades son las del perfil propuesto, no todas", () => {
  // Madrid marcada y Aragón sin marcar en la propuesta -> ccaas: ["Madrid"].
});
it("el correo se anuncia por lo que va a salir", () => {
  expect(textoAlerta(0)).toBeNull();
  expect(textoAlerta(5)).toBe("Cada mañana, un correo con lo nuevo de esto.");
  expect(textoAlerta(6)).toBe("Cada mañana, un correo con lo nuevo de las cinco primeras.");
});
```

```tsx
// primer-dia.test.tsx
it("enseña lo que va a guardar y guarda lo que queda marcado", async () => {
  // Quita ORACLE, marca «Solo Madrid» -> PUT settings { tecnologias: ["SAP"], ccaas: ["Madrid"], datos_licitador: { pyme: true } }
});
it("si falla el guardado, reintentar manda lo que quedó marcado", async () => {});
it("reconocida sin contratos de tecnología: elige qué vende de la lista y no salen los demás apartados", async () => {
  // Titular «No vemos contratos tuyos de tecnología.»; 25 casillas sin marcar; sin «Qué acreditas».
});
it("sin reconocer, pide el nombre y qué vende", async () => {
  // Marca SAP -> PUT settings { tecnologias: ["SAP"] } y el NIF.
});
it("las referencias se pueden ver antes de confirmar", async () => {});
```

- [ ] **Step 2: Correrlos y ver que fallan.** Expected: FAIL, `confirmar` no existe.
- [ ] **Step 3: Implementar.** `PasoEmpresa` sale de `pasos.tsx` a su fichero, con un `fieldset` y su `legend` por apartado, en el orden y con los textos del §4 del diseño. La procedencia va a la derecha de cada apartado. «Pyme» con `es_pyme` falso se lee «No es pyme». Las referencias, en un `<details>` «Ver cuáles»; si son diez, «Las diez mayores de los últimos tres años». El importe, `Solo desde ${formatCurrency(importe_min)}`. Sin tecnologías conocidas, `CasillasTecnologia` con todas las disponibles.
- [ ] **Step 4: Correrlos y ver que pasan**, y con ellos los de `editor-ambito`, `make web-lint web-typecheck check-frontend-invariants`.
- [ ] **Step 5: CU-53.** «Ve qué vende, qué puede limitar, qué acredita y si es pyme, cada cosa con su casilla y de dónde sale. Se guarda solo lo marcado.»
- [ ] **Step 6: Commit** — `feat(alta): una pantalla con todo lo que se va a guardar`

---

### Task 5: Por dónde se sigue, y contar las altas

**Files:**
- Modify: `equipo/_components/primer-dia/{pasos,primer-dia}.tsx`, `equipo/_hooks/use-primer-dia.ts`, `web/src/lib/analytics.ts`, `shared/eventos_producto.py`
- Test: `primer-dia.test.tsx`, los de `analytics` y `tests/test_unit_eventos_producto.py`

**Interfaces:**
- Consumes: `dia.empezar` (Task 4).
- Produces: evento `alta_terminada: { origen: "resumen" | "equipo"; reconocida: "contratos" | "ccn" | "nada" | "sin_nif" }`, emitido una vez al crearse la organización. «contratos» exige alguno de tecnología; una empresa de la que solo se sabe el nombre es «nada». El origen es `equipo` hasta la Task 6.

- [ ] **Step 1: Escribir los tests que fallan**

```tsx
it("lo primero es ver lo que encaja, en el Radar", async () => {
  expect(await screen.findByRole("link", { name: /^Mira las licitaciones que encajan/ })).toHaveAttribute("href", "/radar");
});
it("sin tecnologías no promete nada: lo primero es elegirlas", async () => {
  // «Elige qué vendes» lleva al ancla `tecnologias` de Equipo › Empresa; no hay enlace al Radar.
});
it("cuenta el alta una vez, sin el NIF, aunque haya que reintentar el guardado", async () => {
  expect(vi.mocked(registrarEvento).mock.calls.filter(([e]) => e === "alta_terminada")).toEqual([
    ["alta_terminada", { origen: "equipo", reconocida: "contratos" }],
  ]);
});
```

- [ ] **Step 2: Correrlos y ver que fallan.**
- [ ] **Step 3: Implementar.** Tres salidas en este orden: la de arriba; «Completa lo que falta», con «Facturación y otros certificados. Los puedes soltar en PDF», que sustituye a «Suma tus papeles»; y «Mira a tu equipo».
- [ ] **Step 4: Correrlos y ver que pasan**, en la web y en `pytest tests/test_unit_eventos_producto.py`.
- [ ] **Step 5: Commit** — `feat(alta): al acabar, las licitaciones que encajan, y se cuenta cada alta`

---

### Task 6: La pregunta en Resumen

**Files:**
- Create: `nif-de-entrada.ts` en `web/src/components/onboarding/` y `pregunta-nif.tsx` en `web/src/app/(dashboard)/resumen/_components/`
- Modify: `web/src/components/onboarding/descarte.ts`, `resumen/_components/{resumen-view,primeros-pasos}.tsx`, `equipo/_hooks/use-primer-dia.ts`, `equipo/_lib/primer-dia.ts`, `docs/casos-de-uso.md` (CU-34 y CU-51)
- Test: Create `resumen/_components/__tests__/pregunta-nif.test.tsx`; Modify `primeros-pasos.test.tsx`, `resumen-view.test.tsx`, `primer-dia.test.tsx`, `web/src/__tests__/first-load-diferido.test.ts`

**Interfaces:**
- Produces, en `nif-de-entrada.ts`: `nifLimpio(texto: string): string | null` (viene de `primer-dia.ts`), `dejarNif(nif: string): void`, `nifDejado(): string | null`, `olvidarNif(): void`. En memoria: ni URL ni `localStorage`.
- Produces, en `descarte.ts`: `nifDescartado(): boolean` y `descartarNif(): void`, con clave propia y los mismos oyentes.
- Produces: `usePrimerosPasos()` gana `preguntarNif: boolean`.

`preguntarNif` es cierto solo si **todas** sus organizaciones son la personal, los pasos
están en lugar de las puertas (ninguno hecho y ninguno sin resolver) y no se ha dicho
«Ahora no». Mientras no se sabe, el titular sale como hoy: la espera no la paga nadie más.

- [ ] **Step 1: Escribir los tests que fallan**

```tsx
it("a una cuenta vacía le pregunta el NIF y nada más", async () => {
  // h1 «¿Cuál es el NIF de tu empresa?»; ni puertas ni «Primeros pasos»; el mapa sigue.
});
it.each(["una oportunidad", "una alerta", "otra organización", "la consulta de alertas caída"])(
  "con %s no pregunta", async () => {});
it("mientras se comprueba sale el titular de siempre", async () => {});
it("«Ahora no» deja los primeros pasos, no vuelve a preguntar y el foco no se pierde", async () => {});
it("«Buscar» lleva a Equipo sin el NIF en la dirección", async () => {
  expect(push).toHaveBeenCalledWith("/equipo?tab=organizacion");
  expect(nifDejado()).toBe(NIF);
});
it("un NIF que no cuadra se dice ahí y no sale de Resumen", async () => {});
// primer-dia.test.tsx
it("con el NIF de Resumen busca sola, y volver a entrar empieza de cero", async () => {
  // Bajo StrictMode: una sola propuesta pedida; origen «resumen» en `alta_terminada`.
});
```

- [ ] **Step 2: Correrlos y ver que fallan.**
- [ ] **Step 3: Implementar.** `usePrimerDia` lee `nifDejado()` en el inicializador del estado y llama a `olvidarNif()` en un efecto. `PreguntaNif` ocupa el sitio de `Portada` (clase `PORTADA`, cajas con `data-ocupa`), con el `h1` y el prefijo «Resumen. » para lectores de pantalla; se carga con `next/dynamic` y entra en `VIGILADOS`. `preguntarNif` se suma a la `clave` de `useMedidas`.
- [ ] **Step 4: Correrlos y ver que pasan**, y con ellos `make web-lint web-typecheck web-test check-frontend-invariants`.
- [ ] **Step 5: CU-34 y CU-51.** A quien solo tiene su espacio personal, vacío, Resumen le pregunta el NIF en lugar del titular; con «Ahora no» ve los primeros pasos.
- [ ] **Step 6: Commit** — `feat(resumen): una cuenta vacía empieza por el NIF de su empresa`

---

### Task 7: De punta a punta, en el navegador

**Files:**
- Modify: `web/e2e/recorrido-primeros-pasos.spec.ts`, `web/e2e/recorrido-primer-dia.spec.ts`, `docs/casos-de-uso.md` (tabla, `make casos-uso`), `docs/IMPROVEMENT_BACKLOG.md` (S2)

- [ ] **Step 1: Adaptar los recorridos.** `recorrido-primeros-pasos`: la cuenta nueva ve la pregunta, pulsa «Ahora no» y sigue como hoy. `recorrido-primer-dia`: empieza en `/resumen`, escribe el NIF, llega a Equipo con la búsqueda hecha, elige SAP, crea la empresa y acaba en «Mira las licitaciones que encajan»; la URL nunca contiene el NIF. Revisar también los demás `web/e2e/*.spec.ts` que entran en `/resumen` con cuenta desechable.
- [ ] **Step 2: Correrlos** contra la app local con `--trace off`. Expected: PASS.
- [ ] **Step 3: Mirar las pantallas** en local a 390 y 1440 px, en claro y en oscuro: la pregunta sobre el mapa, la confirmación con seis tecnologías y diez referencias, la reconocida sin contratos de tecnología y el último paso. Medir cuánto se ve el titular antes de la pregunta en una cuenta nueva.
- [ ] **Step 4: Backlog S2.** Reescribir su **Estado actual**: qué cambió y qué se mide («con 20 altas con NIF, si más de una de cada cuatro sale `nada`, se vuelve a la fuente de pago»), con la consulta a `uso_diario`.
- [ ] **Step 5: Controles** — `make check`, `make gates`, `make check-casos-uso`, `make diff-cover`.
- [ ] **Step 6: Commit** — `test(alta): del NIF en Resumen a las licitaciones que encajan`
