import { CONSOLE_SPACES, findConsoleSpace, landingHref } from "@/lib/console-spaces";
import { PARAMETRO_FICHA_FLOTANTE, rutaFicha } from "./enlace-ficha";

/** Parámetro de /detalle con el espacio desde el que se abrió la ficha completa. */
export const PARAMETRO_ORIGEN = "origen";

/** Los que no se leen bien con «a» a secas: «Volver al Radar». */
const VOLVER_A: Record<string, string> = {
  resumen: "al Resumen",
  radar: "al Radar",
  investigador: "al Investigador",
  "mi-pipeline": "a la Agenda",
};

/** La ficha completa de `idExterno`, con el espacio de `pathname` para poder volver a él. */
export function rutaFichaCompleta(idExterno: string, pathname: string): string {
  const espacio = findConsoleSpace(pathname);
  return `${rutaFicha(idExterno)}&ficha=completa${espacio ? `&${PARAMETRO_ORIGEN}=${espacio.slug}` : ""}`;
}

export interface VueltaAlOrigen {
  rotulo: string;
  href: string;
}

/**
 * A dónde vuelve la ficha completa: al espacio de `origen`, con la misma ficha
 * abierta al lado. `origen` viene de la URL y solo vale si nombra un espacio de
 * la consola: nunca se navega a la ruta que traiga.
 */
export function vueltaAlOrigen(origen: string | null, idExterno: string | null): VueltaAlOrigen | null {
  const espacio = CONSOLE_SPACES.find((candidato) => candidato.slug === origen);
  if (!espacio || !idExterno || espacio.slug === "detalle") return null;
  return {
    rotulo: `Volver ${VOLVER_A[espacio.slug] ?? `a ${espacio.label}`}`,
    href: `${landingHref(espacio)}?${PARAMETRO_FICHA_FLOTANTE}=${encodeURIComponent(idExterno)}`,
  };
}
