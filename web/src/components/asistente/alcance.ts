// Aparte de `textos.ts` y del store: con el primero, el Investigador cargaría textos que
// no usa; con el segundo, los cargaría cualquier pantalla.
import type { OpcionesCorpus } from "@/lib/api-types";

/** Sobre qué responde sin expedientes elegidos: decir «todas» con el ámbito aplicado sería falso. */
export function alcanceDelCorpus({ ficha, ccaa, tecnologia, fecha_desde, fecha_hasta }: OpcionesCorpus = {}): string {
  if (ficha) return "los contratos de tu pregunta";
  return ccaa?.length || tecnologia?.length || fecha_desde || fecha_hasta
    ? "las licitaciones de tu ámbito"
    : "todas las licitaciones";
}
