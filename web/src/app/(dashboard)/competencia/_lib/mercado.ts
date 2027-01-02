/**
 * Lo que va debajo del mapa, sin React: los titulares, las filas que se comparan con el
 * periodo anterior y el sitio de cada rótulo en la línea de bajas.
 *
 * Como en `preguntas.ts`, las cifras vienen de la API: aquí se eligen, se ordenan y se dicen.
 */

import type { Schemas } from "@/lib/api-types";
import { celdaSaludPorPct } from "@/lib/cobertura";
import { EMPTY, formatCompactCurrency, formatNumber, formatPercent, MESES_LARGOS } from "@/lib/utils";

import type { CompetitorsData } from "../_hooks/competidores-types";
import type { Vencimiento } from "../_hooks/use-vencimientos";
import { zonaHhi } from "../_hooks/mercado-segmentos";
import { conBaja, type Empresa, nombreReparto } from "./preguntas";
import { bajaDe, esSuyo } from "./resumen-empresa";

/* ── El mercado frente a antes ────────────────────────────────────────── */

const signo = (texto: string, valor: number) => (valor > 0 ? `+${texto}` : texto);
const cambioPct = (ahora: number, antes: number) => (antes > 0 ? ((ahora - antes) / antes) * 100 : null);

/** «El mercado crece un 52% y se reparte más que en 2025.» */
export function tituloMercado(data: CompetitorsData, antes: string | null): string {
  const previo = data.anterior;
  // A cero llega cuando ningún contrato publica su importe, no cuando el mercado se hunde.
  const cambio = previo && data.importe_total ? cambioPct(data.importe_total, previo.importe_total) : null;
  if (!previo || !antes || cambio == null) return "El mercado, en cifras";
  const tamano =
    Math.abs(cambio) < 3
      ? "El mercado sigue igual"
      : `El mercado ${cambio > 0 ? "crece" : "cae"} un ${formatPercent(Math.abs(cambio), 0)}`;
  const reparto = cambioPct(data.hhi, previo.hhi);
  // El índice se mueve solo de un periodo a otro: por debajo de un 10% no es un cambio.
  if (reparto == null || Math.abs(reparto) < 10)
    return Math.abs(cambio) < 3 ? `${tamano} que ${antes}.` : `${tamano} frente a ${sinEn(antes)}.`;
  return `${tamano} y se reparte ${reparto < 0 ? "más" : "menos"} que ${antes}.`;
}

/** «en 2025» detrás de otra preposición es «2025»; «en esas fechas de 2025», «esas fechas de 2025». */
const sinEn = (antes: string) => antes.replace(/^en /, "");

interface FilaMercado {
  rotulo: string;
  /** La entrada del glosario que explica la medida. */
  termino?: string;
  ahora: string;
  antes: string | null;
  cambio: string | null;
}

export function filasMercado(data: CompetitorsData): FilaMercado[] {
  const previo = data.anterior;
  const fila = (
    rotulo: string,
    ahora: number | null | undefined,
    antes: number | null | undefined,
    formato: (v: number) => string,
    cambio: (ahora: number, antes: number) => string,
    termino?: string,
  ): FilaMercado => ({
    rotulo,
    termino,
    ahora: ahora == null ? EMPTY : formato(ahora),
    antes: antes == null ? null : formato(antes),
    cambio: ahora == null || antes == null ? null : cambio(ahora, antes),
  });
  const enteros = (v: number) => formatNumber(Math.round(v));
  // Se restan las cifras ya redondeadas: son las que se ven, y la cuenta tiene que salir.
  const resta = (ahora: number, antes: number) => {
    const d = Math.round(ahora) - Math.round(antes);
    return signo(formatNumber(d), d);
  };
  const puntos = (ahora: number, antes: number) => {
    const d = (Math.round(ahora * 10) - Math.round(antes * 10)) / 10;
    return `${signo(formatNumber(d, "es-ES", { decimales: 1 }), d)} puntos`;
  };
  // Con el dato en menos de la mitad de los contratos, el porcentaje no se da por bueno: ni el de ahora ni el de antes.
  const ofertaUnica = (d: Pick<CompetitorsData, "cobertura_ofertas_pct"> & { pct_oferta_unica: number | null }) =>
    celdaSaludPorPct(d.pct_oferta_unica, d.cobertura_ofertas_pct, "").value === EMPTY ? null : d.pct_oferta_unica;
  const sola = ofertaUnica(data);
  // Un cero en el importe o en el índice es que no se ha publicado ninguno.
  const filas = [
    fila("Adjudicado", data.importe_total || null, previo?.importe_total || null, formatCompactCurrency, (a, b) => {
      const pct = cambioPct(a, b);
      return pct == null ? EMPTY : signo(formatPercent(pct, 0), Math.round(pct));
    }),
    fila("Contratos", data.total_adjudicaciones, previo?.total_adjudicaciones, enteros, resta),
    fila("Empresas que ganan", data.total_empresas, previo?.total_empresas, enteros, resta),
    fila("Concentración", data.hhi || null, previo?.hhi || null, enteros, resta, "hhi"),
    fila("Baja media", bajaDe(data), previo && bajaDe(previo), formatPercent, puntos, "baja"),
  ];
  if (data.hhi) filas[3].ahora = `${filas[3].ahora}, ${nombreReparto(data.hhi).toLowerCase()}`;
  if (sola != null)
    filas.push(fila("Con una sola oferta", sola, previo && ofertaUnica(previo), formatPercent, puntos, "oferta_unica"));
  return filas;
}

/** Cuánto ganan las pymes, o por qué no se puede decir. */
export function frasePymes(data: CompetitorsData): string | null {
  const cobertura = data.cobertura_pyme_pct;
  if (cobertura == null) return null;
  const sabido = `El tamaño de la empresa solo consta en el ${formatPercent(cobertura, 0)} de los contratos`;
  return celdaSaludPorPct(data.pct_pyme_declaradas, cobertura, "").value === EMPTY || data.pct_pyme_declaradas == null
    ? `${sabido}: no basta para decir cuánto ganan las pymes.`
    : `Las pymes ganan el ${formatPercent(data.pct_pyme_declaradas, 0)} de los contratos en los que consta el tamaño.`;
}

/* ── Lo último y lo que se acaba ──────────────────────────────────────── */

const mesLargo = (mes: string) => MESES_LARGOS[Number(mes.slice(5, 7)) - 1]?.toLowerCase() ?? mes;

/** «Orange firma 5 de los 50 contratos de diciembre»: quién se mueve más en el último mes con contratos. */
export function fraseUltimoMes(data: CompetitorsData, empresas: readonly Empresa[]): string | null {
  const meses = data.meses ?? [];
  const i = meses.findLastIndex((m) => m.count > 0);
  if (i < 0) return null;
  const [primera] = [...empresas].sort((a, b) => (b.actividad?.[i] ?? 0) - (a.actividad?.[i] ?? 0));
  const suyos = primera?.actividad?.[i] ?? 0;
  if (suyos < 2 || suyos === meses[i].count) return null;
  return `${primera.corto} firma ${formatNumber(suyos)} de los ${formatNumber(meses[i].count)} contratos de ${mesLargo(meses[i].mes)}.`;
}

const UN_MILLON = 1_000_000;

/** Cuántos de los grandes vencen en 12 meses; con las `tope` recibidas todas grandes, «al menos». Llegan por importe. */
export function fraseVencen(
  vencimientos: readonly Vencimiento[],
  { tope, aLaVista }: { tope: number; aLaVista: number },
): string {
  const esGrande = (v: Vencimiento | undefined) => (v?.importe_adjudicado ?? 0) >= UN_MILLON;
  const grandes = vencimientos.filter((v) => esGrande(v) && esSuyo(v)).length;
  const alMenos = vencimientos.length >= tope && esGrande(vencimientos.at(-1)) ? "al menos " : "";
  const cuales = vencimientos.length > aLaVista ? ` Estos son los ${aLaVista} mayores.` : "";
  if (grandes === 0) return `Contratos que vencen en 12 meses.${cuales}`;
  if (grandes === 1) return `En 12 meses vence ${alMenos}1 contrato de más de un millón.${cuales}`;
  return `En 12 meses vencen ${alMenos}${formatNumber(grandes)} contratos de más de un millón.${cuales}`;
}

/* ── La línea de bajas ────────────────────────────────────────────────── */

type ConBaja = Empresa & { baja_media: number };

export interface Bajas {
  titulo: string;
  /** Las que se dibujan, de menos a más. */
  lista: ConBaja[];
  /** Dónde acaba la línea, en puntos. */
  hasta: number;
}

const ROTULOS_DE_BAJA = 20;

/** `null` con menos de dos empresas que comparar. */
export function bajasDe(empresas: readonly Empresa[], elegida: string | undefined): Bajas | null {
  const todas = empresas.filter(conBaja).sort((a, b) => b.baja_media - a.baja_media);
  if (todas.length < 2) return null;
  const menos = todas[todas.length - 1];
  // Siempre las del titular y la elegida; después, las mayores mientras quepan.
  const dentro = new Set([todas[0], todas[1], menos, ...todas.filter((e) => e.nombre === elegida)]);
  for (const e of [...todas].sort((a, b) => a.puesto - b.puesto)) if (dentro.size < ROTULOS_DE_BAJA) dentro.add(e);
  return {
    titulo:
      todas.length >= 4
        ? `${todas[0].corto} y ${todas[1].corto} son quienes más bajan; ${menos.corto}, quien menos.`
        : `${todas[0].corto} es quien más baja; ${menos.corto}, quien menos.`,
    lista: todas.filter((e) => dentro.has(e)).reverse(),
    hasta: Math.max(30, Math.ceil(todas[0].baja_media / 10) * 10),
  };
}

/** Lo que ocupa un rótulo con su porcentaje, a 14 px. */
const anchoRotulo = (corto: string) => corto.length * 7.3 + 46;

/**
 * A qué altura va cada rótulo para no pisar al anterior, y dónde empieza sin salirse.
 * `lista` viene de menos a más baja.
 */
export function escalonar(
  lista: readonly Pick<ConBaja, "corto" | "baja_media">[],
  hasta: number,
  ancho: number,
): { x: number; izquierda: number; nivel: number }[] {
  const ocupado: number[] = [];
  return lista.map(({ corto, baja_media }) => {
    const x = (Math.max(baja_media, 0) / hasta) * ancho;
    const w = anchoRotulo(corto);
    const izquierda = Math.max(0, Math.min(x - w / 2, ancho - w));
    const libre = ocupado.findIndex((fin) => fin <= izquierda);
    const nivel = libre < 0 ? ocupado.length : libre;
    ocupado[nivel] = izquierda + w + 6;
    return { x, izquierda, nivel };
  });
}

/* ── Quién domina cada sitio ──────────────────────────────────────────── */

export type Segmento = Schemas["SegmentoCompetencia"];

/** Con menos contratos, que una empresa lo gane casi todo es casualidad. */
export const MINIMO_PARA_DOMINAR = 10;
const DOMINA = 40;

export const conArticulo = (ccaa: string) =>
  ccaa.startsWith("Comunidad") ? `la ${ccaa}` : ccaa === "País Vasco" ? `el ${ccaa}` : ccaa;

/** «Telefónica domina la Comunidad Valenciana. En Cataluña no domina nadie.» */
export function tituloSegmentos(segmentos: readonly Segmento[], corto: (empresa: string) => string): string {
  const sitios = segmentos.filter((s) => s.dimension === "ccaa" && s.count >= MINIMO_PARA_DOMINAR);
  const [copado] = sitios
    .flatMap(({ valor, lideres }) => (lideres ?? []).slice(0, 1).map((lider) => ({ valor, ...lider })))
    .sort((a, b) => b.cuota - a.cuota);
  const abierto = sitios.find((s) => s.importe > 0 && zonaHhi(s.hhi) === "competitivo");
  const frases = [
    copado && copado.cuota >= DOMINA ? `${corto(copado.empresa)} domina ${conArticulo(copado.valor)}.` : null,
    abierto ? `En ${conArticulo(abierto.valor)} no domina nadie.` : null,
  ].filter((f) => f != null);
  return frases.length ? frases.join(" ") : "Quién domina en cada sitio";
}
