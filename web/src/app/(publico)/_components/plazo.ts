import { estaCerrada } from "@/lib/estados";
import type { LicitacionPublica } from "@/lib/publico-api";
import { daysLeft, EMPTY, formatDate, tieneHora, ZONA_ES } from "@/lib/utils";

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
   * El plazo ya pasó: por su hora si se publicó con ella y,
   * si no, porque el día en España es **posterior** al de cierre.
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

/**
 * Cuántos anuncios de un hub admiten ofertas, o `null` si no se sabe.
 *
 * Lo da el índice de hubs. Un hub bajo su umbral no está en él, pero cabe entero
 * en una página y sus filas lo dicen. Un prefijo CPV, o una API anterior al
 * campo, se quedan sin cifra: contar solo la página a la vista sería inventarla.
 */
export function enPlazoDelHub(
  hub: { en_plazo?: number | null } | undefined,
  licitaciones: readonly Pick<LicitacionPublica, "en_plazo">[],
  total: number,
): number | null {
  // El índice y la página se cachean por separado: nunca más de los que hay.
  if (hub?.en_plazo != null) return Math.min(hub.en_plazo, total);
  const seSabe = licitaciones.length === total && licitaciones.every((lic) => lic.en_plazo != null);
  return seSabe ? licitaciones.filter((lic) => lic.en_plazo).length : null;
}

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
 * Resuelve la fecha límite contra `ahora`.
 *
 * En el servidor es el instante en el que Next genera la página, y con ISR la
 * copia se rehace al pedirla pasada una hora (`revalidate = 3600`): quien la pide
 * recibe aún la vieja, que en una página con pocas visitas puede tener días. Un
 * «cierra mañana» de anteayer invitaría a un plazo ya cerrado, así que el texto se
 * recalcula en la visita (`plazo-en-visita.tsx`). Sin JavaScript queda el del
 * servidor, y por eso los días van siempre junto a la fecha, nunca en su lugar.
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
  const conHora = lic.fecha_limite != null && tieneHora(lic.fecha_limite);
  // Una fecha sola llega como medianoche sin zona, y el navegador la leería en la
  // suya: al este de Madrid saldría el día anterior.
  const limite = conHora ? lic.fecha_limite : lic.fecha_limite?.replace(/^(\d{4}-\d{2}-\d{2})T.*$/, "$1");
  const fecha = formatDate(limite, "es-ES", ZONA_ES);
  if (!limite || fecha === EMPTY) return null;
  const dias = diasHastaCierre(limite, ahora);
  const pasoSuHora = conHora && Date.parse(limite) <= ahora.getTime();
  const vencido = pasoSuHora || (dias !== null && dias < 0);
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
