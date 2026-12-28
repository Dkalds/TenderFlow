"use client";

/**
 * Vista compartida por la ruta `/tecnologias` y por `?vista=tecnologias` del
 * espacio Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo
 * no vive en el `page.tsx` de la ruta.
 */

import { useEffect } from "react";
import { PanelError } from "@/components/console/panel";
import { ExportPopover } from "@/components/export-popover";

import { useTecnologiasView } from "../_hooks/use-tecnologias-view";
import { TecnologiasBarras, TecnologiasDistribucion, TecnologiasEvolucion } from "./tecnologias-graficos";
import { TecnologiasCobertura, TecnologiasKpis } from "./tecnologias-kpis";
import { TecnologiasDetalle } from "./tecnologias-detalle";
import { TecnologiasHeatmap } from "./tecnologias-heatmap";
import { TecnologiasModulosSap } from "./tecnologias-modulos-sap";
import { TecnologiasTabla, TecnologiasTopScore } from "./tecnologias-tablas";
import { TitularVista } from "./titular-vista";
import { titularTecnologias } from "./titulares";

export default function TecnologiasView({ ancla }: { ancla?: string }) {
  const {
    data,
    items,
    filteredItems,
    donutData,
    volumeBar,
    importeBar,
    evolData,
    evolTechs,
    heatmap,
    geoData,
    geoTechs,
    detalle,
    detalleLoading,
    detalleError,
    refetchDetalle,
    scoredItems,
    filter,
    setFilter,
    selectedTech,
    setSelectedTech,
    trendMetric,
    setTrendMetric,
    isLoading,
    error,
    refetch,
  } = useTecnologiasView();

  // Con los datos puestos: antes, lo de arriba aún crece y mueve la sección.
  useEffect(() => {
    if (ancla && !isLoading) document.getElementById(ancla)?.scrollIntoView?.({ block: "start" });
  }, [ancla, isLoading]);

  if (error) {
    return <PanelError title="No se pudieron cargar las tecnologías" error={error} onRetry={refetch} />;
  }

  return (
    <div className="space-y-4">
      <TitularVista
        nombre="Tecnologías"
        titular={isLoading ? null : titularTecnologias(data)}
        pregunta="Qué tecnologías se licitan en el ámbito actual"
        detalle="Una licitación puede llevar varias tecnologías."
      >
        <ExportPopover extraParams={{ recurso: "tecnologias" }} label="Exportar tecnologías" />
      </TitularVista>

      <TecnologiasKpis data={data} isLoading={isLoading} />

      <TecnologiasCobertura data={data} isLoading={isLoading} />

      <TecnologiasEvolucion
        data={evolData}
        techs={evolTechs}
        trendMetric={trendMetric}
        onTrendMetricChange={setTrendMetric}
        isLoading={isLoading}
      />

      <TecnologiasBarras volumeBar={volumeBar} importeBar={importeBar} isLoading={isLoading} />

      <TecnologiasDistribucion donutData={donutData} geoData={geoData} geoTechs={geoTechs} isLoading={isLoading} />

      {heatmap && <TecnologiasHeatmap heatmap={heatmap} />}

      <TecnologiasDetalle
        items={items}
        selectedTech={selectedTech}
        onSelectTech={setSelectedTech}
        detalle={detalle}
        isLoading={detalleLoading}
        error={detalleError}
        onRetry={refetchDetalle}
      />

      <TecnologiasTabla filas={filteredItems} filter={filter} onFilterChange={setFilter} isLoading={isLoading} />

      <TecnologiasModulosSap filas={data?.modulos_sap ?? []} isLoading={isLoading} />

      {scoredItems.length > 0 && <TecnologiasTopScore items={scoredItems} />}
    </div>
  );
}
