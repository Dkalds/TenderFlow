/** Cómo se nombra y se escribe una obligación de contrato. */
import type { Obligacion } from "@/hooks/use-obligaciones";
import { formatNumber } from "@/lib/utils";

export const TIPO_OBLIGACION: Record<Obligacion["tipo"], string> = {
  nivel_servicio: "Nivel de servicio",
  penalidad: "Penalidad",
  garantia: "Garantía",
  otra: "Otra",
};

/** Con céntimos si los hay: una penalización se cuadra con una factura. */
export function euros(importe: number): string {
  return `${formatNumber(importe, "es-ES", {
    agruparSiempre: true,
    decimales: Number.isInteger(importe) ? 0 : 2,
  })} €`;
}
