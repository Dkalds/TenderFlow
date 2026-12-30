"use client";

import * as React from "react";
import { parseAsStringLiteral, useQueryState } from "nuqs";
import { PARAMETRO_ALERTAS } from "@/lib/radar-alertas";

export interface RadarFiltros {
  soloElegibles: boolean;
  setSoloElegibles: (valor: boolean) => void;
  deMisAlertas: boolean;
  setDeMisAlertas: (valor: boolean) => void;
}

/**
 * Los dos conmutadores que recortan el ranking en el servidor. «De mis alertas»
 * vive en la URL porque la campana, la Agenda, Mi Watchlist y el correo enlazan
 * al Radar con él puesto.
 */
export function useRadarFiltros(): RadarFiltros {
  const [soloElegibles, setSoloElegibles] = React.useState(false);
  const [alertas, setAlertas] = useQueryState(
    PARAMETRO_ALERTAS,
    parseAsStringLiteral(["1"] as const).withOptions({ history: "replace", shallow: true }),
  );
  const setDeMisAlertas = React.useCallback((valor: boolean) => void setAlertas(valor ? "1" : null), [setAlertas]);
  return { soloElegibles, setSoloElegibles, deMisAlertas: alertas === "1", setDeMisAlertas };
}
