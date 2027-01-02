"use client";

import { useEffect, useRef } from "react";
import { registrarEvento, tramoDeFiltros } from "@/lib/analytics";
import type { Estado } from "../_lib/en-plazo/estado";
import { puestos } from "../_lib/en-plazo/filtros";
import { escribirFiltros } from "../_lib/en-plazo/filtros-url";

/**
 * F1.1 — `busqueda_realizada` desde el listado, con cuántos filtros llevaba: ¿se usan, o
 * la gente sigue buscando por texto?
 *
 * Una vez por combinación de filtros con respuesta, no por orden ni por página. Sin ningún
 * filtro no hay búsqueda que medir (es abrir la tabla). Nunca viaja qué filtros: solo
 * cuántos, en tramos (`tramoDeFiltros`). `cuantas`, `null` mientras no se sabe.
 */
export function useBusquedaListado({ filtros, plazo }: Pick<Estado, "filtros" | "plazo">, cuantas: number | null) {
  const ultima = useRef<string | null>(null);
  useEffect(() => {
    const n = puestos(filtros).length;
    if (cuantas == null || n === 0) return;
    const clave = JSON.stringify([plazo, escribirFiltros(filtros)]);
    if (ultima.current === clave) return;
    ultima.current = clave;
    registrarEvento("busqueda_realizada", {
      superficie: "listado",
      con_resultados: cuantas > 0 ? "si" : "no",
      filtros: tramoDeFiltros(n),
    });
  }, [filtros, plazo, cuantas]);
}
