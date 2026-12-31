import type { Cierre } from "../cierres";

/** Un jueves, y el último día del año: los cierres de esta semana ya son del que viene. */
export const HOY = "2026-12-31";

/** Una oportunidad tuya que cierra el viernes 8 de enero, ya con el Go dado. */
export function cierre(cambios: Partial<Cierre> = {}): Cierre {
  return {
    id: "EXP-1",
    clase: "tuya",
    dias: 8,
    dia: "2027-01-08",
    hora: null,
    titulo: "Soporte de sistemas",
    organo: "Alcaldía del Ayuntamiento de Vigo",
    corto: "Ayuntamiento de Vigo",
    ccaa: "Galicia",
    importe: 120_000,
    href: "/oportunidades/1",
    porDecidir: false,
    ...cambios,
  };
}
