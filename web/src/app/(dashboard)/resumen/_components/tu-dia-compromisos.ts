import { formatCompactCurrency, formatNumber } from "@/lib/utils";

/** Los contadores de la Agenda que son trabajo pendiente. Los cuenta la API. */
export interface CifrasDeHoy {
  goNoGo: number;
  acciones: number;
  plazos: number;
  plazosImporte: number | null | undefined;
  sinAccion: number;
}

export interface Compromiso {
  /** El filtro de la Agenda que enseña justo lo que se cuenta. */
  filtro: string;
  n: number;
  texto: string;
  /** El texto del botón cuando es el titular. */
  accion: string;
}

const contar = (n: number, uno: string, varios: string) => (n === 1 ? `1 ${uno}` : `${formatNumber(n)} ${varios}`);

/**
 * Lo que hay que hacer, en el orden en que se atiende: primero lo que está
 * parado a la espera de una decisión. Lo que está a cero no se escribe.
 */
export function compromisosDe({ goNoGo, acciones, plazos, plazosImporte, sinAccion }: CifrasDeHoy): Compromiso[] {
  // La API suma un importe sin declarar como cero: «0 € en juego» sería falso.
  const enJuego = plazosImporte ? ` (${formatCompactCurrency(plazosImporte)} en juego)` : "";
  return [
    {
      filtro: "go_no_go",
      n: goNoGo,
      texto: contar(goNoGo, "decisión Go/No-Go pendiente", "decisiones Go/No-Go pendientes"),
      accion: "Decidir ahora",
    },
    {
      filtro: "accion_vencida",
      n: acciones,
      texto: contar(acciones, "acción de hoy o vencida", "acciones de hoy o vencidas"),
      accion: "Ver las acciones",
    },
    {
      filtro: "plazo_semana",
      n: plazos,
      texto: `${contar(plazos, "oferta", "ofertas")} por presentar en 7 días${enJuego}`,
      accion: "Ver los plazos",
    },
    {
      filtro: "sin_paso",
      n: sinAccion,
      texto: `${contar(sinAccion, "oportunidad", "oportunidades")} sin próxima acción`,
      accion: "Planificar",
    },
  ].filter((compromiso) => compromiso.n > 0);
}
