/** Con qué se abre la lista según lo que enseñe: las columnas que caben en 1280 px. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import type { Columna } from "./catalogo";
import type { Orden } from "./orden";

interface DeEntrada {
  columnas: readonly Columna[];
  /** Con la ficha al lado no caben más. */
  conFicha: readonly Columna[];
  orden: readonly Orden[];
}

export const DE_ENTRADA: Readonly<Record<Plazo, DeEntrada>> = {
  abiertas: {
    columnas: ["tecnologia", "ccaa", "importe", "cierre", "score"],
    conFicha: ["importe", "cierre", "score"],
    // Lo mejor puntuado primero y, a igualdad, lo que antes cierra.
    orden: [{ por: "score", desc: true }],
  },
  cerradas: {
    columnas: ["tecnologia", "importe", "cierre", "adjudicatario", "adjudicado"],
    conFicha: ["cierre", "adjudicatario"],
    orden: [{ por: "cierre", desc: true }],
  },
  todas: {
    columnas: ["tecnologia", "importe", "publicacion", "cierre", "estado"],
    conFicha: ["importe", "cierre", "estado"],
    orden: [{ por: "publicacion", desc: true }],
  },
};
