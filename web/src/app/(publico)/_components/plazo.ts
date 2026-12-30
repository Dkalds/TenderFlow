import { estaCerrada } from "@/lib/estados";
import type { LicitacionPublica } from "@/lib/publico-api";
import { daysLeft, EMPTY, formatDate, ZONA_ES } from "@/lib/utils";

/**
 * Cómo se presenta la fecha límite de un anuncio: abierta o ya cerrada, y
 * cuántos días le quedan.
 *
 * El listado y la ficha pintaban «Hasta el 3 mar 2026» sin mirar el calendario,
 * así que un expediente con el plazo vencido hace meses se leía exactamente
 * igual que uno vivo. Es el peor error posible en la superficie de adquisición:
 * quien llega desde Google no viene a auditar el histórico, viene a presentarse,
 * y la página le prometía un plazo que ya no existe. Los expedientes cerrados
 * **siguen indexados** —tienen valor de búsqueda y de contexto— pero dejan de
 * anunciarse como oportunidades abiertas.
 *
 * Vive en un módulo compartido porque las dos superficies tienen que dar el
 * mismo veredicto sobre el mismo anuncio: si el chip del hub dice «cerrado» y el
 * destacado de la ficha dice «Hasta el», la contradicción la ve el visitante en
 * dos clics.
 */
export type Plazo = {
  /** La fecha límite ya formateada, en la zona horaria del corpus. */
  fecha: string;
  /**
   * El día del render en España es **posterior** al día de cierre.
   *
   * Es `false` ante la duda: un valor que no se pudo interpretar como fecha se
   * presenta como abierto, porque anunciar un cierre que no consta es una
   * afirmación que el dato no respalda.
   */
  vencido: boolean;
  /**
   * La fecha no ha pasado, pero el estado ya no admite ofertas: una anulada o
   * una adjudicada antes de tiempo. Prometerle días sería el mismo error que
   * `vencido` evita.
   */
  cerradoPorEstado: boolean;
  /** «quedan 5 días», «cierra hoy»; `null` si está cerrado o la fecha no se entiende. */
  resto: string | null;
  /** Cierra en siete días o menos: lo único del plazo que se pinta con peso. */
  urgente: boolean;
};

const DIAS_URGENTE = 7;

/**
 * Días naturales hasta el cierre, en Madrid, o `null` si no es una fecha.
 *
 * Repite el arreglo del formato heredado `DD/MM/YYYY` que ya hace `formatDate`
 * (`daysLeft` no lo trata) porque aquí no basta con pintar la fecha: hay que
 * compararla. Ver la nota temporal de `formatDate`:
 * ese formato sólo sobrevive en filas anteriores a la migración v22.
 */
function diasHastaCierre(valor: string, ahora: Date): number | null {
  const dmy = valor.match(/^(\d{2})[/\-](\d{2})[/\-](\d{4})$/);
  return daysLeft(dmy ? `${dmy[3]}-${dmy[2]}-${dmy[1]}` : valor, ahora.getTime());
}

function textoResto(dias: number): string {
  if (dias === 0) return "cierra hoy";
  if (dias === 1) return "cierra mañana";
  return `quedan ${dias} días`;
}

/**
 * Resuelve la fecha límite contra el momento del render.
 *
 * `ahora` se inyecta para los tests; en producción es el instante en el que
 * Next genera la página. Que sea el instante de **generación** y no el de la
 * visita es una consecuencia asumida del ISR: las páginas públicas revalidan
 * cada hora (`revalidate = 3600`), así que el veredicto puede llegar hasta una
 * hora tarde. Por eso la cuenta es por día y no por instante — con
 * granularidad de hora, un plazo que cierra hoy se anunciaría como cerrado
 * durante la hora en que todavía se puede presentar oferta. Un día de margen
 * mantiene el error del lado seguro: nunca se declara muerto lo que sigue vivo.
 * Por lo mismo, los días van siempre junto a la fecha y nunca en su lugar: si
 * la copia es vieja, la fecha sigue siendo cierta.
 *
 * La zona es la del corpus, no la del runtime. El servidor de Next corre en
 * UTC: sin fijarla, entre medianoche y las dos de la mañana en Madrid tanto la
 * fecha pintada como el «hoy» contra el que se compara serían los del día
 * anterior. Mismo motivo por el que `FranjaDatos` pasa `ZONA_ES`.
 */
export function plazoPresentacion(
  lic: Pick<LicitacionPublica, "fecha_limite" | "estado">,
  ahora: Date = new Date(),
): Plazo | null {
  const fecha = formatDate(lic.fecha_limite, "es-ES", ZONA_ES);
  if (!lic.fecha_limite || fecha === EMPTY) return null;
  const dias = diasHastaCierre(lic.fecha_limite, ahora);
  const vencido = dias !== null && dias < 0;
  const cerradoPorEstado = !vencido && estaCerrada(lic.estado?.trim());
  const cuenta = vencido || cerradoPorEstado ? null : dias;
  return {
    fecha,
    vencido,
    cerradoPorEstado,
    resto: cuenta === null ? null : textoResto(cuenta),
    urgente: cuenta !== null && cuenta <= DIAS_URGENTE,
  };
}
