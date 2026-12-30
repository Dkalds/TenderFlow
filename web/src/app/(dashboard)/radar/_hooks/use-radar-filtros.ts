"use client";

import * as React from "react";
import { parseAsBoolean, parseAsStringLiteral, useQueryState } from "nuqs";
import { PARAMETRO_ALERTAS } from "@/lib/radar-alertas";
import { SEGMENTS, SORTS, type SegmentKey, type SortKey } from "./radar-segmentos";
import { useEstadoRecordado } from "./use-estado-recordado";

export interface RadarFiltros {
  soloElegibles: boolean;
  setSoloElegibles: (valor: boolean) => void;
  deMisAlertas: boolean;
  setDeMisAlertas: (valor: boolean) => void;
  segment: SegmentKey;
  setSegment: (segment: SegmentKey) => void;
  sort: SortKey;
  setSort: (sort: SortKey) => void;
}

const ELEGIBLES = parseAsBoolean.withDefault(false);
const BANDEJA = parseAsStringLiteral(SEGMENTS.map((s) => s.key)).withDefault("bandeja");
const ORDEN = parseAsStringLiteral(SORTS.map((s) => s.key)).withDefault("score");

/**
 * El segmento, el orden y los dos conmutadores que recortan el ranking en el
 * servidor. «De mis alertas» se lee de la URL en vivo porque la campana, la
 * Agenda, Mi Watchlist y el correo enlazan al Radar con él puesto; los demás
 * solo se recuerdan en ella para la vuelta.
 */
export function useRadarFiltros(): RadarFiltros {
  const [soloElegibles, setSoloElegibles] = useEstadoRecordado("elegibles", ELEGIBLES);
  const [sort, setSort] = useEstadoRecordado<SortKey>("orden", ORDEN);
  const [alertas, setAlertas] = useQueryState(
    PARAMETRO_ALERTAS,
    parseAsStringLiteral(["1"] as const).withOptions({ history: "replace", shallow: true }),
  );
  const setDeMisAlertas = React.useCallback((valor: boolean) => void setAlertas(valor ? "1" : null), [setAlertas]);
  const deMisAlertas = alertas === "1";

  // Un enlace que lo pone con el Radar ya abierto en otro segmento, donde el
  // filtro no se aplica, no cambiaría nada en pantalla: se vuelve a la bandeja.
  const [segment, setSegment] = useEstadoRecordado<SegmentKey>("bandeja", BANDEJA);
  const [antes, setAntes] = React.useState(deMisAlertas);
  if (antes !== deMisAlertas) {
    setAntes(deMisAlertas);
    if (deMisAlertas) setSegment("bandeja");
  }
  return { soloElegibles, setSoloElegibles, deMisAlertas, setDeMisAlertas, segment, setSegment, sort, setSort };
}
