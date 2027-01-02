"use client";

/** Lo que el campo de filtrar escribiendo sabe de la lista: qué nombres hay y cuántas quedarían. */
import { useMemo } from "react";
import { useDebounce } from "@/hooks/use-debounce";
import { useMetaFilters, type MetaFilters } from "@/hooks/use-meta-filters";
import { aplica, DIMENSION } from "../_lib/en-plazo/catalogo";
import { DIMENSIONES, pasa, SIN_DATO, type Dimension, type Filtros } from "../_lib/en-plazo/filtros";
import { terminosDe, type Termino } from "../_lib/en-plazo/terminos";
import { useCasan } from "./use-en-plazo";
import type { Mesa } from "./use-mesa";

/** Lo que se puede pedir aunque hoy no haya ninguna: «negociado» no es un texto que buscar, es un filtro a cero. */
const DEL_CATALOGO: Partial<Record<Dimension, (meta: MetaFilters) => readonly string[]>> = {
  ccaa: (meta) => meta.ccaa,
  provincia: (meta) => (meta.provincia ?? []).map(({ nombre }) => nombre),
  tipo: (meta) => (meta.tipo_contrato ?? []).map(({ codigo }) => codigo),
  procedimiento: (meta) => (meta.procedimiento ?? []).map(({ codigo }) => codigo),
};

export const claveDe = ({ d, valor }: { d: Dimension; valor: string }) => `${d}:${valor}`;

/** Los nombres que entiende el campo y cuántas de las licitaciones que se enseñan hay de cada uno. */
export function useTerminos({ todas, rotulo, comunidadDe, estado: { plazo } }: Mesa) {
  const meta = useMetaFilters().data;
  return useMemo(() => {
    const peso = new Map<string, number>();
    const terminos = DIMENSIONES.filter((d) => DIMENSION[d].seEscribe && aplica(d, plazo)).flatMap((d): Termino[] => {
      const suyos = new Map<string, number>();
      for (const fila of todas) for (const valor of fila.valores[d]) suyos.set(valor, (suyos.get(valor) ?? 0) + 1);
      for (const [valor, n] of suyos) peso.set(claveDe({ d, valor }), n);
      const valores = new Set([...((meta && DEL_CATALOGO[d]?.(meta)) ?? []), ...suyos.keys()]);
      valores.delete(SIN_DATO);
      // «Madrid» es la comunidad, que trae también las que no dicen su provincia: dos propuestas iguales sobran.
      if (d === "provincia") for (const [suya, comunidad] of comunidadDe) if (suya === comunidad) valores.delete(suya);
      return terminosDe(
        d,
        [...valores].map((valor) => ({ valor, nombre: rotulo(d, valor) })),
      );
    });
    return { terminos, pesoDe: (termino: Termino) => peso.get(claveDe(termino)) ?? 0 };
  }, [todas, rotulo, comunidadDe, meta, plazo]);
}

/** Con menos letras casa media lista, y no dice nada. */
const MINIMO_TEXTO = 3;

/** Cuántas dejarían estos filtros. El texto lo cuenta el servidor, al dejar de escribir; mientras no se sabe, `null`. */
export function useCuantasDejan({ todas, estado, cargando }: Mesa, filtros: Filtros, activo: boolean): number | null {
  const q = useDebounce(activo ? filtros.q : "", 400);
  const buscable = q.length >= MINIMO_TEXTO;
  const { etiqueta } = filtros;
  // Sin nada nuevo que buscar se pide lo que ya tiene la lista.
  const texto = useCasan({ q: buscable ? q : estado.filtros.q, etiqueta }, estado.plazo);
  const casan = useMemo(() => (texto.data ? new Set(texto.data) : null), [texto.data]);
  return useMemo(() => {
    if (!activo || cargando) return null;
    const busca = Boolean(filtros.q || etiqueta);
    const pedido = filtros.q === (buscable ? q : estado.filtros.q);
    if (busca && (!casan || !pedido || texto.isPlaceholderData)) return null;
    return todas.filter((fila) => (!busca || casan!.has(fila.id)) && pasa(fila, filtros)).length;
  }, [activo, cargando, filtros, etiqueta, buscable, q, estado.filtros.q, casan, texto.isPlaceholderData, todas]);
}
