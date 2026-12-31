/**
 * Por cuánto ir, listo para dibujarlo: los precios que da la API, puestos en el
 * río por lo que bajan del presupuesto.
 *
 * Los márgenes, los percentiles y las bajas que se escriben son los de la API;
 * aquí solo se ordenan, se nombran y se les da sitio.
 */
import type { CosteOferta } from "@/hooks/use-pursuit-costes";
import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatPercent } from "@/lib/utils";
import type { Frase } from "./frase-fase";
import { HILO } from "./rio-ficha";

type Distribucion = Schemas["HistoricalDistribution"];
type Escenarios = Schemas["PriceScenariosResult"];
type Origen = Schemas["MargenEscenario"]["origen"];

/** Un precio de los que da la API, donde la boya se puede parar. */
export interface Parada {
  clave: string;
  /** De dónde sale; más de uno si coinciden en el mismo precio. */
  origenes: Origen[];
  precio_eur: number;
  /** La que da la API; sin ella no se escribe ninguna. */
  baja: number | null;
  /** Lo que baja del presupuesto, para darle sitio en el río. */
  sitio: number | null;
  /** Sin coste escrito, o sin que la API lo haya calculado a ese precio, no hay. */
  margen_eur: number | null;
  margen_pct: number | null;
}

/** Con céntimos o sin ellos, es el mismo precio. */
export const mismoPrecio = (uno: number, otro: number) => Math.abs(uno - otro) < 1;

/** El presupuesto contra el que se baja; sin constar que va sin IVA, ninguno. */
export function presupuestoDe(coste: CosteOferta | undefined, escenarios: Escenarios | undefined): number | null {
  if (coste?.presupuesto.base === "sin_iva") return coste.presupuesto.importe_eur ?? null;
  return escenarios?.tender_amount_base === "sin_iva" && escenarios.tender_amount_eur > 0
    ? escenarios.tender_amount_eur
    : null;
}

/** Tu oferta, los escenarios del mercado y las bajas del simulador: del más caro al más barato y sin repetir precio. */
export function paradasDe({
  oferta,
  coste,
  escenarios,
}: {
  oferta: number | null | undefined;
  coste: CosteOferta | undefined;
  escenarios: Escenarios | undefined;
}): Parada[] {
  const margenes = coste?.margenes ?? [];
  const presupuesto = presupuestoDe(coste, escenarios);
  // Los de los escenarios de verdad: al acotar la muestra cambian, y los del coste no.
  const mercado = escenarios
    ? (escenarios.scenarios ?? []).map(({ name, price_eur, discount }) => ({
        origen: name as Origen,
        precio_eur: price_eur,
        baja: discount as number | null,
      }))
    : [];
  const propios = margenes.filter(
    ({ origen }) => origen === "simulador" || (!escenarios && origen !== "oferta_prevista"),
  );
  const candidatos = [
    ...(oferta != null ? [{ origen: "oferta_prevista" as Origen, precio_eur: oferta, baja: null }] : []),
    ...mercado,
    ...propios,
  ];

  const paradas: Parada[] = [];
  for (const { origen, precio_eur, baja = null } of candidatos) {
    const igual = paradas.find((parada) => mismoPrecio(parada.precio_eur, precio_eur));
    if (igual) {
      igual.origenes.push(origen);
      // Manda la del escenario: es la del percentil, y la de tu oferta, sin sus céntimos, se queda a un pelo de él.
      if (baja != null && (igual.baja == null || origen !== "simulador")) igual.baja = igual.sitio = baja;
      continue;
    }
    const margen = margenes.find((m) => mismoPrecio(m.precio_eur, precio_eur));
    const suya = baja ?? margen?.baja ?? null;
    paradas.push({
      clave: `${origen}-${precio_eur}`,
      origenes: [origen],
      precio_eur,
      baja: suya,
      sitio: suya ?? (presupuesto ? 1 - precio_eur / presupuesto : null),
      margen_eur: margen?.margen_eur ?? null,
      margen_pct: margen?.margen_pct ?? null,
    });
  }
  return paradas.sort((a, b) => b.precio_eur - a.precio_eur);
}

const NOMBRE: Record<Exclude<Origen, "simulador">, string> = {
  oferta_prevista: "Tu oferta prevista",
  defensivo: "Defensivo",
  central: "Central",
  competitivo: "Competitivo",
};

export function nombreDeParada({ origenes, baja }: Pick<Parada, "origenes" | "baja">): string {
  const nombres = origenes.flatMap((origen) => (origen === "simulador" ? [] : [NOMBRE[origen]]));
  return nombres.length > 0 ? nombres.join(" · ") : `Baja del ${formatPercent((baja ?? 0) * 100, 0)}`;
}

/** De más a menos barata; quien pasa de un percentil deja por detrás a todos los de antes. */
const LEIDO = [
  ["p90_discount", "Más barata que 9 de cada 10."],
  ["p75_discount", "Más barata que 3 de cada 4."],
  ["p50_discount", "Más barata que la mitad."],
  ["p25_discount", "Más barata que 1 de cada 4."],
  ["p10_discount", "Más barata que 1 de cada 10."],
] as const;

/**
 * Dónde cae entre las ganadoras parecidas (cuántas son lo dice la línea de debajo).
 * Lee el percentil que ya ha pasado: entre dos, no se inventa el de en medio.
 */
export function masBarataQue(baja: number, distribucion: Distribucion): string {
  if (baja < 0) return "Por encima del presupuesto.";
  if (baja === 0) return "Sin bajar del presupuesto.";
  return LEIDO.find(([percentil]) => baja >= distribucion[percentil])?.[1] ?? "Más cara que 9 de cada 10.";
}

export function fraseDePrecio({
  parada,
  esLaOferta,
  distribucion,
  hayCoste,
  presupuesto,
  cargando,
  fallo = false,
}: {
  parada: Parada | undefined;
  esLaOferta: boolean;
  /** Solo con muestra suficiente: con tres adjudicaciones no se compara nada. */
  distribucion: Distribucion | null;
  hayCoste: boolean;
  presupuesto: number | null;
  cargando: boolean;
  /** No llegaron los escenarios o el coste: de lo que falta no se dice que no exista. */
  fallo?: boolean;
}): Frase {
  const frase = (primera: string, segunda: string | null, espera = false): Frase => ({ primera, segunda, espera });
  if (!parada) {
    if (cargando) return frase("Por cuánto ir.", null);
    return frase(
      "Sin oferta prevista.",
      fallo
        ? "No se pudieron cargar los precios."
        : presupuesto == null
          ? "No consta el presupuesto sin IVA."
          : "No hay adjudicaciones parecidas.",
      true,
    );
  }
  const a = formatCompactCurrency(parada.precio_eur);
  const { margen_eur: margen, baja } = parada;
  const comparada = distribucion && baja != null ? masBarataQue(baja, distribucion) : null;
  if (margen != null) {
    if (margen < 0) return frase(`A ${a} pierdes ${formatCompactCurrency(-margen)}.`, "Por debajo de tu coste.", true);
    return frase(
      margen === 0 ? `A ${a} cubres tu coste.` : `A ${a} ganas ${formatCompactCurrency(margen)}.`,
      comparada,
    );
  }
  const primera = esLaOferta || baja == null ? `Tu oferta: ${a}.` : `A ${a} bajas un ${formatPercent(baja * 100)}.`;
  if (comparada) return frase(primera, comparada);
  return cargando || hayCoste || fallo
    ? frase(primera, null)
    : frase(primera, "Falta tu coste para saber qué ganas.", true);
}

/* ── El río ───────────────────────────────────────────────────────────── */

/** Dónde está el presupuesto y dónde la baja más honda que se dibuja. */
export const PRESUPUESTO_X = 150;
const FONDO_X = 1164;
/** Hasta aquí llegan las bajas del simulador. */
const BAJA_MINIMA = 0.26;
/** Un coste muy por debajo no estira el dibujo hasta aplastar los precios. */
const COSTE_LEJOS = 0.45;

/** La baja que queda en `FONDO_X`: la escala es la misma para todo lo que se dibuja. */
export function fondoDe(
  paradas: readonly Parada[],
  distribucion: Distribucion | null,
  equilibrio: number | null,
): number {
  const coste = equilibrio != null && equilibrio <= COSTE_LEJOS ? equilibrio : 0;
  return Math.max(BAJA_MINIMA, distribucion?.p90_discount ?? 0, coste, ...paradas.map(({ sitio }) => sitio ?? 0));
}

/** Por encima del presupuesto queda aguas arriba, sin salirse del lienzo. */
export const xDeBaja = (baja: number, fondo: number) =>
  Math.max(48, PRESUPUESTO_X + (baja / fondo) * (FONDO_X - PRESUPUESTO_X));

const sube = (v: number) => 1 / (1 + Math.exp(-v / 0.02));

/**
 * El medio ancho del río en cada `x`: más ancho donde más se adjudica. Reparte
 * lo adjudicado entre los percentiles que da la API y lo suaviza. Sin ellos, un hilo.
 */
export function perfilDeBajas(distribucion: Distribucion | null, fondo: number): (x: number) => number {
  if (!distribucion) return () => HILO;
  const {
    p10_discount: p10,
    p25_discount: p25,
    p50_discount: p50,
    p75_discount: p75,
    p90_discount: p90,
  } = distribucion;
  const cortes = [0, p10, p25, p50, p75, p90, p90 + (p90 - p75)];
  const cantidad = (baja: number) =>
    [0.1, 0.15, 0.25, 0.25, 0.15, 0.1].reduce((suma, parte, i) => {
      // Dos percentiles iguales no son un pico infinito.
      const hasta = Math.max(cortes[i + 1], cortes[i] + 0.01);
      return suma + (parte * (sube(baja - cortes[i]) - sube(baja - hasta))) / (hasta - cortes[i]);
    }, 0);
  const mayor = Math.max(...Array.from({ length: 81 }, (_, i) => cantidad((fondo * i) / 80)));
  return (x) => {
    const baja = Math.max(0, ((x - PRESUPUESTO_X) / (FONDO_X - PRESUPUESTO_X)) * fondo);
    // La raíz, para que un pico no deje el resto en un hilo.
    return HILO + 41 * Math.sqrt(cantidad(baja) / mayor);
  };
}

/** La parada más cercana a un punto del río. */
export function masCercana(paradas: readonly Parada[], x: number, fondo: number): Parada | undefined {
  const lejos = ({ sitio }: Parada) => (sitio == null ? Infinity : Math.abs(xDeBaja(sitio, fondo) - x));
  return paradas.reduce<Parada | undefined>(
    (mejor, parada) => (lejos(parada) < (mejor ? lejos(mejor) : Infinity) ? parada : mejor),
    undefined,
  );
}
