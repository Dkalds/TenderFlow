/**
 * Burbujas que caen y se posan, y puntos en columna: los dibujos de lo que vence, de quién gana y de
 * cuánto suma cada año. El área es el importe; la altura se mide desde el suelo.
 */

import type { Grano } from "./criba";

interface PorPosar<T> {
  dato: T;
  r: number;
  /** Dónde quiere caer, y entre qué paredes. */
  x: number;
  desde: number;
  hasta: number;
}

export interface Burbuja<T> extends Grano {
  dato: T;
  r: number;
}

interface Caida {
  /** Cuánto se aparta como mucho de su sitio para quedar más abajo, y a qué saltos lo prueba. */
  desvio: number;
  salto: number;
  /** Lo que cuesta apartarse, en altura por unidad. */
  coste: number;
}

/** De mayor a menor, cada una cae hasta tocar el suelo u otra: las grandes abajo, las pequeñas en los huecos. */
export function posar<T>(cosas: readonly PorPosar<T>[], { desvio, salto, coste }: Caida): Burbuja<T>[] {
  const AIRE = 1;
  const puestas: Burbuja<T>[] = [];
  for (const { dato, r, x: ideal, desde, hasta } of [...cosas].sort((a, b) => b.r - a.r)) {
    const entre = (x: number) =>
      hasta - desde <= 2 * r ? (desde + hasta) / 2 : Math.min(hasta - r, Math.max(desde + r, x));
    let mejor = { valor: Infinity, x: entre(ideal), y: r };
    for (let d = 0; d <= desvio; d += salto) {
      for (const x of d ? [entre(ideal + d), entre(ideal - d)] : [entre(ideal)]) {
        if (Math.abs(x - ideal) * coste >= mejor.valor) continue;
        const y = caer(x, r, puestas, AIRE);
        const valor = y + Math.abs(x - ideal) * coste;
        if (valor < mejor.valor) mejor = { valor, x, y };
      }
    }
    puestas.push({ dato, r, x: mejor.x, y: mejor.y });
  }
  return puestas;
}

/** La altura del centro de una burbuja que baja por `x` hasta que algo la para. */
function caer(x: number, r: number, puestas: readonly Burbuja<unknown>[], aire: number): number {
  let y = r;
  for (;;) {
    let subir = y;
    for (const otra of puestas) {
      const juntas = r + otra.r + aire;
      const dx = otra.x - x;
      if (Math.abs(dx) >= juntas) continue;
      const dy = Math.sqrt(juntas * juntas - dx * dx);
      if (Math.abs(otra.y - y) < dy - 1e-6) subir = Math.max(subir, otra.y + dy);
    }
    if (subir === y) return y;
    y = subir;
  }
}

const MIN_RADIO = 2;

/** La escala más grande (unidades de radio por raíz de euro) con la que todas caben. */
export function posarCabiendo<T>(
  cosas: readonly (Omit<PorPosar<T>, "r"> & { importe: number })[],
  { radioMaximo, cabe, ...caida }: Caida & { radioMaximo: number; cabe: (burbuja: Burbuja<T>) => boolean },
): Burbuja<T>[] {
  const mayor = Math.max(1, ...cosas.map((c) => c.importe));
  for (let k = radioMaximo / Math.sqrt(mayor); ; k *= 0.85) {
    const puestas = posar(
      cosas.map(({ importe, ...c }) => ({ ...c, r: Math.max(MIN_RADIO, Math.sqrt(Math.max(0, importe)) * k) })),
      caida,
    );
    if (puestas.every(cabe) || Math.sqrt(mayor) * k < 4 * MIN_RADIO) return puestas;
  }
}

/** Cada vaso con sus burbujas, todos a la misma escala: la más grande con la que ninguno rebosa. */
export function llenarVasos<T>(
  vasos: readonly (readonly { dato: T; importe: number }[])[],
  { ancho, alto }: { ancho: number; alto: number },
): Burbuja<T>[][] {
  const mayor = Math.max(1, ...vasos.flat().map((c) => c.importe));
  const lleno = Math.max(1, ...vasos.map((v) => v.reduce((suma, c) => suma + c.importe, 0)));
  // Un montón de círculos tapa unas cuatro quintas partes de su sitio: más grande no cabría.
  const escala = Math.min((ancho / 2 - 4) / Math.sqrt(mayor), Math.sqrt((0.84 * ancho * alto) / (Math.PI * lleno)));
  for (let k = escala; ; k *= 0.93) {
    const puestos = vasos.map((v) =>
      posar(
        v.map(({ dato, importe }) => ({
          dato,
          r: Math.max(MIN_RADIO, Math.sqrt(Math.max(0, importe)) * k),
          x: ancho / 2,
          desde: 3,
          hasta: ancho - 3,
        })),
        { desvio: ancho / 2, salto: Math.max(2, ancho / 60), coste: 0.12 },
      ),
    );
    if (puestos.every((v) => v.every(({ y, r }) => y + r <= alto)) || Math.sqrt(mayor) * k < 4 * MIN_RADIO) {
      return puestos;
    }
  }
}

/** Una burbuja por cosa, en fila y sobre el suelo: las grandes ocupan más sitio, y ninguna menos de `minimo`. */
export function ponerEnFila(
  importes: readonly number[],
  { ancho, minimo, techo }: { ancho: number; minimo: number; techo: (izquierda: number) => number },
): { cx: number; r: number }[] {
  const mayor = Math.max(1, ...importes);
  for (let radio = ancho / 4; ; radio *= 0.95) {
    let x = 0;
    const puestas = importes.map((importe) => {
      const r = Math.max(MIN_RADIO, Math.sqrt(Math.max(0, importe) / mayor) * radio);
      const hueco = Math.max(minimo, 2 * r + 6);
      const cx = x + hueco / 2;
      x += hueco;
      return { cx, r };
    });
    if ((x <= ancho && puestas.every(({ cx, r }) => 2 * r <= techo(cx - r))) || radio < 4 * MIN_RADIO) return puestas;
  }
}

/* ── Columnas de puntos ───────────────────────────────────────────────── */

const VALE = [1, 5, 10, 50, 100, 500, 1_000] as const;

interface Hueco {
  cx: number;
  ancho: number;
  alto: number;
}

/**
 * Un punto por contrato en la columna de cada uno, todos del mismo tamaño: el más grande con el que
 * caben todas las columnas.
 */
export function ponerColumnas(
  cuantos: readonly number[],
  huecos: readonly Hueco[],
  suelo: number,
): { cada: number; lado: number; columnas: Grano[][] } {
  for (const cada of VALE) {
    for (let lado = 18; lado >= 6; lado -= 1.5) {
      const medidas = cuantos.map((n, i) => {
        const puntos = Math.ceil(n / cada);
        const { ancho, alto } = huecos[i];
        // Lo más estrecha que puede ser sin pasarse de alto: una columna, si cabe.
        const filasQueCaben = Math.floor(alto / lado);
        const deAncho = Math.max(1, Math.ceil(puntos / filasQueCaben));
        return { puntos, deAncho, cabe: deAncho * lado <= ancho };
      });
      if (!medidas.every((m) => m.cabe) && (cada !== VALE.at(-1) || lado > 6)) continue;
      return {
        cada,
        lado,
        columnas: medidas.map(({ puntos, deAncho }, i) =>
          Array.from({ length: puntos }, (_, j) => ({
            x: huecos[i].cx + ((j % deAncho) - (deAncho - 1) / 2) * lado,
            y: suelo - (Math.floor(j / deAncho) + 0.5) * lado,
          })),
        ),
      };
    }
  }
  return { cada: 1, lado: 6, columnas: [] };
}
