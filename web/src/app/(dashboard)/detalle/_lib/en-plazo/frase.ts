/**
 * Leer una frase como filtros: «SAP o Oracle de más de 100 mil, sin Madrid, que
 * cierren antes del 20 de enero». Lo que no se entiende se busca como texto, y se
 * dice cuál es. Funciones puras, sin React ni modelo: responde mientras se escribe.
 */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { foldText } from "@/lib/utils";
import {
  conCorte,
  DIMENSIONES,
  esLugar,
  filtrada,
  MAGNITUDES,
  SIN_DATO,
  SIN_FILTROS,
  type Dimension,
  type Filtros,
} from "./filtros";
import { leerFechas, tapar } from "./frase-fechas";
import { PALABRAS_VACIAS, type Termino } from "./terminos";

export interface Lectura {
  filtros: Filtros;
  /** «Solo Cataluña» sustituye a lo que hubiera; «Cataluña» se suma. */
  solo: boolean;
  /** Las que pide: «SAP cerradas», «adjudicadas en 2025». Si no lo dice, `null`. */
  plazo: Plazo | null;
}

/** «Con un presupuesto» delante de la cifra, que no se busca como texto. */
const DE_IMPORTE = "(?:(?:con |de )?(?:(?:un |el )?(?:presupuesto|importe|valor) ))?";
/** «Licencias 2026 a 2027»: un número suelto que puede ser un año, sin unidad ni moneda, no es un importe. */
const ANIO = String.raw`(?!(?:19|20)\d\d(?!\d|[.,]\d|\s*(?:mil|millon|millones|k|m|€|eur|euros)(?![a-z])))`;
const CIFRA = String.raw`(\d[\d.,]*)\s*(mil(?!l)|k|millones|millon|m)?(?:\s*(€|euros|eur))?(?![a-z\d])`;
const IMPORTE = `${ANIO}${CIFRA}`;

/** El plazo que se nombra. «Adjudicadas» vale entre todas; «cerradas», no. */
function plazoDicho(texto: string, actual: Plazo): Plazo | null {
  // «Abiertos» no: son los procedimientos.
  const [dicho] = /(?<![a-z])(abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)(?![a-z])/.exec(texto) ?? [];
  if (!dicho) return null;
  if (dicho === "abiertas") return dicho;
  return dicho.startsWith("adjudic") && actual === "todas" ? null : "cerradas";
}

function importe(cifra: string, unidad: string | undefined): number {
  const n = Number.parseFloat(cifra.replace(/\.(?=\d{3})/g, "").replace(",", "."));
  return n * (!unidad ? 1 : /^(mil|k)$/.test(unidad) ? 1e3 : 1e6);
}

/** Por debajo de mil euros y sin unidad es un número cualquiera: «menos de 3 lotes». */
const esImporte = (v: number, unidad: string | undefined) => Number.isFinite(v) && (!!unidad || v >= 1000);

/** Lo que niega al nombre que lleva detrás, con lo que cabe entre medias: «no quiero ver nada de SAP». */
const NIEGA =
  /(?<![a-z])(sin|menos|excepto|salvo|fuera|quitando|quita|ni|no|nada)\s+(?:(?:de|en|del|la|el|los|las|nada|sean?|esten?|quiero|ver|me|interesan?|incluyan?)\s+)*$/;
/** Lo que puede ir entre dos nombres de una misma lista: «sin SAP, Oracle ni Sage». */
const ENLACE = /^[\s,;]*(?:(?:y|e|o|u|ni|de|del|la|el|los|las|en)[\s,;]+)*$/;

/** Los nombres, de más largo a más corto: «Ayuntamiento de Madrid» antes que «Madrid». Son miles y se lee a cada tecla. */
const ordenados = new WeakMap<readonly Termino[], readonly Termino[]>();
function deLargoACorto(terminos: readonly Termino[]): readonly Termino[] {
  const ya = ordenados.get(terminos) ?? [...terminos].sort((a, b) => b.nombre.length - a.nombre.length);
  ordenados.set(terminos, ya);
  return ya;
}

/** Con más, la palabra no dice de quién se habla («grupo»), y los nombres no caben en la URL. */
const MAX_EMPRESAS = 25;

/**
 * «Adjudicadas a Indra»: las empresas cuyo nombre empieza así, que suelen ser varias, y por
 * dónde va en el texto. De lo que sigue a la «a», lo más largo que sea el principio de alguna.
 */
function empresasDichas(texto: string, terminos: readonly Termino[]): (Termino & { inicio: number; fin: number })[] {
  const seguido = /(?<=\sal? )[^\s,;]+(?: [^\s,;]+)*/.exec(texto);
  if (!seguido) return [];
  const palabras = seguido[0].split(" ");
  const tope = palabras.findIndex((palabra) => PALABRAS_VACIAS.has(palabra));
  for (let n = tope < 0 ? palabras.length : tope; n > 0; n -= 1) {
    const dicho = palabras.slice(0, n).join(" ");
    const suyas = terminos.filter(
      ({ d, nombre }) =>
        d === "adjudicatario" && nombre.startsWith(dicho) && !/[a-z\d]/.test(nombre[dicho.length] ?? " "),
    );
    if (suyas.length > MAX_EMPRESAS) return [];
    if (suyas.length) {
      return suyas.map((termino) => ({ ...termino, inicio: seguido.index, fin: seguido.index + dicho.length }));
    }
  }
  return [];
}

/**
 * Lee la frase. `hoy` en días desde 1970. Cada trozo reconocido se tapa con espacios
 * del mismo largo: así lo que queda se recupera de la frase original, con sus tildes.
 */
export function leerFrase(
  frase: string,
  terminos: readonly Termino[],
  hoy: number,
  actual: Plazo = "abiertas",
): Lectura {
  const original = ` ${frase.normalize("NFC").replace(/\s+/g, " ")} `;
  const plegada = foldText(original);
  const pedido = plazoDicho(plegada, actual);
  const adjudicadas = /(?<![a-z])adjudic(ad[ao]s|aron)(?![a-z])/.test(plegada);
  const fechas = leerFechas(plegada, hoy, pedido ?? actual);
  let { resto } = fechas;
  const filtros = { ...SIN_FILTROS, tramos: { ...SIN_FILTROS.tramos, ...fechas.tramos } };
  const comer = (patron: string, leer: (...grupos: string[]) => boolean | void) => {
    resto = tapar(resto, patron, leer);
  };

  // Primero lo largo: «entre» antes que «más de».
  // Sin el «entre», solo una unidad o una moneda dicen que es dinero: «expediente 1234-5678», «1500 a 3000 usuarios».
  const rango =
    (conEntre: boolean) =>
    (...[a, ua, moneda, b, ub, otra]: string[]) => {
      const pareceAnio = [a, b].some((n) => /^(19|20)\d\d$/.test(n));
      const esDinero = ua || moneda || ub || otra || (conEntre && !pareceAnio);
      const [desde, hasta] = [importe(a, ua || ub), importe(b, ub)];
      if (!esDinero || !esImporte(hasta, ub)) return false;
      filtros.tramos.importe = [Math.min(desde, hasta), Math.max(desde, hasta)];
    };
  comer(`${DE_IMPORTE}(?:de )?entre ${CIFRA} y ${CIFRA}`, rango(true));
  comer("(?:con )?(?:un )?score (?:(?:de|desde|mas|por|encima|minimo|al|que) )*(\\d{1,3})(?: o mas)?", (n) => {
    filtros.tramos.score = [Math.min(100, Number(n)), null];
  });
  comer("(?:las )?calientes?", () => {
    filtros.tramos.score = [75, null];
  });
  // «De 100 a 300 mil euros», sin el «entre».
  comer(`${DE_IMPORTE}(?:de )?${CIFRA}(?: a | ?[-–] ?)${CIFRA}`, rango(false));
  comer(
    `${DE_IMPORTE}(?:de )?(?:mas de|desde|minimo|al menos|a partir de|por encima de|superior a|mayor de|mayor que) ${IMPORTE}`,
    (n, u) => {
      const v = importe(n, u);
      if (!esImporte(v, u)) return false;
      filtros.tramos.importe = [v, filtros.tramos.importe[1]];
    },
  );
  const TOPE = "menos de|hasta|maximo|como mucho|por debajo de|inferior a|menor de|menor que";
  comer(`${DE_IMPORTE}(?:de )?(?:${TOPE}) ${IMPORTE}`, (n, u) => {
    const v = importe(n, u);
    if (!esImporte(v, u)) return false;
    filtros.tramos.importe = [filtros.tramos.importe[0], v];
  });

  const vistos: (Termino & { inicio: number; fin: number })[] = [];
  for (const termino of deLargoACorto(terminos)) {
    let inicio = resto.indexOf(termino.nombre);
    while (termino.nombre && inicio >= 0) {
      const fin = inicio + termino.nombre.length;
      if (/[a-z\d]/.test(resto[inicio - 1] ?? " ") || /[a-z\d]/.test(resto[fin] ?? " ")) {
        inicio = resto.indexOf(termino.nombre, fin);
        continue;
      }
      vistos.push({ ...termino, inicio, fin });
      resto = resto.slice(0, inicio) + " ".repeat(termino.nombre.length) + resto.slice(fin);
      inicio = resto.indexOf(termino.nombre, fin);
    }
  }
  if (adjudicadas && !vistos.some(({ d }) => d === "adjudicatario")) {
    const empresas = empresasDichas(resto, terminos);
    vistos.push(...empresas);
    // Todas salen del mismo trozo.
    const { inicio, fin } = empresas[0] ?? { inicio: 0, fin: 0 };
    resto = resto.slice(0, inicio) + " ".repeat(fin - inicio) + resto.slice(fin);
  }
  let leidos: Filtros = filtros;
  let previo = null as { d: Dimension; fin: number; fuera: boolean } | null;
  for (const { d, valor, inicio, fin } of vistos.sort((a, b) => a.inicio - b.inicio)) {
    const siguen: boolean = previo?.d === d && previo.fuera && ENLACE.test(resto.slice(previo.fin, inicio));
    const fuera: boolean = siguen || NIEGA.test(resto.slice(previo?.fin ?? 0, inicio));
    const { si, no } = leidos.cortes[d];
    if (!si.includes(valor) && !no.includes(valor)) {
      leidos = conCorte(leidos, d, fuera ? { si, no: [...no, valor] } : { si: [...si, valor], no });
    }
    previo = { d, fin, fuera };
  }
  // «Adjudicadas», sin decir a quién: las que tienen adjudicatario.
  if (adjudicadas && !leidos.cortes.adjudicatario.si.length) {
    leidos = conCorte(leidos, "adjudicatario", { si: [], no: [...leidos.cortes.adjudicatario.no, SIN_DATO] });
  }

  const palabras = [...resto.matchAll(/[^\s,;]+/g)].filter(([p]) => !PALABRAS_VACIAS.has(p) && /[a-z\d]/.test(p));
  // Una letra rara puede cambiar de largo al plegarla: entonces no se puede volver a la original.
  const fuente = original.length === resto.length ? original : resto;
  return {
    filtros: { ...leidos, q: palabras.map((m) => fuente.slice(m.index, m.index + m[0].length)).join(" ") },
    solo: /(?<![a-z])(solo|solamente)(?![a-z])/.test(foldText(original)),
    plazo: pedido,
  };
}

/** Los filtros de antes con lo leído encima. Lo último que se dice manda. */
export function sumarLectura(antes: Filtros, { filtros, solo }: Lectura): Filtros {
  // El texto sustituye al de antes: corregir «salesfroce» no es buscar las dos.
  let juntos: Filtros = { ...antes, q: filtros.q || antes.q };
  const hayLugar = filtros.cortes.ccaa.si.length + filtros.cortes.provincia.si.length > 0;
  for (const d of DIMENSIONES) {
    const { si, no } = filtros.cortes[d];
    const sustituye = solo && (esLugar(d) ? hayLugar : si.length > 0);
    const previos = sustituye ? SIN_FILTROS.cortes[d] : antes.cortes[d];
    const elegidos = [...new Set([...previos.si.filter((v) => !no.includes(v)), ...si])];
    juntos = conCorte(juntos, d, {
      si: elegidos,
      // Diciendo cuáles ya no hace falta decir que alguna: «adjudicadas» y después «adjudicadas a Indra».
      no: [...new Set([...previos.no, ...no])].filter(
        (v) => !elegidos.includes(v) && !(v === SIN_DATO && elegidos.length),
      ),
    });
  }
  const tramos = { ...juntos.tramos };
  for (const m of MAGNITUDES) if (filtrada(filtros, m)) tramos[m] = filtros.tramos[m];
  return { ...juntos, tramos };
}
