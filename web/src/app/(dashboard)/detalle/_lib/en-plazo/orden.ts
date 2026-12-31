/** Ordenar y agrupar lo que está en plazo. Funciones puras, sin React. */
import { formatDia, formatNumber } from "@/lib/utils";
import { diaDeNumero, esDimension, SIN_DATO, type Columna, type Dimension, type Fila } from "./filtros";

/** Las columnas de la tabla: las de los filtros y el título. */
export type ColumnaTabla = "titulo" | Columna;

export interface Orden {
  por: ColumnaTabla;
  desc: boolean;
}

/** Lo mejor puntuado primero y, a igualdad, lo que antes cierra. */
export const ORDEN_INICIAL: readonly Orden[] = [{ por: "score", desc: true }];

/** Hacia dónde ordena el primer clic: en estas, lo que se busca está arriba del todo. */
const EMPIEZA_DESC: ReadonlySet<ColumnaTabla> = new Set(["importe", "score", "publicacion"]);

/** Los rótulos de cada valor (`SAP`, `Servicios`), que es por lo que se ordena y no por el código. */
export type RotuloValor = (d: Dimension, valor: string) => string;

/**
 * El orden tras pulsar una cabecera: su sentido natural, el contrario y ninguno. Con
 * `sumar` se añade a los que ya hay en vez de sustituirlos.
 */
export function alPulsar(orden: readonly Orden[], por: ColumnaTabla, sumar: boolean): readonly Orden[] {
  const natural = EMPIEZA_DESC.has(por);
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
  return valor === SIN_DATO ? null : rotulo(por, valor);
}

/** Las filas ordenadas. Lo que no trae el dato va siempre al final, se ordene como se ordene. */
export function ordenar(filas: readonly Fila[], orden: readonly Orden[], rotulo: RotuloValor): Fila[] {
  const claves = new Map(filas.map((f) => [f, orden.map((o) => claveDe(f, o.por, rotulo))]));
  const cierre = (f: Fila) => f.medidas.cierre ?? Infinity;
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
    return cierre(a) - cierre(b) || a.id.localeCompare(b.id);
  });
}

// ── Agrupar ──────────────────────────────────────────────────────────────

export const GRUPOS = ["cierre", "tecnologia", "ccaa", "organo", "score", "tipo", "procedimiento"] as const;
export type AgruparPor = (typeof GRUPOS)[number];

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
      };
    });
}

/** «1 licitación», «264 licitaciones». */
export function cuantas(n: number, singular = "licitación", plural = "licitaciones"): string {
  return `${formatNumber(n)} ${n === 1 ? singular : plural}`;
}
