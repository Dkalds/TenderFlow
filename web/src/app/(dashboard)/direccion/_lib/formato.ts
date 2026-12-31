/**
 * Formato de los cortes de Dirección, fuera de los componentes para probarlo
 * sin montar nada. Presenta, no calcula (ADR-014).
 */
import type { Schemas } from "@/lib/api-types";
import { hrefFichaOrgano } from "@/lib/organos";

export type Corte = Schemas["CorteDireccion"];

/** `0,23–0,88` → «23–88 %». */
export function formatoIntervalo(bajo: number, alto: number): string {
  return `${Math.round(bajo * 100)}–${Math.round(alto * 100)} %`;
}

/**
 * Adónde lleva una fila de un corte: los registros que la sostienen. El órgano
 * abre su ficha; la tecnología, Mercado › Tecnologías con el ámbito puesto. El
 * tramo y el procedimiento no tienen destino propio.
 */
export function enlaceDeCorte(clave: Corte["clave"], valor: string): string | null {
  if (valor === "sin clasificar") return null;
  switch (clave) {
    case "organo":
      return hrefFichaOrgano(valor);
    case "tecnologia":
      return `/mercado?vista=tecnologias&tecnologia=${encodeURIComponent(valor)}`;
    default:
      return null;
  }
}
