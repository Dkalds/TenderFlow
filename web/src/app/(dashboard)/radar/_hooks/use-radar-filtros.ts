"use client";

import * as React from "react";
import { parseAsStringLiteral, useQueryState } from "nuqs";
import { PARAMETRO_ALERTAS } from "@/lib/radar-alertas";
import type { SegmentKey } from "./radar-segmentos";

export interface RadarFiltros {
  soloElegibles: boolean;
  setSoloElegibles: (valor: boolean) => void;
  deMisAlertas: boolean;
  setDeMisAlertas: (valor: boolean) => void;
  segment: SegmentKey;
  setSegment: (segment: SegmentKey) => void;
}

/**
 * El segmento y los dos conmutadores que recortan el ranking en el servidor. «De mis alertas»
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
  const deMisAlertas = alertas === "1";

  // Un enlace que lo pone con el Radar ya abierto en otro segmento, donde el
  // filtro no se aplica, no cambiaría nada en pantalla: se vuelve a la bandeja.
  const [segment, setSegment] = React.useState<SegmentKey>("bandeja");
  const [antes, setAntes] = React.useState(deMisAlertas);
  if (antes !== deMisAlertas) {
    setAntes(deMisAlertas);
    if (deMisAlertas) setSegment("bandeja");
  }
  return { soloElegibles, setSoloElegibles, deMisAlertas, setDeMisAlertas, segment, setSegment };
}
