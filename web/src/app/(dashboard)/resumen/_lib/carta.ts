import type { Curvas } from "@/generated/costa-curvas";
import { PASO, recorrer, repartir, tramosLibres } from "./recorrido";

/**
 * Dónde va cada cosa en la costa. Función pura: recibe las curvas de cada día,
 * el tamaño real del dibujo y lo que ya está ocupado (el titular, la ficha, los
 * mandos) y devuelve un sitio para cada marca con nombre y los puntos de los
 * demás cierres de cada día, sin pisarse.
 *
 * Todo sale en píxeles del dibujo, porque el mapa se estira con la pantalla y
 * los rótulos no: lo que cabe a 1440 px no cabe a 1100.
 */

export interface Caja {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export type Lado = "der" | "izq" | "abajo";

export interface MarcaPorColocar {
  id: string;
  /** Días hasta el cierre; más allá del horizonte va en la curva de lo lejano. */
  dias: number;
  /** Caja del rótulo en píxeles. */
  rotulo: { ancho: number; alto: number };
  /** A qué altura de la curva se busca sitio, de 0 a 1. Sin él, la de una licitación con nombre. */
  altura?: number;
  /** Es uno de los cierres de su día: si encuentra sitio, sobra su punto. */
  esCierre?: boolean;
}

export interface MarcaColocada {
  id: string;
  x: number;
  y: number;
  /** `null`: no lleva nombre o no cabe en ningún lado, se queda el punto. */
  lado: Lado | null;
}

/** La distancia de hoy a una marca, para contar los días sobre ella. */
export interface Rumbo {
  desde: [number, number];
  hasta: [number, number];
  /** Grados, sin pasar de la vertical para que lo escrito encima no quede boca abajo. */
  giro: number;
}

interface Colocacion {
  marcas: MarcaColocada[];
  /** Los de cada día, como `x, y, x, y…`. */
  puntos: Map<number, number[]>;
  /** Cuántos cierres vale un punto, como mucho: 1 mientras quepan todos. */
  porPunto: number;
  /** De centro a centro de punto, en píxeles: con mucho mercado se aprietan y el punto encoge. */
  cada: number;
  rumbo: Rumbo | null;
}

/** Medio lado de una marca con nombre, con su aire. */
const MEDIA_MARCA = 19;
/** Medio lado de una sin nombre: lo que hace falta para pulsarla (WCAG 2.5.8). */
export const MEDIA_SIN_NOMBRE = 12;
/** Y el de su figura, que es lo que les quita a los puntos. */
const MEDIA_FIGURA = 7;
/** Medio lado del sitio de un punto. */
const MEDIO_PUNTO = 5;
/** De la marca al rótulo, con el filete que los une. */
export const SEPARACION_ROTULO = 32;
/**
 * De punto a punto: lo cómodo, hasta dónde se aprietan todos los días a la vez y
 * hasta dónde uno solo. De pie hay menos curva: antes que montar los puntos, cada
 * uno pasa a valer por varios cierres.
 */
const ENTRE_PUNTOS = { ancha: [21, 8, PASO], alta: [14, 11, 8] } as const;
/** En la orilla hay sitio: los de hoy se reparten para que se vean uno a uno. */
const ENTRE_PUNTOS_HOY = 130;
/** Un rumbo más corto no da para escribir los días encima. */
const RUMBO_MIN = 110;

const seTocan = (a: Caja, b: Caja) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
const alrededor = (x: number, y: number, r: number): Caja => ({ x0: x - r, y0: y - r, x1: x + r, y1: y + r });

function cajaRotulo(x: number, y: number, lado: Lado, { ancho, alto }: MarcaPorColocar["rotulo"]): Caja {
  if (lado === "abajo")
    return { x0: x - ancho / 2, y0: y + MEDIA_MARCA, x1: x + ancho / 2, y1: y + MEDIA_MARCA + alto };
  const x0 = lado === "der" ? x + SEPARACION_ROTULO : x - SEPARACION_ROTULO - ancho;
  return { x0, y0: y - alto / 2, x1: x0 + ancho, y1: y + alto / 2 };
}

/** La recta de la orilla más próxima a la marca, sin llegar a pisarla. */
function trazarRumbo(orilla: readonly [number, number][], { x, y }: MarcaColocada): Rumbo | null {
  const lejos = ([px, py]: readonly [number, number]) => Math.hypot(px - x, py - y);
  const desde = orilla.reduce((a, b) => (lejos(b) < lejos(a) ? b : a));
  const largo = lejos(desde);
  if (largo < RUMBO_MIN) return null;
  const [ux, uy] = [(x - desde[0]) / largo, (y - desde[1]) / largo];
  const giro = (Math.atan2(uy, ux) * 180) / Math.PI;
  return {
    desde,
    hasta: [x - ux * MEDIA_MARCA, y - uy * MEDIA_MARCA],
    giro: giro > 90 ? giro - 180 : giro < -90 ? giro + 180 : giro,
  };
}

/** El día del punto más próximo, si está a menos de `radio`: un punto de 6 px no se acierta con el dedo. */
export function diaCercano(
  puntos: ReadonlyMap<number, readonly number[]>,
  x: number,
  y: number,
  radio: number,
): number | null {
  let mejor: number | null = null;
  let distancia = radio;
  for (const [dia, xy] of puntos) {
    for (let i = 0; i < xy.length; i += 2) {
      const d = Math.hypot(xy[i] - x, xy[i + 1] - y);
      if (d < distancia) [mejor, distancia] = [dia, d];
    }
  }
  return mejor;
}

export const chocan = (caja: Caja, otras: readonly Caja[]) => otras.some((otra) => seTocan(caja, otra));

export function colocar({
  carta,
  ancho,
  alto,
  ocupado,
  marcas,
  sueltas = [],
  cierres,
  contar,
}: {
  carta: Curvas;
  ancho: number;
  alto: number;
  /** Lo que ya hay encima del mapa. */
  ocupado: readonly Caja[];
  /** En orden de importancia: la primera elige sitio. */
  marcas: readonly MarcaPorColocar[];
  /** Cierres con marca y sin nombre, que van entre los puntos de su día. */
  sueltas?: readonly Pick<MarcaPorColocar, "id" | "dias">[];
  /** Cuántas licitaciones cierran cada día, con nombre o sin él. */
  cierres: ReadonlyMap<number, number>;
  /** La marca hasta la que se cuentan los días que quedan. */
  contar?: string;
}): Colocacion {
  const tumbada = carta.alto > carta.ancho;
  const eje = tumbada ? 0 : 1;
  const largo = tumbada ? ancho : alto;
  const horizonte = carta.curvas.length - 1;
  const ex = ancho / carta.ancho;
  const ey = alto / carta.alto;
  const curvas = new Map<number, [number, number][]>();
  const curva = (dia: number) => {
    const clave = Math.min(Math.max(dia, 0), horizonte + 1);
    let puntos = curvas.get(clave);
    if (!puntos) curvas.set(clave, (puntos = recorrer(carta.curvas[clave] ?? carta.lejos, ex, ey)));
    return puntos;
  };

  const lienzo: Caja = { x0: 8, y0: 8, x1: ancho - 8, y1: alto - 8 };
  const dentro = (c: Caja) => c.x0 >= lienzo.x0 && c.y0 >= lienzo.y0 && c.x1 <= lienzo.x1 && c.y1 <= lienzo.y1;
  const cajas: Caja[] = [...ocupado];
  const cabe = (c: Caja) => dentro(c) && !cajas.some((otra) => seTocan(otra, c));

  const colocadas = marcas.flatMap(({ id, dias, rotulo, altura }): MarcaColocada[] => {
    // Cerca de hoy el mar es ancho en la bahía; lejos, las marcas van en la
    // cabecera de la curva y dejan el centro a los puntos.
    const ideal = largo * (altura ?? (dias <= 4 ? (tumbada ? 0.77 : 0.67) : tumbada ? 0.12 : 0.26));
    let mejor: { coste: number; x: number; y: number; lado: Lado | null; rotulo?: Caja } | null = null;
    for (const [x, y] of curva(dias)) {
      const base = Math.abs((eje ? y : x) - ideal);
      if ((mejor && base >= mejor.coste) || !cabe(alrededor(x, y, MEDIA_MARCA))) continue;
      const lados: [Lado, number][] = [
        ["der", 0],
        ["izq", 24],
        ["abajo", 48],
      ];
      for (const [lado, extra] of lados) {
        const caja = cajaRotulo(x, y, lado, rotulo);
        if (base + extra >= (mejor?.coste ?? Infinity) || !cabe(caja)) continue;
        // El nombre de lo que no cierra hoy no se escribe encima de la orilla.
        if (dias > 0 && curva(0).some(([ox, oy]) => seTocan(caja, alrededor(ox, oy, 4)))) continue;
        mejor = { coste: base + extra, x, y, lado, rotulo: caja };
      }
      // Un punto sin nombre es el último recurso, por cerca que esté.
      if (base + largo < (mejor?.coste ?? Infinity)) mejor = { coste: base + largo, x, y, lado: null };
    }
    if (!mejor) return [];
    cajas.push(alrededor(mejor.x, mejor.y, MEDIA_MARCA));
    if (mejor.rotulo) cajas.push(mejor.rotulo);
    return [{ id, x: mejor.x, y: mejor.y, lado: mejor.lado }];
  });

  const contada = colocadas.find((m) => m.id === contar);
  const rumbo = contada ? trazarRumbo(curva(0), contada) : null;
  if (rumbo) {
    // Los puntos dejan libre la línea y, encima de ella, el hueco del número.
    const [[ax, ay], [bx, by]] = [rumbo.desde, rumbo.hasta];
    const pasos = Math.ceil(Math.hypot(bx - ax, by - ay) / 8);
    for (let i = 0; i <= pasos; i++) {
      cajas.push(alrededor(ax + ((bx - ax) * i) / pasos, ay + ((by - ay) * i) / pasos, 4));
    }
    cajas.push(alrededor((ax + bx) / 2, (ay + by) / 2, 30));
  }

  const conSitio = new Set(colocadas.map(({ id }) => id));
  const [comodo, minimo, tope] = ENTRE_PUNTOS[tumbada ? "alta" : "ancha"];
  let dias = [...cierres].flatMap(([dia, total]) => {
    // shortcut: una marca tuya que el ámbito deja fuera también resta un punto ese día, pedir a la API si cada una entra si se nota
    const n = total - marcas.filter((m) => m.esCierre && m.dias === dia && conSitio.has(m.id)).length;
    if (n <= 0 || dia > horizonte) return [];
    const puntos = curva(dia);
    const huecos = puntos.map(([x, y]) => cabe(alrededor(x, y, MEDIO_PUNTO)));
    if (!huecos.includes(true)) return [];
    // Con uno o dos cierres al día, todos a la misma altura dibujarían una recta
    // que no significa nada: cada día se aparta lo suyo (la razón áurea reparte
    // sin repetir), y menos cuantos más cierres lleva.
    const aparte = (0.4 * (((dia * 0.618) % 1) - 0.5)) / Math.sqrt(n);
    const ideal = largo * ((tumbada ? 0.45 : dia > 20 ? 0.5 : 0.56) + aparte);
    // Se empieza a repartir en un hueco: al menos un punto cabe siempre.
    const lejos = (i: number) => (huecos[i] ? Math.abs(puntos[i][eje] - ideal) : Infinity);
    const centro = puntos.reduce((mejor, _, i) => (lejos(i) < lejos(mejor) ? i : mejor), 0);
    return [{ dia, n, puntos, libres: huecos, centro }];
  });
  // Donde no caben todos, cada punto vale por varios, los mismos en todos los
  // días: así un día con el doble de cierres sigue llevando el doble de puntos.
  let porPunto = 1;
  const entran = ({ libres, centro, n }: (typeof dias)[number], paso: number) =>
    repartir(libres, centro, paso, Math.ceil(n / porPunto));
  while (!dias.every((d) => entran(d, tope))) porPunto += 1;

  // Una suelta va lo más cerca que puede del centro de su día sin obligar a que
  // los puntos valgan por más; si no hay dónde, se queda contada en ellos.
  const dedos: Caja[] = [];
  for (const { id, dias: suyo } of sueltas) {
    const ideal = largo * (tumbada ? 0.45 : 0.56);
    const sitio = curva(suyo)
      .filter(([x, y]) => cabe(alrededor(x, y, MEDIA_SIN_NOMBRE)) && !chocan(alrededor(x, y, MEDIA_SIN_NOMBRE), dedos))
      .sort((a, b) => Math.abs(a[eje] - ideal) - Math.abs(b[eje] - ideal))
      .find(([x, y]) => {
        const figura = alrededor(x, y, MEDIA_FIGURA);
        const quedan = dias.map((d) => ({
          ...d,
          n: d.dia === suyo ? d.n - 1 : d.n,
          libres: d.libres.map((libre, i) => libre && !seTocan(figura, alrededor(...d.puntos[i], MEDIO_PUNTO))),
        }));
        if (!quedan.every((d) => entran(d, tope))) return false;
        dias = quedan.filter((d) => d.n > 0);
        return true;
      });
    if (!sitio) continue;
    dedos.push(alrededor(...sitio, MEDIA_SIN_NOMBRE));
    colocadas.push({ id, x: sitio[0], y: sitio[1], lado: null });
  }
  const filas = dias.map((d) => {
    const enteros = { ...d, libres: tramosLibres(d.libres) };
    return entran(enteros, tope) ? enteros : d;
  });
  // El mismo paso para todos. Solo se aprieta aparte el que ni así cabe.
  let cada: number = comodo;
  while (cada > minimo && filas.some((d) => d.dia > 0 && !entran(d, cada))) cada -= 1;

  const puntos = new Map<number, number[]>();
  for (const d of filas) {
    let propio = d.dia === 0 ? ENTRE_PUNTOS_HOY : cada;
    let sitios = entran(d, propio);
    while (!sitios && propio > tope) sitios = entran(d, (propio = Math.max(tope, propio * 0.9)));
    const enOrden = (sitios ?? []).sort((a, b) => a - b);
    puntos.set(
      d.dia,
      enOrden.flatMap((i) => d.puntos[i].map((c) => Math.round(c * 10) / 10)),
    );
  }
  return { marcas: colocadas, puntos, porPunto, cada, rumbo };
}
