"use client";

/**
 * Los dos rankings en uno: el nombre en el centro, las licitaciones crecen hacia
 * la izquierda y el importe hacia la derecha, cada ala a escala de su máximo.
 * La asimetría de las alas es el dato: un órgano con el ala derecha más larga
 * compra pocos contratos pero grandes.
 *
 * Es una tabla, y el destino del clic es un botón real en la celda del nombre:
 * el teclado y el lector de pantalla recorren aquí lo que el mapa sólo ofrece
 * al ratón. El `onClick` del `<tr>` se queda como atajo sobre el resto de la fila.
 */

import { Panel, PanelTitle, Segmented } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Pista } from "@/components/ui/pista";
import { CHART_SERIES, SERIES_SOBRIAS } from "@/lib/chart-colors";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";

import { FILAS_MARIPOSA, type FilaMariposa, type MetricaOrganos } from "../_hooks/use-organos-view";
import { OPCIONES_METRICA } from "./organos-cabecera";

/** Un ala de la mariposa: un SVG sin estilo en línea, con el ancho en el propio `rect`. */
function Ala({ pct, lado, color }: { pct: number; lado: "izquierda" | "derecha"; color: string }) {
  const ancho = Math.max(0, Math.min(100, pct));
  return (
    <svg aria-hidden="true" className="h-2.5 w-full" viewBox="0 0 100 10" preserveAspectRatio="none">
      <rect x={lado === "izquierda" ? 100 - ancho : 0} y="0" width={ancho} height="10" fill={color} />
    </svg>
  );
}

export function OrganosMariposa({
  filas,
  metrica,
  onMetricaChange,
  totalOrganos,
  filtrado,
  isLoading,
  onOrganoClick,
}: {
  filas: FilaMariposa[];
  metrica: MetricaOrganos;
  onMetricaChange: (metrica: MetricaOrganos) => void;
  totalOrganos: number | null;
  filtrado: boolean;
  isLoading: boolean;
  onOrganoClick: (organo: string) => void;
}) {
  const ordenTxt = metrica === "count" ? "licitaciones" : "importe";
  return (
    <Panel>
      <PanelTitle
        title={`Los ${FILAS_MARIPOSA} primeros, por las dos medidas`}
        hint={`ordenado por ${ordenTxt}`}
        actions={
          <>
            {filtrado && (
              <Badge variant="neutral" size="sm">
                Filtrado
              </Badge>
            )}
            <Segmented
              value={metrica}
              onChange={onMetricaChange}
              options={OPCIONES_METRICA}
              aria-label="Ordenar por"
              size="xs"
            />
          </>
        }
      />
      {isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      ) : (
        // En el móvil cada cifra va sobre su ala: en línea, las alas no caben y la mariposa se corta.
        <Table className="max-md:table-fixed">
          <TableHeader>
            <TableRow>
              <TableHead className="w-[30%] text-right">
                <span className="inline-flex items-center gap-1.5">
                  <svg aria-hidden="true" className="h-2 w-2" viewBox="0 0 8 8">
                    <rect width="8" height="8" rx="2" fill={CHART_SERIES[0]} />
                  </svg>
                  Licitaciones
                </span>
              </TableHead>
              <TableHead className="w-[40%] text-center max-md:w-[36%]">Órgano</TableHead>
              {/* En el móvil, algo más ancha que la otra ala: nueve cifras no cabían. */}
              <TableHead className="w-[30%] max-md:w-[34%]">
                <span className="inline-flex items-center gap-1.5">
                  <svg aria-hidden="true" className="h-2 w-2" viewBox="0 0 8 8">
                    <rect width="8" height="8" rx="2" fill={SERIES_SOBRIAS[2]} />
                  </svg>
                  Importe
                </span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filas.map((fila, idx) => (
              <TableRow
                key={fila.organo}
                className={cn("cursor-pointer", fila.seleccionado && "bg-primary-selected")}
                onClick={(e) => {
                  // El foco va al botón de la fila: es adonde vuelve al cerrar el perfil.
                  e.currentTarget.querySelector("button")?.focus({ preventScroll: true });
                  onOrganoClick(fila.organo);
                }}
              >
                <TableCell>
                  <div className="flex items-center gap-2 max-md:flex-col max-md:items-end max-md:gap-1">
                    <span className="tf-tnum text-tf-meta w-12 shrink-0 text-right font-semibold">
                      {formatNumber(fila.count)}
                    </span>
                    <Ala pct={fila.pctCount} lado="izquierda" color={CHART_SERIES[0]} />
                  </div>
                </TableCell>
                <TableCell className="max-w-xs max-md:px-0">
                  <div className="flex items-center justify-center gap-2">
                    <span
                      className={cn(
                        "tf-tnum text-tf-meta w-5 shrink-0 text-right font-semibold",
                        fila.seleccionado ? "text-primary" : "text-muted-foreground",
                      )}
                    >
                      {idx + 1}
                    </span>
                    <Pista contenido={fila.organo}>
                      <button
                        type="button"
                        className="hover:text-primary block max-w-full min-w-0 cursor-pointer truncate text-left transition-colors max-md:text-balance max-md:whitespace-normal"
                        onClick={(e) => {
                          // Sin esto el clic sube al `<tr>` y el handler corre
                          // dos veces por pulsación. Safari no enfoca el botón
                          // que se pulsa, así que se le da el foco aquí.
                          e.stopPropagation();
                          e.currentTarget.focus({ preventScroll: true });
                          onOrganoClick(fila.organo);
                        }}
                      >
                        {fila.organo}
                      </button>
                    </Pista>
                  </div>
                </TableCell>
                <TableCell className="max-md:pr-0">
                  <div className="flex items-center gap-2 max-md:flex-col-reverse max-md:items-start max-md:gap-1">
                    <Ala pct={fila.pctImporte} lado="derecha" color={SERIES_SOBRIAS[2]} />
                    <span className="tf-tnum text-tf-meta min-w-24 shrink-0 font-semibold whitespace-nowrap max-md:min-w-0">
                      {formatCurrency(fila.importe)}
                    </span>
                  </div>
                </TableCell>
              </TableRow>
            ))}
            {filas.length === 0 && (
              <TableRow>
                <TableCell colSpan={3} className="text-muted-foreground py-8 text-center">
                  Ningún órgano coincide con la búsqueda en el ámbito actual.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      )}
      {!isLoading && filas.length > 0 && (
        <p className="border-divider text-tf-meta text-muted-foreground mt-3 border-t pt-2.5">
          {totalOrganos != null && totalOrganos > filas.length
            ? `${formatNumber(filas.length)} de ${formatNumber(totalOrganos)} órganos. `
            : ""}
          Un órgano con el ala derecha más larga que la izquierda compra pocos contratos pero grandes.
        </p>
      )}
    </Panel>
  );
}
