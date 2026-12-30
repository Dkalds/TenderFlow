/**
 * La superficie de un panel, para elementos que no pueden ser un `Panel`. Fuera
 * de `./panel` porque la usan los esqueletos de los `loading.tsx`, y Turbopack
 * les metía el módulo entero (14 KB por ruta). La reexporta `./panel`.
 */
export const SUPERFICIE_PANEL = "rounded-xl border border-divider bg-card";
