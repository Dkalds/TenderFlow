/** Las vistas fijas: las preguntas con las que se entra a la lista cada mañana. */
import { conTramo, type Fila, type Filtros, type Magnitud, type Tramo } from "./filtros";
import { escribirFiltros } from "./filtros-url";

export interface VistaFija {
  nombre: string;
  m: Magnitud;
  tramo: Tramo;
}

/** Un buen Score, de más a menos exigente: se ofrece el primero que cumple alguna. */
const SCORES = [75, 60, 50];

/**
 * Las que se ofrecen con lo que hay hoy en plazo. No «Calientes»: con 75 puntos, una que
 * la empresa no puede ganar no lo es (`banda_concurrible`).
 */
export function vistasDe(todas: readonly Fila[], hoy: number): readonly VistaFija[] {
  const mejor = Math.max(0, ...todas.map((fila) => fila.medidas.score ?? 0));
  const score = SCORES.find((minimo) => mejor >= minimo);
  return [
    { nombre: "Cierran en 7 días", m: "cierre", tramo: [null, hoy + 7] },
    { nombre: "De 1 M € o más", m: "importe", tramo: [1e6, null] },
    ...(score ? [{ nombre: `Score de ${score} o más`, m: "score", tramo: [score, null] } as const] : []),
  ];
}

const mismosFiltros = (a: Filtros, b: Filtros): boolean =>
  JSON.stringify(escribirFiltros(a)) === JSON.stringify(escribirFiltros(b));

/**
 * Si la vista está puesta con estos filtros y cuáles deja pulsarla. Se suma a lo que
 * hubiera y pulsada otra vez quita solo lo suyo.
 */
export function vistaSobre(
  { m, tramo }: VistaFija,
  filtros: Filtros,
): { puesta: boolean; con: Filtros; deja: Filtros } {
  // Se parte de cero en lo suyo: con el importe va «incluir las que no lo publican», y «De 1 M € o más» no las quiere.
  const sinLoSuyo = conTramo(filtros, m, [null, null]);
  const con = conTramo(sinLoSuyo, m, tramo);
  const puesta = mismosFiltros(filtros, con);
  return { puesta, con, deja: puesta ? sinLoSuyo : con };
}
