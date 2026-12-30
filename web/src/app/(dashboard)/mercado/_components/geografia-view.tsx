"use client";

/**
 * Vista compartida por la ruta `/geografia` y por `?vista=geografia` del espacio
 * Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo no vive
 * en el `page.tsx` de la ruta.
 */

import { EnlaceIr, PanelError } from "@/components/console/panel";
import { ExportPopover } from "@/components/export-popover";
import { useScopedHref } from "@/lib/filters";
import { formatNumber } from "@/lib/utils";

import { useGeografiaView } from "../_hooks/use-geografia-view";
import { GeografiaRanking, GeografiaReparto } from "./geografia-graficos";
import { GeografiaMapa } from "./geografia-mapa";
import { GeografiaTablaCcaa, GeografiaTablaProvincias } from "./geografia-tablas";
import { TitularVista } from "./titular-vista";
import { titularComunidad, titularGeografia } from "./titulares";

export default function GeografiaView() {
  const {
    items,
    top3Concentration,
    ccaaMayorTicket,
    mapData,
    mapMetric,
    setMapMetric,
    barData,
    repartoData,
    sortedItems,
    sortKey,
    sortDir,
    toggleSort,
    sortedProvincias,
    provSortKey,
    provSortDir,
    toggleProvSort,
    activeCcaa,
    toggleCcaa,
    isLoading,
    error,
    refetch,
  } = useGeografiaView();
  const scopedHref = useScopedHref();

  if (error) {
    return <PanelError title="No se pudo cargar la geografía" error={error} onRetry={refetch} />;
  }

  const hayElegida = activeCcaa.size > 0;
  // Con varias no hay cifra servida que las sume, y aquí no se suma.
  const elegida = activeCcaa.size === 1 ? items.find((i) => activeCcaa.has(i.ccaa)) : undefined;

  return (
    <div className="space-y-4">
      <TitularVista
        // La API reparte todas las comunidades aunque el ámbito tenga alguna:
        // con una elegida, la frase de la concentración hablaría de otras.
        titular={hayElegida ? titularComunidad(elegida) : titularGeografia(items, top3Concentration)}
        pregunta="Dónde se licita en el ámbito actual"
        detalle={
          hayElegida
            ? "Las cifras cuentan todas las comunidades, no solo las elegidas, para poder compararlas."
            : `Cuenta las licitaciones con comunidad publicada${
                ccaaMayorTicket ? `; el importe medio más alto es el de ${ccaaMayorTicket}` : ""
              }. Pulsa una en el mapa o en los gráficos para quedarte con ella.`
        }
      >
        {hayElegida && (
          <EnlaceIr href={scopedHref("/detalle")}>
            {!elegida
              ? "Ver sus licitaciones"
              : elegida.count === 1
                ? "Ver su licitación"
                : `Ver sus ${formatNumber(elegida.count)} licitaciones`}
          </EnlaceIr>
        )}
        <ExportPopover extraParams={{ recurso: "geografia" }} label="Exportar geografía" />
      </TitularVista>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <GeografiaMapa
          data={mapData}
          metric={mapMetric}
          activas={activeCcaa}
          onMetricChange={setMapMetric}
          onCcaaClick={toggleCcaa}
          isLoading={isLoading}
        />
        <GeografiaRanking data={barData} metric={mapMetric} onSelect={toggleCcaa} isLoading={isLoading} />
      </div>

      <GeografiaReparto data={repartoData} activas={activeCcaa} onSelect={toggleCcaa} isLoading={isLoading} />

      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <GeografiaTablaCcaa
          filas={sortedItems}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={toggleSort}
          activeCcaa={activeCcaa}
          onToggleCcaa={toggleCcaa}
          isLoading={isLoading}
        />

        <GeografiaTablaProvincias
          filas={sortedProvincias}
          sortKey={provSortKey}
          sortDir={provSortDir}
          onSort={toggleProvSort}
          isLoading={isLoading}
        />
      </div>
    </div>
  );
}
