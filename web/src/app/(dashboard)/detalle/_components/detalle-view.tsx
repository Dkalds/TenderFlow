"use client";

import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import { pideHistorico } from "@/lib/modo-licitaciones";

// Cada cara se descarga cuando toca: quien entra a lo que está en plazo no paga la del histórico.
const DetalleHistorico = dynamic(() => import("./detalle-historico").then((modulo) => modulo.DetalleHistorico));
const EnPlazoView = dynamic(() => import("./en-plazo-view").then((modulo) => modulo.EnPlazoView));

/**
 * Licitaciones: lo que está en plazo o, si la URL lo pide, el histórico entero. Lo dice
 * la URL y no un estado, para que un enlace abra lo mismo que se veía.
 */
export function DetalleView() {
  const search = useSearchParams();
  return pideHistorico((param) => search.get(param)) ? <DetalleHistorico /> : <EnPlazoView />;
}
