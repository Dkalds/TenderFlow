/** Lo que niega en una frase: «sin», «que no sean de», «excepto las». Sobre texto ya sin tildes ni mayúsculas. */
import { esLugar, type Dimension } from "./filtros";
import { LETRAS, SUELO, TOPE } from "./frase-cifras";
import type { Termino } from "./terminos";

/** «Menos las», pero no «o menos», «al menos» ni «menos de dos», que ponen un tope. */
const MENOS = `(?<!(?:^|\\s)(?:o|al|lo)\\s+)menos(?! de (?:\\d|(?:${LETRAS})(?![a-z])))`;
/** El que `repartirNo` pone en el sitio de una «y» o de una coma. */
const OTRO_NO = "¬";
/** No a mitad de una palabra. El de una coma va pegado a la de antes. */
const AL_PRINCIPIO = `(?:(?<![a-z\\d])|(?=${OTRO_NO}))`;
const NO =
  `sin|${MENOS}|excepto|exceptuando|excepcion|salvo|fuera|(?:aparte|distintas?|distintos?)(?= del? )|quita(?:r|ndo)?|` +
  `exclu(?:ye|yendo|ir)|descarta(?:r|ndo)?|evita(?:r|ndo)?|tampoco|ni|no|nada|nunca|ningun[ao]?|${OTRO_NO}`;
/** Lo que cabe entre el «no» y lo que niega: «no quiero ver nada de», «que no hayan sido». */
const ENTRE_MEDIAS =
  "de|en|del|al?|l[ao]s?|el|una?s?|unos|ningun[ao]?|con|por|para|ni|tampoco|nada|que|se|me|tambien|quiero|busco|ver|contar|interesan?|" +
  "inclu(?:ir|y[ae][ns]?)|sean?|son|est[ae]n?|han?|hayan?|hay|sido|fue|fueron|ten(?:er|gan?)|tienen?|licitacion(?:es)?|concursos?|contratos?";
/** Lo que niega a lo que lleve detrás. */
export const NO_A = `${AL_PRINCIPIO}(?:${NO}) +(?:(?:${ENTRE_MEDIAS}) +)*`;
/** A un nombre también lo niegan «que no hayan sido publicadas por» y «sin procedimiento». */
const DE_NOMBRE = "publicad[ao]s?|publicaron|procedimientos?|tecnologias?|tipos?|organos?";
/** También el guion de «SAP -Madrid». */
export const NIEGA = new RegExp(`(?:${AL_PRINCIPIO}(?:${NO}) +(?:(?:${ENTRE_MEDIAS}|${DE_NOMBRE}) +)*|(?<=\\s)-)$`);
/** El «no» puede ir detrás: «Madrid no, Cataluña sí». */
export const NO_DETRAS = /^[a-z]* no *(?:$|[,;.])/;
/** Lo mismo delante de una fecha o una cifra. */
export const NEGADO = `(?:que )?(?:(${NO}) (?:(?:${ENTRE_MEDIAS}) +)*)?`;
/** Un «no» que no niega nada de lo leído. «No más de 3» es un tope, y «nada más que», «solo». */
const NO_SUELTO = new RegExp(`(?<!-)${AL_PRINCIPIO}(?:${NO})(?= )(?! (?:(?:mas|menos) de \\d|mas que |mas $))`, "g");

const ENLACES = "y/o|[yeou]|ni";
/** Con lo que empieza otra cosa, y no lo siguiente de la lista: «sin lotes y con prórroga». */
const OTRA_COSA =
  `(?:${ENLACES}|con|en|del?|para|por|que|pero|sin|no|solo|tambien|ademas|desde|hasta|antes|despues|entre|mas|menos|al|` +
  `calientes?|score|iva|presupuesto|importe|duracion|plazo|cierr[ae]n?|(?:abiert|cerrad|adjudicad|publicad)[ao]s?|` +
  // «Sin SAP y superior a 100 mil», «que no sea de Madrid y sea de SAP», «no quiero obras y busco servicios».
  `${SUELO}|${TOPE}|quiero|busco|necesito|prefiero|me|dame|sean?|son|est[ae]n?|ten(?:er|gan?)|tienen?|hay|hayan?|` +
  "admit[ae]n?|permit[ae]n?|inclu[a-z]+|dur[ae]n?|cuest[ae]n?|val(?:en?|gan?)|poca|muy|prorrogables?|bajas?|" +
  `\\d[^ ]*|${LETRAS})(?![^\\s,;])`;
const PALABRA = "[^\\s,;]+";
const Y_MAS = `(?: (?!(?:${ENLACES}|con|en|para|por|que|pero) )${PALABRA})`;
const UNO = `(?!${OTRA_COSA})${PALABRA}${Y_MAS}*?`;
const ENTERO = `(?!${OTRA_COSA})${PALABRA}${Y_MAS}*`;
const CON_COMAS = new RegExp(`(${NO_A}${UNO})((?:, ${UNO})+)(?=,? ni )`, "g");
const ENLAZADA = new RegExp(
  `(${NO_A})(${UNO},? )(y/o|[yeou]) (${ENTERO}(?:,? (?:${ENLACES}) ${ENTERO})*)(?![^\\s,;])`,
  "g",
);
const COLUMNA =
  /^(?:(?:division|divididos?) (?:en |por )?)?(?:lotes?|prorrogas?|acuerdos? marco|sistemas? dinamicos?|sda|adjudica(?:r|tario))(?![^\s,;])/;

/**
 * El «no» es de toda la lista: «sin lotes, prórroga ni acuerdo marco», «fuera de Madrid o Barcelona». Cada
 * enlace pasa a ser otro «no», sin mover nada de sitio. Las comas, solo si la lista acaba en «ni»: en
 * «sin Madrid, SAP y Oracle» se piden los dos. «Sin Madrid y SAP» puede ser las dos cosas: se quita de en
 * medio, a `dudosos`.
 */
export function repartirNo(texto: string, terminos: readonly Termino[], dudosos: Trozo[]): string {
  /** De qué es lo que empieza por ahí: una tecnología, un lugar, una columna… */
  const clasesDe = (trozo: string): readonly string[] => {
    const dicho = trozo.replace(/^(?:(?:el|la|los|las|una?) )+/, "");
    if (COLUMNA.test(dicho)) return ["columna"];
    const suyos = terminos.filter(
      ({ nombre }) => dicho.startsWith(nombre) && !/^[a-z\d]/.test(dicho.slice(nombre.length)),
    );
    return suyos.map(({ d }) => (esLugar(d) ? "lugar" : d));
  };
  /** «Castilla y León» es un nombre, y en «sin SAP de Madrid y Aragón» la lista es de lugares, que se piden. */
  const noEsLista = (primero: string, donde: number) =>
    terminos.some(({ nombre }) => {
      if (primero.includes(` de ${nombre} `)) return true;
      const desde = / [yeou] /.test(nombre) ? texto.lastIndexOf(nombre, donde) : -1;
      return desde >= 0 && desde + nombre.length > donde;
    });
  const nuevo = texto
    .replace(CON_COMAS, (_, negada: string, demas: string) => negada + demas.replaceAll(",", OTRO_NO))
    .replace(ENLAZADA, (todo: string, no: string, primero: string, enlace: string, demas: string, donde: number) => {
      if (noEsLista(primero, donde + (no + primero).length)) return todo;
      const [una, otra] = [clasesDe(primero), clasesDe(demas)];
      if (!otra.length || otra.some((clase) => una.includes(clase)))
        return `${no}${primero}${OTRO_NO.padStart(enlace.length)} ${demas}`;
      dudosos.push([donde, donde + todo.length]);
      return " ".repeat(todo.length);
    });
  return nuevo === texto ? texto : repartirNo(nuevo, terminos, dudosos);
}

/** «Sin servicios de limpieza» no es «sin servicios»: lo que va pegado detrás de lo que se niega, que acaba en `fin`. */
const APELLIDO = new RegExp(`^ (?!(?:${ENLACES}|con|en|para|por|que|pero|sin|no|${OTRO_NO}) )${PALABRA}${Y_MAS}*`);
export const apellidoDe = (texto: string, fin: number): string =>
  (APELLIDO.exec(texto.slice(fin))?.[0] ?? "").replace(ENLACE_FINAL, "");

/** De lo que se nombra, en su orden, lo que niega un «no» de detrás: «Madrid y Barcelona no». */
export function negadosDetras<T extends { d: Dimension; inicio: number; fin: number }>(
  texto: string,
  vistos: readonly T[],
): ReadonlySet<T> {
  const negados = new Set<T>();
  let ultimo: T | undefined;
  for (const visto of vistos.toReversed()) {
    const sigue =
      ultimo &&
      (ultimo.d === visto.d || (esLugar(ultimo.d) && esLugar(visto.d))) &&
      (ultimo.inicio === visto.inicio || Y_OTRO.test(texto.slice(visto.fin, ultimo.inicio)));
    if (!sigue && !NO_DETRAS.test(texto.slice(visto.fin))) ultimo = undefined;
    else negados.add((ultimo = visto));
  }
  return negados;
}

/** Un trozo de la frase: dónde empieza y dónde acaba. */
export type Trozo = readonly [inicio: number, fin: number];
/** El texto con un trozo tapado: lo demás no cambia de sitio. */
export const enBlanco = (texto: string, [inicio, fin]: Trozo) =>
  texto.slice(0, inicio) + " ".repeat(fin - inicio) + texto.slice(fin);

/** Lo que se ha leído sin negar. `aparte`, si no va con el «sin» de delante: «sin mantenimiento de 2 años». */
export interface Afirmado {
  trozo: Trozo;
  d?: Dimension;
  aparte?: boolean;
}

/** Hasta donde llega un «no»: la coma o lo siguiente que se ha leído, que son varios espacios. */
const SEGUIDO = `${PALABRA}(?: ${PALABRA})*`;
const Y_LO_SEGUIDO = new RegExp(`^ ${SEGUIDO}`);
/** «Sin mantenimiento, soporte y formación». */
const SUELTO = new RegExp(`^${SEGUIDO}(?:(?:, ${UNO})*, ${UNO} [yeou] (?!${OTRA_COSA})${SEGUIDO})?`);
/** El «en» de «sin migración en Madrid», que es de Madrid. */
const ENLACE_FINAL = /(?: (?:y|e|o|u|ni|de|del|al?|la|el|los|las|en|con|para|que))+$/;
/** Lo que puede ir entre dos nombres de una misma lista: «sin SAP, Oracle ni Sage». */
export const ENLACE = /^[\s,;/&+]*(?:(?:y|e|o|u|ni|de|del|al?|la|el|los|las|en)[\s,;]+)*$/;
const Y_OTRO = /^ (?:y|e|o|u|ni) (?:(?:en|de|del|la|el|los|las) )*$/;

/**
 * Lo que se niega sin que se sepa qué es: «sin mantenimiento». Con `leido`, si acaba justo en algo que se
 * había leído como si se pidiera: «sin licencias de SAP u Oracle».
 */
export function negadoSinLeer(texto: string, afirmado: readonly Afirmado[]): { trozo: Trozo; leido: boolean }[] {
  let hasta = 0;
  return [...texto.matchAll(NO_SUELTO)].flatMap(({ 0: no, index }) => {
    if (index < hasta) return [];
    hasta = index + SUELTO.exec(texto.slice(index))![0].length;
    // «Que no paguen más de 100 mil» niega el importe; «sin mantenimiento de más de 100 mil», no.
    let suyo = afirmado.find(({ trozo, aparte }) => trozo[0] === hasta + 1 && !(aparte && no !== "no"));
    const leido = suyo != null;
    while (suyo) {
      const { d, trozo } = suyo;
      hasta = trozo[1];
      const sigue = (donde: number) => donde > hasta && ENLACE.test(texto.slice(hasta, donde).replace(/ con $/, " "));
      suyo = d && afirmado.find((otro) => otro.d === d && sigue(otro.trozo[0]));
    }
    // Lo leído está en blanco: el enlace que sobra se busca solo en lo que le sigue.
    const desde = leido ? hasta : index;
    if (leido) hasta += Y_LO_SEGUIDO.exec(texto.slice(hasta))?.[0].length ?? 0;
    return [{ trozo: [index, desde + texto.slice(desde, hasta).replace(ENLACE_FINAL, "").length], leido }];
  });
}

/** Los trozos de un texto, en su orden. Los que van seguidos son uno: «sin mantenimiento, soporte ni formación». */
export function juntarTrozos(texto: string, trozos: readonly Trozo[]): string {
  const juntos: [number, number][] = [];
  for (const [inicio, fin] of trozos.toSorted(([a], [b]) => a - b)) {
    const ultimo = juntos.at(-1);
    if (ultimo && !texto.slice(ultimo[1], inicio).trim()) ultimo[1] = Math.max(fin, ultimo[1]);
    else juntos.push([inicio, fin]);
  }
  // De «sin SAP y mantenimiento», si SAP se ha leído, queda «ni mantenimiento».
  return juntos
    .map((trozo) =>
      texto
        .slice(...trozo)
        .trim()
        .replace(/^(?:,|[yeou] )\s*/i, "ni "),
    )
    .join(", ");
}

/** Lee los trozos que casen y los tapa con espacios, salvo los que `leer` diga que no eran eso (`false`). */
export function tapar(
  texto: string,
  patron: string,
  leer: (trozo: Trozo, ...grupos: string[]) => boolean | void,
): string {
  const buscado = new RegExp(`${AL_PRINCIPIO}(?:${patron})(?![a-z\\d])`, "g");
  return texto.replace(buscado, (todo: string, ...grupos) => {
    const inicio: number = grupos.at(-2);
    return leer([inicio, inicio + todo.length], ...grupos) === false ? todo : " ".repeat(todo.length);
  });
}
