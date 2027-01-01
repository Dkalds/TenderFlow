/**
 * De qué fechas habla Competidores y cómo se dice.
 *
 * Sin filtros, la pantalla pide el mercado entero, que la API tiene ya calculado, y
 * entonces no hay tramo ni año con el que comparar. En cuanto se acota, habla de los
 * últimos doce meses o de un año, siempre contra las mismas fechas del año anterior.
 */

import type { DateRange } from "@/lib/filter-params";
import { diaISO, formatDia, formatVentana } from "@/lib/utils";

/** «12m» o un año, «2026». */
export type ClaveTramo = "12m" | `${number}`;

export interface Tramo {
  /** Lo que se pide a la API; vacío cuando manda el ámbito o no se acota. */
  params: Record<string, string>;
  /** «en 2026», «en los últimos 12 meses». */
  en: string;
  /** «en 2025», «un año antes»; `null` si no hay con qué comparar. */
  antes: string | null;
  /** La columna de este tramo y la del anterior. */
  columnas: readonly [string, string];
}

const AÑOS_ATRAS = 3;

const ONCE_MESES = 335 * 24 * 60 * 60 * 1000;

/** «4 dic», o «4 dic 2025» cuando el día solo no dice de qué año es: a más de once meses. */
export const diaCorto = (iso: string, hoy: string = diaISO()): string =>
  formatDia(iso.slice(0, 10), {
    day: "numeric",
    month: "short",
    ...(Math.abs(Date.parse(iso.slice(0, 10)) - Date.parse(hoy)) < ONCE_MESES ? {} : { year: "numeric" }),
  });

export function opcionesDeTramo(hoy: string = diaISO()): { value: ClaveTramo; label: string }[] {
  const año = Number(hoy.slice(0, 4));
  const años = Array.from({ length: AÑOS_ATRAS }, (_, i) => String(año - i) as `${number}`);
  return [{ value: "12m", label: "Últimos 12 meses" }, ...años.map((value) => ({ value, label: `Año ${value}` }))];
}

export const TRAMO_INICIAL: ClaveTramo = "12m";

/** Un enlace guardado puede traer un año que ya no se ofrece. */
export const esTramo = (clave: string | null, hoy?: string): clave is ClaveTramo =>
  opcionesDeTramo(hoy).some(({ value }) => value === clave);

/** El día siguiente al de hace un año: doce meses justos, con hoy dentro. */
function haceUnAño(hoy: string): string {
  const [año, mes, dia] = hoy.split("-").map(Number);
  return new Date(Date.UTC(año - 1, mes - 1, dia + 1)).toISOString().slice(0, 10);
}

export function tramoDe(
  clave: ClaveTramo,
  { delAmbito, acotado, hoy = diaISO() }: { delAmbito: DateRange; acotado: boolean; hoy?: string },
): Tramo {
  if (delAmbito.desde || delAmbito.hasta) {
    const ventana = formatVentana(delAmbito.desde, delAmbito.hasta) ?? "Las fechas del ámbito";
    return {
      params: {},
      en: "en esas fechas",
      antes: delAmbito.desde ? "un año antes" : null,
      columnas: [ventana, "Un año antes"],
    };
  }
  if (!acotado) return { params: {}, en: "en lo más reciente", antes: null, columnas: ["Ahora", "Antes"] };
  if (clave === "12m")
    return {
      params: { fecha_desde: haceUnAño(hoy), fecha_hasta: hoy },
      en: "en 12 meses",
      antes: "un año antes",
      columnas: ["Últimos 12 meses", "Los 12 anteriores"],
    };
  const fin = `${clave}-12-31`;
  const enCurso = hoy < fin;
  const previo = Number(clave) - 1;
  return {
    params: { fecha_desde: `${clave}-01-01`, fecha_hasta: enCurso ? hoy : fin },
    en: `en ${clave}`,
    // Un año a medias se compara con el mismo trozo del anterior, y se dice.
    antes: enCurso ? `en esas fechas de ${previo}` : `en ${previo}`,
    columnas: [clave, enCurso ? `${previo}, mismas fechas` : String(previo)],
  };
}
