/**
 * Los umbrales del HHI, en un solo sitio: los usan el ámbito entero y la lista de segmentos, y
 * con una copia en cada uno un segmento podía salir «moderado» en una y «concentrado» en la otra
 * con el mismo índice. Son los que documentan el backend (`services/competitive/mercado.py`,
 * `concentracion_hhi`) y el glosario (`lib/glosario.ts`, `hhi`).
 */

/** Los dos umbrales del índice, los habituales en defensa de la competencia. */
const HHI_MODERADO = 1500;
const HHI_CONCENTRADO = 2500;

/** Con menos contratos, que una empresa lo gane casi todo es casualidad: ni domina ni hay reparto que nombrar. */
export const MINIMO_PARA_DOMINAR = 10;

export type ZonaHhi = "competitivo" | "moderado" | "concentrado";

export function zonaHhi(hhi: number): ZonaHhi {
  if (hhi < HHI_MODERADO) return "competitivo";
  if (hhi < HHI_CONCENTRADO) return "moderado";
  return "concentrado";
}
