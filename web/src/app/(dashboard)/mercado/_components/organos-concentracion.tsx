"use client";

/**
 * Cuánto mercado se llevan los 10 primeros órganos, como waffle: 100 casillas,
 * las llenas en primario. Se lee de un vistazo y conmuta con la medida.
 *
 * Por licitaciones la cifra es la de la API sobre todo el ámbito. Por importe
 * no hay cifra de la API: se calcula sobre la lista recibida —los 50 órganos
 * más activos— y el panel lo dice como parcial en vez de presentarlo como total.
 */

import { Panel, PanelLoading, PanelTitle, StatCell, StatStrip } from "@/components/console/panel";
import { valorOEmpty } from "@/lib/cobertura";
import { cn, EMPTY, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { MetricaOrganos } from "../_hooks/use-organos-view";

const CASILLAS = Array.from({ length: 100 }, (_, i) => i);

export function OrganosConcentracion({
  concentracion,
  metrica,
  nItems,
  totalOrganos,
  importeTotal,
  importeMedio,
  isLoading,
}: {
  concentracion: { pct: number | null; parcial: boolean };
  metrica: MetricaOrganos;
  /** Órganos de la lista recibida: el universo de la cifra parcial. */
  nItems: number;
  totalOrganos: number | null;
  importeTotal: number | null;
  importeMedio: number | null;
  isLoading: boolean;
}) {
  const pct = concentracion.pct;
  const llenas = pct == null ? 0 : Math.max(0, Math.min(100, Math.round(pct)));
  const deQue = metrica === "count" ? "de las licitaciones" : "del importe";
  const restantes = totalOrganos != null && totalOrganos > 10 ? totalOrganos - 10 : null;
  const descripcion =
    pct == null
      ? `Sin cifra de concentración ${deQue} para el ámbito actual.`
      : `Los 10 primeros órganos concentran el ${formatPercent(pct, 0)} ${deQue}${
          concentracion.parcial ? ` entre los ${formatNumber(nItems)} órganos más activos` : ""
        }.`;

  return (
    <Panel className="flex min-w-0 flex-col gap-4">
      <PanelTitle title="Concentración" hint={`Cada casilla es el 1 % ${deQue}`} className="mb-0" />
      {isLoading ? (
        <PanelLoading height={300} />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-4">
            {/* Una imagen con su texto alternativo: la rejilla no es navegable y
                no tiene por qué serlo. */}
            <div role="img" aria-label={descripcion} className="grid w-60 max-w-full grid-cols-10 gap-1">
              {CASILLAS.map((i) => (
                <span key={i} className={cn("aspect-square rounded-sm", i < llenas ? "bg-primary" : "bg-muted")} />
              ))}
            </div>
            <div className="min-w-36 flex-1 space-y-4">
              {/* Por licitaciones, la cifra es el titular de la vista. */}
              {(metrica === "importe" || pct == null) && (
                <div>
                  <p className="tf-tnum font-display text-tf-hero text-primary font-semibold">
                    {valorOEmpty(pct, (v) => formatPercent(v, 0))}
                  </p>
                  <p className="text-tf-meta text-muted-foreground">
                    {pct == null
                      ? "Sin cifra para el ámbito actual"
                      : `${deQue}${concentracion.parcial ? `, entre los ${formatNumber(nItems)} más activos` : ""}`}
                  </p>
                </div>
              )}
              <ul className="text-tf-body space-y-2">
                <li className="flex items-start gap-2">
                  <span aria-hidden="true" className="bg-primary mt-1 size-3 flex-none rounded-sm" />
                  Los 10 primeros órganos
                </li>
                <li className="text-muted-foreground flex items-start gap-2">
                  <span aria-hidden="true" className="bg-muted mt-1 size-3 flex-none rounded-sm" />
                  {restantes != null ? `Los otros ${formatNumber(restantes)}` : "El resto"}
                </li>
              </ul>
            </div>
          </div>
          <StatStrip columns={2} sinMarco className="border-divider mt-auto border-t">
            {/* A media columna de móvil el total se cortaba: una cifra a medias no se lee. */}
            <StatCell
              label="Importe total"
              value={valorOEmpty(importeTotal, formatCurrency)}
              className="max-sm:col-span-2"
            />
            <StatCell
              className="max-sm:col-span-2"
              label="Importe medio"
              value={importeMedio != null ? formatCurrency(importeMedio) : EMPTY}
              hint="Por licitación del ámbito"
            />
          </StatStrip>
        </>
      )}
    </Panel>
  );
}
