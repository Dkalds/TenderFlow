"use client";

import * as React from "react";
import { parseAsBoolean, parseAsStringLiteral, useQueryState } from "nuqs";
import { PARAMETRO_ALERTAS, PARAMETRO_PARA_TI } from "@/lib/radar-alertas";
import { SEGMENTS, SORTS, type SegmentKey, type SortKey } from "./radar-segmentos";
import { useEstadoRecordado } from "./use-estado-recordado";

export interface RadarFiltros {
  soloElegibles: boolean;
  setSoloElegibles: (valor: boolean) => void;
  deMisAlertas: boolean;
  setDeMisAlertas: (valor: boolean) => void;
  paraTi: boolean;
  setParaTi: (valor: boolean) => void;
  segment: SegmentKey;
  setSegment: (segment: SegmentKey) => void;
  sort: SortKey;
  setSort: (sort: SortKey) => void;
}

const ELEGIBLES = parseAsBoolean.withDefault(false);
const BANDEJA = parseAsStringLiteral(SEGMENTS.map((s) => s.key)).withDefault("bandeja");
const ORDEN = parseAsStringLiteral(SORTS.map((s) => s.key)).withDefault("score");
const PUESTO = parseAsStringLiteral(["1"] as const).withOptions({ history: "replace", shallow: true });

function useConmutadorDeEnlace(parametro: string): [boolean, (valor: boolean) => void] {
  const [valor, setValor] = useQueryState(parametro, PUESTO);
  const poner = React.useCallback((puesto: boolean) => void setValor(puesto ? "1" : null), [setValor]);
  return [valor === "1", poner];
}

/**
 * El segmento, el orden y los conmutadores que recortan el ranking en el
 * servidor. «De mis alertas» y «Para ti» se leen de la URL en vivo porque la
 * campana, la Agenda, Mi Watchlist, Mi perfil y el correo enlazan al Radar con
 * ellos puestos; los demás solo se recuerdan en ella para la vuelta.
 */
export function useRadarFiltros(): RadarFiltros {
  const [soloElegibles, setSoloElegibles] = useEstadoRecordado("elegibles", ELEGIBLES);
  const [sort, setSort] = useEstadoRecordado<SortKey>("orden", ORDEN);
  const [deMisAlertas, setDeMisAlertas] = useConmutadorDeEnlace(PARAMETRO_ALERTAS);
  const [paraTi, setParaTi] = useConmutadorDeEnlace(PARAMETRO_PARA_TI);

  // Un enlace que pone uno con el Radar ya abierto en otro segmento, donde el
  // filtro no se aplica, no cambiaría nada en pantalla: se vuelve a la bandeja.
  const [segment, setSegment] = useEstadoRecordado<SegmentKey>("bandeja", BANDEJA);
  const [antes, setAntes] = React.useState({ deMisAlertas, paraTi });
  if (antes.deMisAlertas !== deMisAlertas || antes.paraTi !== paraTi) {
    setAntes({ deMisAlertas, paraTi });
    if ((deMisAlertas && !antes.deMisAlertas) || (paraTi && !antes.paraTi)) setSegment("bandeja");
  }
  return {
    soloElegibles,
    setSoloElegibles,
    deMisAlertas,
    setDeMisAlertas,
    paraTi,
    setParaTi,
    segment,
    setSegment,
    sort,
    setSort,
  };
}
