"use client";

import * as React from "react";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { usePriceScenarios } from "@/hooks/use-price-scenarios";
import { usePursuitCostes } from "@/hooks/use-pursuit-costes";
import type { Pursuit } from "@/hooks/use-pursuits";
import { mismoPrecio, paradasDe, presupuestoDe, type Parada } from "../_lib/precio";

/**
 * Los precios de la oportunidad y cuál se está mirando. El dibujo, la frase, la
 * tabla y la composición leen de aquí: si cambia la muestra, cambian los cuatro.
 */
export function usePrecio(pursuit: Pursuit) {
  const [mirado, setMirado] = React.useState<number | null>(null);
  const [acotado, setAcotado] = React.useState(false);
  const competencia = useCompetenciaEsperada(pursuit.licitacion_id).data;
  const esperadas = competencia?.ofertas.estimacion ?? null;
  // Con número y sin id, la publicación dejó de traer ese lote. El precio del
  // expediente entero sería el de otra cosa: no se pide.
  const loteRetirado = pursuit.lote_id == null && pursuit.lote_numero != null;
  const escenarios = usePriceScenarios(pursuit.licitacion_id, pursuit.lote_id ?? null, {
    enabled: !loteRetirado,
    competencia: acotado ? esperadas : null,
  });
  const costes = usePursuitCostes(pursuit.id);

  const paradas = paradasDe({ oferta: pursuit.offer_price_eur, coste: costes.data, escenarios: escenarios.data });
  const de = (origen: Parada["origenes"][number]) => paradas.find(({ origenes }) => origenes.includes(origen));
  const parada =
    (mirado != null ? paradas.find(({ precio_eur }) => mismoPrecio(precio_eur, mirado)) : undefined) ??
    de("oferta_prevista") ??
    de("central") ??
    paradas[0];
  const datos = escenarios.data;

  return {
    competencia,
    costes,
    escenarios,
    loteRetirado,
    paradas,
    parada,
    elegir: (nueva: Parada) => setMirado(nueva.precio_eur),
    de,
    presupuesto: presupuestoDe(costes.data, datos),
    // Con una muestra que la propia API da por corta no se compara ni se dibuja.
    distribucion: datos && datos.sample_quality !== "insuficiente" ? (datos.distribution ?? null) : null,
    cargando: costes.isPending || (escenarios.isPending && !loteRetirado),
    fallo: costes.isLoadingError || escenarios.isLoadingError,
    acotar: { esperadas, puesto: acotado, cambiar: () => setAcotado((actual) => !actual) },
  };
}

export type Precio = ReturnType<typeof usePrecio>;
