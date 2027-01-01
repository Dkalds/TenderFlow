/**
 * El terreno del mapa de competencia: ruido, tierra, costa y contornos sobre una
 * rejilla. Aquí solo hay geometría; quién ocupa cada país lo pone `territorios.ts`.
 *
 * Todo sale de una semilla: con los mismos datos el mapa es siempre el mismo.
 */

export type Punto = readonly [number, number];

/** Una rejilla de celdas cuadradas de `celda` unidades del dibujo. */
export interface Rejilla {
  w: number;
  h: number;
  celda: number;
}

/** Generador de números con semilla (mulberry32). */
export function azar(semilla: number): () => number {
  let estado = semilla >>> 0;
  return () => {
    estado = (estado + 0x6d2b79f5) >>> 0;
    let t = estado;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Un entero estable a partir de un nombre. */
export function semillaDe(texto: string): number {
  let h = 2166136261;
  for (let i = 0; i < texto.length; i++) h = Math.imul(h ^ texto.charCodeAt(i), 16777619);
  return h >>> 0;
}

const suave = (t: number) => t * t * (3 - 2 * t);

/** Ruido de valor en `[-1, 1]`; `escala` es el tamaño de las formas, en unidades del dibujo. */
export function ruido({ w, h, celda }: Rejilla, escala: number, semilla: number, octavas: number): Float32Array {
  const al = azar(semilla);
  const campo = new Float32Array(w * h);
  let fuerza = 1;
  for (let o = 0; o < octavas; o++) {
    const paso = Math.max(1.5, escala / celda / 2 ** o);
    const gw = Math.ceil(w / paso) + 2;
    const gh = Math.ceil(h / paso) + 2;
    const nodos = Float32Array.from({ length: gw * gh }, () => al() * 2 - 1);
    for (let y = 0; y < h; y++) {
      const gy = Math.floor(y / paso);
      const ty = suave(y / paso - gy);
      for (let x = 0; x < w; x++) {
        const gx = Math.floor(x / paso);
        const tx = suave(x / paso - gx);
        const i = gy * gw + gx;
        const arriba = nodos[i] + (nodos[i + 1] - nodos[i]) * tx;
        const abajo = nodos[i + gw] + (nodos[i + gw + 1] - nodos[i + gw]) * tx;
        campo[y * w + x] += fuerza * (arriba + (abajo - arriba) * ty);
      }
    }
    fuerza *= 0.5;
  }
  let maximo = 0;
  for (const v of campo) maximo = Math.max(maximo, Math.abs(v));
  return maximo > 0 ? campo.map((v) => v / maximo) : campo;
}

/** Los trozos de celdas contiguas con el mismo valor (el cero no cuenta): a cuál pertenece cada una y cuánto mide. */
export function trozos(dentro: ArrayLike<number>, w: number): { etiqueta: Int32Array; tamanos: number[] } {
  const etiqueta = new Int32Array(dentro.length).fill(-1);
  const tamanos: number[] = [];
  const cola = new Int32Array(dentro.length);
  for (let inicio = 0; inicio < dentro.length; inicio++) {
    if (!dentro[inicio] || etiqueta[inicio] >= 0) continue;
    const id = tamanos.length;
    const valor = dentro[inicio];
    let fin = 0;
    const visita = (j: number) => {
      if (j < 0 || j >= dentro.length || dentro[j] !== valor || etiqueta[j] >= 0) return;
      etiqueta[j] = id;
      cola[fin++] = j;
    };
    visita(inicio);
    for (let k = 0; k < fin; k++) {
      const i = cola[k];
      const x = i % w;
      if (x > 0) visita(i - 1);
      if (x < w - 1) visita(i + 1);
      visita(i - w);
      visita(i + w);
    }
    tamanos.push(fin);
  }
  return { etiqueta, tamanos };
}

const mayor = (tamanos: number[]) => tamanos.indexOf(Math.max(...tamanos));

/** Una sola tierra sin lagos, que ocupa `fraccion` del dibujo. */
export function tierra(rejilla: Rejilla, fraccion: number, semilla: number): Uint8Array {
  const { w, h, celda } = rejilla;
  const ondas = ruido(rejilla, Math.min(w, h) * celda * 0.36, semilla, 5);
  const lejos = new Float32Array(w * h);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const dx = Math.abs(x / w - 0.47) / 0.44;
      const dy = Math.abs(y / h - 0.52) / 0.44;
      lejos[y * w + x] = (dx ** 2.3 + dy ** 2.3) ** (1 / 2.3) + 0.27 * ondas[y * w + x];
    }
  const corte = lejos.slice().sort()[Math.floor(fraccion * w * h)];
  const dentro = Uint8Array.from(lejos, (v) => (v < corte ? 1 : 0));
  const { etiqueta, tamanos } = trozos(dentro, w);
  const principal = mayor(tamanos);
  const mar = Uint8Array.from(etiqueta, (id) => (id === principal ? 0 : 1));
  const aguas = trozos(mar, w);
  const oceano = mayor(aguas.tamanos);
  return Uint8Array.from(aguas.etiqueta, (id) => (id === oceano ? 0 : 1));
}

/** Distancia de cada celda a la más próxima de `dentro`, en unidades del dibujo (dos pasadas de chaflán). */
export function distancia(dentro: Uint8Array, { w, h, celda }: Rejilla): Float32Array {
  const d = Float32Array.from(dentro, (v) => (v ? 0 : 1e9));
  const recto = celda;
  const oblicuo = celda * Math.SQRT2;
  const baja = (i: number, j: number, paso: number) => {
    if (d[j] + paso < d[i]) d[i] = d[j] + paso;
  };
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (x > 0) baja(i, i - 1, recto);
      if (y > 0) baja(i, i - w, recto);
      if (x > 0 && y > 0) baja(i, i - w - 1, oblicuo);
      if (x < w - 1 && y > 0) baja(i, i - w + 1, oblicuo);
    }
  for (let y = h - 1; y >= 0; y--)
    for (let x = w - 1; x >= 0; x--) {
      const i = y * w + x;
      if (x < w - 1) baja(i, i + 1, recto);
      if (y < h - 1) baja(i, i + w, recto);
      if (x < w - 1 && y < h - 1) baja(i, i + w + 1, oblicuo);
      if (x > 0 && y < h - 1) baja(i, i + w - 1, oblicuo);
    }
  return d;
}

const MARGEN = 3;
const NUCLEO = [0.061, 0.242, 0.394, 0.242, 0.061];

/** La máscara con un margen alrededor y suavizada, para que su frontera no sea una escalera. */
function campoSuave(dentro: (i: number) => boolean, w: number, h: number) {
  const W = w + 2 * MARGEN;
  const H = h + 2 * MARGEN;
  let campo = new Float32Array(W * H);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) if (dentro(y * w + x)) campo[(y + MARGEN) * W + x + MARGEN] = 1;
  for (const paso of [1, W]) {
    const otro = new Float32Array(W * H);
    for (let y = 2; y < H - 2; y++)
      for (let x = 2; x < W - 2; x++) {
        const i = y * W + x;
        for (let k = -2; k <= 2; k++) otro[i] += NUCLEO[k + 2] * campo[i + k * paso];
      }
    campo = otro;
  }
  return { campo, W, H };
}

/** Los contornos de una máscara, del más largo al más corto (cuadrados marchantes). */
export function contornos(dentro: (i: number) => boolean, { w, h, celda }: Rejilla): Punto[][] {
  const { campo, W, H } = campoSuave(dentro, w, h);
  const sigue = new Map<number, number>();
  const corte = new Map<number, Punto>();
  // Cada arista de la rejilla tiene un número: las horizontales, par; las verticales, impar.
  const cruce = (a: number, b: number): number => {
    const arista = Math.min(a, b) * 2 + (Math.abs(a - b) === 1 ? 0 : 1);
    if (!corte.has(arista)) {
      const t = (0.5 - campo[a]) / (campo[b] - campo[a]);
      const x = (a % W) + ((b % W) - (a % W)) * t;
      const y = Math.floor(a / W) + (Math.floor(b / W) - Math.floor(a / W)) * t;
      corte.set(arista, [(x - MARGEN + 0.5) * celda, (y - MARGEN + 0.5) * celda]);
    }
    return arista;
  };
  for (let y = 0; y < H - 1; y++)
    for (let x = 0; x < W - 1; x++) {
      const i = y * W + x;
      const aqui = campo[i] >= 0.5;
      // Casi todas las celdas están lejos del borde: se saltan sin crear nada.
      if (campo[i + 1] >= 0.5 === aqui && campo[i + W] >= 0.5 === aqui && campo[i + W + 1] >= 0.5 === aqui) continue;
      const esquinas = [i, i + 1, i + W + 1, i + W];
      const v = esquinas.map((e) => campo[e] >= 0.5);
      const salen: number[] = [];
      const entran: number[] = [];
      for (let k = 0; k < 4; k++) {
        const n = (k + 1) % 4;
        if (v[k] === v[n]) continue;
        (v[k] ? salen : entran).push(cruce(esquinas[k], esquinas[n]));
      }
      salen.forEach((arista, k) => sigue.set(arista, entran[k]));
    }
  const lineas: Punto[][] = [];
  while (sigue.size) {
    const inicio = sigue.keys().next().value as number;
    const linea: Punto[] = [];
    for (let arista: number | undefined = inicio; arista !== undefined;) {
      linea.push(corte.get(arista) as Punto);
      const siguiente: number | undefined = sigue.get(arista);
      sigue.delete(arista);
      arista = siguiente;
    }
    if (linea.length > 6) lineas.push(linea);
  }
  return lineas.sort((a, b) => b.length - a.length);
}

/** Quita los puntos que no cambian la línea más de `error` (Ramer-Douglas-Peucker). */
function simplifica(p: Punto[], error: number): Punto[] {
  if (p.length < 3) return p;
  const [ax, ay] = p[0];
  const [bx, by] = p[p.length - 1];
  const largo = Math.hypot(bx - ax, by - ay);
  let lejos = 0;
  let donde = 0;
  for (let i = 1; i < p.length - 1; i++) {
    const [x, y] = p[i];
    const d = largo < 1e-6 ? Math.hypot(x - ax, y - ay) : Math.abs((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / largo;
    if (d > lejos) [lejos, donde] = [d, i];
  }
  if (lejos <= error) return [p[0], p[p.length - 1]];
  return [...simplifica(p.slice(0, donde + 1), error).slice(0, -1), ...simplifica(p.slice(donde), error)];
}

const n = (v: number) => String(Math.round(v * 10) / 10);

/** Una curva cerrada que pasa por el medio de cada tramo: sin picos, sea cual sea el número de puntos. */
export function curva(puntos: readonly Punto[]): string {
  const medio = (i: number): Punto => {
    const [a, b] = [puntos[i], puntos[(i + 1) % puntos.length]];
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  };
  const [x0, y0] = medio(puntos.length - 1);
  const tramos = puntos.map(([x, y], i) => {
    const [mx, my] = medio(i);
    return `Q${n(x)} ${n(y)} ${n(mx)} ${n(my)}`;
  });
  return `M${n(x0)} ${n(y0)}${tramos.join("")}Z`;
}

/** El contorno como trazo SVG. */
export function trazo(contorno: Punto[] | undefined, error = 0.7): string {
  if (!contorno) return "";
  // Abierto por la mitad: con el principio y el final en el mismo sitio no hay recta que simplificar.
  const medio = contorno.length >> 1;
  const cerrado = [...contorno, contorno[0]];
  const puntos = [
    ...simplifica(cerrado.slice(0, medio + 1), error),
    ...simplifica(cerrado.slice(medio), error).slice(1),
  ];
  return curva(puntos.slice(0, -1));
}

/** Una isla redondeada de radio `r`, con el área exacta del círculo. */
export function islote(x: number, y: number, r: number, semilla: number): string {
  const al = azar(semilla);
  const vertices = r < 5 ? 7 : 11;
  const [a, b] = [al() * 6, al() * 6];
  const paso = (2 * Math.PI) / vertices;
  const radios = Array.from({ length: vertices }, (_, i) => {
    const t = i * paso;
    return 1 + 0.2 * Math.sin(2 * t + a) + 0.15 * Math.sin(3 * t + b) + 0.1 * (al() - 0.5);
  });
  const area = radios.reduce((s, k, i) => s + (k * radios[(i + 1) % vertices] * Math.sin(paso)) / 2, 0);
  const escala = r * Math.sqrt(Math.PI / area);
  return curva(radios.map((k, i) => [x + escala * k * Math.cos(i * paso), y + escala * k * Math.sin(i * paso)]));
}
