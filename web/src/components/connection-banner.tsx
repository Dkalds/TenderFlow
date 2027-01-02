"use client";

import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { haFalladoLaApi } from "@/lib/query-feedback";

/**
 * Forma mínima que necesita `hayReintentosEnVuelo` de una query de React Query.
 * Es estructural a propósito: así el test puede pasar estados falsos sin montar
 * un `QueryClient` real ni pelearse con temporizadores.
 */
export interface QueryObservable {
  state: { fetchStatus: string; fetchFailureCount: number; fetchFailureReason?: unknown };
}

/**
 * ¿Hay ahora mismo alguna petición que ya falló y está en su ciclo de
 * reintentos?
 *
 * `fetchStatus === "fetching"` se mantiene durante toda la vida del reintentador
 * (también mientras duerme el backoff), y `fetchFailureCount > 0` distingue "va
 * por el intento 2" de "es la primera carga normal". No se cuenta `"paused"`
 * —el estado de React Query cuando el navegador está offline—: eso no es
 * reconectar con un servidor que despierta, es no tener red, y merecería otro
 * mensaje distinto del que da esta banda. Tampoco un 500 de la API: está en pie.
 */
export function hayReintentosEnVuelo(queries: readonly QueryObservable[]): boolean {
  return queries.some(
    ({ state }) =>
      state.fetchStatus === "fetching" && state.fetchFailureCount > 0 && !haFalladoLaApi(state.fetchFailureReason),
  );
}

/**
 * Banda de reconexión.
 *
 * La API corre en Render con spin-down (plan free): tras un rato de inactividad
 * el primer request paga un arranque en frío de decenas de segundos. Antes eso
 * era invisible hasta que se agotaban los reintentos y caía una cascada de
 * toasts rojos; con esta banda el hueco tiene explicación mientras dura.
 *
 * El texto dice lo que está pasando —se está reintentando—, no promete que vaya
 * a funcionar: si los reintentos se agotan, el toast agrupado de
 * `query-feedback.ts` es quien da la mala noticia.
 *
 * A11y: el contenedor con `role="status"`/`aria-live="polite"` está **siempre**
 * montado y lo que aparece y desaparece es su contenido. Una región live que se
 * inserta en el DOM a la vez que su texto no se anuncia de forma fiable en
 * varios lectores de pantalla.
 *
 * El texto no habla de servidores ni de arranques en frío: dice qué pasa y
 * cuánto puede durar, en lenguaje de quien espera.
 *
 * Movimiento: entrada de 150ms con fade + 2px de desplazamiento (el primitivo
 * `animate-in` del repo, `docs/frontend-motion.md`). Sin spinner ni pulso
 * infinitos — nada que compita por la atención mientras el usuario sigue
 * leyendo lo que ya tiene en pantalla. Bajo `prefers-reduced-motion` el bloque
 * global de `globals.css` neutraliza el desplazamiento y deja el fade.
 */
export function ConnectionBanner() {
  const client = useQueryClient();

  const subscribe = React.useCallback((alCambiar: () => void) => client.getQueryCache().subscribe(alCambiar), [client]);
  const leerEstado = React.useCallback(() => hayReintentosEnVuelo(client.getQueryCache().getAll()), [client]);
  // El estado no se guarda aparte: se deriva del propio caché de React Query,
  // que es quien sabe la verdad. Sin duplicado que pueda quedarse colgado.
  const reconectando = React.useSyncExternalStore(subscribe, leerEstado, () => false);

  return (
    <div
      role="status"
      aria-live="polite"
      // Abajo: arriba tapaba el título de la pantalla y sus controles.
      className="pointer-events-none fixed inset-x-0 bottom-[calc(0.75rem+var(--alto-barra-inferior))] z-50 flex justify-center px-4"
    >
      {reconectando ? (
        <div
          data-testid="connection-banner"
          // Capa flotante anclada abajo: `bg-card/95` y la sombra de lo
          // flotante (`shadow-md`); el punto es el tono de aviso, sin pulso.
          // eslint-disable-next-line no-restricted-syntax -- capa `fixed` sobre el contenido que se desplaza: aquí la translucidez sí deja ver algo detrás (regla 5)
          className="animate-in fade-in-0 slide-in-from-bottom-2 border-divider bg-card/95 text-tf-micro text-muted-foreground flex items-center gap-2 rounded-full border px-3 py-1.5 leading-none shadow-md"
        >
          <span aria-hidden="true" className="bg-warning size-1.5 rounded-full" />
          <span>
            <span className="text-foreground">Reconectando…</span> puede tardar unos segundos si llevabas un rato sin
            usarlo
          </span>
        </div>
      ) : null}
    </div>
  );
}
