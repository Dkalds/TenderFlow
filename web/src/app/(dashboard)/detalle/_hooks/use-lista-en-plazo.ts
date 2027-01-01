"use client";

import { useMemo, useState } from "react";
import { filasDe } from "../_lib/en-plazo/estado";
import { pasa, type Fila } from "../_lib/en-plazo/filtros";
import { agrupar, type Grupo } from "../_lib/en-plazo/grupos";
import { ordenar } from "../_lib/en-plazo/orden";
import type { Mesa } from "./use-mesa";

/** De cincuenta en cincuenta: caben en un par de pantallas y la tabla responde al arrastrar. */
export const PAGINA = 50;
/** Al abrir un grupo, sus primeras: el resto se pide. */
const POR_GRUPO = 5;

export interface TramoDeLista {
  /** `null` sin agrupar: la lista es un solo tramo. */
  grupo: Grupo | null;
  plegado: boolean;
  filas: readonly Fila[];
  /** Cuántas del tramo no se enseñan. */
  quedan: number;
  /** Posición de su primera fila entre todas las visibles. */
  desde: number;
}

export interface ListaEnPlazo {
  /** Todas las que pasan los filtros, en su orden. */
  filtradas: readonly Fila[];
  tramos: readonly TramoDeLista[];
  /** Las que están en pantalla, de arriba abajo. Agrupada por tecnología, una puede salir dos veces. */
  visibles: readonly Fila[];
  /** Cuántos grupos no se enseñan. */
  masGrupos: number;
  /** Otra página de la lista (agrupada, de grupos) o, con su clave, de las filas de uno. */
  verMas: (grupo?: string) => void;
  plegar: (grupo: string, plegado: boolean) => void;
  plegarTodos: (plegado: boolean) => void;
}

/** De las licitaciones del plazo a lo que se pinta: filtradas, ordenadas, en grupos y por páginas. */
export function useListaEnPlazo({ filas, filtros, estado, rotulo, hoy }: Mesa): ListaEnPlazo {
  const { plazo, orden, grupo: por } = estado;
  const filtradas = useMemo(
    () =>
      ordenar(
        filas.filter((fila) => pasa(fila, filtros)),
        orden,
        rotulo,
        plazo,
      ),
    [filas, filtros, orden, rotulo, plazo],
  );

  const [paginas, setPaginas] = useState(1);
  /** Cuántas filas enseña cada grupo que se ha tocado; cero, plegado. */
  const [grupos, setGrupos] = useState<Readonly<Record<string, number>>>({});
  // Otra vista empieza por arriba. Ajuste durante el render, sin pintar antes la página de la anterior.
  const vista = filasDe(estado);
  const [vistaDePaginas, setVistaDePaginas] = useState(vista);
  if (vistaDePaginas !== vista) {
    setVistaDePaginas(vista);
    setPaginas(1);
    setGrupos({});
  }

  const agrupadas = useMemo(
    () => (por ? agrupar(filtradas, por, hoy, rotulo, plazo) : null),
    [por, filtradas, hoy, rotulo, plazo],
  );
  const { tramos, visibles } = useMemo(() => {
    if (!agrupadas) {
      const caben = filtradas.slice(0, paginas * PAGINA);
      const unico = { grupo: null, plegado: false, filas: caben, quedan: filtradas.length - caben.length, desde: 0 };
      return { tramos: [unico], visibles: caben };
    }
    let desde = 0;
    const partidos = agrupadas.slice(0, paginas * PAGINA).map((grupo, i): TramoDeLista => {
      // De entrada solo está abierto el primero: lo que se compara son los grupos, y así caben en una pantalla.
      const tope = grupos[grupo.clave] ?? (i === 0 ? POR_GRUPO : 0);
      const plegado = tope === 0;
      // Por una o dos que faltan no se pone un botón: ocupa lo mismo.
      const caben = plegado ? [] : grupo.filas.slice(0, grupo.filas.length <= tope + 2 ? undefined : tope);
      const tramo = { grupo, plegado, filas: caben, quedan: grupo.filas.length - caben.length, desde };
      desde += caben.length;
      return tramo;
    });
    return { tramos: partidos, visibles: partidos.flatMap((tramo) => tramo.filas) };
  }, [agrupadas, filtradas, paginas, grupos]);

  return {
    filtradas,
    tramos,
    visibles,
    masGrupos: Math.max(0, (agrupadas?.length ?? 0) - tramos.length),
    verMas: (grupo) => {
      if (grupo == null) setPaginas((n) => n + 1);
      else setGrupos((previos) => ({ ...previos, [grupo]: (previos[grupo] ?? POR_GRUPO) + PAGINA }));
    },
    plegar: (grupo, plegado) => setGrupos((previos) => ({ ...previos, [grupo]: plegado ? 0 : POR_GRUPO })),
    plegarTodos: (plegado) =>
      setGrupos(
        Object.fromEntries(
          tramos.flatMap(({ grupo }) => (grupo ? [[grupo.clave, plegado ? 0 : POR_GRUPO] as const] : [])),
        ),
      ),
  };
}
