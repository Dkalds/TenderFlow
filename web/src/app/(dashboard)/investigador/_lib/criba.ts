/**
 * La geometría de la criba: un grano por contrato y un montón por sector. Solo coloca; lo que dice
 * cada dibujo también se lee en texto. Las bajas y su límite, en `bajas.ts`.
 */

import type { Schemas } from "@/lib/api-types";
import { SECTOR } from "@/lib/sectores";
import { formatNumber } from "@/lib/utils";

export type Criba = Schemas["Criba"];
export type Punto = Schemas["PuntoContrato"];

export interface Grano {
  x: number;
  y: number;
}

/** Cada grano, un trazo de largo cero: con el extremo redondo se pinta como un punto. */
export const trazo = (granos: readonly Grano[]) =>
  granos.map(({ x, y }) => `M${x.toFixed(1)} ${y.toFixed(1)}h0`).join("");

interface Pila {
  columnas: number;
  /** En granos, como las coordenadas. */
  alto: number;
  /** Desde el centro del pie, de abajo arriba. */
  granos: Grano[];
}

/** Un montón de arena de `n` granos. `esbeltez`: cuánto sube para lo que ocupa. */
export function pila(n: number, esbeltez: number): Pila {
  for (let columnas = 1; ; columnas++) {
    const alturas = Array.from({ length: columnas }, (_, i) =>
      Math.max(1, Math.round(esbeltez * columnas * Math.cos((Math.PI * (i + 0.5 - columnas / 2)) / columnas) ** 2)),
    );
    if (alturas.reduce((a, b) => a + b, 0) < n) continue;
    const granos = alturas
      .flatMap((alto, i) =>
        Array.from({ length: alto }, (_, j) => ({ x: i - (columnas - 1) / 2 + (j % 2 ? 0.25 : -0.25), y: j * 0.9 })),
      )
      .sort((a, b) => a.y - b.y || Math.abs(a.x) - Math.abs(b.x))
      .slice(0, n);
    return { columnas, alto: (granos.at(-1)?.y ?? 0) + 0.9, granos };
  }
}

/** Lo que puede valer un grano cuando hay demasiados contratos para uno por cada uno. */
const VALE = [1, 5, 10, 50, 100, 500, 1_000, 5_000, 10_000] as const;

/** Un solo montón dentro de un hueco, con `senalados` contratos en el centro del pie. */
export function montonEn(
  n: number,
  {
    ancho,
    alto,
    paso,
    esbeltez,
    senalados = 0,
  }: { ancho: number; alto: number; paso: number; esbeltez: number; senalados?: number },
): { cada: number; paso: number; base: number; baseSenalada: number; resto: Grano[]; centro: Grano[] } {
  const cada = VALE.find((v) => n / v <= 2_000) ?? VALE[VALE.length - 1];
  const { columnas, alto: filas, granos } = pila(Math.max(1, Math.round(n / cada)), esbeltez);
  const lado = Math.min(paso, ancho / columnas, alto / filas);
  const lejos = ({ x, y }: Grano) => Math.hypot(x / columnas, (y / filas) * 0.6);
  const ordenados = [...granos].sort((a, b) => lejos(a) - lejos(b)).map(({ x, y }) => ({ x: x * lado, y: y * lado }));
  const corte = senalados ? Math.max(1, Math.round(senalados / cada)) : 0;
  const centro = ordenados.slice(0, corte);
  const baseSenalada = 2 * Math.max(0, ...centro.map(({ x }) => Math.abs(x)));
  return { cada, paso: lado, base: columnas * lado, baseSenalada, resto: ordenados.slice(corte), centro };
}

/** Lo que ocupa una letra del rótulo, en unidades del dibujo a su menor escala. */
const LETRA = 7.7;
/** Cuánto se juntan los granos, si hace falta, sin dejar de verse uno a uno. */
const APRETADOS = [1, 0.9, 0.8, 0.7] as const;

export interface DatoDuna {
  nombre: string;
  contratos: number;
  /** Los que además cumplen: se encienden los granos de arriba. */
  cumplen?: number;
}

export interface Duna<T> {
  dato: T;
  cx: number;
  /** Lo que se le reserva, y lo que mide el montón. */
  ancho: number;
  base: number;
  alto: number;
  apagados: Grano[];
  encendidos: Grano[];
  /** El recuento y el nombre, partidos en lo que cabe debajo. */
  rotulo: string[];
}

interface MedidasDunas {
  ancho: number;
  /** Donde apoyan. */
  suelo: number;
  /** Entre grano y grano, si sobra sitio. */
  paso: number;
  esbeltez: number;
  /** Lo más alta que puede ser la que empieza en `x`: a la izquierda está el titular. */
  techo: (x: number) => number;
  /** Donde acaba el titular: si caben todas a su derecha, empiezan aquí. */
  derecha?: number;
  /** Cuántos granos hay como mucho: con más, dejan de verse uno a uno. */
  granos?: number;
}

/** Las palabras en líneas de `letras` como mucho; una más larga va sola. */
export function partir(texto: string, letras: number): string[] {
  const lineas: string[] = [];
  for (const palabra of texto.split(" ")) {
    const ultima = lineas.at(-1);
    if (ultima !== undefined && ultima.length + 1 + palabra.length <= letras) {
      lineas[lineas.length - 1] = `${ultima} ${palabra}`;
    } else lineas.push(palabra);
  }
  return lineas;
}

/** Una duna por dato, en su orden, con el valor de grano más pequeño que cabe. */
export function ponerDunas<T extends DatoDuna>(
  datos: readonly T[],
  { ancho, suelo, paso: holgado, esbeltez, techo, derecha = 0, granos = 2_000 }: MedidasDunas,
): { cada: number; paso: number; dunas: Duna<T>[] } {
  const contratos = datos.reduce((n, d) => n + d.contratos, 0);
  const minimos = datos.map(({ nombre, contratos }) =>
    Math.max(...[formatNumber(contratos), ...nombre.split(" ")].map((palabra) => palabra.length * LETRA + 8)),
  );
  const ultimo = VALE[VALE.length - 1];
  // Antes de que un grano valga por varios, se aprietan.
  const pruebas = VALE.flatMap((cada) => APRETADOS.map((parte) => ({ cada, paso: holgado * parte })));
  for (const { cada, paso } of pruebas) {
    if (contratos / cada > granos && cada !== ultimo) continue;
    const pilas = datos.map((d) => pila(d.contratos && Math.max(1, Math.round(d.contratos / cada)), esbeltez));
    const anchos = pilas.map(({ columnas }, i) => Math.max(minimos[i], columnas * paso + 14));
    const total = anchos.reduce((a, b) => a + b, 0);
    const desde = total <= ancho - derecha ? derecha : 0;
    const aire = Math.max(0, (ancho - desde - total) / datos.length);
    let x = desde;
    const sitios = anchos.map((w) => {
      const sitio = { x, ancho: w + aire };
      x += w + aire;
      return sitio;
    });
    const cabe = total <= ancho && pilas.every(({ alto }, i) => alto * paso <= techo(sitios[i].x));
    if (!cabe && cada !== ultimo) continue;
    return {
      cada,
      paso,
      dunas: datos.map((dato, i) => {
        const { granos: monton, alto, columnas } = pilas[i];
        const cx = sitios[i].x + sitios[i].ancho / 2;
        const puestos = monton.map((g) => ({ x: cx + g.x * paso, y: suelo - g.y * paso }));
        const luces = dato.cumplen ? Math.max(1, Math.round(dato.cumplen / cada)) : 0;
        const corte = puestos.length - luces;
        return {
          dato,
          cx,
          ancho: sitios[i].ancho,
          base: columnas * paso,
          alto: alto * paso,
          apagados: puestos.slice(0, corte),
          encendidos: puestos.slice(corte),
          rotulo: partir(`${formatNumber(dato.contratos)} ${dato.nombre}`, Math.floor(sitios[i].ancho / LETRA)),
        };
      }),
    };
  }
  return { cada: 1, paso: holgado, dunas: [] };
}

export type Sector = NonNullable<Schemas["RepartoSector"]["sector"]>;

export interface DatoSector extends DatoDuna {
  /** Sin él, los organismos que aún no tienen sector: no se pueden pedir aparte. */
  sector: Sector | null;
}

/** De menos a más contratos; los que no tienen sector, al final. El que se pide está aunque no tenga ninguno. */
export function repartoPorSector(sectores: Criba["sectores"], pedido: Sector | null = null): DatoSector[] {
  const conAlguno = (sectores ?? []).filter((s) => s.contratos > 0);
  const falta = pedido !== null && conAlguno.length > 0 && !conAlguno.some((s) => s.sector === pedido);
  return [...conAlguno, ...(falta ? [{ sector: pedido, contratos: 0, cumplen: 0 }] : [])]
    .map(({ sector, contratos, cumplen }) => ({
      sector: sector ?? null,
      nombre: sector ? SECTOR[sector] : "Sin sector asignado",
      contratos,
      cumplen,
    }))
    .sort((a, b) => Number(a.sector === null) - Number(b.sector === null) || a.contratos - b.contratos);
}
