"use client";

import { useMemo, useState } from "react";
import { consultaDe } from "../_lib/en-plazo/estado";
import { pasa, type Fila } from "../_lib/en-plazo/filtros";
import { agrupar, ordenar, type Grupo } from "../_lib/en-plazo/orden";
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
  /** Enseña más de la lista o, con su clave, el grupo entero. */
  verMas: (grupo?: string) => void;
  plegar: (grupo: string, plegado: boolean) => void;
  plegarTodos: (plegado: boolean) => void;
}

/** De las licitaciones en plazo a lo que se pinta: filtradas, ordenadas, en grupos y por páginas. */
export function useListaEnPlazo({ filas, filtros, estado, rotulo, hoy }: Mesa): ListaEnPlazo {
  const { orden, grupo: por } = estado;
  const filtradas = useMemo(
    () =>
      ordenar(
        filas.filter((fila) => pasa(fila, filtros)),
        orden,
        rotulo,
      ),
    [filas, filtros, orden, rotulo],
  );

  const [paginas, setPaginas] = useState(1);
  // De entrada solo está abierto el primero: lo que se compara son los grupos, y así caben en una pantalla.
  const [grupos, setGrupos] = useState<Readonly<Record<string, "plegado" | "abierto" | "entero">>>({});
  // Otra vista empieza por arriba. Ajuste durante el render, sin pintar antes la página de la anterior.
  const vista = consultaDe(estado);
  const [vistaDePaginas, setVistaDePaginas] = useState(vista);
  if (vistaDePaginas !== vista) {
    setVistaDePaginas(vista);
    setPaginas(1);
    setGrupos({});
  }

  const { tramos, visibles } = useMemo(() => {
    if (!por) {
      const caben = filtradas.slice(0, paginas * PAGINA);
      const unico = { grupo: null, plegado: false, filas: caben, quedan: filtradas.length - caben.length, desde: 0 };
      return { tramos: [unico], visibles: caben };
    }
    let desde = 0;
    const partidos = agrupar(filtradas, por, hoy, rotulo).map((grupo, i): TramoDeLista => {
      const como = grupos[grupo.clave] ?? (i === 0 ? "abierto" : "plegado");
      const plegado = como === "plegado";
      // Por una o dos que faltan no se pone un botón: ocupa lo mismo.
      const entero = como === "entero" || grupo.filas.length <= POR_GRUPO + 2;
      const caben = plegado ? [] : entero ? grupo.filas : grupo.filas.slice(0, POR_GRUPO);
      const tramo = { grupo, plegado, filas: caben, quedan: grupo.filas.length - caben.length, desde };
      desde += caben.length;
      return tramo;
    });
    return { tramos: partidos, visibles: partidos.flatMap((tramo) => tramo.filas) };
  }, [por, filtradas, paginas, grupos, hoy, rotulo]);

  return {
    filtradas,
    tramos,
    visibles,
    verMas: (grupo) => {
      if (grupo == null) setPaginas((n) => n + 1);
      else setGrupos((previos) => ({ ...previos, [grupo]: "entero" }));
    },
    plegar: (grupo, plegado) => setGrupos((previos) => ({ ...previos, [grupo]: plegado ? "plegado" : "abierto" })),
    plegarTodos: (plegado) =>
      setGrupos(
        Object.fromEntries(
          tramos.flatMap(({ grupo }) => (grupo ? [[grupo.clave, plegado ? "plegado" : "abierto"] as const] : [])),
        ),
      ),
  };
}
