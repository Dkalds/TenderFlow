"use client";

/**
 * Los CPV con más importe: ranking y tabla en una pieza, con la barra de cada
 * uno en su fila. La fila pone o quita ese CPV en el multilínea de arriba.
 */

import { Panel, PanelEmpty, PanelTitle } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { getSeriesColor } from "@/lib/chart-colors";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";

import type { CpvTableRow } from "../_hooks/use-tendencias-cpv-view";

export function TendenciasCpvTabla({
  filas,
  effectiveCpvs,
  onToggle,
  isLoading,
}: {
  filas: CpvTableRow[];
  /** Los que están ahora en el gráfico. */
  effectiveCpvs: Set<string>;
  onToggle: (cpv: string) => void;
  isLoading: boolean;
}) {
  const mayor = Math.max(...filas.map((f) => f.importe), 1);
  return (
    <Panel className="min-w-0">
      <PanelTitle title="CPV con más importe" hint="Pulsa una fila para ponerlo o quitarlo del gráfico" />
      {isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      ) : filas.length > 0 ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10 text-right">N.º</TableHead>
              <TableHead>CPV</TableHead>
              <TableHead className="text-right">Licitaciones</TableHead>
              <TableHead className="text-right">Importe</TableHead>
              <TableHead className="w-2/5 max-md:hidden">
                <span className="sr-only">Importe frente al mayor</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filas.map((row) => {
              const conSerie = row.indice >= 0;
              const enGrafico = conSerie && effectiveCpvs.has(row.cpv);
              const color = conSerie ? getSeriesColor(row.indice) : undefined;
              const nombre = (
                <>
                  {row.label && <span className="block">{row.label}</span>}
                  <span className={cn("block font-mono", row.label && "text-tf-meta text-muted-foreground")}>
                    {row.cpv}
                  </span>
                </>
              );
              return (
                <TableRow
                  key={row.cpv}
                  data-state={enGrafico ? "selected" : undefined}
                  className={cn(conSerie && "cursor-pointer")}
                  onClick={conSerie ? () => onToggle(row.cpv) : undefined}
                >
                  <TableCell numeric className="text-muted-foreground">
                    {row.rank}
                  </TableCell>
                  <TableCell>
                    {conSerie ? (
                      // Sin `onClick` propio: su clic sube a la fila, que es la diana grande.
                      <button
                        type="button"
                        aria-pressed={enGrafico}
                        className="focus-visible:ring-ring flex min-h-6 items-center gap-2 rounded-sm text-left focus-visible:ring-2 focus-visible:outline-none"
                      >
                        <span
                          aria-hidden="true"
                          className="size-2.5 shrink-0 rounded-full border-2"
                          style={{
                            borderColor: color,
                            backgroundColor: enGrafico ? color : undefined,
                          }}
                        />
                        <span>{nombre}</span>
                      </button>
                    ) : (
                      nombre
                    )}
                  </TableCell>
                  <TableCell numeric>{formatNumber(row.count)}</TableCell>
                  <TableCell numeric className="font-medium">
                    {formatCurrency(row.importe)}
                  </TableCell>
                  <TableCell className="max-md:hidden">
                    <div
                      data-slot="barra-importe"
                      aria-hidden="true"
                      className={cn("h-2.5 rounded-r-sm", enGrafico ? "bg-primary" : "bg-primary-ramp-2")}
                      style={{ width: `${(row.importe / mayor) * 100}%` }}
                    />
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : (
        <PanelEmpty
          title="Ningún CPV"
          hint="Ningún CPV con licitaciones en el ámbito actual. Amplía las fechas o quita filtros."
        />
      )}
    </Panel>
  );
}
