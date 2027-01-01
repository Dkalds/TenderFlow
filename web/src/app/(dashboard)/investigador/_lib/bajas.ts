/** El eje de las bajas: cada contrato en la suya, a un lado u otro del límite que se pide. */

import { pila, type Grano, type Punto } from "./criba";

export type Estado = "cumple" | "duda" | "no" | "sinDato";

export interface Colocado extends Grano {
  punto: Punto;
  estado: Estado;
}

export interface MedidasEje {
  x0: number;
  /** Lo que ocupa un punto porcentual. */
  porPunto: number;
  /** La malla: encima, lo que no pasa. */
  malla: number;
  /** El fondo, donde caen los que cumplen. */
  fondo: number;
  /** Lo que se puede amontonar sobre la malla y en el fondo. */
  sitioMalla: number;
  sitioFondo: number;
  /** Los recipientes de los que no tienen baja que colocar; sin ellos, no se dibujan. */
  apartados?: { sinBaja: number; sinRebaja: number; ancho: number };
  /** Lado de la celda de cada punto según cuántos hay, de más grande a más pequeña. */
  celdas: readonly { hasta: number; lado: number }[];
}

/** De aquí en adelante, todas en el mismo sitio. */
export const BAJA_TOPE = 70;

export const xDeBaja = (baja: number, { x0, porPunto }: Pick<MedidasEje, "x0" | "porPunto">) =>
  x0 + Math.min(Math.max(baja, 0), BAJA_TOPE) * porPunto;

export interface Limites {
  min: number | null;
  max: number | null;
}

export function estadoDe({ baja_pct: baja, duda }: Punto, { min, max }: Limites): Estado {
  if (baja == null) return "sinDato";
  const dentro = (min == null || baja >= min) && (max == null || baja <= max);
  if (dentro) return duda ? "duda" : "cumple";
  return duda ? "sinDato" : "no";
}

/** Uno que quizá no es de esa tecnología solo cuenta si cumple la baja: entonces está en duda. */
export const visibles = (puntos: readonly Punto[], limites: Limites) =>
  puntos.filter((p) => p.duda !== "tecnologia_posible" || estadoDe(p, limites) === "duda");

/**
 * Cada contrato en su baja, sin que dos se pisen si caben y sin que ninguno cruce el límite: a un
 * lado, los que no llegan; al otro, los que sí, que caen al fondo si no hay dudas.
 */
export function colocarEnEje(
  puntos: readonly Punto[],
  limites: Limites,
  medidas: MedidasEje,
): { lado: number; puntos: Colocado[] } {
  const vistos = visibles(puntos, limites);
  const primera = medidas.celdas.findIndex(({ hasta }) => vistos.length <= hasta);
  let puesto = { lado: 1, alto: 0, puntos: [] as Colocado[] };
  for (const { lado } of medidas.celdas.slice(primera < 0 ? -1 : primera)) {
    puesto = amontonar(vistos, limites, medidas, lado);
    if (puesto.alto <= 1) return puesto;
  }
  // Ni los más pequeños caben: se aprietan todos lo mismo, y un montón el doble de alto lo sigue siendo.
  return amontonar(vistos, limites, medidas, puesto.lado, puesto.alto);
}

function amontonar(puntos: readonly Punto[], limites: Limites, medidas: MedidasEje, lado: number, aprieta = 1) {
  const { malla, fondo, sitioMalla, sitioFondo, apartados, x0 } = medidas;
  const colocados: Colocado[] = [];
  /** Cuánto llena el montón más alto de lo que tiene: por encima de 1 no cabe. */
  let alto = 0;
  const sobreMalla = malla - 3 - lado * 0.45;
  const apartar = (grupo: readonly Punto[], cx: number | undefined) => {
    if (cx === undefined || !apartados || grupo.length === 0) return;
    let esbeltez = 0.75;
    let monton = pila(grupo.length, esbeltez);
    while (monton.columnas * lado > apartados.ancho) monton = pila(grupo.length, (esbeltez *= 1.3));
    alto = Math.max(alto, (monton.alto * lado) / sitioMalla);
    monton.granos.forEach((g, i) =>
      colocados.push({
        punto: grupo[i],
        estado: estadoDe(grupo[i], limites),
        x: cx + g.x * lado,
        y: sobreMalla - (g.y * lado) / aprieta,
      }),
    );
  };
  apartar(
    puntos.filter((p) => p.baja_pct == null),
    apartados?.sinBaja,
  );
  const conBaja = puntos.filter((p) => p.baja_pct != null);
  const hayRebaja = (p: Punto) => !apartados || p.baja_pct! >= 1;
  apartar(
    conBaja.filter((p) => !hayRebaja(p)),
    apartados?.sinRebaja,
  );

  const [corteMin, corteMax] = [limites.min, limites.max].map((l) => (l == null ? null : xDeBaja(l, medidas)));
  const arriba = new Map<number, number>();
  const abajo = new Map<number, number>();
  const deMenosAMas = conBaja.filter(hayRebaja).sort((a, b) => a.baja_pct! - b.baja_pct!);
  for (const punto of deMenosAMas) {
    const estado = estadoDe(punto, limites);
    const dentro = estado === "cumple" || estado === "duda";
    const cae = estado === "cumple";
    const montones = cae ? abajo : arriba;
    const x = xDeBaja(punto.baja_pct!, medidas);
    const sePuede = (cx: number) => {
      if (cx < x0) return false;
      const despuesDelMin = corteMin == null || cx >= corteMin - 1;
      const antesDelMax = corteMax == null || cx <= corteMax + 1;
      if (dentro) return despuesDelMin && antesDelMax;
      if (corteMin != null && punto.baja_pct! < limites.min!) return cx <= corteMin - lado * 0.5;
      return corteMax == null || cx >= corteMax + lado * 0.5;
    };
    const suya = Math.round(x / lado);
    let columna = suya;
    let mejor = Infinity;
    for (let desvio = -4; desvio <= 4; desvio++) {
      const c = suya + desvio;
      const coste = (montones.get(c) ?? 0) + Math.abs(desvio) * 1.7;
      if (coste < mejor && sePuede(c * lado)) [mejor, columna] = [coste, c];
    }
    const n = montones.get(columna) ?? 0;
    montones.set(columna, n + 1);
    alto = Math.max(alto, ((n + 1) * lado * 0.94) / (cae ? sitioFondo : sitioMalla));
    const suelo = cae ? fondo - lado * 0.5 : sobreMalla;
    colocados.push({ punto, estado, x: columna * lado, y: suelo - (n * lado * 0.94) / aprieta });
  }
  return { lado, alto, puntos: colocados };
}

/** El contrato sin dudas que menos se aleja de los límites, si ninguno entra. */
export function masCercano(puntos: readonly Punto[], limites: Limites): Punto | null {
  const lejos = ({ baja_pct: baja }: Punto) =>
    Math.max((limites.min ?? -Infinity) - baja!, baja! - (limites.max ?? Infinity));
  return puntos
    .filter((p) => estadoDe(p, limites) === "no")
    .reduce<Punto | null>((mejor, p) => (!mejor || lejos(p) < lejos(mejor) ? p : mejor), null);
}

/** El límite redondo más alto, por debajo del pedido, que deja pasar alguno. */
export function limiteQueDaAlguno(puntos: readonly Punto[], limites: Limites): { min: number; cuantos: number } | null {
  if (limites.min == null) return null;
  for (let min = Math.ceil(limites.min / 5) * 5 - 5; min >= 5; min -= 5) {
    const cuantos = puntos.filter((p) => estadoDe(p, { min, max: limites.max }) === "cumple").length;
    if (cuantos) return { min, cuantos };
  }
  return null;
}
