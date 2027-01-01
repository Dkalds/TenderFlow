/** El titular de una respuesta: qué cumple, qué está en duda y cuánto falta para que cumpla alguno. */

import { formatNumber, formatPercent } from "@/lib/utils";

const NUMEROS = ["ninguno", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"];
const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** En letra hasta diez, que es como se lee al principio de una frase. */
export const enLetra = (n: number) => conMayuscula(NUMEROS[n] ?? formatNumber(n));
export const contratos = (n: number) => `${formatNumber(n)} ${n === 1 ? "contrato" : "contratos"}`;
/** El límite que se escribió: sin decimales si no los tiene. */
export const tantoPorCiento = (n: number) => formatPercent(n, Number.isInteger(n) ? 0 : 1);

export interface Titular {
  primera: string;
  segunda: string | null;
  /** La segunda pide algo: va en amarillo. */
  espera: boolean;
}

interface Listado {
  total: number;
  dudosos: number;
  /** Cuántos filtros tiene la pregunta. */
  condiciones: number;
  conBaja: boolean;
  /** Se sabe que soltando alguna hay contratos. */
  haySalida?: boolean;
}

/** «Ninguno cumple las tres. / Dos están en duda.» */
export function titularListado({ total, dudosos, condiciones, conBaja, haySalida }: Listado): Titular {
  const enDuda =
    dudosos > 0 &&
    `${enLetra(dudosos)}${total > 0 && !conBaja ? " más" : ""} ${dudosos === 1 ? "está" : "están"} en duda.`;
  if (total > 0 && !conBaja) return { primera: `${contratos(total)}.`, segunda: enDuda || null, espera: true };
  const todas = condiciones > 1 ? `las ${NUMEROS[condiciones] ?? formatNumber(condiciones)}` : null;
  const verbo = total > 1 ? "cumplen" : "cumple";
  const cuantos = total === 1 ? "Uno" : total ? formatNumber(total) : "Ninguno";
  return {
    primera: todas ? `${cuantos} ${verbo} ${todas}.` : `${cuantos} lo ${verbo}.`,
    segunda: enDuda || (total === 0 && haySalida ? "Prueba a soltar una." : null),
    espera: Boolean(enDuda),
  };
}

/** «64 contratos vencen / de aquí a junio.» Si solo hay dudosos, no se dice que no vence ninguno. */
export function titularVencen(total: number, dudosos: number, fechas: string): Titular {
  if (total === 0 && dudosos > 0) {
    return {
      primera: `Ninguno vence con seguridad ${fechas}.`,
      segunda: `${enLetra(dudosos)} ${dudosos === 1 ? "está" : "están"} en duda.`,
      espera: true,
    };
  }
  const vencen = total === 0 ? "Ningún contrato vence" : `${contratos(total)} ${total === 1 ? "vence" : "vencen"}`;
  return { primera: vencen, segunda: `${fechas}.`, espera: false };
}

interface Primeros {
  /** Ya cortos. */
  primero: string;
  /** Quien va primero por la otra medida, si es otro. */
  otro: string | null;
  medida: "contratos" | "importe";
  /** «gana» una empresa, «contrata» un organismo. */
  verbo: "gana" | "contrata";
}

/** «SIRT gana más veces. / El Corte Inglés, más dinero.» */
export function titularRanking({ primero, otro, medida, verbo }: Primeros): Titular {
  const [esta, laOtra] = medida === "contratos" ? ["más veces", "más dinero"] : ["más dinero", "más veces"];
  return { primera: `${primero} ${verbo} ${esta}.`, segunda: otro && `${otro}, ${laOtra}.`, espera: false };
}

const PARTES = [
  [1 / 2, "más de la mitad"],
  [1 / 3, "más de un tercio"],
  [1 / 4, "más de la cuarta parte"],
] as const;

/** Qué parte del total pone uno solo; por debajo de la cuarta parte no se dice. */
export const parteDe = (uno: number, total: number): string | null =>
  PARTES.find(([parte]) => uno > total * parte)?.[1] ?? null;

/** «2026 queda un 6 % por encima de 2025», o casi igual. Con un cero no hay nada que comparar. */
export function comparar([ahora, este]: [number, number], [antes, aquel]: [number, number]): string | null {
  if (!(antes > 0 && ahora > 0)) return null;
  const cambio = (ahora / antes - 1) * 100;
  if (Math.abs(cambio) < 1) return `${este} y ${aquel} quedan casi igual.`;
  return `${este} queda un ${formatPercent(Math.abs(cambio), 0)} por ${cambio > 0 ? "encima" : "debajo"} de ${aquel}.`;
}

interface Bajas {
  /** Los que cumplen todo lo demás. */
  n: number;
  /** De ellos, los que tienen una baja sin dudas; sin saberlo, no se dice. */
  comprobados: number | null;
  total: number;
  /** La del que más se acerca sin llegar. */
  cercano: number | null;
}

/** Cuánto falta, o sobre cuántos se ha podido mirar. */
export function fraseDeBajas({ n, comprobados, total, cercano }: Bajas): string | null {
  const de = n === 1 ? "Solo un contrato cumple lo demás" : `De ${contratos(n)} que cumplen lo demás`;
  if (n === 0) return "Ningún contrato cumple lo demás.";
  if (total === 0 && cercano != null) {
    return n === 1
      ? `${de}, y se quedó en el ${tantoPorCiento(cercano)}.`
      : `${de}, el que más se acerca sin dudas se quedó en el ${tantoPorCiento(cercano)}.`;
  }
  if (comprobados == null) return null;
  if (comprobados === 0)
    return n === 1
      ? `${de}, y su baja no se puede comprobar.`
      : `${de}, ninguno tiene una baja que se pueda comprobar.`;
  return n === 1
    ? `${de}, y su baja se puede comprobar.`
    : `${de}, ${formatNumber(comprobados)} ${comprobados === 1 ? "tiene" : "tienen"} una baja que se puede comprobar.`;
}
