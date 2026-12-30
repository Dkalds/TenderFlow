"use client";

/**
 * Heatmap Mes × Estado de Tendencias.
 *
 * Cada celda es el cruce REAL que calcula el backend (`GROUP BY mes, estado`
 * en `/analytics/trends`), no el producto de marginales que se pintaba antes
 * con el badge «Estimado» (RFC ux-tendencias #1, ADR-014).
 *
 * Drill-down (RFC #3): cada celda con licitaciones enlaza al listado de ese mes
 * y ese estado, y la cabecera de cada mes al listado del mes entero. Las
 * celdas no son paradas de tabulación (serían meses × estados); las cabeceras
 * sí, y son el camino de teclado.
 */

import { Fragment, useLayoutEffect, useRef } from "react";
import Link from "next/link";

import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { estadoLabel } from "@/lib/estados";
import { useScopedHref } from "@/lib/filters";
import { cn, formatMonth, formatNumber } from "@/lib/utils";

import { mesHref, type HeatmapMesEstado } from "../_hooks/use-tendencias-view";
import { claseCalor, LeyendaCalor } from "./escala-calor";

export function TendenciasHeatmap({
  heatmapData,
  isLoading,
}: {
  heatmapData: HeatmapMesEstado | null;
  isLoading: boolean;
}) {
  const scopedHref = useScopedHref();
  const hayDatos = heatmapData && heatmapData.meses.length > 0 && heatmapData.estados.length > 0;
  const cajaRef = useRef<HTMLDivElement>(null);
  // Los meses van de antiguo a reciente: sin esto la vista se abría por los más viejos.
  useLayoutEffect(() => {
    const caja = cajaRef.current;
    if (caja && !isLoading) caja.scrollLeft = caja.scrollWidth;
  }, [heatmapData, isLoading]);
  return (
    <Panel className="min-w-0">
      <PanelTitle
        title="Por mes y estado"
        className="mb-1"
        actions={!isLoading && hayDatos ? <LeyendaCalor max={heatmapData.maxVal} /> : undefined}
      />
      <p className="text-tf-meta text-muted-foreground mb-3">
        Publicadas cada mes, por su estado actual. Pulsa un mes o una celda para verlas.
      </p>
      {isLoading ? (
        <PanelLoading height={300} />
      ) : hayDatos ? (
        <div
          ref={cajaRef}
          role="region"
          aria-label="Mapa de calor: licitaciones por mes y estado"
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- región con scroll: WCAG 2.1.1 exige que el teclado pueda desplazarla sin recorrer sus enlaces
          tabIndex={0}
          className="relative overflow-x-auto rounded-sm"
        >
          {/* Una sola rejilla para cabecera y filas: con una por fila, los meses
              se iban corriendo respecto a su columna. */}
          <div
            className="grid items-center gap-1"
            style={{
              // Tan ancha como sus columnas: si no, los rótulos fijos se quedan atrás al desplazarla.
              minWidth: `${8.5 + heatmapData.meses.length * 3}rem`,
              gridTemplateColumns: `8.5rem repeat(${heatmapData.meses.length}, minmax(2.75rem, 1fr))`,
            }}
          >
            {/* El anillo del color de la tarjeta tapa los meses que pasan por detrás entre fila y fila. */}
            <div className="bg-card ring-card sticky left-0 z-10 h-full ring-2" />
            {heatmapData.meses.map((mes, i) => (
              <Link
                key={mes}
                href={scopedHref(mesHref(mes))}
                aria-label={`Ver licitaciones publicadas en ${formatMonth(mes, true)}`}
                className="text-tf-meta text-muted-foreground hover:text-foreground focus-visible:ring-ring flex h-9 flex-col items-center justify-end rounded-sm leading-tight transition-colors hover:underline focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
              >
                {/* El año, donde cambia: en cada columna sería ruido. */}
                {(i === 0 || mes.endsWith("-01")) && <span className="text-tf-micro">{mes.slice(0, 4)}</span>}
                <span>{formatMonth(mes)}</span>
              </Link>
            ))}
            {heatmapData.estados.map((estado) => (
              <Fragment key={estado}>
                {/* `col` viaja con el código de la columna, no con la
                    etiqueta: sin traducir, la fila del heatmap se rotula "AGR". */}
                <Pista contenido={estadoLabel(estado)}>
                  <div className="text-tf-meta bg-card ring-card sticky left-0 z-10 truncate pr-2 leading-8 ring-2">
                    {estadoLabel(estado)}
                  </div>
                </Pista>
                {heatmapData.meses.map((mes) => {
                  const value = heatmapData.valores.get(`${mes}|${estado}`) ?? 0;
                  const etiqueta = `${estadoLabel(estado)}, ${formatMonth(mes, true)}: ${formatNumber(value)}`;
                  return (
                    <Pista key={mes} contenido={etiqueta}>
                      <div
                        className={cn(
                          "text-tf-meta tf-tnum h-8 rounded-sm font-medium",
                          claseCalor(value, heatmapData.maxVal),
                        )}
                      >
                        {value > 0 && (
                          <Link
                            href={scopedHref(mesHref(mes, estado))}
                            tabIndex={-1}
                            aria-label={`${etiqueta}. Ver licitaciones`}
                            className="hover:ring-ring flex h-full w-full items-center justify-center rounded-sm hover:ring-2 hover:ring-inset"
                          >
                            {formatNumber(value)}
                          </Link>
                        )}
                      </div>
                    </Pista>
                  );
                })}
              </Fragment>
            ))}
          </div>
        </div>
      ) : (
        <PanelEmpty
          title="Sin licitaciones"
          hint="Ninguna licitación publicada en el ámbito actual. Amplía las fechas o quita filtros."
          height={300}
        />
      )}
    </Panel>
  );
}
