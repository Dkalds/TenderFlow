/**
 * Las cuatro preguntas de Competidores: qué responde cada una y con qué titular. De qué
 * color pinta el mapa, en `tonos.ts`.
 *
 * Nada de aquí calcula el mercado: cada cifra viene de `/analytics/competitors` y
 * estas funciones eligen cuáles se dicen y cómo.
 */

import { formatNumber, formatPercent } from "@/lib/utils";

import type { Competitor, CompetitorsData, Metrica } from "../_hooks/competidores-types";
import { MINIMO_PARA_DOMINAR, zonaHhi } from "../_hooks/mercado-segmentos";
import { nombresCortos } from "./nombre-empresa";
import type { Tramo } from "./tramo";

export type Modo = "manda" | "reparto" | "baja" | "mueve";

export const PREGUNTAS: readonly { modo: Modo; texto: string }[] = [
  { modo: "manda", texto: "Quién manda" },
  { modo: "reparto", texto: "Cuánto se concentra" },
  { modo: "baja", texto: "Quién baja más y menos" },
  { modo: "mueve", texto: "Quién crece y quién cae" },
];

/** Con menos contratos comparables, la baja media de una empresa es la de esos contratos y no la suya. */
export const MINIMO_COMPARABLES = 5;
/** Con menos contratos de diferencia, la empresa gana parecido. */
export const CAMBIO = 3;
export const PRIMERAS = 5;

/** Una empresa del mercado con lo que la pantalla repite de ella. */
export interface Empresa extends Competitor {
  /** Su marca, para el mapa y los titulares. */
  corto: string;
  /** Su sitio por la medida activa, desde 1. */
  puesto: number;
  /** Lo que pesa en la medida activa, y su parte del total del mercado. */
  peso: number;
  parte: number;
}

/**
 * Las empresas de la respuesta, de mayor a menor por la medida activa.
 *
 * shortcut: llegan las 500 de más importe también para ordenar por contratos. Las doce
 * con más contratos están siempre entre ellas; más abajo puede faltar alguna si se mira
 * el mercado entero. Pedirlas con `orden=contratos` el día que esa cola importe.
 */
export function empresasDe(data: CompetitorsData | undefined, metrica: Metrica): Empresa[] {
  if (!data) return [];
  const lista = data.competitors ?? [];
  const cortos = nombresCortos(lista.map((c) => c.nombre));
  const total = metrica === "importe" ? data.importe_total : data.total_adjudicaciones;
  return [...lista]
    .sort((a, b) => b[metrica] - a[metrica] || b.importe - a.importe || b.count - a.count)
    .map((c, i) => ({
      ...c,
      // Con periodo anterior, la que no viene en él no ganó nada.
      anterior: c.anterior ?? (data.anterior ? { count: 0, importe: 0 } : null),
      corto: cortos.get(c.nombre) ?? c.nombre,
      puesto: i + 1,
      peso: c[metrica],
      parte: total > 0 ? (c[metrica] / total) * 100 : 0,
    }));
}

export const conBaja = <T extends Competitor>(c: T): c is T & { baja_media: number } =>
  c.comparables >= MINIMO_COMPARABLES && c.baja_media != null;

/* ── Lo que responde cada pregunta ────────────────────────────────────── */

/** Las dos líneas del titular y las dos de su botón. */
export interface Respuesta {
  titular: readonly [string, string];
  corta: readonly [string, string];
}

const en = (nombre: string) => (/^h?i(?!e)/i.test(nombre) ? "e" : "y");
const contratos = (n: number) => `${formatNumber(n)} ${n === 1 ? "contrato" : "contratos"}`;

/** «más de un tercio», «casi la mitad»; si no hay fracción cerca, el porcentaje. */
export function fraccion(pct: number): string {
  const partes: [number, string][] = [
    [75, "tres cuartas partes"],
    [66.7, "dos tercios"],
    [50, "la mitad"],
    [33.3, "un tercio"],
    [25, "una cuarta parte"],
    [20, "una quinta parte"],
  ];
  for (const [limite, nombre] of partes) {
    if (pct >= limite && pct < limite + 5) return `más de ${nombre}`;
    if (pct < limite && pct >= limite - 1.5) return `casi ${nombre}`;
  }
  return `el ${formatPercent(pct, 0)}`;
}

function manda(empresas: Empresa[], metrica: Metrica, mercado: string, cuando: string): Respuesta {
  const [a, b] = empresas;
  const cifra = (e: Empresa) => (metrica === "importe" ? formatPercent(e.parte) : contratos(e.count));
  const corta = [`${a.corto}, ${cifra(a)}`, b ? `${b.corto}, ${cifra(b)}` : "Nadie más gana"] as const;
  if (!b) return { titular: [`Solo gana ${a.corto}:`, `${contratos(a.count)} ${cuando}.`], corta };
  if (metrica === "count")
    return a.count === b.count
      ? { titular: [`${a.corto} ${en(b.corto)} ${b.corto} empatan`, `con ${contratos(a.count)} ${cuando}.`], corta }
      : { titular: [`${a.corto} es quien más gana:`, `${contratos(a.count)} ${cuando}.`], corta };
  // Dos al mismo nivel mandan juntas; una sola, muy por delante, manda sola.
  return b.parte >= a.parte * 0.7
    ? {
        titular: [`${a.corto} ${en(b.corto)} ${b.corto} se llevan`, `${fraccion(a.parte + b.parte)} ${mercado}.`],
        corta,
      }
    : { titular: [`${a.corto} se lleva`, `${fraccion(a.parte)} ${mercado}.`], corta };
}

const REPARTO = { competitivo: "Reparto abierto", moderado: "Reparto moderado", concentrado: "Muy concentrado" };

/** Lo que dice el índice de concentración, en dos palabras; con muy pocos contratos no dice nada. */
export const nombreReparto = (hhi: number, contratos: number): string =>
  contratos < MINIMO_PARA_DOMINAR ? "Pocos datos" : REPARTO[zonaHhi(hhi)];

function reparto(
  empresas: Empresa[],
  metrica: Metrica,
  mercado: string,
  { hhi, total_adjudicaciones: contratos }: CompetitorsData,
): Respuesta {
  const primeras = empresas.slice(0, PRIMERAS);
  const suma = primeras.reduce((s, e) => s + e.parte, 0);
  const n = primeras.length;
  const quienes = n === 1 ? "1 empresa" : `${n} empresas`;
  // El índice sale siempre de los importes: por contratos hay que decirlo, y sin ninguno no hay índice.
  const indice = !hhi
    ? "Sin importes publicados"
    : metrica === "count"
      ? `Por importe, ${nombreReparto(hhi, contratos).toLowerCase()}`
      : nombreReparto(hhi, contratos);
  const corta = [`${quienes}, el ${formatPercent(suma)}`, indice] as const;
  if (empresas.length <= PRIMERAS)
    return {
      titular: [n === 1 ? "Una sola empresa gana" : `${n} empresas se reparten`, "todo lo adjudicado."],
      corta,
    };
  return metrica === "count" && suma < 35
    ? { titular: ["Por contratos no manda nadie:", `las cinco primeras, el ${formatPercent(suma, 0)}.`], corta }
    : { titular: ["Cinco empresas se llevan", `${fraccion(suma)} ${mercado}.`], corta };
}

function baja(empresas: Empresa[]): Respuesta {
  const lista = empresas.filter(conBaja).sort((a, b) => b.baja_media - a.baja_media);
  if (!lista.length)
    return {
      titular: ["Todavía no hay bajas suficientes", "para comparar empresas."],
      corta: ["Pocos datos", `Hacen falta ${MINIMO_COMPARABLES} contratos`],
    };
  const [mas, menos] = [lista[0], lista[lista.length - 1]];
  const entera = (e: { baja_media: number }) => formatPercent(e.baja_media, 0);
  if (lista.length === 1)
    return {
      titular: [`Solo ${mas.corto} tiene datos`, `suficientes: baja un ${entera(mas)}.`],
      corta: [`${mas.corto}, ${formatPercent(mas.baja_media)}`, "Las demás, pocos datos"],
    };
  return {
    titular: [
      `${mas.corto} baja un ${entera(mas)}.`,
      menos.baja_media < 10
        ? `${menos.corto}, apenas un ${entera(menos)}.`
        : `${menos.corto} se queda en el ${entera(menos)}.`,
    ],
    corta: [`${mas.corto}, ${formatPercent(mas.baja_media)}`, `${menos.corto}, ${formatPercent(menos.baja_media)}`],
  };
}

function mueve(empresas: Empresa[], data: CompetitorsData, antes: string | null): Respuesta {
  if (!data.anterior)
    return {
      // Puede que no haya contratos de antes, o que haya más de los que se analizan: no se dice cuál.
      titular: ["No se puede comparar", "con el periodo anterior."],
      // Recortado a los últimos contratos no se compara aunque haya tramo: acotar sí lo arregla.
      corta: ["Sin comparación", antes && !data.truncado ? "con el periodo anterior" : "Acota el ámbito o las fechas"],
    };
  const ausentes = data.anterior.ya_no_ganan ?? [];
  const cortos = nombresCortos(ausentes.map((a) => a.nombre));
  const cambios = [
    ...empresas.flatMap((e) => (e.anterior ? [{ corto: e.corto, de: e.anterior.count, a: e.count }] : [])),
    // Quien ya no gana nada no está en el mapa, y suele ser quien más cae.
    ...ausentes.map((a) => ({ corto: cortos.get(a.nombre) ?? a.nombre, de: a.count, a: 0 })),
  ].sort((x, y) => y.a - y.de - (x.a - x.de));
  const [sube, cae] = [cambios[0], cambios[cambios.length - 1]];
  const paso = (c: { de: number; a: number }) => `de ${formatNumber(c.de)} a ${formatNumber(c.a)}`;
  const haySube = sube && sube.a > sube.de;
  const hayCae = cae && cae.a < cae.de;
  return {
    titular: [
      haySube
        ? `${sube.corto} ${sube.a >= sube.de * 3 && sube.a - sube.de >= CAMBIO ? "se dispara" : "crece"}: ${paso(sube)}.`
        : "Nadie gana más que antes.",
      hayCae ? `${cae.corto} cae: ${paso(cae)}.` : "Nadie cae.",
    ],
    corta: [
      haySube ? `${sube.corto}, ${paso(sube)}` : "Nadie crece",
      hayCae ? `${cae.corto}, ${paso(cae)}` : "Nadie cae",
    ],
  };
}

/** Las cuatro respuestas; `null` si en el mercado no hay ninguna empresa con valor. */
export function respuestas(
  data: CompetitorsData,
  empresas: Empresa[],
  metrica: Metrica,
  /** `tecnologia`: su nombre, si se mira una sola. */
  { tecnologia, en: cuando, antes }: { tecnologia: string | null } & Pick<Tramo, "en" | "antes">,
): Record<Modo, Respuesta> | null {
  if (!empresas.length || empresas[0].peso <= 0) return null;
  const mercado =
    metrica === "count"
      ? `de los contratos${tecnologia ? ` de ${tecnologia}` : ""}`
      : tecnologia
        ? `de lo que se gasta en ${tecnologia}`
        : "del mercado";
  return {
    manda: manda(empresas, metrica, mercado, cuando),
    reparto: reparto(empresas, metrica, mercado, data),
    baja: baja(empresas),
    mueve: mueve(empresas, data, antes),
  };
}
