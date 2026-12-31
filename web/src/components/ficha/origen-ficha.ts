import { findConsoleSpace } from "@/lib/console-spaces";
import { PARAMETRO_FICHA_FLOTANTE, rutaFicha } from "./enlace-ficha";

/** Parámetro de /detalle con la pantalla desde la que se abrió la ficha completa. */
export const PARAMETRO_ORIGEN = "origen";

/** Los que no se leen bien con «a» a secas: «Volver al Radar». */
const VOLVER_A: Record<string, string> = {
  resumen: "al Resumen",
  radar: "al Radar",
  investigador: "al Investigador",
  "mi-pipeline": "a la Agenda",
};

/** Solo sirve para resolver rutas: ninguna pantalla vive ahí. */
const BASE = "http://consola.invalid";

/**
 * La ficha completa de `idExterno`, con la pantalla de la que sale (ruta y
 * búsqueda) para volver a ella con su bandeja, su orden y sus filtros.
 */
export function rutaFichaCompleta(idExterno: string, pantalla: string): string {
  const origen = findConsoleSpace(new URL(pantalla, BASE).pathname) ? pantalla : null;
  return `${rutaFicha(idExterno)}&ficha=completa${origen ? `&${PARAMETRO_ORIGEN}=${encodeURIComponent(origen)}` : ""}`;
}

export interface VueltaAlOrigen {
  rotulo: string;
  href: string;
}

/**
 * A dónde vuelve la ficha completa: a la pantalla de `origen`, con la ficha
 * `idExterno` abierta al lado. `origen` viene de la URL y no se cree sin más:
 * solo vale una ruta de este mismo sitio que sea de un espacio de la consola.
 */
export function vueltaAlOrigen(origen: string | null, idExterno: string | null): VueltaAlOrigen | null {
  if (!origen?.startsWith("/") || !idExterno || !URL.canParse(origen, BASE)) return null;
  const url = new URL(origen, BASE);
  const espacio = findConsoleSpace(url.pathname);
  // `/.//sitio.malo/radar` es de este origen, pero su ruta (`//sitio.malo/radar`) lleva fuera.
  if (url.origin !== BASE || url.pathname.startsWith("//") || !espacio || espacio.slug === "detalle") return null;
  url.searchParams.set(PARAMETRO_FICHA_FLOTANTE, idExterno);
  return {
    rotulo: `Volver ${VOLVER_A[espacio.slug] ?? `a ${espacio.label}`}`,
    href: url.pathname + url.search,
  };
}
