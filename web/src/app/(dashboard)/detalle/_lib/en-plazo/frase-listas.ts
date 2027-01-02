/** A cuáles de los nombres de una lista les toca un «no». Sobre texto ya sin tildes ni mayúsculas. Funciones puras. */
import { esLugar, type Dimension } from "./filtros";
import { AHI_ACABA, ENLACE, noDetras, type Trozo } from "./frase-negacion";
import { dice } from "./terminos";

/** Un nombre que se ha leído, y dónde está. */
interface Nombre {
  d: Dimension;
  inicio: number;
  fin: number;
}

const CON_SI = new RegExp(`^ si${AHI_ACABA}`);
const Y_OTRO = /^ (?:y|e|o|u|ni) (?:(?:en|de|del|la|el|los|las) )*$/;
/** «La provincia de Sevilla», «en la comunidad de Aragón»: lo que va delante de un lugar. */
export const DE_LUGAR = /(?<![a-z])(?:provincias?|comunidad(?: autonoma)?|ciudad|region)(?: de(?: la| las| los|l)?)? $/;

const entreDos = (texto: string, antes: Nombre, despues: Nombre) =>
  texto.slice(antes.fin, despues.inicio).replace(DE_LUGAR, "");
const delMismoTipo = (a: Nombre, b: Nombre) => a.d === b.d || (esLugar(a.d) && esLugar(b.d));

const conSi = (texto: string, { fin }: Nombre) => CON_SI.test(texto.slice(fin));

/** Dónde acaba la lista en la que va `vistos[i]`, con su «sí»: «sin Oracle, Microsoft y Sage». */
export function finDeLista(texto: string, vistos: readonly Nombre[], i: number): number {
  const [suyo, otro] = [vistos[i], vistos.at(i + 1)];
  if (otro && delMismoTipo(suyo, otro) && ENLACE.test(entreDos(texto, suyo, otro)))
    return finDeLista(texto, vistos, i + 1);
  return suyo.fin + (conSi(texto, suyo) ? " si".length : 0);
}

/**
 * El «no» que va delante de un nombre y empieza en `desde` puede no ser suyo, «Madrid no Cataluña sí», o ser
 * también del anterior: «no quiero obras en Madrid ni en Cataluña», que se pedía (`pedido`). Devuelve el trozo
 * que no se entiende.
 */
export function noAmbiguo(
  texto: string,
  vistos: readonly Nombre[],
  i: number,
  { desde, pedido, detras }: { desde: number; pedido: boolean; detras: readonly Trozo[] },
): Trozo | null {
  const suyo = vistos[i];
  const previo = vistos.find(({ fin }) => fin === desde - 1);
  const inicio = previo?.inicio ?? desde;
  const acaba = noDetras(texto, suyo.fin, detras);
  if (acaba) return [inicio, acaba];
  const conNi = pedido && previo && delMismoTipo(previo, suyo) && texto.startsWith("ni ", desde);
  return conNi || conSi(texto, suyo) ? [inicio, finDeLista(texto, vistos, i)] : null;
}

/**
 * Si el «no» de un nombre llega al siguiente, que es `vistos[i]`, o `null` si no se sabe. `negada`, si entre
 * los dos se repite el «no»; `hay`, si antes ya se pedía otro del mismo tipo, y `enLista`, si al de antes ya le
 * llegaba del suyo.
 */
export function sigueElNo(
  texto: string,
  vistos: readonly Nombre[],
  i: number,
  { negada, hay, enLista }: { negada: boolean; hay: boolean; enLista: boolean },
): boolean | null {
  const entre = (k: number) => entreDos(texto, vistos[k - 1], vistos[k]);
  const [previo, enlace] = [vistos[i - 1], entre(i)];
  // El guion de «-Oracle SAP» es solo de Oracle.
  if (!ENLACE.test(enlace) || texto[previo.inicio - 1] === "-") return false;
  // «No obras, servicios sí» pide servicios; «no obras, servicios y SAP sí» puede pedir los dos.
  if (conSi(texto, vistos[i])) return false;
  // «Sin obras, servicios y SAP»: SAP puede ir con la lista o pedirse.
  if (!delMismoTipo(previo, vistos[i])) return enLista && !negada && Y_OTRO.test(enlace) ? null : false;
  for (let k = i + 1; k < vistos.length && ENLACE.test(entre(k)); k += 1) if (conSi(texto, vistos[k])) return null;
  if (!enlace || /(?<![a-z])ni /.test(enlace) || (negada && !/ [yeou] /.test(enlace))) return true;
  // «Fuera de Barcelona, en Cataluña» pide Cataluña; «no en Barcelona, en Cataluña» puede ser una lista.
  if (/, *en /.test(enlace))
    return /(?<![a-z])en (?:el |l[ao]s? )?$/.test(texto.slice(0, previo.inicio)) ? null : false;
  const conY = Y_OTRO.test(enlace);
  // «Cataluña menos Barcelona y Aragón», «Cataluña, no Madrid, Aragón»: Aragón puede ir con la primera.
  if (hay) return (conY && previo.d === vistos[i].d) || null;
  if (conY || previo.d === vistos[i].d) return true;
  // «Sin Barcelona, Cataluña» son dos cosas, y «fuera de Madrid, Barcelona y Sevilla», una lista.
  let k = i + 1;
  while (k < vistos.length && ENLACE.test(entre(k)) && !Y_OTRO.test(entre(k))) k += 1;
  return (k < vistos.length && Y_OTRO.test(entre(k))) || null;
}

/** Desde dónde puede negar un «no» de detrás: en «SAP y Oracle no» no se sabe si es de los dos. */
export function desdeDonde(texto: string, vistos: readonly Nombre[], inicio: number): number {
  let [desde, enlace] = [inicio, Y_OTRO];
  for (;;) {
    const otro = vistos.findLast(({ fin }) => fin <= desde);
    if (!otro || !enlace.test(texto.slice(otro.fin, desde))) return desde;
    [desde, enlace] = [otro.inicio, ENLACE];
  }
}

/**
 * Lo que niega un «no» de detrás y no se ha leído: «mantenimiento no». Con el nombre del que cuelga, que
 * tampoco se pide: «servicios de limpieza no», «SAP y mantenimiento no». `resto`, el texto con lo leído en
 * blanco, y `sinEntender`, lo que ya no se entendía: «más de 3 lotes no».
 */
export const sinLeerDetras = (
  texto: string,
  resto: string,
  vistos: readonly Nombre[],
  { detras, sinEntender }: { detras: readonly Trozo[]; sinEntender: readonly Trozo[] },
): Trozo[] =>
  detras.flatMap(([inicio, fin]): Trozo[] => {
    const suyo = /(?:[^\s,;]+ )*[^\s,;]+,? $/.exec(resto.slice(0, inicio));
    if (suyo?.[0].split(/[\s,]/).some(dice)) {
      const nombre = /^(?:del?|[yeou]|ni) /.test(suyo[0]) && vistos.find((otro) => otro.fin === suyo.index - 1);
      return [[nombre ? desdeDonde(texto, vistos, nombre.inicio) : suyo.index, fin]];
    }
    const pegado = sinEntender.some(([, acaba]) => acaba < inicio && !/[^\s,]/.test(texto.slice(acaba, inicio)));
    return pegado ? [[inicio, fin]] : [];
  });
