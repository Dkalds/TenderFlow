/**
 * La fecha prevista de adjudicación con su explicación, para la ficha. Las reglas
 * son las de `adjudicacion-prevista.ts`; va aparte para que el tablero, que solo
 * pinta una línea, no cargue estos textos.
 */
import { fechaCorta, type AdjudicacionPrevista } from "@/lib/adjudicacion-prevista";

export interface TextoAdjudicacion {
  /** Lo que va en la celda: «sin estimación», una fecha o un intervalo. */
  valor: string;
  /** Una línea de contexto: de dónde sale y sobre cuántos casos. */
  base: string;
  metodo: AdjudicacionPrevista["metodo"] | null;
}

export function textoAdjudicacion(prevista: AdjudicacionPrevista | null | undefined): TextoAdjudicacion {
  if (!prevista) {
    return {
      valor: "Sin estimación",
      base: "El órgano no tiene adjudicaciones suficientes para estimarla, o falta la fecha límite.",
      metodo: null,
    };
  }
  if (prevista.metodo === "hito") {
    return {
      valor: fechaCorta(prevista.fecha),
      base: "Fecha publicada por el órgano en el procedimiento.",
      metodo: "hito",
    };
  }
  return {
    valor: `${fechaCorta(prevista.p25)} – ${fechaCorta(prevista.p75)}`,
    base: `Estimación: fecha límite más el plazo habitual del órgano (mediana ${fechaCorta(
      prevista.fecha,
    )}, sobre ${prevista.n} adjudicaciones).`,
    metodo: "estimacion",
  };
}
