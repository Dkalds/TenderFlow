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
import { empresasDichas, type Visto } from "./frase-empresas";
import { leerFechas, NEGADO, NIEGA, NO_A, NO_SUELTO, tapar } from "./frase-fechas";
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

/** «También las cerradas»: esas además de las que hay. */
const ADEMAS = /(?<![a-z])(?:tambien|ademas|inclu[a-z]+)(?: (?:de|con|las))* $/;

/** El plazo que se nombra. «Adjudicadas» vale entre todas; «cerradas», no. */
function plazoDicho(texto: string, hoy: number, actual: Plazo): Plazo | null {
  // «Abiertos» no: son los procedimientos.
  const vistos = texto.matchAll(/(?<![a-z])(abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)(?![a-z])/g);
  const dichos = [...vistos].map(({ 0: dicho, index }): Plazo | null => {
    if (dicho.startsWith("adjudic")) return actual === "todas" ? null : "cerradas";
    const antes = texto.slice(0, index);
    const niega = NIEGA.test(antes);
    // «Menos las cerradas este año» niega la fecha, no que hayan cerrado.
    if (niega && leerFechas(texto, hoy, actual).conFecha(index)) return null;
    if (!niega && ADEMAS.test(antes)) return "todas";
    return (dicho === "abiertas") !== niega ? "abiertas" : "cerradas";
  });
  const lasDos = dichos.includes("abiertas") && dichos.includes("cerradas");
  return lasDos || dichos.includes("todas") ? "todas" : (dichos[0] ?? null);
}

function importe(cifra: string, unidad: string | undefined): number {
  const n = Number.parseFloat(cifra.replace(/\.(?=\d{3})/g, "").replace(",", "."));
  return n * (!unidad ? 1 : /^(mil|k)$/.test(unidad) ? 1e3 : 1e6);
}

/** Por debajo de mil euros y sin unidad es un número cualquiera: «menos de 3 lotes». */
const esImporte = (v: number, unidad: string | undefined) => Number.isFinite(v) && (!!unidad || v >= 1000);

const PALABRA = /[^\s,;]+/g;
const ADJUDICADAS = /(?<![a-z])adjudic(?:ad[ao]s|aron)(?![a-z])/;
const NO_AL_PLAZO = new RegExp(`${NO_A}(?=(?:abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)(?![a-z]))`, "g");
/** «Sin importe», «fuera de plazo»: solas no dicen nada, pero negadas sí. */
const NEGADA = new RegExp(`${NO_A}(?=(?:plazo|presupuesto|importe|valor|procedimiento|abiertos)(?![a-z]))`, "g");
/** Lo que puede ir entre dos nombres de una misma lista: «sin SAP, Oracle ni Sage». */
const ENLACE = /^[\s,;]*(?:(?:y|e|o|u|ni|de|del|al?|la|el|los|las|en)[\s,;]+)*$/;

/** Los nombres, de más largo a más corto: «Ayuntamiento de Madrid» antes que «Madrid». Son miles y se lee a cada tecla. */
const ordenados = new WeakMap<readonly Termino[], readonly Termino[]>();
function deLargoACorto(terminos: readonly Termino[]): readonly Termino[] {
  const ya = ordenados.get(terminos) ?? [...terminos].sort((a, b) => b.nombre.length - a.nombre.length);
  ordenados.set(terminos, ya);
  return ya;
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
  const pedido = plazoDicho(plegada, hoy, actual);
  const adjudicadas = plegada.search(ADJUDICADAS);
  const fechas = leerFechas(plegada, hoy, pedido ?? actual);
  // El «no» de «no cerradas» y «no adjudicadas» ya se ha tenido en cuenta.
  let resto = fechas.resto.replace(NO_AL_PLAZO, (todo) => " ".repeat(todo.length));
  const filtros = { ...SIN_FILTROS, tramos: { ...SIN_FILTROS.tramos, ...fechas.tramos } };
  const comer = (patron: string, leer: (niega: boolean, ...grupos: string[]) => boolean | void) => {
    resto = tapar(resto, `${NEGADO}(?:${patron})`, (no, ...grupos) => leer(Boolean(no), ...grupos));
  };

  // Primero lo largo: «entre» antes que «más de».
  // Sin el «entre», solo una unidad o una moneda dicen que es dinero: «expediente 1234-5678», «1500 a 3000 usuarios».
  const rango =
    (conEntre: boolean) =>
    (niega: boolean, ...[a, ua, moneda, b, ub, otra]: string[]) => {
      const pareceAnio = [a, b].some((n) => /^(19|20)\d\d$/.test(n));
      const esDinero = ua || moneda || ub || otra || (conEntre && !pareceAnio);
      const [desde, hasta] = [importe(a, ua || ub), importe(b, ub)];
      if (niega || !esDinero || !esImporte(hasta, ub)) return false;
      filtros.tramos.importe = [Math.min(desde, hasta), Math.max(desde, hasta)];
    };
  comer(`${DE_IMPORTE}(?:de )?entre ${CIFRA} y ${CIFRA}`, rango(true));
  comer("(?:con )?(?:un )?score (?:(?:de|desde|mas|por|encima|minimo|al|que) )*(\\d{1,3})(?: o mas)?", (niega, n) => {
    if (niega) return false;
    filtros.tramos.score = [Math.min(100, Number(n)), null];
  });
  comer("(?:las )?calientes?", (niega) => {
    filtros.tramos.score = niega ? [null, 74] : [75, null];
  });
  // La misma cifra que en una alerta (`services/regla_de_frase.py`), que negada no la sabe guardar.
  comer("(?:con |de )?(?:muy )?poca competencia", (niega) => {
    filtros.tramos.esperadas = niega ? [3, null] : [null, 2];
  });
  // «De 100 a 300 mil euros», sin el «entre».
  comer(`${DE_IMPORTE}(?:de )?${CIFRA}(?: a | ?[-–] ?)${CIFRA}`, rango(false));
  /** «No más de 100 mil» es «hasta 100 mil», y «no menos de», «desde». */
  const limite = (esTope: boolean) => (niega: boolean, n: string, u: string) => {
    const v = importe(n, u);
    if (!esImporte(v, u)) return false;
    const [desde, hasta] = filtros.tramos.importe;
    filtros.tramos.importe = esTope !== niega ? [desde, v] : [v, hasta];
  };
  const SUELO = "mas de|desde|minimo|al menos|a partir de|por encima de|superior a|mayor de|mayor que";
  comer(`${DE_IMPORTE}(?:de )?(?:${SUELO}) ${IMPORTE}`, limite(false));
  const TOPE = "menos de|hasta|maximo|como mucho|por debajo de|inferior a|menor de|menor que";
  comer(`${DE_IMPORTE}(?:de )?(?:${TOPE}) ${IMPORTE}`, limite(true));

  const vistos: Visto[] = [];
  const leerEmpresas = (lejos = false) => {
    if (adjudicadas < 0 || vistos.some(({ d }) => d === "adjudicatario")) return;
    for (const empresa of empresasDichas(resto, adjudicadas, terminos, lejos)) {
      vistos.push(empresa);
      resto = resto.slice(0, empresa.inicio) + " ".repeat(empresa.fin - empresa.inicio) + resto.slice(empresa.fin);
    }
  };
  // Antes que los demás nombres, que pueden empezar igual: «Oracle Ibérica» no es la tecnología.
  leerEmpresas();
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
  // Y después, por si iban entre medias: «adjudicadas en Madrid a Indra».
  leerEmpresas(true);
  const sinAdjudicar = adjudicadas >= 0 && NIEGA.test(fechas.resto.slice(0, adjudicadas));
  let leidos: Filtros = filtros;
  let previo = null as { d: Dimension; fin: number; fuera: boolean } | null;
  for (const { d, valor, inicio, fin } of vistos.sort((a, b) => a.inicio - b.inicio)) {
    const delante = resto.slice(previo?.fin ?? 0, inicio);
    const siguen: boolean = previo?.d === d && previo.fuera && ENLACE.test(delante);
    // «No adjudicadas a Indra» niega a Indra; «no adjudicadas en Madrid», no a Madrid.
    const negada = d === "adjudicatario" && previo?.d !== d && sinAdjudicar;
    const negacion = siguen ? delante : (NIEGA.exec(delante)?.[0] ?? "");
    const fuera: boolean = siguen || negada || negacion !== "";
    resto = resto.slice(0, inicio - negacion.length) + " ".repeat(negacion.length) + resto.slice(inicio);
    const { si, no } = leidos.cortes[d];
    if (!si.includes(valor) && !no.includes(valor)) {
      leidos = conCorte(leidos, d, fuera ? { si, no: [...no, valor] } : { si: [...si, valor], no });
    }
    previo = { d, fin, fuera };
  }
  // «Adjudicadas», sin decir a quién: las que tienen adjudicatario. «No adjudicadas», las que no.
  const { si, no } = leidos.cortes.adjudicatario;
  if (adjudicadas >= 0 && !si.length) {
    if (!sinAdjudicar) leidos = conCorte(leidos, "adjudicatario", { si, no: [...no, SIN_DATO] });
    else if (!no.length) leidos = conCorte(leidos, "adjudicatario", { si: [SIN_DATO], no });
  }

  const dice = ([p]: RegExpExecArray) => !PALABRAS_VACIAS.has(p) && /[a-z\d]/.test(p);
  // «SAP excluyendo mantenimiento»: un «no» que no ha negado nada se queda a la vista, salvo que aún no siga nada.
  const ultima = [...plegada.matchAll(PALABRA)].findLast(dice)?.index ?? 0;
  const aLaVista = new Set([
    ...[...resto.matchAll(NO_SUELTO)].map(({ index }) => index).filter((donde) => donde < ultima),
    ...[...resto.matchAll(NEGADA)].flatMap(({ 0: no, index }) => [index, index + no.length]),
  ]);
  const palabras = [...resto.matchAll(PALABRA)].filter((m) => dice(m) || aLaVista.has(m.index));
  // Una letra rara puede cambiar de largo al plegarla: entonces no se puede volver a la original.
  const fuente = original.length === resto.length ? original : resto;
  // «En diciembre de 2024»: de las abiertas no cerró ninguna.
  const [, ultimo] = filtros.tramos.cierre;
  const yaCerradas = actual === "abiertas" && ultimo != null && ultimo < hoy;
  return {
    filtros: { ...leidos, q: palabras.map((m) => fuente.slice(m.index, m.index + m[0].length)).join(" ") },
    solo: /(?<![a-z])(solo|solamente)(?![a-z])/.test(foldText(original)),
    plazo: pedido ?? (yaCerradas ? "cerradas" : null),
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
