"use client";

/**
 * F4.1 — «Lo que puede entrar»: el valor ponderado de lo abierto, repartido por
 * trimestre.
 *
 * La cifra y el reparto los calcula la API, y sus supuestos van detrás de «Cómo
 * se pondera»: las probabilidades por etapa que usó y cuántas oportunidades
 * quedaron fuera por no tener importe comparable. Sin eso el número no se puede
 * reproducir, y es un número que se lleva a comité.
 *
 * Es el único sitio que pinta el reparto: Dirección lo repetía con el mismo
 * cálculo y hoy enlaza aquí desde su tarjeta. Se queda aquí porque esta vista
 * la ve cualquier miembro del equipo, y Dirección solo un owner o un admin.
 */
import { Panel, PanelTitle } from "@/components/console/panel";
import { PrevisionTrimestral, SupuestosEtapas } from "@/components/pursuits/prevision-trimestral";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { previsionOrdenada, supuestosEtapas } from "@/lib/pipeline-ponderado";
import { formatCompactCurrency, formatNumber } from "@/lib/utils";
import { ponderadoDe } from "../../_lib/en-juego";

/** El desplegable con el que los paneles de esta vista guardan su letra pequeña. */
export const RESUMEN_DETALLE =
  "text-tf-meta text-primary w-fit cursor-pointer font-medium hover:underline max-md:py-2.5";

export function ValorPonderado({ metrics }: { metrics: PursuitMetrics }) {
  const { importe, fuera } = ponderadoDe(metrics);
  // La misma cifra sale en «En juego» sobre todas las abiertas: si aquí es otra, se dice por qué.
  const alcance = [metrics.period_from ? "solo las identificadas en el periodo" : null, fuera].filter(Boolean);
  return (
    <Panel>
      <PanelTitle
        title="Lo que puede entrar"
        actions={
          <span className="tf-tnum font-display text-tf-title text-primary -my-1 font-semibold whitespace-nowrap [[aria-busy=true]_&]:opacity-60">
            {formatCompactCurrency(importe)}
          </span>
        }
      />
      {alcance.length ? (
        <p className="text-tf-meta text-muted-foreground mb-3 first-letter:uppercase">{alcance.join(", ")}</p>
      ) : null}
      <PrevisionTrimestral prevision={previsionOrdenada(metrics)} />
      <details className="mt-4">
        <summary className={RESUMEN_DETALLE}>Cómo se pondera</summary>
        <div className="text-tf-meta text-muted-foreground mt-2 space-y-2">
          <p>
            Importe de cada oportunidad abierta del periodo por la probabilidad de su fase: el precio ofertado si lo hay
            y, si no, el presupuesto sin IVA. Es un supuesto, no una previsión de cobro.
            {metrics.pipeline_sin_importe > 0
              ? ` ${formatNumber(metrics.pipeline_sin_importe)} sin importe comparable no cuentan.`
              : null}
            {metrics.pipeline_plazo_vencido > 0
              ? ` Tampoco ${formatNumber(metrics.pipeline_plazo_vencido)} sin presentar con el plazo ya pasado.`
              : null}
          </p>
          <SupuestosEtapas supuestos={supuestosEtapas(metrics)} />
          <p>El trimestre sale de la fecha prevista de adjudicación y, sin ella, de la fecha límite.</p>
        </div>
      </details>
    </Panel>
  );
}
