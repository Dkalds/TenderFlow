/** La geometría del mural: una celda por página de pliego, en columnas, con las que dicen lo buscado. */

import type { Schemas } from "@/lib/api-types";

export type PaginasPliego = Schemas["PaginasPliego"];

/** Cuánto de lo buscado dice una página. */
export type Tono = "nada" | "parte" | "todo";

export interface Celda {
  documento: number;
  pagina: number;
  /** El centro. */
  x: number;
  y: number;
  tono: Tono;
}

export interface Expediente {
  id: string;
  x: number;
  ancho: number;
  paginas: number;
  /** Las que lo dicen todo. */
  conTodo: number;
  celdas: Celda[];
}

/** El hueco entre los documentos de un expediente y lo más que se separan dos expedientes. */
const ENTRE_DOCUMENTOS = 9;
const ENTRE_EXPEDIENTES = { min: 24, max: 90 };
/** Lo que necesita el nombre de debajo. */
const ROTULO = 130;
/** Una página, de ancho respecto a su alto. */
const PROPORCION = 0.73;

const suma = (numeros: readonly number[]) => numeros.reduce((a, b) => a + b, 0);

export const tonoDe = ({ con_todo, con_parte }: PaginasPliego, pagina: number): Tono =>
  con_todo.includes(pagina) ? "todo" : con_parte.includes(pagina) ? "parte" : "nada";

/** Los pliegos uno al lado de otro, con las páginas tan grandes como quepan en `ancho` × `alto`. */
export function ponerMural(
  pliegos: readonly PaginasPliego[],
  { ancho, alto }: { ancho: number; alto: number },
): { celda: { w: number; h: number }; expedientes: Expediente[] } {
  const ids = [...new Set(pliegos.map((p) => p.licitacion_id))];
  const porExpediente = ids.map((id) => pliegos.filter((p) => p.licitacion_id === id));
  for (let filas = 10; ; filas += 2) {
    const h = alto / filas;
    const w = h * PROPORCION;
    const anchos = porExpediente.map(
      (docs) => suma(docs.map((d) => Math.ceil(d.paginas / filas) * w)) + (docs.length - 1) * ENTRE_DOCUMENTOS,
    );
    const sitios = anchos.map((a) => Math.max(a, ROTULO));
    const hueco = (ancho - suma(sitios)) / Math.max(1, ids.length - 1);
    if (hueco < ENTRE_EXPEDIENTES.min && filas < 60) continue;
    let x = 0;
    const expedientes = porExpediente.map((docs, i) => {
      const desde = x;
      const celdas = docs.flatMap((d) => {
        const inicio = x;
        x += Math.ceil(d.paginas / filas) * w + ENTRE_DOCUMENTOS;
        return Array.from({ length: d.paginas }, (_, p) => ({
          documento: d.documento_id,
          pagina: p + 1,
          x: inicio + (Math.floor(p / filas) + 0.5) * w,
          y: ((p % filas) + 0.5) * h,
          tono: tonoDe(d, p + 1),
        }));
      });
      x = desde + sitios[i] + Math.min(hueco, ENTRE_EXPEDIENTES.max);
      return {
        id: ids[i],
        x: desde,
        ancho: sitios[i],
        paginas: suma(docs.map((d) => d.paginas)),
        conTodo: suma(docs.map((d) => d.con_todo.length)),
        celdas,
      };
    });
    return { celda: { w, h }, expedientes };
  }
}

/** Un solo documento, en filas de `columnas`. */
export function ponerTira(pliego: PaginasPliego, columnas: number): Celda[] {
  return Array.from({ length: pliego.paginas }, (_, p) => ({
    documento: pliego.documento_id,
    pagina: p + 1,
    x: (p % columnas) + 0.5,
    y: Math.floor(p / columnas) + 0.5,
    tono: tonoDe(pliego, p + 1),
  }));
}

/** Las celdas de un tono, en un solo trazo. */
export const rectangulos = (celdas: readonly Celda[], tono: Tono, w: number, h: number) =>
  celdas
    .filter((c) => c.tono === tono)
    .map(
      ({ x, y }) =>
        `M${(x - w / 2).toFixed(2)} ${(y - h / 2).toFixed(2)}h${w.toFixed(2)}v${h.toFixed(2)}h-${w.toFixed(2)}z`,
    )
    .join("");
