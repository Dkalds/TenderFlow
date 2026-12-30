"use client";

/**
 * El mapa de compradores: cada órgano es un punto (licitaciones × importe,
 * tamaño = importe medio por licitación) y las medianas de los órganos
 * dibujados parten el plano en cuatro perfiles. Es lo que dos rankings
 * separados nunca enseñan: un órgano puede ser el tercero por licitaciones y el
 * primero por importe.
 *
 * Un clic en un punto abre el perfil del órgano. El mismo recorrido existe con
 * teclado en el ranking de debajo, que es una tabla con un botón por órgano.
 */

import dynamic from "next/dynamic";

import { Muestra } from "@/components/console/dibujos";
import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { ALTO_MAPA } from "@/components/charts/alturas";
import { CHART_SERIES } from "@/lib/chart-colors";
import { formatCurrency, formatNumber } from "@/lib/utils";

import type { PuntoMapaOrgano } from "@/components/charts/organos-charts";

const OrganosMapaChart = dynamic(
  () => import("@/components/charts/organos-charts").then((m) => ({ default: m.OrganosMapaChart })),
  { ssr: false, loading: () => <PanelLoading height={ALTO_MAPA} /> },
);

const VACIO = "Ningún órgano con licitaciones en el ámbito actual o con esa búsqueda.";

export function OrganosMapa({
  puntos,
  medianas,
  filtrado,
  isLoading,
  onOrganoClick,
}: {
  puntos: PuntoMapaOrgano[];
  medianas: { count: number | null; importe: number | null };
  /** Hay búsqueda local activa: el panel se marca como filtrado. */
  filtrado: boolean;
  isLoading: boolean;
  onOrganoClick: (organo: string) => void;
}) {
  // La misma condición con la que el gráfico pinta los cuadrantes.
  const conMedianas = medianas.count != null && medianas.importe != null && medianas.count > 0 && medianas.importe > 0;
  // Los ejes son logarítmicos y no tienen cero: un órgano sin importe conocido
  // no se puede situar. Se dice cuántos quedan fuera en vez de esconderlos.
  const dibujables = puntos.filter((p) => p.count > 0 && p.importe > 0);
  const sinImporte = puntos.length - dibujables.length;
  return (
    <Panel className="min-w-0">
      <PanelTitle
        title="Mapa de compradores"
        hint="Licitaciones en horizontal e importe en vertical, en escala logarítmica"
        actions={
          filtrado ? (
            <Badge variant="neutral" size="sm">
              Filtrado
            </Badge>
          ) : null
        }
      />
      {isLoading ? (
        <PanelLoading height={ALTO_MAPA} />
      ) : dibujables.length === 0 ? (
        <PanelEmpty title="Ningún órgano" hint={VACIO} size="sm" />
      ) : (
        <>
          <OrganosMapaChart
            puntos={dibujables}
            medianaCount={medianas.count}
            medianaImporte={medianas.importe}
            onOrganoClick={onOrganoClick}
          />
          <ul className="text-tf-micro text-muted-foreground mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
            <li className="flex items-center gap-1.5">
              <svg aria-hidden="true" className="h-2.5 w-2.5 flex-none" viewBox="0 0 10 10">
                <circle cx="5" cy="5" r="5" fill={CHART_SERIES[0]} />
              </svg>
              Órgano · el tamaño es su importe medio por licitación
            </li>
            <li className="flex items-center gap-1.5">
              <svg aria-hidden="true" className="h-2.5 w-2.5 flex-none" viewBox="0 0 10 10">
                <circle cx="5" cy="5" r="4" fill={CHART_SERIES[0]} stroke="hsl(var(--foreground))" strokeWidth="1.5" />
              </svg>
              Seleccionado
            </li>
            {conMedianas && (
              <>
                {/* El rótulo del cuadrante no cabe dentro del dibujo por debajo de `lg`: aquí se lee siempre. */}
                <li className="flex items-center gap-1.5">
                  <Muestra color="hsl(var(--chart-1) / 0.15)" />
                  Grandes compradores: más licitaciones y más importe que la mediana
                </li>
                <li className="flex items-center gap-1.5">
                  <svg aria-hidden="true" className="h-2.5 w-4 flex-none" viewBox="0 0 16 10">
                    <line x1="0" y1="5" x2="16" y2="5" stroke="currentColor" strokeDasharray="3 2" />
                  </svg>
                  Medianas de los {formatNumber(puntos.length)} órganos:{" "}
                  <span className="tf-tnum">
                    {formatNumber(medianas.count)} licitaciones y {formatCurrency(medianas.importe)}
                  </span>
                </li>
              </>
            )}
            {sinImporte > 0 && (
              <li>
                {sinImporte === 1
                  ? "1 órgano sin importe conocido no aparece en el mapa"
                  : `${formatNumber(sinImporte)} órganos sin importe conocido no aparecen en el mapa`}
              </li>
            )}
          </ul>
        </>
      )}
    </Panel>
  );
}
