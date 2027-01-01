/**
 * El análisis completo de una empresa, sin React: de qué fechas habla, su titular y el de
 * cada sección. Las cifras vienen de su perfil (`/competitive/empresas/{id}/perfil`); aquí
 * se elige cuáles se dicen y cómo.
 */

import type { Schemas } from "@/lib/api-types";
import type { DateRange } from "@/lib/filter-params";
import { diaISO, diaISOEnDias, formatCompactCurrency, formatNumber, formatPercent, formatVentana } from "@/lib/utils";

import type { Vencimiento } from "../_hooks/use-vencimientos";
import { conArticulo } from "./mercado";
import { contarVencimientos } from "./resumen-empresa";
import { type ClaveTramo, opcionesDeTramo, tramoDe } from "./tramo";

type Perfil = Schemas["CompetitiveCompanyProfileDTO"];
type Parte = Schemas["CompetitiveCompanyBreakdownDTO"];
type Corte = Schemas["CompetitiveCompanyCorteDTO"];
export type Año = Schemas["CompetitiveCompanyYearDTO"];

/* ── El periodo ───────────────────────────────────────────────────────── */

/** `historico` no aplica tampoco los filtros del ámbito: es todo lo que ha ganado la empresa. */
export type ClavePeriodo = ClaveTramo | "ambito" | "3y" | "todo" | "historico";

export interface Periodo {
  /** Las fechas que se piden a la API. */
  params: Record<string, string>;
  /** «en 2026»; `null` si son todos los años. */
  en: string | null;
  /** Detrás de «sus contratos»: «de 2026». */
  de: string;
  /** La cabecera de sus cifras: «Su 2026». */
  titulo: string;
}

const SIN_FECHAS: DateRange = { desde: null, hasta: null };
const TRES_AÑOS = 1095;

/** El que se abre si la URL no dice otro: las fechas del ámbito o, si no tiene, todos los años. */
export const periodoInicial = (conFechas: boolean): ClavePeriodo => (conFechas ? "ambito" : "todo");

export function opcionesDePeriodo(
  { conFechas, conFiltros }: { conFechas: boolean; conFiltros: boolean },
  hoy: string = diaISO(),
): { value: ClavePeriodo; label: string }[] {
  return [
    ...(conFechas ? [{ value: "ambito" as const, label: "Las fechas del ámbito" }] : []),
    ...opcionesDeTramo(hoy),
    { value: "3y", label: "Últimos 3 años" },
    { value: "todo", label: "Todos los años" },
    ...(conFiltros ? [{ value: "historico" as const, label: "Todo su histórico, sin tu ámbito" }] : []),
  ];
}

/** `filtrado`: el ámbito o el enfoque dejan fuera parte de sus contratos por algo que no son las fechas. */
export function periodoDe(
  clave: ClavePeriodo,
  { rango, filtrado }: { rango: DateRange; filtrado: boolean },
  hoy: string = diaISO(),
): Periodo {
  switch (clave) {
    case "ambito": {
      const params: Record<string, string> = {};
      if (rango.desde) params.fecha_desde = rango.desde;
      if (rango.hasta) params.fecha_hasta = rango.hasta;
      return { params, en: "en esas fechas", de: "en esas fechas", titulo: "Esas fechas, en corto" };
    }
    case "historico":
    case "todo":
      // Con filtros no es toda su historia, y la portada dice cuáles son.
      return filtrado && clave === "todo"
        ? { params: {}, en: "con estos filtros", de: "con estos filtros", titulo: "Con estos filtros, en corto" }
        : { params: {}, en: null, de: "", titulo: "Toda su historia, en corto" };
    case "3y":
      return {
        params: { fecha_desde: diaISOEnDias(-TRES_AÑOS, Date.parse(hoy)), fecha_hasta: hoy },
        en: "en los últimos tres años",
        de: "de los últimos tres años",
        titulo: "Sus tres años, en corto",
      };
    case "12m":
      return {
        params: tramoDe(clave, { delAmbito: SIN_FECHAS, acotado: true, hoy }).params,
        en: "en los últimos 12 meses",
        de: "de los últimos 12 meses",
        titulo: "Sus 12 meses, en corto",
      };
    default:
      return {
        params: tramoDe(clave, { delAmbito: SIN_FECHAS, acotado: true, hoy }).params,
        en: `en ${clave}`,
        de: `de ${clave}`,
        titulo: `Su ${clave}, en corto`,
      };
  }
}

/**
 * Lo mismo, antes. El perfil compara con el tramo inmediatamente anterior e igual de largo;
 * con todos los años no hay anterior, y lo que dice es cuánto es del último.
 */
export function notasDeAntes(
  { comparacion }: Pick<Perfil, "comparacion">,
  clave: ClavePeriodo,
): { importe: string | null; contratos: string | null } {
  if (clave === "todo" || clave === "historico")
    return {
      importe: `${formatCompactCurrency(comparacion.importe)} en el último año`,
      contratos: `${formatNumber(comparacion.contratos)} en el último año`,
    };
  // Su historia puede no llegar a los seis años que hacen falta: un cero ahí no diría nada.
  if (clave === "3y" && !comparacion.contratos_anterior) return { importe: null, contratos: null };
  const cuando =
    clave === "12m"
      ? "un año antes"
      : clave === "3y"
        ? "en los tres anteriores"
        : // Un año entero contra el anterior; empezado, contra los días que le preceden.
          comparacion.hasta === `${clave}-12-31`
          ? `en ${Number(clave) - 1}`
          : (formatVentana(comparacion.anterior_desde, comparacion.anterior_hasta) ?? "antes");
  return {
    importe: `${comparacion.importe_anterior ? formatCompactCurrency(comparacion.importe_anterior) : "nada"} ${cuando}`,
    contratos: `${comparacion.contratos_anterior ? formatNumber(comparacion.contratos_anterior) : "ninguno"} ${cuando}`,
  };
}

/* ── El titular ───────────────────────────────────────────────────────── */

const DEPENDE_DE_UNO = 40;
const DEPENDE_DE_DOS = 50;

/** Lo primero que hay que saber de la empresa: de qué depende lo que gana. */
export function titularDe(
  { totales, concentracion_clientes: clientes }: Pick<Perfil, "totales" | "concentracion_clientes">,
  en: string | null,
  organo: (nombre: string) => string,
): readonly [string, string] {
  const entero = (pct: number) => formatPercent(pct, 0);
  const cola = en ? `de lo que ha ganado ${en}.` : "de todo lo que ha ganado.";
  const cuando = en ? `${en}.` : "en toda su historia.";
  const { contratos, organos } = totales;
  if (contratos === 0) return ["No ha ganado nada", cuando];
  if (contratos === 1) return ["Ha ganado un solo contrato", cuando];
  if (contratos === 2) return ["Ha ganado dos contratos", cuando];
  if (totales.pct_mayor_contrato >= DEPENDE_DE_UNO)
    return [`Un contrato es el ${entero(totales.pct_mayor_contrato)}`, cola];
  if (totales.pct_dos_mayores_contratos >= DEPENDE_DE_DOS)
    return [`Dos contratos son el ${entero(totales.pct_dos_mayores_contratos)}`, cola];
  if (clientes.organo_principal && clientes.top1_importe_pct >= DEPENDE_DE_UNO)
    return [`${organo(clientes.organo_principal)} le compra`, `el ${entero(clientes.top1_importe_pct)} ${cola}`];
  // Con tres organismos o menos, «los tres primeros» son todos.
  if (organos > 3 && clientes.top3_importe_pct > 0)
    return [`Vende a ${formatNumber(organos)} organismos:`, `tres suman el ${entero(clientes.top3_importe_pct)}.`];
  return [`Ha ganado ${formatNumber(contratos)} contratos`, cuando];
}

/* ── Los títulos de las secciones ─────────────────────────────────────── */

/** Todos los años entre el primero con contratos y hoy: el que no viene no tuvo ninguno. */
export function añosSeguidos(años: readonly Año[], hoy: string = diaISO()): Año[] {
  if (!años.length) return [];
  const porAño = new Map(años.map((a) => [a.anio, a]));
  const primero = Math.min(...porAño.keys());
  return Array.from({ length: Number(hoy.slice(0, 4)) - primero + 1 }, (_, i) => {
    const anio = primero + i;
    return porAño.get(anio) ?? { anio, contratos: 0, importe: 0 };
  });
}

/** Por debajo de esto, dos años se parecen. */
const CAMBIO_ANUAL = 0.15;

/** «En dos años ha pasado de 3,3 M€ a 58,3 M€.», con años cerrados: el que corre no se compara. */
export function tituloAnual(seguidos: readonly Año[], hoy: string = diaISO()): string {
  const cerrados = seguidos.filter((a) => `${a.anio}-12-31` <= hoy || a.anio < Number(hoy.slice(0, 4)));
  const ultimo = cerrados.at(-1);
  const previo = cerrados.at(-3) ?? cerrados.at(-2);
  if (!ultimo || !previo || !ultimo.importe || !previo.importe) return "Lo que gana cada año";
  const tiempo = ultimo.anio - previo.anio === 2 ? "En dos años" : "En un año";
  if (Math.abs(ultimo.importe - previo.importe) < previo.importe * CAMBIO_ANUAL)
    return `Gana parecido ${ultimo.anio - previo.anio === 2 ? "desde hace dos años" : "al año anterior"}.`;
  return `${tiempo} ha pasado de ${formatCompactCurrency(previo.importe)} a ${formatCompactCurrency(ultimo.importe)}.`;
}

/** En qué unidad van las barras de los años: con millones, una empresa pequeña serían todo ceros. */
export function escalaAnual(años: readonly Año[]): { unidad: string; cifra: (importe: number) => string } {
  const [unidad, divisor] =
    Math.max(0, ...años.map((a) => a.importe)) >= 1_000_000
      ? ["Millones de euros", 1_000_000]
      : ["Miles de euros", 1000];
  return {
    unidad,
    cifra: (importe) => {
      const valor = importe / divisor;
      if (valor > 0 && valor < 0.05) return "<0,1";
      return formatNumber(valor, "es-ES", { decimales: valor === 0 ? 0 : 1 });
    },
  };
}

/** «Gana más dinero en la Comunitat Valenciana y más contratos en Madrid.» `partes` llega por importe. */
export function tituloComunidades(partes: readonly Parte[]): string {
  const [primera] = partes;
  if (!primera) return "Dónde gana";
  if (partes.length === 1) return `Solo gana en ${conArticulo(primera.label)}.`;
  const masContratos = [...partes].sort((a, b) => b.contratos - a.contratos)[0];
  if (masContratos.contratos > primera.contratos)
    return `Gana más dinero en ${conArticulo(primera.label)} y más contratos en ${conArticulo(masContratos.label)}.`;
  return `Donde más gana es en ${conArticulo(primera.label)}: el ${formatPercent(primera.cuota_empresa_pct, 0)}.`;
}

/** Puntos entre la celda que más baja y la que menos a partir de los que la diferencia es de contar. */
const DIFERENCIA_DE_BAJA = 0.03;

/** «Baja un 15% en el procedimiento abierto y un 4% en el negociado.», con celdas que publican su media. */
export function tituloCortes(porProcedimiento: readonly Corte[]): string {
  const conMedia = porProcedimiento
    .flatMap((c) => (c.baja_media == null ? [] : [{ clave: c.clave, baja: c.baja_media }]))
    .sort((a, b) => b.baja - a.baja);
  const [mas, menos] = [conMedia[0], conMedia.at(-1)];
  if (!mas || !menos || mas.baja - menos.baja < DIFERENCIA_DE_BAJA) return "Cómo gana según el concurso";
  const dice = (c: typeof mas) => `un ${formatPercent(c.baja * 100, 0)} en «${c.clave}»`;
  return `Baja ${dice(mas)} y ${dice(menos)}.`;
}

/** «En 12 meses se le acaban 8 contratos: 5,4 M€.» */
export function tituloVencimientos(vencimientos: readonly Vencimiento[]): string {
  if (!vencimientos.length) return "No se le acaba nada en 12 meses";
  const { suyos, marcos, lleno } = contarVencimientos(vencimientos);
  const n = suyos.length;
  if (!n) return `En 12 meses ${lleno ? "sobre todo" : "solo"} se le acaban acuerdos marco.`;
  const cola = marcos ? `, y ${marcos === 1 ? "1 acuerdo" : `${marcos} acuerdos`} marco.` : ".";
  // Con el tope de vuelta puede haber más, y la suma no sería la de todos.
  if (lleno)
    return `En 12 meses se le ${n === 1 ? "acaba al menos un contrato" : `acaban al menos ${n} contratos`}${cola}`;
  const suma = suyos.reduce((s, v) => s + (v.importe_adjudicado ?? 0), 0);
  const alMenos = suyos.some((v) => v.importe_adjudicado == null) ? "al menos " : "";
  const importe = suma ? `: ${alMenos}${formatCompactCurrency(suma)}` : "";
  return `En 12 meses se le ${n === 1 ? "acaba un contrato" : `acaban ${n} contratos`}${importe}${cola}`;
}

/** «Sus 17 contratos de 2026». */
export function tituloContratos(contratos: number, de: string): string {
  return (contratos === 1 ? `Su único contrato ${de}` : `Sus ${formatNumber(contratos)} contratos ${de}`).trim();
}

/** Con cuántas ofertas ganó un contrato, detrás de su fecha. */
export function fraseOfertas(ofertas: number | null | undefined): string {
  if (!ofertas) return "no consta cuántas ofertas hubo";
  return ofertas === 1 ? "fue la única oferta" : `ganó entre ${formatNumber(ofertas)} ofertas`;
}

/** La banda de «Identidad»: con cuántos nombres firma y cuántas veces está en el registro. */
export function titularIdentidad(nombres: number, identidades: number): readonly [string, string | null] {
  if (nombres > 1) return [`Firma con ${formatNumber(nombres)} nombres.`, "Aquí es una sola empresa."];
  if (identidades > 1) return [`Está ${formatNumber(identidades)} veces en el registro.`, "Aquí es una sola empresa."];
  return ["Firma siempre con el mismo nombre.", null];
}

/** La banda de «Contra mí»: en cuántos concursos has coincidido con ella y cómo han acabado. */
export function titularContraMi({
  n,
  ventana,
  batallas = [],
}: Pick<Schemas["BatallasContraMi"], "n" | "ventana" | "batallas">): readonly [string, string] {
  if (n === 0) return ["No has coincidido con ella", `en los ${ventana}.`];
  const de = (resultado: Schemas["Batalla"]["resultado"]) => batallas.filter((b) => b.resultado === resultado).length;
  const veces = (k: number) => (k === 1 ? "uno" : formatNumber(k));
  const [ganamos, ellos, perdimos] = [de("ganamos"), de("ellos_ganaron"), de("perdimos")];
  const partes = [
    ganamos ? `ganaste ${veces(ganamos)}` : null,
    ellos ? `ganaron ellos ${veces(ellos)}` : null,
    perdimos ? `perdiste ${veces(perdimos)}` : null,
  ].filter((p) => p != null);
  const dicho = partes.join(", ");
  return [
    n === 1 ? "Has coincidido con ella en un concurso." : `Has coincidido con ella en ${formatNumber(n)} concursos.`,
    dicho ? `${dicho.charAt(0).toUpperCase()}${dicho.slice(1)}.` : "Ninguno está resuelto.",
  ];
}
