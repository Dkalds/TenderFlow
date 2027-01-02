/**
 * La montaña de Dirección: dónde cae cada contrato y qué se dice de ella.
 *
 * **Coloca, no calcula** (ADR-014): lo ganado, la diferencia con el año pasado y
 * cómo acabaría el año vienen del backend. Lo único que se suma aquí es para
 * apilar bloques y para «¿y si gano estas?», que es una suposición de quien mira
 * y se escribe como tal.
 */
import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";

export type Cumbre = Schemas["CumbreAnual"];
export type Contrato = Schemas["ContratoCumbre"];
type Objetivo = Schemas["ObjetivoAnual"];

export const MESES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
];

/** Alto en px, en escritorio, de lo más alto que haya: el objetivo o la pila entera. */
const ALTO = 410;
/** Hasta dónde puede subir lo ganado a principio de año sin tocar la cifra y su botón. */
const BAJO_LA_CIFRA = 180;
/** Lo que mide como poco lo que se pulsa, una oferta o un estrato (WCAG 2.5.8). */
export const DIANA_MINIMA = 24;
const OFERTAS_VISIBLES = 6;
/** Parte del ancho que ocupa el año hasta hoy. Lo demás es el sitio de lo que falta por saber. */
const ANCHO_HASTA_HOY = 76;
/** El de un año que ya acabó: no queda nada por saber. */
export const ANCHO_CERRADO = 100;

/** «800.000 €» o «4,4 M €»: los millones, abreviados; por debajo, el importe entero. */
export function dinero(valor: number): string {
  return Math.abs(valor) >= 1e6 ? formatCompactCurrency(valor) : formatCurrency(valor);
}

/** «una», «dos»… hasta diez; después, la cifra. Siempre femenino: ofertas y capas. */
export function enPalabras(n: number): string {
  const palabras = ["ninguna", "una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"];
  return palabras[n] ?? formatNumber(n);
}

export const mayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** `2026-10-15` → «15 oct». */
export function diaYMes(iso: string): string {
  const [, mes, dia] = iso.split("-");
  return `${Number(dia)} ${MESES[Number(mes) - 1].slice(0, 3)}`;
}

/** Qué parte del año ha pasado al empezar ese día, de 0 a 1. */
export function fraccionDelAnio(iso: string): number {
  const [anio, mes, dia] = iso.slice(0, 10).split("-").map(Number);
  const inicio = Date.UTC(anio, 0, 1);
  return (Date.UTC(anio, mes - 1, dia) - inicio) / (Date.UTC(anio + 1, 0, 1) - inicio);
}

interface TonoEstrato {
  background: string;
  /** Si encima va la tinta clara. */
  claro: boolean;
}

/**
 * De honda a cima según la posición (0-1) en la pila. Salta el tramo entre el
 * 20 y el 40 % de la rampa: ahí ninguna de las dos tintas llega a 4,5:1.
 */
export function tonoEstrato(posicion: number): TonoEstrato {
  const claro = posicion < 0.5;
  const t = claro ? posicion * 0.4 : 0.4 + (posicion - 0.5) * 1.2;
  const [abajo, arriba, parte] = t < 0.7 ? ["honda", "media", t / 0.7] : ["media", "cima", (t - 0.7) / 0.3];
  return {
    background: `color-mix(in srgb, hsl(var(--cumbre-${arriba})) ${Math.round(Number(parte) * 100)}%, hsl(var(--cumbre-${abajo})))`,
    claro,
  };
}

export interface Estrato {
  contrato: Contrato;
  /** De 0 (1 de enero) a 1 (hoy). */
  inicio: number;
  /** Píxeles de escritorio desde el suelo. */
  suelo: number;
  alto: number;
  tono: TonoEstrato;
}

/** Una oferta sin resultado, o varias pequeñas juntas (`n` > 1). */
export type Oferta = Contrato & { n: number };
/** El `pursuit_id` del bloque de las pequeñas: ninguno de verdad es 0. */
const GRUPO = 0;

export interface Montana {
  estratos: Estrato[];
  /** Las que se dibujan, de mayor a menor. */
  ofertas: Oferta[];
  /** Las que no caben: cuántas y por cuánto. */
  resto: { n: number; importe: number };
  /** Píxeles por euro. */
  escala: number;
  altoGanado: number;
  altoObjetivo: number | null;
}

const suma = (contratos: readonly Contrato[]) => contratos.reduce((total, c) => total + c.importe_eur, 0);

/** Píxeles por euro: que quepa lo más alto, y que lo que queda bajo la cifra no la toque. */
export function escalaPara(techo: number, bajoLaCifra: number): number {
  return Math.min(ALTO / techo, bajoLaCifra > 0 ? BAJO_LA_CIFRA / bajoLaCifra : Infinity);
}

/** Coloca lo ganado, el objetivo y lo que falta por saber en la misma escala. */
export function levantarMontana(cumbre: Cumbre, objetivo: number | null, anchoHastaHoy = ANCHO_HASTA_HOY): Montana {
  const ganadas = cumbre.ganadas ?? [];
  const presentadas = cumbre.presentadas ?? [];
  const hoy = Math.max(fraccionDelAnio(cumbre.hoy), 1 / 366);
  const ganado = suma(ganadas);

  // Una oferta muy por encima del objetivo aplastaría todo lo demás: se dibujan
  // las que caben en vez y media, y siempre al menos la mayor.
  const tope = objetivo ? Math.max(objetivo * 1.5, ganado + (presentadas[0]?.importe_eur ?? 0)) : Infinity;
  const caben = (contratos: readonly Contrato[]) => ganado + suma(contratos) <= tope;
  let candidatas = presentadas.slice(0, OFERTAS_VISIBLES);
  while (candidatas.length > 1 && !caben(candidatas)) candidatas = candidatas.slice(0, -1);

  const techo = Math.max(objetivo ?? 0, ganado + suma(caben(presentadas) ? presentadas : candidatas), 1);
  const escala = escalaPara(
    techo,
    suma(ganadas.filter((c) => c.fecha != null && (fraccionDelAnio(c.fecha) / hoy) * anchoHastaHoy < 50)),
  );

  let suelo = 0;
  const estratos = ganadas.map((contrato, i) => {
    const estrato = {
      contrato,
      inicio: contrato.fecha ? Math.min(1, fraccionDelAnio(contrato.fecha) / hoy) : 0,
      suelo: suelo * escala,
      alto: contrato.importe_eur * escala,
      tono: tonoEstrato(ganadas.length > 1 ? i / (ganadas.length - 1) : 0),
    };
    suelo += contrato.importe_eur;
    return estrato;
  });

  const grandes = candidatas.filter((c) => c.importe_eur * escala >= DIANA_MINIMA);
  const fuera = presentadas.filter((c) => !grandes.includes(c));
  const ofertas: Oferta[] = grandes.map((contrato) => ({ ...contrato, n: 1 }));
  // Las pequeñas, una a una, no se podrían pulsar; juntas son un bloque más.
  const juntas = fuera.length > 1 && caben(presentadas) && suma(fuera) * escala >= DIANA_MINIMA;
  if (juntas) {
    ofertas.push({
      pursuit_id: GRUPO,
      titulo: `${ofertas.length > 0 ? "Otras " : ""}${formatNumber(fuera.length)} ofertas`,
      importe_eur: suma(fuera),
      n: fuera.length,
    });
  }
  return {
    estratos,
    ofertas,
    resto: juntas ? { n: 0, importe: 0 } : { n: fuera.length, importe: suma(fuera) },
    escala,
    altoGanado: ganado * escala,
    altoObjetivo: objetivo ? objetivo * escala : null,
  };
}

/** Lo que diría el año si se ganaran las elegidas. */
export function siGanas(ganado: number, objetivo: number | null, elegidas: readonly Contrato[]) {
  const total = ganado + suma(elegidas);
  return { total, falta: objetivo == null ? null : Math.max(0, objetivo - total) };
}

/**
 * La pregunta sobre las ofertas pendientes, o su respuesta al marcar alguna. Solo
 * «deciden el año» si ganándolas todas se llega al objetivo.
 */
export function preguntaOfertas(
  { n: total, importe }: { n: number; importe: number },
  ganado: number,
  objetivo: number | null,
  elegidas: readonly Oferta[],
): string {
  if (elegidas.length > 0) {
    const con = elegidas.length === 1 && elegidas[0].n === 1 ? "Con esa" : "Con esas";
    const { total: acabaria, falta } = siGanas(ganado, objetivo, elegidas);
    const cola = falta == null ? "" : falta === 0 ? " ¡Llegas!" : ` Faltarían ${dinero(falta)}.`;
    return `${con}, ${dinero(acabaria)}.${cola}`;
  }
  const enJuego = objetivo != null && ganado < objetivo && ganado + importe >= objetivo;
  if (total === 1) return enJuego ? "Una oferta decide el año. ¿La ganas?" : "Una oferta espera resultado. ¿La ganas?";
  const cuantas = mayuscula(enPalabras(total));
  return `${cuantas} ofertas ${enJuego ? "deciden el año" : "esperan resultado"}. ¿Cuáles ganas?`;
}

/** Cuando no hay ninguna que dibujar: porque no la hay o porque no tiene importe. */
export function sinOfertasQueDibujar(sinImporte: number): string {
  if (sinImporte === 0) return "Ninguna oferta presentada espera resultado este año.";
  if (sinImporte === 1) return "Una oferta espera resultado y no tiene importe.";
  return `${mayuscula(enPalabras(sinImporte))} ofertas esperan resultado y no tienen importe.`;
}

/** Lo ganado que no está en la cifra porque nadie apuntó su importe. */
export const ganadasSinImporte = (n: number): string =>
  n === 1 ? "1 ganada no tiene importe y no suma." : `${formatNumber(n)} ganadas no tienen importe y no suman.`;

/**
 * La frase bajo la cifra: cuánto era, cómo va frente a hace un año y en qué
 * acabaría. Sin base de cierres (`sinBase`), lo último se calla.
 */
export function fraseDelAnio(objetivo: Objetivo, cumbre: Cumbre, sinBase = false): string {
  const meta = objetivo.objetivo_eur ?? null;
  const cumplido = meta != null && objetivo.ganado_eur >= meta;
  const inicio =
    meta == null
      ? `ganados en ${objetivo.anio}.`
      : `ganados de ${dinero(meta)}${cumplido ? ": objetivo cumplido" : ""}.`;

  const delta = cumbre.delta_eur;
  const anterior = objetivo.anio - 1;
  // En enero, cero contra cero no es ir igual: aún no hay nada que comparar.
  const ritmo =
    delta == null || (delta === 0 && objetivo.ganado_eur === 0)
      ? null
      : delta === 0
        ? `Vas igual que en ${anterior}`
        : `Vas ${dinero(Math.abs(delta))} por ${delta > 0 ? "delante" : "detrás"} de ${anterior}`;

  // Sin nada abierto que pueda caer este año, el final es lo que ya hay: no se repite.
  const final = cumbre.fin_previsto_eur;
  const llega = meta != null && final >= meta;
  const previsto =
    sinBase || cumplido || final <= objetivo.ganado_eur
      ? null
      : `lo previsto te ${llega || meta == null ? "lleva a" : "deja en"} ${dinero(final)}`;

  const partes = [inicio];
  if (ritmo && previsto)
    partes.push(`${ritmo}${(delta ?? 0) >= 0 && meta != null && !llega ? ", pero" : " y"} ${previsto}.`);
  else if (ritmo) partes.push(`${ritmo}.`);
  else if (previsto) partes.push(`${mayuscula(previsto)}.`);
  return partes.join(" ");
}

/** La de un año que ya acabó: si se llegó, cuánto faltó y cómo quedó frente al anterior. */
export function fraseDelAnioCerrado(objetivo: Objetivo, cumbre: Cumbre): string {
  const { anio, objetivo_eur: meta, falta_eur: falta } = objetivo;
  const inicio =
    meta == null
      ? `ganados en ${anio}.`
      : `ganados de ${dinero(meta)} en ${anio}${falta ? `. Faltaron ${dinero(falta)}.` : ": objetivo cumplido."}`;
  const delta = cumbre.delta_eur;
  return delta
    ? `${inicio} Ganaste ${dinero(Math.abs(delta))} ${delta > 0 ? "más" : "menos"} que en ${anio - 1}.`
    : inicio;
}

/** «desde marzo», o «desde marzo de 2025» si no es de este año. */
export function desdeCuando(iso: string | null | undefined, anio: number): string {
  if (!iso) return "";
  const [suAnio, mes] = iso.split("-").map(Number);
  return ` desde ${MESES[mes - 1]}${suAnio === anio ? "" : ` de ${suAnio}`}`;
}

export interface RotuloMes {
  texto: string;
  /** Desde la izquierda, en %. */
  x: number;
}

/**
 * El calendario al pie: el año hasta hoy ocupa `ANCHO_HASTA_HOY` y el resto, lo
 * que queda. Cada mes va entero, abreviado o sin rótulo según el sitio que le toca.
 */
export function rotulosDeMeses(hoy: string, anchoHastaHoy = ANCHO_HASTA_HOY): RotuloMes[] {
  const anio = hoy.slice(0, 4);
  const ahora = Math.max(fraccionDelAnio(hoy), 1 / 366);
  const x = (f: number) =>
    f <= ahora ? (f / ahora) * anchoHastaHoy : anchoHastaHoy + ((f - ahora) / (1 - ahora || 1)) * (100 - anchoHastaHoy);
  const inicios = MESES.map((_, i) => x(fraccionDelAnio(`${anio}-${String(i + 1).padStart(2, "0")}-01`)));
  return MESES.flatMap((mes, i) => {
    const ancho = (inicios[i + 1] ?? 100) - inicios[i];
    const texto = ancho >= 7.5 ? mes : ancho >= 3.4 ? mes.slice(0, 3) : null;
    if (texto) return [{ texto, x: inicios[i] }];
    // A principios de año lo que queda no da para rótulos: al menos, dónde acaba.
    return i === 11 ? [{ texto: "dic", x: 96 }] : [];
  });
}
