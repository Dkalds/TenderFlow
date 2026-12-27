"use client";

import { useSyncExternalStore } from "react";

const sinSuscripcion = () => () => {};

/**
 * `false` en el servidor y en el render que hidrata su HTML; `true` después y en
 * lo que monta el cliente por su cuenta.
 *
 * El marco se hidrata antes que la página, así que una consulta que comparten
 * puede estar ya en caché cuando la página hidrata un HTML pintado sin ella, y
 * React lo descarta entero (error #418). `useQuery` no lo evita: su instantánea
 * de servidor es el resultado actual. Lo mismo pasa con `localStorage`.
 */
export function useHidratado(): boolean {
  return useSyncExternalStore(
    sinSuscripcion,
    () => true,
    () => false,
  );
}
