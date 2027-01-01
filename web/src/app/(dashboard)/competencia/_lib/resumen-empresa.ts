/** Lo que el resumen y la comparación dicen de una empresa, sin React. */

import type { Schemas } from "@/lib/api-types";
import { esMarco } from "@/lib/sistema-contratacion";
import { formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { drillDownIds } from "../_hooks/competidores-tabla";
import type { Competitor, CompetitorsData, HeatmapEntry } from "../_hooks/competidores-types";
import { TOPE_VENCIMIENTOS, type Vencimiento } from "../_hooks/use-vencimientos";
import { MINIMO_COMPARABLES } from "./preguntas";
import { type ClaveTramo, diaCorto, esTramo, TRAMO_INICIAL } from "./tramo";

/** La cabecera de la tarjeta: adónde se salta al elegir una empresa desde abajo. */
export const ID_RESUMEN = "resumen-empresa";
export const ID_MAPA = "mapa-competencia";
/** El `?enfoque=` de quien mira el mercado entero y no lo que vende. */
export const TODO_EL_MERCADO = "*";
/** Cuando la tarjeta no cabe al lado del mapa (`xl`), va debajo. */
export const RESUMEN_DEBAJO = "(max-width: 79.99rem)";

/**
 * El análisis completo, con todas las identidades del grupo y lo que se está mirando.
 * `enfoque`: las tecnologías, si no son las del ámbito (`useAlcanceEmpresa`).
 */
export function hrefAnalisis(
  empresa: Competitor,
  { enfoque, periodo }: { enfoque?: string | null; periodo?: ClaveTramo | null } = {},
): string | null {
  const ids = drillDownIds(empresa);
  if (!ids.length) return null;
  const params = new URLSearchParams();
  if (ids.length > 1) params.set("ids", ids.join(","));
  if (enfoque) params.set("enfoque", enfoque);
  if (periodo) params.set("periodo", periodo);
  const query = params.toString();
  return `/competencia/empresa/${ids[0]}${query ? `?${query}` : ""}`;
}

/** De vuelta a Competidores, con la tecnología y el periodo que se miraban si allí se ofrecen. */
export function hrefCompetidores({ enfoque, clave }: { enfoque: readonly string[]; clave: string }): string {
  const params = new URLSearchParams({ vista: "competidores" });
  if (enfoque.length === 1) params.set("enfoque", enfoque[0]);
  if (clave !== TRAMO_INICIAL && esTramo(clave)) params.set("periodo", clave);
  return `/competencia?${params}`;
}

/** Una suma de importes: 0 es que nadie los publicó, no que se ganara por nada. */
export const sumaPublicada = (importe: number): string => formatCompactCurrency(importe || null);

/** Su parte del mercado, o `null` si no consta ningún importe suyo. */
export const cuotaDe = (e: Pick<Competitor, "importe" | "cuota">): number | null => (e.importe ? e.cuota : null);

/** Con menos contratos de diferencia, gana casi lo mismo. */
const CAMBIO = 5;

/** Lo primero que hay que saber de una empresa, en una frase. */
export function fraseClave(empresa: Competitor, antes: string | null, organo: (nombre: string) => string): string {
  const { mayor, anterior, count } = empresa;
  if (count === 1) return "Ha ganado un único contrato.";
  const peso = mayor?.importe && empresa.importe > 0 ? (mayor.importe / empresa.importe) * 100 : 0;
  if (mayor && peso >= 45)
    return `Un solo contrato pesa el ${formatPercent(peso, 0)}: ${mayor.organo ? `${organo(mayor.organo)}, ` : ""}${formatCompactCurrency(mayor.importe)}.`;
  if (!anterior || !antes) return `Ha ganado ${formatNumber(count)} contratos.`;
  if (anterior.count === 0) return `No ganó nada ${antes}.`;
  if (count - anterior.count >= CAMBIO) return `Gana bastante más que ${antes}.`;
  if (anterior.count - count >= CAMBIO) return `Gana menos que ${antes}.`;
  return `Gana casi lo mismo que ${antes}.`;
}

/** Contra qué se mide la baja (ADR-032 §B): `BASE_COMPARABLE_SQL`, en `db/sql_fragments.py`. */
export const BASE_DE_LA_BAJA =
  "La baja se mide contra el presupuesto sin IVA; si el anuncio no dice si lo lleva, contra el que publica.";

/** La baja media de una empresa o del mercado, o `null` si sale de muy pocos contratos. */
export const bajaDe = (e: Pick<Competitor, "baja_media" | "comparables">): number | null =>
  e.comparables >= MINIMO_COMPARABLES ? (e.baja_media ?? null) : null;

/** «más que la media, 15,3%»; a menos de un punto, «como la media». */
export function frenteALaMedia(baja: number, media: number | null | undefined): string | null {
  if (media == null) return null;
  if (Math.abs(baja - media) < 1) return "como la media";
  return `${baja > media ? "más" : "menos"} que la media, ${formatPercent(media)}`;
}

/** Dónde gana más por importe, y cuántas comunidades hay además. */
export function dondeGana(nombre: string, celdas: readonly HeatmapEntry[]): { valor: string; nota: string } | null {
  const suyas = celdas.filter((c) => c.empresa === nombre).sort((a, b) => b.importe - a.importe);
  if (!suyas.length) return null;
  const nota =
    suyas.length === 1 ? "" : suyas.length === 2 ? `y ${suyas[1].ccaa}` : `y ${formatNumber(suyas.length - 1)} más`;
  return { valor: suyas[0].ccaa, nota };
}

/** Sus contratos, en cuántos acuerdos marco está y si con el tope de vuelta puede haber más. */
export function contarVencimientos(vencimientos: readonly Vencimiento[]) {
  return {
    suyos: vencimientos.filter(esSuyo),
    // Llega una fila por lote: el mismo acuerdo marco puede venir varias veces.
    marcos: new Set(vencimientos.filter((v) => !esSuyo(v)).map((v) => v.licitacion_id)).size,
    lleno: vencimientos.length >= TOPE_VENCIMIENTOS,
  };
}

/** «8 contratos; el mayor, Aena, el 28 feb 2027 (fecha estimada)». */
export function fraseVencimientos(vencimientos: readonly Vencimiento[], organo: (nombre: string) => string): string {
  const { suyos, marcos, lleno } = contarVencimientos(vencimientos);
  const ademas = marcos
    ? ` Está en ${lleno ? "al menos " : ""}${marcos === 1 ? "1 acuerdo marco que se acaba" : `${marcos} acuerdos marco que se acaban`}.`
    : "";
  const [mayor] = suyos;
  // Los acuerdos marco pueden haber llenado el tope y dejado fuera contratos suyos.
  if (!mayor) return lleno ? ademas.trim() : `Ningún contrato en los próximos 12 meses.${ademas}`;
  const n = suyos.length;
  const cuantos = `${lleno ? "Al menos " : ""}${n} ${n === 1 ? "contrato" : "contratos"}`;
  const quien = mayor.organo_contratacion ? organo(mayor.organo_contratacion) : null;
  const cuando = mayor.fecha_fin_efectiva
    ? `el ${diaCorto(mayor.fecha_fin_efectiva)}${esEstimada(mayor) ? " (fecha estimada)" : ""}`
    : null;
  const detalle = [quien, cuando].filter(Boolean).join(", ");
  if (!detalle) return `${cuantos}.${ademas}`;
  return `${cuantos}${n === 1 && !lleno ? ": " : "; el mayor, "}${detalle}.${ademas}`;
}

/** De un acuerdo marco o un SDA solo es una de las admitidas: ni el contrato ni su importe son suyos. */
export const esSuyo = (v: Vencimiento): boolean => !esMarco(v.sistema_contratacion);

/** La fecha de fin es la publicada o se calcula con la duración del contrato. */
export const esEstimada = (v: Vencimiento): boolean => v.fecha_fin_origen !== "real";

/** Cómo te ha ido contra ella en los concursos en los que coincidiste. */
export function fraseContraTi(data: Schemas["BatallasContraMi"]): string {
  if (data.n === 0) return "No has coincidido con ella en ningún concurso en dos años.";
  const de = (resultado: Schemas["Batalla"]["resultado"]) =>
    (data.batallas ?? []).filter((b) => b.resultado === resultado).length;
  const partes = [
    [de("ganamos"), "ganaste"],
    [de("ellos_ganaron"), "ganaron ellos"],
    [de("perdimos"), "perdiste"],
  ] as const;
  const dicho = partes.filter(([n]) => n > 0).map(([n, verbo]) => `${verbo} ${formatNumber(n)}`);
  const juntos = data.n === 1 ? "1 concurso juntos" : `${formatNumber(data.n)} concursos juntos`;
  return `${juntos} en dos años: ${dicho.length ? dicho.join(", ") : "sin resolver"}.`;
}

interface FilaDuelo {
  rotulo: string;
  a: string;
  b: string;
  /** Quién va por delante en esta medida, para marcarlo. */
  mas: "a" | "b" | null;
}

/** Las dos empresas, medida a medida. */
export function duelo(a: Competitor, b: Competitor, antes: string | null): FilaDuelo[] {
  const fila = (
    rotulo: string,
    valor: (e: Competitor) => number | null | undefined,
    formato: (v: number) => string,
  ): FilaDuelo => {
    const [va, vb] = [valor(a) ?? null, valor(b) ?? null];
    return {
      rotulo,
      a: va == null ? "sin dato" : formato(va),
      b: vb == null ? "sin dato" : formato(vb),
      mas: va == null || vb == null || va === vb ? null : va > vb ? "a" : "b",
    };
  };
  const numero = (v: number) => formatNumber(v);
  const filas = [
    fila("Adjudicado", (e) => e.importe || null, formatCompactCurrency),
    fila("Cuota", cuotaDe, formatPercent),
    fila("Contratos", (e) => e.count, numero),
  ];
  if (antes && a.anterior && b.anterior) filas.push(fila(`Contratos ${antes}`, (e) => e.anterior?.count, numero));
  return [
    ...filas,
    fila("Importe por contrato", (e) => e.importe_medio || null, formatCompactCurrency),
    fila("Mayor contrato", (e) => e.mayor?.importe, formatCompactCurrency),
    fila("Baja media", bajaDe, formatPercent),
    fila(
      "Ofertas por concurso",
      (e) => e.ofertas_medias,
      (v) => formatNumber(v, "es-ES", { decimales: 1 }),
    ),
    fila("Gana sin rival", (e) => e.pct_monopolio, formatPercent),
    fila("Órganos que le compran", (e) => e.n_organos, numero),
  ];
}

/** El orden fijo de las tecnologías del mercado: cada una lleva el mismo tono en todas las empresas. */
export const ordenDeTecnologias = (data: CompetitorsData | undefined): string[] =>
  (data?.segmentos ?? []).filter((s) => s.dimension === "tecnologia").map((s) => s.valor);
