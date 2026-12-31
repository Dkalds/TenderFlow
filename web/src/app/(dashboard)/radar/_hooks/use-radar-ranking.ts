"use client";

import * as React from "react";
import { useRadar } from "@/hooks/use-radar";
import type { SegmentKey } from "./radar-segmentos";

/**
 * Los dos rankings del Radar: el de la Bandeja, sin lo que ya es una
 * oportunidad del equipo, y el de «Todas», que lo deja dentro.
 *
 * El segundo es otra petición y no se lanza hasta entrar en «Todas». Mientras
 * tanto su contador dice lo único cierto: si la Bandeja viene recortada, «Todas»
 * tiene como mínimo las mismas («24+»); si vino entera, no se sabe y va a `null`.
 */
export function useRadarRanking(
  tecnologia: string | null,
  { segment, soloElegibles, deMisAlertas }: { segment: SegmentKey; soloElegibles: boolean; deMisAlertas: boolean },
) {
  const bandeja = useRadar(tecnologia, soloElegibles, deMisAlertas);
  const [todasVista, setTodasVista] = React.useState(false);
  if (segment === "todas" && !todasVista) setTodasVista(true);

  const recortada = bandeja.data != null && bandeja.data.total > bandeja.data.items.length;
  const entera = bandeja.data != null && !recortada;
  // «De mis alertas» ya no trae las que tienen oportunidad: las dos bandejas son la misma lista.
  // Con la Bandeja entera se mantiene viva tras visitarla, para que su contador no se quede viejo.
  const pedirTodas = !deMisAlertas && (segment === "todas" || (todasVista && entera));
  const todas = useRadar(tecnologia, soloElegibles, false, { conOportunidad: true, enabled: pedirTodas });

  const deTodas = pedirTodas ? todas.data : deMisAlertas || recortada ? bandeja.data : undefined;
  return {
    /** Lo que ordena la Bandeja, para contarla. */
    bandeja,
    /** El ranking de la vista activa: sus filas, su error y su total. */
    vista: segment === "todas" && !deMisAlertas ? todas : bandeja,
    totalTodas: deTodas?.items.length ?? null,
    /** Qué contadores llevan «+»: el ranking tiene más señales que las cargadas. */
    recortadas: { bandeja: recortada, todas: deTodas != null && deTodas.total > deTodas.items.length },
  };
}
