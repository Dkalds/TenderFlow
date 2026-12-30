"use client";

/**
 * Los dos repartos de Geografía: comunidades ordenadas por la magnitud del mapa
 * y qué parte del importe se lleva cada una. Los dos filtran como la tabla y el
 * mapa: un clic marca esa CCAA en el ámbito global.
 */

import dynamic from "next/dynamic";

import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { cn, formatCompactCurrency, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { GeoItem, MapMetric } from "../_hooks/use-geografia-view";

const BarrasCcaa = dynamic(
  () =>
    import("@/components/charts/barras-ranking").then((m) => ({
      default: m.BarrasRanking<GeoItem>,
    })),
  { ssr: false, loading: () => <PanelLoading height={480} /> },
);

export function GeografiaRanking({
  data,
  metric,
  onSelect,
  isLoading,
}: {
  data: GeoItem[];
  metric: MapMetric;
  onSelect: (ccaa: string) => void;
  isLoading: boolean;
}) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title={metric === "count" ? "De más a menos licitaciones" : "De más a menos importe"} />
      {isLoading ? (
        <PanelLoading height={480} />
      ) : data.length > 0 ? (
        <BarrasCcaa
          data={data}
          categoria="ccaa"
          valor={metric}
          serie={metric === "count" ? "Licitaciones" : "Importe"}
          formato={metric === "count" ? formatNumber : formatCompactCurrency}
          detalle={(fila) => (metric === "count" ? formatNumber(fila.count) : formatCurrency(fila.importe))}
          altoFila={36}
          anchoCategoria={132}
          onSelect={onSelect}
        />
      ) : (
        <PanelEmpty
          title="Ninguna CCAA"
          hint="No hay licitaciones con comunidad autónoma en el ámbito actual."
          size="sm"
        />
      )}
    </Panel>
  );
}

const OTROS = "Otros";

/** Un solo tono que se aclara con el puesto; el grupo «Otros», en gris. */
const tono = (ccaa: string, puesto: number) =>
  ccaa === OTROS ? { fill: SERIE_RESTO } : { fill: SERIE_PRINCIPAL, fillOpacity: Math.max(0.2, 1 - puesto * 0.09) };

export function GeografiaReparto({
  data,
  activas,
  onSelect,
  isLoading,
}: {
  /** Las 9 primeras por importe más el grupo «Otros» cuando hay más de diez CCAA. */
  data: GeoItem[];
  activas: ReadonlySet<string>;
  onSelect: (ccaa: string) => void;
  isLoading: boolean;
}) {
  const total = data.reduce((suma, { importe }) => suma + importe, 0);
  const tramos = data.map(({ ccaa, importe }, i) => ({
    ccaa,
    importe,
    parte: (importe / total) * 100,
    desde: (data.slice(0, i).reduce((suma, d) => suma + d.importe, 0) / total) * 100,
  }));
  return (
    <Panel>
      <PanelTitle title="Reparto del importe por CCAA" hint="Pulsa una para filtrar el ámbito" />
      {isLoading ? (
        <PanelLoading height={140} />
      ) : total > 0 ? (
        <>
          {/* Los botones de debajo dicen lo mismo en texto: la barra es solo dibujo. */}
          <svg className="block h-8 w-full overflow-hidden rounded-md" aria-hidden="true">
            {tramos.map(({ ccaa, parte, desde }, i) => (
              <rect
                key={ccaa}
                x={`${desde}%`}
                width={`${parte}%`}
                height="100%"
                className="stroke-card"
                strokeWidth={2}
                {...tono(ccaa, i)}
              />
            ))}
          </svg>
          <ul className="mt-3 grid grid-cols-1 gap-x-4 gap-y-1 min-[26rem]:grid-cols-2 md:grid-cols-3 xl:grid-cols-5">
            {tramos.map(({ ccaa, importe, parte }, i) => {
              const contenido = (
                <>
                  <svg className="mt-1 size-3 shrink-0" aria-hidden="true">
                    <rect width="12" height="12" rx="3" {...tono(ccaa, i)} />
                  </svg>
                  <span className="min-w-0">
                    <span className="text-tf-body block truncate">{ccaa}</span>
                    <span className="tf-tnum text-tf-meta text-muted-foreground block">
                      <span className="text-foreground font-medium">{formatPercent(parte)}</span> ·{" "}
                      {formatCompactCurrency(importe)}
                    </span>
                  </span>
                </>
              );
              const caja = "-mx-2 flex items-start gap-2 rounded-md px-2 py-1.5 text-left";
              return (
                <li key={ccaa} className="min-w-0">
                  {ccaa === OTROS ? (
                    <div className={caja}>{contenido}</div>
                  ) : (
                    <button
                      type="button"
                      aria-pressed={activas.has(ccaa)}
                      onClick={() => onSelect(ccaa)}
                      className={cn(
                        caja,
                        "hover:bg-accent w-full cursor-pointer transition-colors",
                        activas.has(ccaa) && "bg-primary-selected",
                      )}
                    >
                      {contenido}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      ) : (
        <PanelEmpty title="Sin importes" hint="Ninguna licitación del ámbito actual trae importe." size="sm" />
      )}
    </Panel>
  );
}
