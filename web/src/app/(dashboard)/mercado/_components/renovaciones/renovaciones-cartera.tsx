"use client";

import { BarrasRanking } from "@/components/charts/barras-ranking";
import { Panel, PanelEmpty, PanelError, PanelLoading, PanelTitle } from "@/components/console/panel";
import { formatCurrency, formatCompactCurrency } from "@/lib/utils";
import type { Renovaciones } from "../../_hooks/use-renovaciones";

/**
 * Cartera en juego por empresa.
 *
 * El ranking es el del endpoint de resumen —los diez primeros de su lista, ya
 * ordenada en el servidor— y no un `groupBy` de las filas de la tabla. El
 * horizonte se rotula en la cabecera porque el mismo gráfico dice cosas muy
 * distintas a 3 y a 24 meses.
 */
export function RenovacionesCartera({
  meses,
  topCartera,
  isLoading,
  error,
  onRetry,
}: {
  meses: string;
  topCartera: Renovaciones["topCartera"];
  isLoading: boolean;
  error?: unknown;
  onRetry?: () => void;
}) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Cartera en juego por empresa" hint={`Las 10 con más importe que vence en ${meses} meses`} />
      {isLoading ? (
        <PanelLoading height={300} />
      ) : error ? (
        <PanelError variant="inline" title="No se pudo cargar la cartera en juego" error={error} onRetry={onRetry} />
      ) : topCartera.length === 0 ? (
        <PanelEmpty title="Ninguna empresa con contratos que venzan en esta ventana" size="linea" />
      ) : (
        <BarrasRanking
          data={topCartera}
          categoria="empresa"
          valor="importe"
          serie="Importe en juego"
          formato={formatCompactCurrency}
          detalle={(e) => formatCurrency(e.importe)}
          anchoCategoria={150}
        />
      )}
    </Panel>
  );
}
