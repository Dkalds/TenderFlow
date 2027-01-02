---
paths:
  - "web/src/app/**/page.tsx"
  - "web/src/app/**/layout.tsx"
  - "web/src/app/**/loading.tsx"
  - "web/src/app/**/_lib/prefetch*"
  - "web/src/components/layout/**"
  - "web/src/components/prefetch-servidor.tsx"
  - "web/src/lib/server-prefetch.ts"
  - "web/src/lib/auth.tsx"
  - "web/src/lib/query-keys.ts"
  - "web/src/lib/claves-raiz.ts"
  - "web/src/lib/organization-store.ts"
  - "web/src/lib/forms/esquemas-acceso.ts"
  - "web/src/app/login/**"
  - "web/src/components/providers.tsx"
  - "web/src/components/ui/data-table.tsx"
  - "web/src/components/ui/indicador-orden.tsx"
  - "web/bundle-budget.json"
---

# Prefetch en servidor con hidratación

Las pantallas del dashboard son `"use client"`, pero su primer dato puede pedirse
en servidor y llegar hidratado al `QueryClient` del navegador: una `page.tsx` de
servidor envuelve la vista cliente en `PrefetchServidor`. Referencias: `resumen`
(con el ámbito de la URL) y `radar` (sin él). Las reglas y los límites están en
`web/src/lib/server-prefetch.ts`.

1. **La clave sale de los mismos módulos puros que usa el hook**
   (`web/src/lib/filtered-query.ts`, `web/src/lib/filter-params.ts`,
   `web/src/lib/query-keys.ts`), nunca escrita a mano, y un test de paridad por
   ruta monta el hook real y comprueba que cachea bajo ella. Una clave distinta
   se paga dos veces.
2. **Nada que dependa de la organización activa**: vive en `localStorage` y el
   servidor no la ve, así que el HTML no casaría con el primer render del cliente.
3. **El prefetch nunca rompe y retiene poco**: cada consulta tiene un presupuesto
   corto (`PRESUPUESTO_PREFETCH_MS`); lo que falla o no llega no se hidrata y el
   hook lo pide desde el navegador. Las consultas pendientes no se deshidratan.
4. **Pocas consultas por ruta**: salen de la IP del servidor de Next y cuentan
   contra el rate limit por IP de la API.
5. **Ningún contexto por encima de las pantallas cambia de valor al cargar.** El
   cuerpo llega en streaming tras el esqueleto; si en ese intervalo cambia un
   proveedor que lo envuelve, React descarta su HTML y la pantalla queda dos veces
   en el DOM, con los IDs duplicados. Lo que cambia tras hidratar va en un almacén
   leído con `useSyncExternalStore` (patrón: `web/src/lib/auth.tsx`; test:
   `web/src/lib/__tests__/auth-streaming.test.tsx`).
6. **Lo que el navegador sabe y el servidor no, tras `useHidratado`**
   (`web/src/hooks/use-hidratado.ts`): `localStorage` y las consultas sin prefetch
   que la página comparte con el marco, o una vista diferida (`next/dynamic`) con
   su página. Lo de fuera se hidrata antes, así que el dato puede estar ya en caché
   y el HTML no casa (error #418). Las fechas de licitación que pinta el servidor
   van con `formatFechaExpediente` y el día de hoy con `diaISO`: su zona es UTC.
   Test: `web/src/__tests__/hidratacion-con-dato-en-cache.test.tsx`.
7. **Ningún `Suspense` propio alrededor de los `children` de un layout.** La pieza
   de Next que elige la pantalla queda dentro y se hidrata tarde: si antes se pulsa
   un enlace del marco, la pantalla nueva se hidrata sobre el HTML de la anterior
   (error #418). El hueco de carga es el `loading.tsx` de cada ruta. Test:
   `web/e2e/navigation.spec.ts`.

Una ruta nueva necesita su módulo `_lib/prefetch`, la página envuelta y su test de
paridad. **En la página, no en el layout**: `loading.tsx` envuelve la página pero
no su layout, así que un `await` en el layout deja la navegación en el esqueleto
del padre, y cada prefetch de un `<Link>` del rail lo ejecutaría.

# Providers

Los providers, el `Toaster` y el nonce de la CSP de las superficies con sesión se
montan en `web/src/components/layout/superficie-privada.tsx`; ningún layout los
monta a mano. `TooltipProvider` lo monta solo el layout del dashboard, para que las
demás superficies no carguen el tooltip. Por qué el tooltip es propio:
[frontend-motion.md](../../docs/frontend-motion.md#tooltip).

# Tamaño del bundle

Un módulo de `web/src/` entra completo en el bundle de quien use cualquiera de sus
exports: Turbopack no recorta los que no se usan.

- Lo que la pantalla de login necesita de un módulo compartido vive en uno propio
  y pequeño (`web/src/lib/claves-raiz.ts`, `web/src/lib/organization-store.ts`,
  `web/src/lib/forms/esquemas-acceso.ts`).
- Lo mismo en el dashboard: `web/src/components/ui/indicador-orden.tsx` está
  separado de `web/src/components/ui/data-table.tsx` para no arrastrar TanStack
  Table, y las claves de caché de la consola y las de empresas están en
  `web/src/lib/claves-admin.ts` y `web/src/lib/claves-empresas.ts`, que
  `query-keys.ts` reexporta.
- Lo que se carga solo al usarse (`next/dynamic`, `React.lazy`) lo fija
  `web/src/__tests__/first-load-diferido.test.ts`. El techo y el objetivo por ruta
  están en `web/bundle-budget.json`: si el build lo supera, se recorta lo que se
  añadió antes que subir el techo.
