/** Los meses de un vencimiento: qué meses se enseñan, dónde cae una fecha y hasta cuándo llega lo que se pide. */

import { formatVentana, MESES_LARGOS } from "@/lib/utils";
import type { Criba } from "./criba";
import type { Ficha } from "./ficha";

/** `AAAA-MM`. */
type Mes = string;

const indice = (dia: string) => Number(dia.slice(0, 4)) * 12 + Number(dia.slice(5, 7)) - 1;
const deIndice = (i: number): Mes => `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
const diasDe = (mes: Mes) => new Date(Date.UTC(Number(mes.slice(0, 4)), Number(mes.slice(5, 7)), 0)).getUTCDate();

export const ultimoDia = (mes: Mes) => `${mes}-${diasDe(mes)}`;
export const masMeses = (dia: string, n: number): Mes => deIndice(indice(dia) + n);
export const mesesEntre = (desde: string, hasta: string) => indice(hasta) - indice(desde);
/** «junio», o «junio de 2028» si no es del año en curso. */
export function nombreMes(mes: Mes, hoy: string): string {
  const nombre = MESES_LARGOS[Number(mes.slice(5, 7)) - 1];
  // Hasta diciembre que viene, un mes solo puede ser uno.
  return mesesEntre(hoy, mes) < 12 && mesesEntre(hoy, mes) >= 0 ? nombre : `${nombre} de ${mes.slice(0, 4)}`;
}

export interface MesDibujado {
  mes: Mes;
  contratos: number;
  importe: number | null;
}

/** Todos los meses que trae la API y los de la ventana pedida, también los que están vacíos. */
export function mesesDe(meses: Criba["meses"], { vence_desde, vence_hasta }: Ficha, hoy: string): MesDibujado[] {
  const conDatos = new Map((meses ?? []).map((m) => [m.mes, m]));
  const limites = [...conDatos.keys(), ...[vence_desde, vence_hasta ?? hoy].filter((d) => d != null)].map(indice);
  const primero = Math.min(...limites);
  // La API mira dos años desde tres meses antes (`vencimientos` de `investigador_ficha.py`): más allá,
  // un cero sería inventado.
  const desde = vence_desde ?? (vence_hasta && vence_hasta < hoy ? vence_hasta : hoy);
  const ultimo = Math.min(Math.max(...limites), indice(desde) + 20);
  return Array.from({ length: ultimo - primero + 1 }, (_, i) => {
    const mes = deIndice(primero + i);
    return { mes, contratos: conDatos.get(mes)?.contratos ?? 0, importe: conDatos.get(mes)?.importe ?? null };
  });
}

/** Dónde cae un día, en meses desde el principio del eje: su mediodía, o su principio (0) o su final (1). */
export function posicionDia(dia: string, primero: Mes, parte = 0.5): number {
  return mesesEntre(primero, dia) + (Number(dia.slice(8, 10)) - 1 + parte) / diasDe(dia.slice(0, 7));
}

/** «de aquí a junio», «de aquí al 1 de julio», o las fechas que haya si no empieza hoy. */
export function enQueFechas({ vence_desde: desde, vence_hasta: hasta }: Ficha, hoy: string): string | null {
  if (!hasta || hasta < hoy || desde !== hoy) return formatVentana(desde, hasta);
  return `de aquí ${acabaMes(hasta) ? "a" : "al"} ${fechaCorta(hasta, hoy)}`;
}

const acabaMes = (dia: string) => dia === ultimoDia(dia.slice(0, 7));
const fechaCorta = (dia: string, hoy: string) =>
  `${acabaMes(dia) ? "" : `${Number(dia.slice(8, 10))} de `}${nombreMes(dia.slice(0, 7), hoy)}`;

/** «Hasta junio», «Hasta el 1 de julio». */
export const hastaCuando = (dia: string, hoy: string) => `Hasta ${acabaMes(dia) ? "" : "el "}${fechaCorta(dia, hoy)}`;

/** Un vencimiento está dentro de lo que se pide. */
export const enVentana = (vence: string, { vence_desde, vence_hasta }: Ficha) =>
  (!vence_desde || vence >= vence_desde) && (!vence_hasta || vence <= vence_hasta);

/** Un mes tiene algún día de lo que se pide. */
export const tocaVentana = (mes: Mes, { vence_desde, vence_hasta }: Ficha) =>
  (!vence_desde || ultimoDia(mes) >= vence_desde) && (!vence_hasta || `${mes}-01` <= vence_hasta);

/** La misma pregunta, solo para un mes entero. */
export function soloEseMes(ficha: Ficha, mes: Mes): Ficha {
  return { ...ficha, vence_desde: `${mes}-01`, vence_hasta: ultimoDia(mes) };
}
