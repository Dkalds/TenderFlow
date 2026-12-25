/**
 * El plazo de presentación de un resultado, en una frase.
 *
 * Es lo primero que decide si un expediente merece el clic, y la tarjeta no lo
 * enseñaba. Solo dice la fecha y si ya pasó: no cuenta días ni deduce si el
 * expediente sigue vivo —eso lo dice su estado, que va al lado.
 *
 * Vence por día de Madrid, como en el resto de la consola y en la ficha pública
 * (`daysLeft`): un plazo de hoy sigue abierto hasta que acaba el día, aunque su
 * hora ya haya pasado.
 */

import { daysLeft, formatDate, ZONA_ES } from "@/lib/utils";

export interface Plazo {
  texto: string;
  /** El plazo ya terminó. */
  vencido: boolean;
}

export function plazoDe(fechaLimite: string | null | undefined, ahora: Date = new Date()): Plazo | null {
  const dias = daysLeft(fechaLimite, ahora.getTime());
  if (dias === null) return null;
  const vencido = dias < 0;
  const fecha = formatDate(fechaLimite, "es-ES", ZONA_ES);
  return { texto: vencido ? `Plazo cerrado el ${fecha}` : `Plazo hasta el ${fecha}`, vencido };
}
