"use client";

import { StatCell, StatStrip } from "@/components/console/panel";
import { formatCurrency, formatNumber, formatPercent } from "@/lib/utils";
import type { Renovaciones } from "../../_hooks/use-renovaciones";

/**
 * Los totales de la ventana que no dice ya el titular (contratos e importe).
 *
 * Vienen del endpoint de resumen, calculados sobre el dataset completo, y no de
 * la página de filas que alimenta la tabla: sumar aquí las 200 filas servidas
 * daría un número más pequeño y con pinta de total (ADR-014 §2). Tampoco salen
 * del cruce con tu cartera, que es una marca por fila y no un agregado.
 *
 * Mientras el resumen no ha llegado se pinta «…», no un cero: un cero es una
 * respuesta, y aquí todavía no hay ninguna.
 */
export function RenovacionesKpis({ totales }: { totales: Renovaciones["totales"] }) {
  return (
    <StatStrip columns={2}>
      <StatCell
        destacado
        label="Importe en alto riesgo"
        value={totales ? formatCurrency(totales.importe_alto_riesgo) : "…"}
        hint={totales ? `Riesgo de cambio ≥ ${formatPercent(totales.riesgo_alto * 100, 0)}` : "Riesgo de cambio alto"}
      />
      <StatCell
        label="Oportunidades calientes"
        value={totales ? formatNumber(totales.calientes) : "…"}
        hint="Alto riesgo y ≤ 30 días"
      />
    </StatStrip>
  );
}
