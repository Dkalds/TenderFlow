/** Las vistas fijas: las cuatro preguntas con las que se entra a la lista cada mañana. */
import { conTramo, SIN_FILTROS, type Filtros, type Magnitud, type Tramo } from "./filtros";
import { escribirFiltros } from "./filtros-url";

export interface VistaFija {
  nombre: string;
  /** Qué acota y en cuánto; «Todas», nada. */
  acota?: readonly [Magnitud, (hoy: number) => Tramo];
}

export const VISTAS: readonly VistaFija[] = [
  { nombre: "Todas" },
  { nombre: "Cierran en 7 días", acota: ["cierre", (hoy) => [null, hoy + 7]] },
  { nombre: "De 1 M € o más", acota: ["importe", () => [1e6, null]] },
  // No «Calientes»: con 75 puntos, una que la empresa no puede ganar no lo es (`banda_concurrible`).
  { nombre: "Score de 75 o más", acota: ["score", () => [75, null]] },
];

const mismosFiltros = (a: Filtros, b: Filtros): boolean =>
  JSON.stringify(escribirFiltros(a)) === JSON.stringify(escribirFiltros(b));

/**
 * Si la vista está puesta con estos filtros y cuáles deja pulsarla. Se suma a lo que
 * hubiera y pulsada otra vez quita solo lo suyo; «Todas» los quita todos.
 */
export function vistaSobre({ acota }: VistaFija, filtros: Filtros, hoy: number): { puesta: boolean; deja: Filtros } {
  if (!acota) return { puesta: mismosFiltros(filtros, SIN_FILTROS), deja: SIN_FILTROS };
  const [m, tramo] = acota;
  // Se parte de cero en lo suyo: con el importe va «incluir las que no lo publican», y «De 1 M € o más» no las quiere.
  const sinLoSuyo = conTramo(filtros, m, [null, null]);
  const conElla = conTramo(sinLoSuyo, m, tramo(hoy));
  const puesta = mismosFiltros(filtros, conElla);
  return { puesta, deja: puesta ? sinLoSuyo : conElla };
}
