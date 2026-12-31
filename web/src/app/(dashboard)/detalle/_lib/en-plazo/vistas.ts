/** Las vistas fijas: las cuatro preguntas con las que se entra a la lista cada mañana. */
import { conTramo, escribirFiltros, SIN_FILTROS, type Filtros } from "./filtros";

export interface VistaFija {
  nombre: string;
  filtros: (hoy: number) => Filtros;
}

export const VISTAS: readonly VistaFija[] = [
  { nombre: "Todas", filtros: () => SIN_FILTROS },
  { nombre: "Cierran en 7 días", filtros: (hoy) => conTramo(SIN_FILTROS, "cierre", [null, hoy + 7]) },
  { nombre: "De 1 M € o más", filtros: () => conTramo(SIN_FILTROS, "importe", [1e6, null]) },
  // No «Calientes»: con 75 puntos, una que la empresa no puede ganar no lo es (`banda_concurrible`).
  { nombre: "Score de 75 o más", filtros: () => conTramo(SIN_FILTROS, "score", [75, null]) },
];

export const mismosFiltros = (a: Filtros, b: Filtros): boolean =>
  JSON.stringify(escribirFiltros(a)) === JSON.stringify(escribirFiltros(b));
