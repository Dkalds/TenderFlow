import { daysLeft, diaISO } from "@/lib/utils";

/** Días de la línea: doce meses. */
export const DIAS = 365;

/** Va donde se cuenta lo que vence: la fuente casi nunca publica la fecha de fin (ADR-014). */
export const FECHAS_ESTIMADAS = "La mayoría de las fechas de fin se estiman con la duración del contrato.";

/** Va donde se cuentan licitaciones bajo la barra de ámbito, que sí las suma (`universo_organos_sql`). */
export const SIN_AGREGADAS = "No cuentan las listas de contratos ya celebrados que publica Cataluña.";

/** Dónde cae un día en la línea, en porcentaje de su ancho. */
export const enLaLinea = (dia: string) => (Math.min(Math.max(daysLeft(dia) ?? 0, 0), DIAS) / DIAS) * 100;

/** El primer día de cada uno de los doce meses que vienen, y dónde cae en la línea. */
export function meses() {
  const [anyo, mes] = diaISO().split("-").map(Number);
  return Array.from({ length: 12 }, (_, i) => {
    const mesSiguiente = mes + i; // De 0 a 11 es este año.
    const clave = `${anyo + Math.floor(mesSiguiente / 12)}-${String((mesSiguiente % 12) + 1).padStart(2, "0")}`;
    return { clave, x: enLaLinea(`${clave}-01`) };
  });
}
