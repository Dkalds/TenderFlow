/** Las cifras de una frase: «más de 3», «hasta dos», «5 o más». Sobre texto ya sin tildes ni mayúsculas. Funciones puras. */
import { foldText } from "@/lib/utils";
import type { Tramo } from "./filtros";

const EN_LETRA: Readonly<Record<string, number>> = {
  un: 1,
  uno: 1,
  una: 1,
  dos: 2,
  tres: 3,
  cuatro: 4,
  cinco: 5,
  seis: 6,
  siete: 7,
  ocho: 8,
  nueve: 9,
  diez: 10,
  once: 11,
  doce: 12,
  quince: 15,
  dieciocho: 18,
  veinte: 20,
  veinticuatro: 24,
  treinta: 30,
};

/** Patrones para una expresión regular. */
export const LETRAS = Object.keys(EN_LETRA).join("|");
export const NUMERO = `((?<![\\d.,])\\d{1,3}(?:[.,]\\d{1,2})?|${LETRAS})`;
/** «Mayores de 65 años» no: son personas. Los que dejan fuera su propia cifra van en `limiteDe`. */
export const SUELO =
  "mas del?|desde|minim[oa](?: de)?|(?:al|por lo) menos|a partir del?|por encima del?|superior(?:es)? al?|mayor (?:del?|que)|" +
  // «Que no superen los 2 años» y «sin pasar de 2 años» son un tope.
  "(?:super(?:[ae]n?|ar)|(?:excede|exceda)[nr]?(?: del?)?|pas(?:[ae]n?|ar) del?|lleg(?:an?|uen?|ar) al?)(?: el| l[ao]s)?";
export const TOPE =
  "menos del?|hasta|maxim[oa](?: de)?|como mucho|por debajo del?|inferior(?:es)? al?|menor (?:del?|que)";
export const LIMITE_DE = `${SUELO}|${TOPE}`;
export const COLA = "( o mas| o menos)?";

/** Si un límite pone el suelo o el tope, y si se salta su propia cifra: «más de 3» no es «desde 3». */
export const limiteDe = (limite: string) => ({
  suelo: new RegExp(`^(?:${SUELO})`).test(limite),
  salta: /^(?:mas|menos|por (?:en|de)|super|exce|pas|inferior|mayor|menor)/.test(limite),
});

export const numero = (dicho: string): number => EN_LETRA[dicho] ?? Number(dicho.replace(",", "."));

const IMPORTE = /^(\d[\d.,]*)\s*(?:(mil|k)|(m|millon(?:es)?))?\s*(?:€|eur|(?:de )?euros?)?$/;

/** «100.000», «100 mil», «1,5 M€» o «2 millones de euros» en euros, o `null` si no es un importe. */
export function importeDicho(texto: string): number | null {
  const [, dicho, miles, millones] = IMPORTE.exec(foldText(texto.trim())) ?? [];
  if (!dicho) return null;
  // En grupos de tres, el punto separa miles y no decimales.
  const n = numero(/^[1-9]\d{0,2}(\.\d{3})+(,\d+)?$/.test(dicho) ? dicho.replaceAll(".", "") : dicho);
  // Al céntimo: 1,1 millones son 1.100.000,0000000002.
  return Number.isNaN(n) ? null : Math.round(n * (miles ? 1e3 : millones ? 1e6 : 1) * 100) / 100;
}

/**
 * El tramo de «más de 3», «hasta 3» o «3 o más», o `false` si no cabe en uno: «que no sean 3».
 * `paso` es lo que va de una cifra a la siguiente: «más de 3 lotes» empieza en 4, y en un
 * importe o un porcentaje, que no se cuentan, da igual.
 */
export function tramoDe(
  n: number,
  { niega, limite, cola }: { niega: boolean; limite?: string; cola?: string },
  paso = 0,
): Tramo | false {
  const { suelo, salta } = limite ? limiteDe(limite) : { suelo: cola === " o mas", salta: false };
  if (!suelo && !limite && !cola) return niega ? false : [n, n];
  const salto = salta ? paso : 0;
  if (suelo) return niega ? [null, n + salto - paso] : [n + salto, null];
  return niega ? [n - salto + paso, null] : [null, n - salto];
}
