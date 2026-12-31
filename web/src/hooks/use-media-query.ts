"use client";

import * as React from "react";

/**
 * `matchMedia` como fuente suscribible.
 *
 * En servidor devuelve siempre `false`: la superficie que se asume es la
 * estrecha, que es la que no depende de JS para funcionar. `useSyncExternalStore`
 * con `getServerSnapshot` es el patrón que React documenta para esto, y evita el
 * desajuste de hidratación que tendría un `useEffect` + `useState`.
 *
 * Los anchos van en rem, como los breakpoints de Tailwind: el porqué está en
 * `app/(dashboard)/radar/_hooks/use-media-query.ts`.
 */
export function useMediaQuery(query: string): boolean {
  const subscribe = React.useCallback(
    (alCambiar: () => void) => {
      const consulta = window.matchMedia(query);
      consulta.addEventListener("change", alCambiar);
      return () => consulta.removeEventListener("change", alCambiar);
    },
    [query],
  );
  const getSnapshot = React.useCallback(() => window.matchMedia(query).matches, [query]);
  return React.useSyncExternalStore(subscribe, getSnapshot, () => false);
}
