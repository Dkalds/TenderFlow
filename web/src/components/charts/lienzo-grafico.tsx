"use client";

import type { ReactElement } from "react";
import { ResponsiveContainer } from "recharts";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";

/** Un gráfico de Recharts al ancho de su panel y dentro de su frontera de error. */
export function LienzoGrafico({ alto, children }: { alto: number; children: ReactElement }) {
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={alto}>
        {children}
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
