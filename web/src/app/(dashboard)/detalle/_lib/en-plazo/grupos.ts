/** Agrupar las licitaciones por una columna. Funciones puras, sin React. */
import { estaCerrada } from "@/lib/estados";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { formatDia } from "@/lib/utils";
import { finDeSemana } from "./calendario";
import { aplica } from "./catalogo";
import {
  conCorte,
  conSinDato,
  conTramo,
  conValor,
  diaDeNumero,
  DIMENSIONES,
  SIN_DATO,
  type Dimension,
  type Fila,
  type Filtros,
} from "./filtros";
import { comparador, type RotuloValor } from "./orden";

/** Las cifras y las fechas que tienen grupos con sentido; las columnas de valores, todas. */
const MAGNITUDES_CON_GRUPOS = ["cierre", "importe", "score"] as const;
export type AgruparPor = Dimension | (typeof MAGNITUDES_CON_GRUPOS)[number];
const GRUPOS: readonly AgruparPor[] = [...MAGNITUDES_CON_GRUPOS, ...DIMENSIONES];

/** Por lo que se puede agrupar lo que se enseña. */
export const gruposDe = (plazo: Plazo): readonly AgruparPor[] => GRUPOS.filter((g) => aplica(g, plazo));

/** Los grupos por importe: desde cuánto y cómo se llaman. Lo más grande, arriba. */
const IMPORTES: readonly (readonly [number, string])[] = [
  [5e6, "5 M € o más"],
  [1e6, "De 1 a 5 M €"],
  [5e5, "De 500 mil a 1 M €"],
  [1e5, "De 100 a 500 mil €"],
  [0, "Menos de 100 mil €"],
];

export function leerGrupo(texto: string | null | undefined): AgruparPor | null {
  return GRUPOS.find((g) => g === texto) ?? null;
}

export interface Grupo {
  clave: string;
  titulo: string;
  filas: readonly Fila[];
  /** La mitad del grupo pasa de aquí; `null` si ninguna publica importe. */
  mediana: number | null;
  /** El de la próxima que cierra; `null` si no queda ninguna por cerrar. */
  primerCierre: number | null;
  calientes: number;
  /** Los filtros que dejan solo este grupo; `null` si no hay ninguno que lo diga. */
  solo: ((filtros: Filtros) => Filtros) | null;
}

/** El primero y el último: con decenas de miles, no caben como argumentos de `Math.min`. */
function extremos(dias: readonly number[]): readonly [number, number] {
  let [min, max] = [Infinity, -Infinity];
  for (const d of dias) {
    if (d < min) min = d;
    if (d > max) max = d;
  }
  return [min, max];
}

/** El filtro que deja solo un grupo, con lo que ya lo acotara. */
function soloEl(por: AgruparPor, clave: string, filas: readonly Fila[]): Grupo["solo"] {
  if (por === "importe") {
    const i = IMPORTES.findIndex(([, titulo]) => titulo === clave);
    if (i < 0) return null;
    // Hasta el céntimo de antes: el tramo siguiente empieza en la cifra redonda.
    const tope = i ? IMPORTES[i - 1][0] - 0.01 : Infinity;
    return (filtros) => {
      const [desde, hasta] = filtros.tramos.importe;
      const max = Math.min(hasta ?? Infinity, tope);
      const tramo = [Math.max(desde ?? 0, IMPORTES[i][0]) || null, max === Infinity ? null : max] as const;
      return conSinDato(conTramo(filtros, por, tramo), por, false);
    };
  }
  if (por === "ccaa") {
    return (filtros) => {
      const { si, no } = filtros.cortes.provincia;
      const suyas = si.filter((p) => p === SIN_DATO || filas[0].provincias.has(p));
      // Sin ninguna provincia suya entre las elegidas, el grupo es la comunidad entera.
      const acota = suyas.some((p) => p !== SIN_DATO) || suyas.length === si.length;
      return conCorte(conValor(filtros, por, clave, "solo"), "provincia", { si: acota ? suyas : [], no });
    };
  }
  if (por === "cierre") {
    const dias = filas.flatMap((fila) => fila.medidas.cierre ?? []);
    if (!dias.length) return null;
    return (filtros) => conTramo(filtros, por, extremos(dias));
  }
  // La banda del Score no sale solo de los puntos: no hay tramo que la diga.
  return por === "score" ? null : (filtros) => conValor(filtros, por, clave, "solo");
}

/** La mediana: con un número par de importes, la media de los dos del centro. */
export function mediana(filas: readonly Fila[]): number | null {
  const v = filas.flatMap((f) => f.medidas.importe ?? []).sort((a, b) => a - b);
  if (!v.length) return null;
  const medio = v.length >> 1;
  return v.length % 2 ? v[medio] : (v[medio - 1] + v[medio]) / 2;
}

const BANDAS = ["Caliente", "Atractiva", "Tibia", "Descarte"];

const dia = (d: number) => formatDia(diaDeNumero(d), { day: "numeric", month: "short" });

/** Detrás de todo lo que está por venir, y lo más reciente antes: `AAAAMM` no llega a esto. */
const YA_PASO = 1e7;

/** Lo que cerró este año y el pasado, por meses; lo de antes, por años. */
function cierrePasado(iso: string, hoy: string): [number, string] {
  const [anio, mes] = iso.split("-").map(Number);
  const hace = Number(hoy.slice(0, 4)) - anio;
  if (hace > 1) return [YA_PASO - anio * 100, `Cerraron en ${anio}`];
  const delMes = `Cerraron en ${formatDia(iso, { month: "long" })}`;
  return [YA_PASO - anio * 100 - mes, hace ? `${delMes} de ${anio}` : delMes];
}

/** La semana de cierre de una fila, y desde el segundo mes, el mes: `[orden, título]`. */
export function semanaDeCierre(cierre: number | null, hoy: number, plazo: Plazo = "abiertas"): [number, string] {
  if (cierre == null) return [Infinity, "Sin fecha de cierre"];
  const iso = diaDeNumero(cierre);
  if (cierre < hoy) return cierrePasado(iso, diaDeNumero(hoy));
  if (cierre === hoy) return [hoy, plazo === "cerradas" ? "Cerraron hoy" : "Cierran hoy"];
  const domingo = finDeSemana(cierre);
  if (domingo === finDeSemana(hoy)) return [domingo, `Esta semana, hasta el ${dia(domingo)}`];
  if (cierre - hoy <= 31) {
    const [lunes, fin] = [dia(domingo - 6), dia(domingo)];
    // «Del 4 al 10 ene»: el mes, dos veces solo si cambia.
    const mismoMes = lunes.split(" ")[1] === fin.split(" ")[1];
    return [domingo, `Del ${mismoMes ? lunes.split(" ")[0] : lunes} al ${fin}`];
  }
  const mes = formatDia(iso, { month: "long" });
  const mismoAnio = iso.slice(0, 4) === diaDeNumero(hoy).slice(0, 4);
  // Detrás de todas las semanas, por mes: `AAAAMM` es siempre mayor que un día desde 1970.
  return [Number(iso.slice(0, 7).replace("-", "")), `En ${mes}${mismoAnio ? "" : ` de ${iso.slice(0, 4)}`}`];
}

/**
 * Los grupos, con sus filas en el orden en que llegan. Una licitación con dos
 * tecnologías sale en los dos grupos: así el número de cada grupo es el mismo que
 * enseña la columna.
 */
export function agrupar(
  filas: readonly Fila[],
  por: AgruparPor,
  hoy: number,
  rotulo: RotuloValor,
  plazo: Plazo = "abiertas",
): Grupo[] {
  const grupos = new Map<string, { orden: number; titulo: string; filas: Fila[] }>();
  const meter = (clave: string, orden: number, titulo: string, fila: Fila) => {
    const grupo = grupos.get(clave);
    if (grupo) grupo.filas.push(fila);
    else grupos.set(clave, { orden, titulo, filas: [fila] });
  };
  /** La semana de cada día de cierre: escribir una fecha cuesta, y muchas cierran el mismo. */
  const semanas = new Map<number | null, [number, string]>();
  for (const fila of filas) {
    if (por === "cierre") {
      const { cierre } = fila.medidas;
      const suya = semanas.get(cierre) ?? semanaDeCierre(cierre, hoy, plazo);
      semanas.set(cierre, suya);
      meter(suya[1], ...suya, fila);
    } else if (por === "importe") {
      const { importe } = fila.medidas;
      const i = importe == null ? IMPORTES.length : IMPORTES.findIndex(([desde]) => importe >= desde);
      const titulo = IMPORTES[i]?.[1] ?? "Sin importe";
      meter(titulo, i, titulo, fila);
    } else if (por === "score") {
      const banda = fila.lic.band ?? "Sin puntuar";
      const i = BANDAS.indexOf(banda);
      meter(banda, i < 0 ? BANDAS.length : i, banda, fila);
    } else {
      for (const valor of fila.valores[por]) meter(valor, 0, rotulo(por, valor), fila);
    }
  }
  return [...grupos]
    .sort(
      ([a, x], [b, y]) =>
        x.orden - y.orden ||
        // «Sin comunidad», al final aunque sean muchas.
        Number(a === SIN_DATO) - Number(b === SIN_DATO) ||
        y.filas.length - x.filas.length ||
        comparador.compare(x.titulo, y.titulo),
    )
    .map(([clave, g]) => {
      const porCerrar = plazo === "cerradas" ? [] : g.filas.filter(({ lic }) => !estaCerrada(lic.estado));
      const cierres = porCerrar.flatMap((f) => f.medidas.cierre ?? []).filter((cierre) => cierre >= hoy);
      return {
        clave,
        titulo: g.titulo,
        filas: g.filas,
        mediana: mediana(g.filas),
        // Agrupado por cierre lo dice ya el título.
        primerCierre: cierres.length && por !== "cierre" ? extremos(cierres)[0] : null,
        calientes: g.filas.filter((f) => f.lic.band === "Caliente").length,
        solo: soloEl(por, clave, g.filas),
      };
    });
}
