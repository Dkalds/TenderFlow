/**
 * El mapa de competencia: cada empresa es un país y su área es lo que gana.
 *
 * Las mayores se reparten la tierra (un diagrama de potencias cuyos pesos se
 * ajustan hasta que cada área es la que toca) y las demás son islas alrededor, a
 * la misma escala. Es la misma información que la tabla, dibujada: no deriva
 * ninguna cifra, coloca las que da la API.
 */

import { repartir, type Sitios } from "./reparto-tierra";
import { contornos, distancia, islote, type Rejilla, ruido, semillaDe, tierra, trazo } from "./terreno";

export interface Pieza {
  id: string;
  valor: number;
  /** Lo que se escribe dentro si cabe. */
  nombre: string;
}

export interface Rotulo {
  x: number;
  /** Las líneas base del nombre y, la última, la de la cifra. */
  lineas: readonly { texto: string; y: number }[];
  talla: number;
  cifra: { y: number; talla: number };
}

export interface Pais {
  id: string;
  d: string;
  rotulo: Rotulo | null;
  /** Celdas que ocupa, para comprobar que el área es proporcional. */
  celdas: number;
}

export interface Isla {
  id: string;
  d: string;
  r: number;
}

export interface Mapa {
  ancho: number;
  alto: number;
  paises: Pais[];
  islas: Isla[];
  /** La tierra entera, por debajo de los países. */
  costa: string;
  /** Dos curvas de nivel en el agua. */
  aguas: string[];
  /** El siguiente mapa parte de aquí. */
  sitios: Sitios;
}

interface Lienzo {
  ancho: number;
  alto: number;
  /** Cuántas empresas son países. */
  paises: number;
  /** La letra más grande de un rótulo. */
  letra: number;
}

export const LIENZO_ANCHO: Lienzo = { ancho: 900, alto: 470, paises: 20, letra: 24 };
export const LIENZO_ESTRECHO: Lienzo = { ancho: 374, alto: 400, paises: 14, letra: 20 };

const LETRA_MINIMA = 11;
const FRACCION_DE_TIERRA = 0.5;
const RADIO_MINIMO = 1.8;
const ISLAS_MAXIMAS = 240;

/** El ancho de un texto en Archivo seminegrita, con holgura: medirlo pediría un lienzo. */
function anchoDeTexto(texto: string, talla: number): number {
  let ems = 0;
  for (const c of texto) {
    if ("ilIjtf.,·' ".includes(c)) ems += 0.32;
    else if ("mwMW".includes(c)) ems += 0.88;
    else ems += c === c.toUpperCase() && c !== c.toLowerCase() ? 0.7 : 0.59;
  }
  return ems * talla;
}

/** Las formas de partir un nombre en una, dos o tres líneas. */
function particiones(nombre: string): string[][] {
  const palabras = nombre.split(" ");
  const junta = (desde: number, hasta?: number) => palabras.slice(desde, hasta).join(" ");
  const opciones = [[nombre]];
  for (let i = 1; i < palabras.length; i++) {
    opciones.push([junta(0, i), junta(i)]);
    for (let j = i + 1; j < palabras.length; j++) opciones.push([junta(0, i), junta(i, j), junta(j)]);
  }
  return opciones;
}

/** La letra más grande con la que nombre y cifra caben dentro del país, y dónde. */
function rotular(
  dentro: (i: number) => boolean,
  { w, h, celda }: Rejilla,
  nombre: string,
  letra: number,
): Rotulo | null {
  let [x0, y0, x1, y1, sx, sy, total] = [w, h, 0, 0, 0, 0, 0];
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++)
      if (dentro(y * w + x)) {
        x0 = Math.min(x0, x);
        x1 = Math.max(x1, x);
        y0 = Math.min(y0, y);
        y1 = Math.max(y1, y);
        sx += x;
        sy += y;
        total++;
      }
  if (!total) return null;
  const [bw, bh] = [x1 - x0 + 1, y1 - y0 + 1];
  // Imagen integral: cuántas celdas del país hay en un rectángulo, con cuatro lecturas.
  const suma = new Int32Array((bw + 1) * (bh + 1));
  for (let y = 0; y < bh; y++)
    for (let x = 0; x < bw; x++) {
      const k = (y + 1) * (bw + 1) + x + 1;
      suma[k] = suma[k - 1] + suma[k - bw - 1] - suma[k - bw - 2] + (dentro((y + y0) * w + x + x0) ? 1 : 0);
    }
  const [cx, cy] = [sx / total - x0, sy / total - y0];
  const opciones = particiones(nombre);
  for (let talla = letra; talla >= LETRA_MINIMA; talla--) {
    const cifra = Math.max(LETRA_MINIMA, Math.round(talla * 0.84));
    let mejor: { x: number; y: number; coste: number; lineas: string[] } | null = null;
    for (const lineas of opciones) {
      const largo = Math.max(...lineas.map((l) => anchoDeTexto(l, talla)), anchoDeTexto("88,8 %", cifra)) + 6;
      const cw = Math.ceil(largo / celda);
      const ch = Math.ceil((talla * 1.16 * lineas.length + cifra * 1.25 + 5) / celda);
      for (let y = 0; y + ch <= bh; y++)
        for (let x = 0; x + cw <= bw; x++) {
          const a = y * (bw + 1) + x;
          const b = a + ch * (bw + 1);
          if (suma[b + cw] - suma[a + cw] - suma[b] + suma[a] < cw * ch) continue;
          const coste = (x + cw / 2 - cx) ** 2 + (y + ch / 2 - cy) ** 2 + 40 * (lineas.length - 1);
          if (!mejor || coste < mejor.coste) mejor = { x: x + cw / 2, y: y + ch / 2, coste, lineas };
        }
    }
    if (mejor) {
      const alto = talla * 1.16 * mejor.lineas.length + cifra * 1.25;
      const arriba = (mejor.y + y0) * celda - alto / 2 + talla * 0.92;
      return {
        x: Math.round((mejor.x + x0) * celda),
        lineas: mejor.lineas.map((texto, i) => ({ texto, y: Math.round(arriba + i * talla * 1.16) })),
        talla,
        cifra: { y: Math.round(arriba + mejor.lineas.length * talla * 1.16 + cifra * 0.1), talla: cifra },
      };
    }
  }
  return null;
}

/** Las islas, de mayor a menor, cada una en el hueco más cercano a la costa donde cabe. */
function colocarIslas(
  resto: readonly Pieza[],
  suelo: Uint8Array,
  rejilla: Rejilla,
  porValor: number,
  semilla: number,
): { islas: Isla[]; mar: Uint8Array } {
  const { w, h, celda } = rejilla;
  const [ancho, alto] = [w * celda, h * celda];
  const aTierra = distancia(suelo, rejilla);
  const corriente = ruido(rejilla, 60, semilla + 77, 3);
  // Una celda de cada cuatro basta para elegir sitio.
  const agua = Int32Array.from(suelo.keys()).filter(
    (i) => !suelo[i] && (i % w) % 2 === 0 && Math.floor(i / w) % 2 === 0,
  );
  const X = Float32Array.from(agua, (i) => ((i % w) + 0.5) * celda);
  const Y = Float32Array.from(agua, (i) => (Math.floor(i / w) + 0.5) * celda);
  const libre = Float32Array.from(agua, (i) => aTierra[i]);
  const coste = Float32Array.from(agua, (i, k) => aTierra[i] + 62 * corriente[i] - 0.06 * X[k]);
  const borde = Float32Array.from(agua, (_, k) => Math.min(X[k], Y[k], ancho - X[k], alto - Y[k]));
  const ocupado = suelo.slice();
  const islas: Isla[] = [];
  for (const pieza of resto.slice(0, ISLAS_MAXIMAS)) {
    const r = Math.max(RADIO_MINIMO, Math.sqrt((porValor * pieza.valor) / Math.PI));
    const hueco = r + (r > 6 ? 5.5 : 3.4);
    let donde = -1;
    for (let k = 0; k < agua.length; k++)
      if (libre[k] > hueco && borde[k] > r + 3 && (donde < 0 || coste[k] < coste[donde])) donde = k;
    if (donde < 0) continue;
    const [x, y] = [X[donde], Y[donde]];
    islas.push({ id: pieza.id, d: islote(x, y, r, semillaDe(pieza.id)), r });
    for (let k = 0; k < agua.length; k++) {
      // Sin `Math.hypot`: aquí costaba la mitad del mapa entero.
      const dx = X[k] - x;
      const dy = Y[k] - y;
      const d = Math.sqrt(dx * dx + dy * dy) - r * 1.2;
      if (d < libre[k]) libre[k] = d;
    }
    const lado = Math.ceil((r * 1.2) / celda);
    const [cx, cy] = [Math.floor(x / celda), Math.floor(y / celda)];
    for (let j = Math.max(0, cy - lado); j <= Math.min(h - 1, cy + lado); j++)
      for (let i = Math.max(0, cx - lado); i <= Math.min(w - 1, cx + lado); i++)
        if ((i - cx) ** 2 + (j - cy) ** 2 <= lado * lado) ocupado[j * w + i] = 1;
  }
  return { islas, mar: ocupado };
}

/**
 * El mapa de unas piezas, de mayor a menor valor.
 *
 * `previos` son los sitios de otro mapa: al cambiar de medida cada empresa se queda
 * cerca de donde estaba.
 */
export function mapaDeTerritorios(
  piezas: readonly Pieza[],
  lienzo: Lienzo,
  { previos = {}, semilla = 3 }: { previos?: Sitios; semilla?: number } = {},
): Mapa {
  const celda = lienzo.ancho > 600 ? 3 : 2;
  const rejilla: Rejilla = { w: Math.floor(lienzo.ancho / celda), h: Math.floor(lienzo.alto / celda), celda };
  const conValor = piezas.filter((p) => p.valor > 0);
  const vacio: Mapa = { ...lienzo, paises: [], islas: [], costa: "", aguas: [], sitios: {} };
  if (!conValor.length) return vacio;

  const grandes = conValor.slice(0, lienzo.paises);
  const base = tierra(rejilla, FRACCION_DE_TIERRA, semilla);
  const { dueno, sitios } = repartir(grandes, base, rejilla, previos, semilla);
  const celdasDeTierra = base.reduce((s, v) => s + v, 0);
  const valorEnTierra = grandes.reduce((s, p) => s + p.valor, 0);
  const porValor = (celdasDeTierra * celda * celda) / valorEnTierra;
  const { islas, mar } = colocarIslas(conValor.slice(lienzo.paises), base, rejilla, porValor, semilla);

  const paises = grandes.map((pieza, j): Pais => {
    const dentro = (i: number) => dueno[i] === j;
    return {
      id: pieza.id,
      d: trazo(contornos(dentro, rejilla)[0]),
      rotulo: rotular(dentro, rejilla, pieza.nombre, lienzo.letra),
      celdas: dueno.reduce((s, d) => s + (d === j ? 1 : 0), 0),
    };
  });
  const lejos = distancia(mar, rejilla);
  const orilla = (a: number) =>
    contornos((i) => lejos[i] < a, rejilla)
      .filter((linea) => linea.length > 60)
      .map((linea) => trazo(linea, 1.2))
      .join("");
  return {
    ancho: lienzo.ancho,
    alto: lienzo.alto,
    paises,
    islas,
    costa: trazo(contornos((i) => base[i] === 1, rejilla)[0]),
    aguas: [orilla(10), orilla(24)],
    sitios: Object.fromEntries(grandes.map((pieza, j) => [pieza.id, sitios[j]])),
  };
}
