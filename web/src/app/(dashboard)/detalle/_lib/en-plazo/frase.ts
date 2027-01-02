/**
 * Leer una frase como filtros: «SAP o Oracle de más de 100 mil, sin Madrid, que
 * cierren antes del 20 de enero». Lo que no es un filtro se busca como texto, y se dice
 * cuál es, salvo lo que se niega: eso se devuelve sin entender, porque buscarlo traería
 * justo lo contrario. Funciones puras, sin React ni modelo: responde mientras se escribe.
 */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { foldText } from "@/lib/utils";
import {
  conCorte,
  conSoloSinDato,
  conTramo,
  DIMENSIONES,
  esLugar,
  filtrada,
  MAGNITUDES,
  SIN_DATO,
  SIN_FILTROS,
  soloSinDato,
  type Dimension,
  type Filtros,
} from "./filtros";
import { importeDicho, SUELO, TOPE } from "./frase-cifras";
import { conDicho, leerColumnas } from "./frase-columnas";
import { empresasDichas, type Visto } from "./frase-empresas";
import { leerFechas } from "./frase-fechas";
import {
  enBlanco,
  ENLACE,
  juntarTrozos,
  NEGADO,
  negadoSinLeer,
  NIEGA,
  NO_A,
  repartirNo,
  tapar,
  type Afirmado,
  type Trozo,
} from "./frase-negacion";
import { PALABRAS_VACIAS, type Termino } from "./terminos";

export interface Lectura {
  filtros: Filtros;
  /** «Solo Cataluña» sustituye a lo que hubiera; «Cataluña» se suma. */
  solo: boolean;
  /** Las que pide: «SAP cerradas», «adjudicadas en 2025». Si no lo dice, `null`. */
  plazo: Plazo | null;
  /** Lo que parece un filtro y no se sabe cuál, tal cual se escribió: «sin mantenimiento». */
  noEntiendo: string;
}

/** «Con un presupuesto» delante de la cifra, que no se busca como texto. */
const DE_IMPORTE = "(?:(?:con |de )?(?:(?:un |el )?(?:presupuesto|importe|valor) ))?";
/** «Licencias 2026 a 2027»: un número suelto que puede ser un año, sin unidad ni moneda, no es un importe. */
const ANIO = String.raw`(?!(?:19|20)\d\d(?!\d|[.,]\d|\s*(?:mil|millon|millones|k|m|€|eur|euros)(?![a-z])))`;
const CIFRA = String.raw`(\d[\d.,]*)\s*(mil(?!l)|k|millones|millon|m)?(?:\s*(€|euros|eur))?(?![a-z\d])`;
const IMPORTE = `${ANIO}${CIFRA}`;

/** «También las cerradas»: esas además de las que hay. */
const ADEMAS = /(?<![a-z])(?:tambien|ademas|inclu[a-z]+)(?: (?:de|con|las))* $/;
const PLAZOS = "abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron|(?<=(?:^|[^a-z])sin )adjudica(?:r|tario)";

/** El plazo que se nombra. «Adjudicadas» vale entre todas; «cerradas», no. */
function plazoDicho(texto: string, hoy: number, actual: Plazo): Plazo | null {
  // «Abiertos» no: son los procedimientos.
  const vistos = texto.matchAll(new RegExp(`(?<![a-z])(?:${PLAZOS})(?![a-z])`, "g"));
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

/** El mismo lector que el del campo del importe. La coma de «100.000,» es de la frase. */
const importe = (cifra: string, unidad = ""): number => importeDicho(`${cifra.replace(/[.,]+$/, "")} ${unidad}`) ?? NaN;

/** Por debajo de mil euros y sin unidad es un número cualquiera: «menos de 3 técnicos». */
const esImporte = (v: number, unidad: string | undefined) => Number.isFinite(v) && (!!unidad || v >= 1000);

const PALABRA = /[^\s,;]+/g;
/** Entre comillas se busca tal cual, diga lo que diga: «"personas sin hogar"». */
const CITA = /["“«]([^"“”«»]*[^"“”«»\s][^"“”«»]*)["”»]/g;
const ADJUDICADAS = /(?<![a-z])adjudic(?:ad[ao]s|aron)(?![a-z])/;
const NO_AL_PLAZO = new RegExp(`${NO_A}(?=(?:abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron)(?![a-z]))`, "g");
/** «Fuera de plazo», «que no sean abiertos»: solas no dicen nada, pero negadas sí. */
const CON_NO = /(?<![a-z])(?:plazo|presupuesto|importe|valor|procedimiento|abiertos)(?![a-z])/;
/** De quién o de dónde es lo que se pide: «sin migración a la nube en Aragón» no niega Aragón. */
const DE_QUIEN = new Set<Dimension>(["ccaa", "provincia", "organo", "adjudicatario"]);
/** Ni los 100 mil de «sin mantenimiento de más de 100 mil». El acuerdo marco de «sin obligación de acuerdo marco», sí. */
const APARTE = /^(?:con |de .*(?:\d|mas|menos))/;
/** «La provincia de Sevilla», «en la comunidad de Aragón»: lo que va delante de un lugar. */
const DE_LUGAR = /(?<![a-z])(?:provincias?|comunidad(?: autonoma)?|ciudad|region)(?: de(?: la| las| los|l)?)? $/;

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
 * `aparte`, los que una lectura anterior vio que se negaban sin saber qué son.
 */
export function leerFrase(
  frase: string,
  terminos: readonly Termino[],
  hoy: number,
  actual: Plazo = "abiertas",
  aparte: readonly Trozo[] = [],
): Lectura {
  const original = ` ${frase.normalize("NFC").replace(/\s+/g, " ")} `;
  /** Lo que se busca, y dónde está. */
  const textos: { index: number; texto: string }[] = [];
  /** De dónde a dónde va lo que no se entiende. */
  const sinEntender: Trozo[] = [];
  let plegada = foldText(original);
  for (const { 0: todo, 1: dicho, index } of plegada.matchAll(CITA)) {
    // «Sin "SAP"» no lo busca.
    const no = NIEGA.exec(plegada.slice(0, index))?.[0].length;
    if (no) sinEntender.push([index - no, index + todo.length]);
    else textos.push({ index, texto: `"${original.slice(index + 1, index + 1 + dicho.length).trim()}"` });
    plegada = enBlanco(plegada, [index - (no ?? 0), index + todo.length]);
  }
  const pedido = plazoDicho(plegada, hoy, actual);
  const adjudicadas = plegada.search(ADJUDICADAS);
  const fechas = leerFechas(plegada, hoy, pedido ?? actual);
  // El «no» de «no cerradas» y «no adjudicadas» ya se ha tenido en cuenta.
  const sinPlazo = fechas.resto.replace(NO_AL_PLAZO, (todo) => " ".repeat(todo.length));
  let resto = repartirNo(sinPlazo, terminos);
  const blanquear = (...trozo: Trozo) => {
    resto = enBlanco(resto, trozo);
  };
  sinEntender.push(...fechas.noCaben);
  const apartar = (trozo: Trozo) => {
    sinEntender.push(trozo);
    blanquear(...trozo);
  };
  aparte.forEach(apartar);
  const afirmado: Afirmado[] = [];
  const comer = (patron: string, leer: (niega: boolean, ...grupos: string[]) => boolean | void) => {
    resto = tapar(resto, `${NEGADO}(?:${patron})`, (trozo, no, ...grupos) => {
      const leido = leer(Boolean(no), ...grupos);
      if (!no && leido !== false) afirmado.push({ trozo, aparte: APARTE.test(plegada.slice(...trozo)) });
      return leido;
    });
  };

  // Los importes ya van sin él.
  comer("sin iva", () => {});
  let leidos: Filtros = { ...SIN_FILTROS, tramos: { ...SIN_FILTROS.tramos, ...fechas.tramos } };
  comer("(?:con )?(?:un )?score (?:(?:de|desde|mas|por|encima|minimo|al|que) )*(\\d{1,3})(?: o mas)?", (niega, n) => {
    if (niega) return false;
    leidos = conTramo(leidos, "score", [Math.min(100, Number(n)), null]);
  });
  comer("(?:las )?calientes?", (niega) => {
    leidos = conTramo(leidos, "score", niega ? [null, 74] : [75, null]);
  });
  // Antes que los importes: «más de 3 lotes» también empieza como «más de 3 millones».
  leidos = leerColumnas(comer, leidos, pedido ?? actual);

  // Primero lo largo: «entre» antes que «más de».
  // Sin el «entre», solo una unidad o una moneda dicen que es dinero: «expediente 1234-5678», «1500 a 3000 usuarios».
  const rango =
    (conEntre: boolean) =>
    (niega: boolean, ...[a, ua, moneda, b, ub, otra]: string[]) => {
      const pareceAnio = [a, b].some((n) => /^(19|20)\d\d$/.test(n));
      const esDinero = ua || moneda || ub || otra || (conEntre && !pareceAnio);
      const [desde, hasta] = [importe(a, ua || ub), importe(b, ub)];
      if (niega || !esDinero || !esImporte(hasta, ub)) return false;
      leidos = conTramo(leidos, "importe", [Math.min(desde, hasta), Math.max(desde, hasta)]);
    };
  comer(`${DE_IMPORTE}(?:de )?entre ${CIFRA} y ${CIFRA}`, rango(true));
  // «De 100 a 300 mil euros», sin el «entre».
  comer(`${DE_IMPORTE}(?:de )?${CIFRA}(?: a | ?[-–] ?)${CIFRA}`, rango(false));
  /** «No más de 100 mil» es «hasta 100 mil», y «no menos de», «desde». */
  const limite = (esTope: boolean) => (niega: boolean, n: string, u: string) => {
    const v = importe(n, u);
    if (!esImporte(v, u)) return false;
    const [desde, hasta] = leidos.tramos.importe;
    leidos = conTramo(leidos, "importe", esTope !== niega ? [desde, v] : [v, hasta]);
  };
  comer(`${DE_IMPORTE}(?:de )?(?:${SUELO}) ${IMPORTE}`, limite(false));
  comer(`${DE_IMPORTE}(?:de )?(?:${TOPE}) ${IMPORTE}`, limite(true));

  const vistos: Visto[] = [];
  const leerEmpresas = (lejos = false) => {
    if (adjudicadas < 0 || vistos.some(({ d }) => d === "adjudicatario")) return;
    for (const empresa of empresasDichas(resto, adjudicadas, terminos, lejos)) {
      vistos.push(empresa);
      blanquear(empresa.inicio, empresa.fin);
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
      blanquear(inicio, fin);
      // Antes de mirar si se niega: «fuera de la provincia de Sevilla».
      if (esLugar(termino.d)) blanquear(inicio - (DE_LUGAR.exec(resto.slice(0, inicio))?.[0].length ?? 0), inicio);
      inicio = resto.indexOf(termino.nombre, fin);
    }
  }
  // Y después, por si iban entre medias: «adjudicadas en Madrid a Indra».
  leerEmpresas(true);
  const sinAdjudicar = adjudicadas >= 0 && NIEGA.test(fechas.resto.slice(0, adjudicadas));
  let previo = null as { d: Dimension; fin: number; fuera: boolean } | null;
  for (const { d, valor, inicio, fin } of vistos.sort((a, b) => a.inicio - b.inicio)) {
    const delante = resto.slice(previo?.fin ?? 0, inicio);
    const misma = previo?.d === d || (previo != null && esLugar(previo.d) && esLugar(d));
    const siguen: boolean = misma && previo!.fuera && ENLACE.test(delante);
    // «No adjudicadas a Indra» niega a Indra; «no adjudicadas en Madrid», no a Madrid.
    const negada = d === "adjudicatario" && previo?.d !== d && sinAdjudicar;
    const negacion = siguen ? delante : (NIEGA.exec(delante)?.[0] ?? "");
    const fuera: boolean = siguen || negada || negacion !== "";
    blanquear(inicio - negacion.length, inicio);
    leidos = conDicho(leidos, d, valor, fuera);
    if (!fuera && !DE_QUIEN.has(d)) afirmado.push({ trozo: [inicio, fin], d });
    previo = { d, fin, fuera };
  }
  // «Adjudicadas», sin decir a quién: las que tienen adjudicatario. «No adjudicadas», las que no.
  const { si, no } = leidos.cortes.adjudicatario;
  if (adjudicadas >= 0 && !si.length) {
    if (!sinAdjudicar) leidos = conCorte(leidos, "adjudicatario", { si, no: [...no, SIN_DATO] });
    else if (!no.length) leidos = conCorte(leidos, "adjudicatario", { si: [SIN_DATO], no });
  }

  const pendiente = negadoSinLeer(resto, afirmado);
  const alReves = pendiente.filter(({ leido }) => leido);
  // «Sin licencias de SAP» no pide SAP: se vuelve a leer sin ese trozo.
  if (alReves.length) {
    return leerFrase(frase, terminos, hoy, actual, [...aparte, ...alReves.map(({ trozo }) => trozo)]);
  }
  // Una letra rara puede cambiar de largo al plegarla: entonces no se puede volver a la original.
  const fuente = original.length === resto.length ? original : plegada;
  const dice = (palabra: string) => !PALABRAS_VACIAS.has(palabra) && /[a-z\d]/.test(palabra);
  for (const { trozo } of pendiente) {
    const dicho = resto.slice(...trozo);
    // «SAP sin»: aún no ha dicho qué.
    if (dicho.split(" ").some(dice) || CON_NO.test(dicho)) apartar(trozo);
  }
  for (const { 0: palabra, index } of resto.matchAll(PALABRA)) {
    if (dice(palabra)) textos.push({ index, texto: fuente.slice(index, index + palabra.length) });
  }
  const q = textos.sort((a, b) => a.index - b.index).map(({ texto }) => texto);
  // «En diciembre de 2024»: de las abiertas no cerró ninguna.
  const [, ultimo] = leidos.tramos.cierre;
  const yaCerradas = actual === "abiertas" && ultimo != null && ultimo < hoy;
  return {
    filtros: { ...leidos, q: q.join(" ") },
    // «Un solo lote» es una cifra.
    solo: /(?<![a-z])(?<! un )(solo|solamente)(?![a-z])/.test(plegada),
    plazo: pedido ?? (yaCerradas ? "cerradas" : null),
    noEntiendo: juntarTrozos(fuente, sinEntender),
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
  for (const m of MAGNITUDES) {
    if (soloSinDato(filtros, m)) juntos = conSoloSinDato(juntos, m);
    else if (filtrada(filtros, m)) juntos = conTramo(juntos, m, filtros.tramos[m]);
  }
  return juntos;
}
