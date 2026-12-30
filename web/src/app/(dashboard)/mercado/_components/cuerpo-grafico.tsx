"use client";

import type { ReactNode } from "react";

import { type AltoEsqueleto, PanelEmpty, PanelLoading } from "@/components/console/panel";

/** El cuerpo de un panel con gráfico: esqueleto, vacío o gráfico, siempre al mismo alto. */
export function CuerpoGrafico({
  alto,
  isLoading,
  vacio,
  titulo,
  hint,
  children,
}: {
  alto: AltoEsqueleto;
  isLoading: boolean;
  vacio: boolean;
  /** Título y pista del estado vacío. */
  titulo: string;
  hint: string;
  children: ReactNode;
}) {
  if (isLoading) return <PanelLoading height={alto} />;
  if (vacio) return <PanelEmpty title={titulo} hint={hint} height={alto} />;
  return children;
}
