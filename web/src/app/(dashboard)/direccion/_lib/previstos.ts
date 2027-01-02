/** Lo que se preveía cada mes, frente a cómo acabó el año o a lo que se cuenta hoy. */
import type { Schemas } from "@/lib/api-types";
import { dinero, MESES } from "./cumbre";

export interface PrevistosDelAnio {
  anio: number;
  /** El año ya acabó: `cifra` es lo ganado. Si no, lo que se cuenta hoy. */
  cerrado: boolean;
  cifra: number;
  /** Ganadas del año que no están en `cifra`: sin su importe, el previsto parece fallar más. */
  sinImporte: number;
  meses: { mes: string; valor: number }[];
  frase: string;
}

/**
 * El año pasado, si se cerró algo en él, y este, en cuanto hay un mes anterior
 * con el que comparar. `null` en vez de una lista vacía si no hay ninguno guardado.
 */
export function previstosPorAnio(cuadro: Schemas["CuadroDireccion"]): PrevistosDelAnio[] | null {
  const { previstos = [], cumbre, objetivo, anio_anterior: pasado } = cuadro;
  if (previstos.length === 0 || !cumbre) return null;
  const actual = Number(cumbre.hoy.slice(0, 4));
  const esteMes = cumbre.hoy.slice(0, 7);
  const delAnio = (
    anio: number,
    cifra: number | undefined,
    sinImporte: number | undefined = 0,
    cerrado = false,
  ): PrevistosDelAnio[] => {
    const suyos = previstos.filter(({ mes }) => mes.startsWith(`${anio}-`));
    if (cifra == null || suyos.length === 0 || suyos[0].mes.startsWith(esteMes)) return [];
    const meses = suyos.map(({ mes, fin_previsto_eur: valor }) => ({ mes: MESES[Number(mes.slice(5, 7)) - 1], valor }));
    const { mes, valor } = meses[0];
    const frase = cerrado
      ? `En ${mes} de ${anio} decías ${dinero(valor)} y acabaste en ${dinero(cifra)}`
      : `En ${mes} decías ${dinero(valor)} y hoy cuentas ${dinero(valor) === dinero(cifra) ? "lo mismo" : dinero(cifra)}`;
    return [{ anio, cerrado, cifra, sinImporte, meses, frase }];
  };
  return [
    ...delAnio(actual - 1, pasado?.objetivo.ganado_eur, pasado?.objetivo.ganadas_sin_importe, true),
    ...delAnio(actual, cumbre.fin_previsto_eur, objetivo?.ganadas_sin_importe),
  ];
}

/** El mes que viene, en el que ya habrá algo que comparar. */
export const mesSiguiente = (hoy: string): string => MESES[Number(hoy.slice(5, 7)) % 12];
