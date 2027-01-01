/** Ordenar y agrupar lo que está en plazo. Funciones puras, sin React. */
import { formatDia, formatNumber } from "@/lib/utils";
import { DIMENSION, ENTRADA } from "./catalogo";
import {
  conCorte,
  conSinDato,
  conTramo,
  conValor,
  diaDeNumero,
  DIMENSIONES,
  esDimension,
  SIN_DATO,
  type Columna,
  type Dimension,
  type Fila,
  type Filtros,
} from "./filtros";

/** Las columnas de la tabla: las de los filtros y el título. */
export type ColumnaTabla = "titulo" | Columna;

export interface Orden {
  por: ColumnaTabla;
  desc: boolean;
}

/** Lo mejor puntuado primero y, a igualdad, lo que antes cierra. */
export const ORDEN_INICIAL: readonly Orden[] = [{ por: "score", desc: true }];

/** Hacia dónde ordena el primer clic. */
export function empiezaDesc(por: ColumnaTabla): boolean {
  const entrada = por === "titulo" ? null : ENTRADA[por];
  return entrada?.clase === "tramo" && entrada.desc === true;
}

/** Los rótulos de cada valor (`SAP`, `Servicios`), que es por lo que se ordena y no por el código. */
export type RotuloValor = (d: Dimension, valor: string) => string;

/**
 * El orden tras pulsar una cabecera: su sentido natural, el contrario y ninguno. Con
 * `sumar` se añade a los que ya hay en vez de sustituirlos.
 */
export function alPulsar(orden: readonly Orden[], por: ColumnaTabla, sumar: boolean): readonly Orden[] {
  const natural = empiezaDesc(por);
  const actual = orden.find((o) => o.por === por);
  const otros = sumar ? orden.filter((o) => o.por !== por) : [];
  if (!actual) return [...otros, { por, desc: natural }];
  const siguiente = actual.desc === natural ? [...otros, { por, desc: !natural }] : otros;
  return siguiente.length ? siguiente : ORDEN_INICIAL;
}

export function mismoOrden(a: readonly Orden[], b: readonly Orden[]): boolean {
  return escribirOrden(a) === escribirOrden(b);
}

export function escribirOrden(orden: readonly Orden[]): string {
  return orden.map((o) => `${o.por}${o.desc ? ".desc" : ""}`).join(",");
}

export function leerOrden(texto: string | null | undefined, columnas: readonly ColumnaTabla[]): readonly Orden[] {
  const orden = (texto ?? "").split(",").flatMap((trozo): Orden[] => {
    const [por, sentido] = trozo.split(".");
    return (columnas as readonly string[]).includes(por)
      ? [{ por: por as ColumnaTabla, desc: sentido === "desc" }]
      : [];
  });
  return orden.length ? orden : ORDEN_INICIAL;
}

const comparador = new Intl.Collator("es", { sensitivity: "base", numeric: true });

function claveDe(fila: Fila, por: ColumnaTabla, rotulo: RotuloValor): string | number | null {
  if (por === "titulo") return fila.lic.titulo || null;
  if (!esDimension(por)) return fila.medidas[por];
  const [valor] = fila.valores[por];
  if (valor === SIN_DATO) return null;
  return DIMENSION[por].cifras ? Number(valor) : rotulo(por, valor);
}

/** Las filas ordenadas. Lo que no trae el dato va siempre al final, se ordene como se ordene. */
export function ordenar(filas: readonly Fila[], orden: readonly Orden[], rotulo: RotuloValor): Fila[] {
  const claves = new Map(filas.map((f) => [f, orden.map((o) => claveDe(f, o.por, rotulo))]));
  const cierre = (f: Fila) => f.medidas.cierre ?? Infinity;
  // Sin hora publicada, detrás de las que la tienen ese mismo día.
  const hora = (f: Fila) => f.cierra ?? Infinity;
  return [...filas].sort((a, b) => {
    const [x, y] = [claves.get(a)!, claves.get(b)!];
    for (let i = 0; i < orden.length; i += 1) {
      const [p, q] = [x[i], y[i]];
      if (p === q) continue;
      if (p == null) return 1;
      if (q == null) return -1;
      const dif = typeof p === "number" && typeof q === "number" ? p - q : comparador.compare(String(p), String(q));
      if (dif) return orden[i].desc ? -dif : dif;
    }
    // `Infinity - Infinity` no es un número, y pasa al siguiente criterio.
    return cierre(a) - cierre(b) || hora(a) - hora(b) || a.id.localeCompare(b.id);
  });
}

// ── Agrupar ──────────────────────────────────────────────────────────────

/** Las cifras y las fechas que tienen grupos con sentido; las columnas de valores, todas. */
const MAGNITUDES_CON_GRUPOS = ["cierre", "importe", "score"] as const;
export type AgruparPor = Dimension | (typeof MAGNITUDES_CON_GRUPOS)[number];
export const GRUPOS: readonly AgruparPor[] = [...MAGNITUDES_CON_GRUPOS, ...DIMENSIONES];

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
  primerCierre: number | null;
  calientes: number;
  /** Los filtros que dejan solo este grupo; `null` si no hay ninguno que lo diga. */
  solo: ((filtros: Filtros) => Filtros) | null;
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
    return (filtros) => conTramo(filtros, por, [Math.min(...dias), Math.max(...dias)]);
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

/** Domingo de la semana de un día (la semana empieza en lunes; el día 0 fue jueves). */
export const finDeSemana = (dia: number) => dia + (6 - ((((dia + 3) % 7) + 7) % 7));

const dia = (d: number) => formatDia(diaDeNumero(d), { day: "numeric", month: "short" });

/** La semana de cierre de una fila, y desde el segundo mes, el mes: `[orden, título]`. */
export function semanaDeCierre(cierre: number | null, hoy: number): [number, string] {
  if (cierre == null) return [Infinity, "Sin fecha de cierre"];
  if (cierre <= hoy) return [hoy, "Cierran hoy"];
  const domingo = finDeSemana(cierre);
  if (domingo === finDeSemana(hoy)) return [domingo, `Esta semana, hasta el ${dia(domingo)}`];
  if (cierre - hoy <= 31) {
    const [lunes, fin] = [dia(domingo - 6), dia(domingo)];
    // «Del 4 al 10 ene»: el mes, dos veces solo si cambia.
    const mismoMes = lunes.split(" ")[1] === fin.split(" ")[1];
    return [domingo, `Del ${mismoMes ? lunes.split(" ")[0] : lunes} al ${fin}`];
  }
  const iso = diaDeNumero(cierre);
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
export function agrupar(filas: readonly Fila[], por: AgruparPor, hoy: number, rotulo: RotuloValor): Grupo[] {
  const grupos = new Map<string, { orden: number; titulo: string; filas: Fila[] }>();
  const meter = (clave: string, orden: number, titulo: string, fila: Fila) => {
    const grupo = grupos.get(clave);
    if (grupo) grupo.filas.push(fila);
    else grupos.set(clave, { orden, titulo, filas: [fila] });
  };
  for (const fila of filas) {
    if (por === "cierre") {
      const [orden, titulo] = semanaDeCierre(fila.medidas.cierre, hoy);
      meter(titulo, orden, titulo, fila);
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
      const cierres = g.filas.flatMap((f) => f.medidas.cierre ?? []);
      return {
        clave,
        titulo: g.titulo,
        filas: g.filas,
        mediana: mediana(g.filas),
        // Agrupado por cierre lo dice ya el título.
        primerCierre: cierres.length && por !== "cierre" ? Math.min(...cierres) : null,
        calientes: g.filas.filter((f) => f.lic.band === "Caliente").length,
        solo: soloEl(por, clave, g.filas),
      };
    });
}

/** «1 licitación», «264 licitaciones». */
export function cuantas(n: number, singular = "licitación", plural = "licitaciones"): string {
  return `${formatNumber(n)} ${n === 1 ? singular : plural}`;
}
