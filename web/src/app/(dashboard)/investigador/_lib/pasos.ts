/** Cuántos contratos quedan tras cada filtro, y cuántos quedarían sin él: qué se pide y cómo se lee. */

import { compactar, chipsDeFicha, quitarDeFicha, type ChipFicha, type Ficha } from "./ficha";
import type { Criba } from "./criba";

/** Los recuentos que admite la API en una petición (`CribaIn`). */
const MAX_PASOS = 12;

export interface PeticionCriba {
  ficha: Ficha | null;
  pasos: Ficha[];
}

/** Para contar, un chip solo importa por los campos que se lleva: el nombre del procedimiento da igual. */
const chipsDe = (ficha: Ficha) => chipsDeFicha(ficha, (codigo) => codigo);
const sinChips = (ficha: Ficha, chips: readonly ChipFicha[]) => chips.reduce(quitarDeFicha, ficha);
const esListado = ({ salida = "listado" }: Ficha) => salida === "listado";

/** El último recuento de un listado ya lo trae la respuesta: es su total. */
function cascada(ficha: Ficha): Ficha[] {
  const chips = chipsDe(ficha);
  const acumulados = chips.map((_, i) => sinChips(ficha, chips.slice(i + 1)));
  return esListado(ficha) ? acumulados.slice(0, -1) : acumulados;
}

/** Con cero resultados, los filtros que se pueden soltar. Sin el último ya está contado en la cascada. */
const sueltables = (ficha: Ficha, total: number) => {
  const chips = chipsDe(ficha);
  return esListado(ficha) && total === 0 && chips.length > 1 ? chips : [];
};

/**
 * La medida y casi ningún orden cambian qué contratos son. El de vencimiento cambia qué se dibuja, y el
 * de baja aparta de un listado los que no tienen una comprobada.
 */
export function peticionDeCriba(ficha: Ficha, total: number): PeticionCriba {
  const cuenta = ficha.orden === "vencimiento" || (ficha.orden === "baja" && esListado(ficha));
  const base = compactar({ ...ficha, medida: undefined, orden: cuenta ? ficha.orden : undefined });
  const sueltas = sueltables(base, total)
    .slice(0, -1)
    .map((chip) => quitarDeFicha(base, chip));
  const seDibuja = esListado(base) || base.salida === "suma_presupuesto" || base.salida === "suma_adjudicado";
  return { ficha: seDibuja ? base : null, pasos: [...cascada(base), ...sueltas].slice(0, MAX_PASOS) };
}

type Recuento = number | null;

/** Cuántos quedan tras cada chip, en su orden. */
export function recuentos(ficha: Ficha, total: number, pasos: readonly Recuento[]): Recuento[] {
  const n = cascada(ficha).length;
  const contados = Array.from({ length: n }, (_, i) => pasos[i] ?? null);
  return esListado(ficha) ? [...contados, total].slice(0, chipsDe(ficha).length) : contados;
}

export interface Suelta {
  chip: ChipFicha;
  /** Los que habría sin él. */
  contratos: number;
}

/** Qué filtro soltar para dejar de ver un cero. Uno que deja el cero como está no se ofrece. */
export function sueltas(
  ficha: Ficha,
  total: number,
  pasos: NonNullable<Criba["pasos"]>,
  nombreProcedimiento: (codigo: string) => string = (codigo) => codigo,
): Suelta[] {
  const chips = sueltables(ficha, total);
  const conNombre = chipsDeFicha(ficha, nombreProcedimiento);
  const n = cascada(ficha).length;
  return chips.flatMap((_, i) => {
    const contratos = i === chips.length - 1 ? pasos[n - 1] : pasos[n + i];
    return contratos ? [{ chip: conNombre[i], contratos }] : [];
  });
}
