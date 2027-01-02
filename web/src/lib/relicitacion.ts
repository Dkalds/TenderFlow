/**
 * Cómo se dice cuándo se espera el concurso siguiente de un contrato, sin prometerlo.
 *
 * El margen, la fecha central y la muestra los calcula la API (`relicitacion_*`). Aquí
 * se redactan por meses, que los días no son esa precisión, y nunca la fecha sola: va
 * con su margen o con la palabra «hacia» (ADR-014). Sin estimación, `null`.
 */
import type { Schemas } from "@/lib/api-types";
import { diaISO, formatMonth } from "@/lib/utils";

type Contrato = Schemas["ContratoCartera"];
/** La comparten los contratos de la cartera, la agenda y las renovaciones. */
export type Relicitacion = Pick<Contrato, Extract<keyof Contrato, `relicitacion_${string}`>>;

/** `2027-04-01` → «abr 2027». */
export const mesYAnio = (dia: string) => formatMonth(dia.slice(0, 7), true);

/** «hacia may 2028»: la mitad de los parecidos salió antes y la otra mitad, después. */
export const haciaCuando = ({ relicitacion_central: central }: Relicitacion) =>
  central ? `hacia ${mesYAnio(central)}` : null;

/** En qué punto está el nuevo concurso; `null` si no se estima. */
export function relicitacionDe(
  { relicitacion_licitacion_id: publicada, relicitacion_desde: desde, relicitacion_hasta: hasta }: Relicitacion,
  hoy: string,
): "publicada" | "ya" | "luego" | "pasada" | null {
  if (publicada) return "publicada";
  if (!desde || !hasta) return null;
  if (hoy < desde) return "luego";
  return hoy <= hasta ? "ya" : "pasada";
}

/** «se espera hacia may 2028»; dentro del margen, el mes central puede haber pasado y se dice «ya». */
export function seEspera(contrato: Relicitacion, hoy = diaISO()): string | null {
  const punto = relicitacionDe(contrato, hoy);
  if (punto === "luego") return `se espera ${haciaCuando(contrato)}`;
  if (punto === "ya") return "se espera ya";
  // Y no «no ha salido»: con otro título, el que saliera no se habría reconocido.
  return punto === "pasada" ? "no consta todavía" : null;
}

/** «entre nov 2027 y sep 2028». */
export const entreCuando = ({ relicitacion_desde: desde, relicitacion_hasta: hasta }: Relicitacion) =>
  desde && hasta ? `entre ${mesYAnio(desde)} y ${mesYAnio(hasta)}` : null;

const PRORROGA: Record<NonNullable<Relicitacion["relicitacion_grupo"]>, string> = {
  ninguna: "No le queda prórroga prevista.",
  // El valor estimado cuenta también las modificaciones: por debajo del 60 % puede no haber prórroga.
  parcial: "Su valor estimado deja margen para una prórroga corta.",
  una: "Admite prórroga.",
  varias: "Admite varias prórrogas.",
  sin_dato: "No consta si admite prórroga.",
};

/** De dónde sale el margen. Dice «que volvieron a salir» porque muchos no vuelven. */
export const porQueEseMargen = ({ relicitacion_grupo: grupo, relicitacion_n: n }: Relicitacion) =>
  grupo && n
    ? `${PRORROGA[grupo]} De ${n} contratos parecidos que volvieron a salir, la mitad lo hizo en ese margen.`
    : null;
