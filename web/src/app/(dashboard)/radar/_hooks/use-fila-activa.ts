"use client";

import * as React from "react";
import { parseAsString } from "nuqs";
import type { RadarTender } from "@/hooks/use-radar";
import { useEstadoRecordado } from "./use-estado-recordado";

export interface FilaActiva {
  active: RadarTender | undefined;
  activeIndex: number;
  setSelected: React.Dispatch<React.SetStateAction<number>>;
}

const FILA = parseAsString.withDefault("");

/**
 * La fila seleccionada del Radar. Se guarda por id, y no solo por índice,
 * porque la lista se reordena y se refresca; si la fila sale de ella, la activa
 * es la que ocupa su sitio. La primera no se guarda: es la de por defecto.
 *
 * La URL no se escribe mientras la lista carga, ni si la fila salió porque se abrió
 * como oportunidad (`abiertos`): se está yendo a ella y cancelaría esa navegación.
 */
export function useFilaActiva(rows: RadarTender[], cargando: boolean, abiertos: readonly string[]): FilaActiva {
  const [fila, setFila] = useEstadoRecordado("fila", FILA);
  const [indice, setIndice] = React.useState(0);

  const encontrada = fila ? rows.findIndex((tender) => tender.id_externo === fila) : -1;
  const activeIndex = encontrada >= 0 ? encontrada : Math.min(indice, Math.max(0, rows.length - 1));
  const active: RadarTender | undefined = rows[activeIndex];

  if (encontrada >= 0 && encontrada !== indice) setIndice(encontrada);
  if (fila && encontrada < 0 && active && !cargando && !abiertos.includes(fila)) setFila(active.id_externo);

  const setSelected = React.useCallback(
    (siguiente: React.SetStateAction<number>) => {
      const index = typeof siguiente === "function" ? siguiente(activeIndex) : siguiente;
      setIndice(index);
      setFila(index > 0 ? (rows[index]?.id_externo ?? "") : "");
    },
    [activeIndex, rows, setFila],
  );

  return { active, activeIndex, setSelected };
}
