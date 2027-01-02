/** Lo que se aparta de una frase antes de leerla: lo que va entre comillas y «no solo…». Funciones puras. */
import { enBlanco, ENLACE, NIEGA, type Trozo } from "./frase-negacion";

/** Entre comillas se busca tal cual, diga lo que diga: «"personas sin hogar"». Las de «27"» son pulgadas. */
const CITA = /(?<=[\s,;([-])["“«]([^"“”«»]*[^"“”«»\s][^"“”«»]*)["”»]/g;
/** «No solo en Madrid» no es «solo en Madrid», ni «no en Madrid». */
const NO_SOLO = /(?<![a-z\d])no (?:solo|solamente|unicamente|exclusivamente) [^\s,;][^,;]*(?<! )/g;

export interface Citas {
  /** La frase plegada, con lo apartado en blanco. */
  plegada: string;
  /** Lo que se busca, y dónde está. */
  textos: { index: number; texto: string }[];
  sinEntender: Trozo[];
}

export function apartarCitas(original: string, entera: string): Citas {
  const [textos, sinEntender]: [Citas["textos"], Trozo[]] = [[], []];
  let plegada = entera;
  /** Dónde acaba la última que se niega: el «sin» de «sin "SAP" y "Oracle"» es de las dos. */
  let negada = -1;
  for (const { 0: todo, 1: dicho, index } of entera.matchAll(CITA)) {
    const fin = index + todo.length;
    const sigue = negada >= 0 && ENLACE.test(entera.slice(negada, index));
    // «Sin "SAP"» no lo busca.
    const desde = sigue ? negada : index - (NIEGA.exec(plegada.slice(0, index))?.[0].length ?? 0);
    if (desde < index) {
      sinEntender.push([desde, fin]);
      negada = fin;
    } else textos.push({ index, texto: `"${original.slice(index + 1, index + 1 + dicho.length).trim()}"` });
    plegada = enBlanco(plegada, [desde, fin]);
  }
  for (const { 0: todo, index } of plegada.matchAll(NO_SOLO)) {
    sinEntender.push([index, index + todo.length]);
    plegada = enBlanco(plegada, [index, index + todo.length]);
  }
  return { plegada, textos, sinEntender };
}
