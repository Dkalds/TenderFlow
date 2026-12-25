"use client";

/**
 * Vista compartida por la ruta `/geografia` y por `?vista=geografia` del espacio
 * Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo no vive
 * en el `page.tsx` de la ruta.
 */

import { PanelError } from "@/components/console/panel";
import { ExportPopover } from "@/components/export-popover";

import { useGeografiaView } from "../_hooks/use-geografia-view";
import { GeografiaGraficos } from "./geografia-graficos";
import { GeografiaKpis } from "./geografia-kpis";
import { GeografiaMapa } from "./geografia-mapa";
import { GeografiaTablaCcaa, GeografiaTablaProvincias } from "./geografia-tablas";
import { TitularVista } from "./titular-vista";
import { titularGeografia } from "./titulares";

export default function GeografiaView() {
  const {
    items,
    topCcaa,
    top3Concentration,
    ccaaMayorTicket,
    mapData,
    mapMetric,
    setMapMetric,
    barData,
    pieData,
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

  if (error) {
    return <PanelError title="No se pudo cargar la geografía" error={error} onRetry={refetch} />;
  }

  const hayElegida = activeCcaa.size > 0;

  return (
    <div className="space-y-4">
      <TitularVista
        nombre="Geografía"
        // La API reparte todas las comunidades aunque el ámbito tenga alguna:
        // con una elegida, la frase hablaría de otras.
        titular={hayElegida ? null : titularGeografia(items, top3Concentration)}
        pregunta="Dónde se licita en el ámbito actual"
        detalle={
          hayElegida
            ? "Las cifras cuentan todas las comunidades, no solo las elegidas, para poder compararlas."
            : "Cuenta las licitaciones con comunidad publicada. Pulsa una en el mapa para quedarte con ella."
        }
      >
        <ExportPopover extraParams={{ recurso: "geografia" }} label="Exportar geografía" />
      </TitularVista>

      <GeografiaKpis
        topCcaa={topCcaa}
        top3Concentration={top3Concentration}
        totalCcaas={items.length}
        ccaaMayorTicket={ccaaMayorTicket}
        isLoading={isLoading}
      />

      <GeografiaMapa
        data={mapData}
        metric={mapMetric}
        activas={activeCcaa}
        onMetricChange={setMapMetric}
        onCcaaClick={toggleCcaa}
        isLoading={isLoading}
      />

      <GeografiaGraficos
        barData={barData}
        pieData={pieData}
        onSelect={toggleCcaa}
        isLoading={isLoading}
      />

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
  );
}
