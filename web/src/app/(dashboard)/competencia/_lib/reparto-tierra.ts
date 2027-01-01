/**
 * Cómo se reparten la tierra los países: un diagrama de potencias cuyos pesos se ajustan
 * hasta que el área de cada uno es la que le toca por su valor.
 */

import type { Pieza } from "./territorios";
import { azar, type Punto, type Rejilla, ruido, trozos } from "./terreno";

/** Dónde quedó cada país, en fracciones del lienzo. */
export type Sitios = Readonly<Record<string, Punto>>;

/** El primer sitio de cada país: los dos mayores, uno a cada lado; el resto, donde haya más hueco. */
function sitiosIniciales(
  piezas: readonly Pieza[],
  objetivo: Float64Array,
  celdas: Int32Array,
  { w, h, celda }: Rejilla,
  previos: Sitios,
  semilla: number,
): Punto[] {
  const al = azar(semilla);
  const [ancho, alto] = [w * celda, h * celda];
  const total = objetivo.reduce((a, b) => a + b, 0);
  const sitios: Punto[] = [];
  piezas.forEach((pieza, i) => {
    const previo = previos[pieza.id];
    if (previo) return sitios.push([previo[0] * ancho, previo[1] * alto]);
    if (i < 2 && piezas.length > 1) return sitios.push([ancho * (0.3 + 0.32 * i), alto * (0.54 - 0.05 * i)]);
    let mejor: { punto: Punto; hueco: number } | null = null;
    for (let k = 0; k < 80; k++) {
      const c = celdas[Math.floor(al() * celdas.length)];
      const punto: Punto = [((c % w) + 0.5) * celda, (Math.floor(c / w) + 0.5) * celda];
      const hueco = Math.min(
        ...sitios.map(
          ([x, y], j) => Math.hypot(punto[0] - x, punto[1] - y) / (0.35 + Math.sqrt(objetivo[j] / total) * 2.4),
        ),
        Infinity,
      );
      if (!mejor || hueco > mejor.hueco) mejor = { punto, hueco };
    }
    return sitios.push((mejor as { punto: Punto }).punto);
  });
  return sitios;
}

/** Reparte las celdas de tierra entre las piezas, con el área de cada una proporcional a su valor. */
export function repartir(
  piezas: readonly Pieza[],
  suelo: Uint8Array,
  rejilla: Rejilla,
  previos: Sitios,
  semilla: number,
) {
  const { w, h, celda } = rejilla;
  const n = piezas.length;
  const celdas = Int32Array.from(suelo.keys()).filter((i) => suelo[i]);
  const suma = piezas.reduce((s, p) => s + p.valor, 0);
  const objetivo = Float64Array.from(piezas, (p) => (p.valor / suma) * celdas.length);
  // Las fronteras siguen un plano arrugado: con el recto serían rectas.
  const ondaX = ruido(rejilla, 46, semilla + 11, 4);
  const ondaY = ruido(rejilla, 46, semilla + 12, 4);
  const X = Float64Array.from(celdas, (c) => ((c % w) + 0.5) * celda + 14 * ondaX[c]);
  const Y = Float64Array.from(celdas, (c) => (Math.floor(c / w) + 0.5) * celda + 14 * ondaY[c]);
  const inicio = sitiosIniciales(piezas, objetivo, celdas, rejilla, previos, semilla);
  const sx = Float64Array.from(inicio, (p) => p[0]);
  const sy = Float64Array.from(inicio, (p) => p[1]);
  const peso = new Float64Array(n);
  const de = new Int16Array(celdas.length);

  const asignar = (salto: number) => {
    const ocupa = new Float64Array(n);
    const mx = new Float64Array(n);
    const my = new Float64Array(n);
    for (let c = 0; c < celdas.length; c += salto) {
      let gana = 0;
      let menor = Infinity;
      for (let j = 0; j < n; j++) {
        const dx = X[c] - sx[j];
        const dy = Y[c] - sy[j];
        const d = dx * dx + dy * dy - peso[j];
        if (d < menor) {
          menor = d;
          gana = j;
        }
      }
      de[c] = gana;
      ocupa[gana] += salto;
      mx[gana] += X[c] * salto;
      my[gana] += Y[c] * salto;
    }
    return { ocupa, mx, my };
  };

  const area = celda * celda;
  // Primero, a grandes rasgos: una celda de cada siete, moviendo sitios y pesos a la vez.
  const GRUESO = 180;
  for (let it = 0; it < GRUESO; it++) {
    const { ocupa, mx, my } = asignar(7);
    const paso = (it < 120 ? 0.55 : 0.3) * 0.19 * area;
    for (let j = 0; j < n; j++) {
      const falta = Math.min(2.2, Math.max(0.4, 1 / Math.sqrt(Math.max(ocupa[j], 1) / objetivo[j])));
      peso[j] += (objetivo[j] - ocupa[j]) * paso * falta;
      if (it < 140 && ocupa[j] > 0) {
        sx[j] += 0.5 * (mx[j] / ocupa[j] - sx[j]);
        sy[j] += 0.5 * (my[j] / ocupa[j] - sy[j]);
      }
    }
  }
  // Después, todas las celdas y los sitios quietos, hasta clavar el área.
  for (let it = 0; it < 24; it++) {
    const { ocupa } = asignar(1);
    let error = 0;
    for (let j = 0; j < n; j++) {
      error = Math.max(error, Math.abs(ocupa[j] - objetivo[j]));
      peso[j] += (objetivo[j] - ocupa[j]) * 0.12 * area;
    }
    if (error / celdas.length < 0.0008) break;
  }

  const dueno = new Int16Array(w * h).fill(-1);
  celdas.forEach((c, k) => (dueno[c] = de[k]));
  unirTrozos(dueno, n, w);
  return { dueno, sitios: piezas.map((_, j): Punto => [sx[j] / (w * celda), sy[j] / (h * celda)]) };
}

/** Un trozo por país: los sueltos pasan al vecino que los rodea. */
function unirTrozos(dueno: Int16Array, n: number, w: number): void {
  const sueltas: number[] = [];
  const { etiqueta, tamanos } = trozos(
    dueno.map((d) => d + 1),
    w,
  );
  const principal = new Int32Array(n).fill(-1);
  etiqueta.forEach((id, i) => {
    if (id >= 0 && !(tamanos[principal[dueno[i]]] >= tamanos[id])) principal[dueno[i]] = id;
  });
  etiqueta.forEach((id, i) => {
    if (id < 0 || id === principal[dueno[i]]) return;
    dueno[i] = -2;
    sueltas.push(i);
  });
  // Se rellenan de fuera adentro: cada pasada toma el dueño de una celda contigua.
  let pendientes = sueltas;
  while (pendientes.length) {
    const toma = pendientes.map((i): [number, number] => [
      i,
      Math.max(...[i - 1, i + 1, i - w, i + w].map((v) => dueno[v] ?? -1)),
    ]);
    const resueltas = toma.filter(([, d]) => d >= 0);
    if (!resueltas.length) break;
    for (const [i, d] of resueltas) dueno[i] = d;
    pendientes = toma.filter(([, d]) => d < 0).map(([i]) => i);
  }
}
