"use client";

/**
 * Vista compartida por la ruta `/tecnologias` y por `?vista=tecnologias` del
 * espacio Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo
 * no vive en el `page.tsx` de la ruta.
 */

import { useEffect, type ReactNode } from "react";
import { PanelError } from "@/components/console/panel";
import { ExportPopover } from "@/components/export-popover";
import { cn } from "@/lib/utils";

import { useTecnologiasView } from "../_hooks/use-tecnologias-view";
import { TecnologiasBarras, TecnologiasEvolucion } from "./tecnologias-graficos";
import { TecnologiasCobertura, TecnologiasKpis } from "./tecnologias-kpis";
import { TecnologiasDetalle } from "./tecnologias-detalle";
import { TecnologiasHeatmap } from "./tecnologias-heatmap";
import { TecnologiasModulosSap } from "./tecnologias-modulos-sap";
import { TecnologiasTabla, TecnologiasTopScore } from "./tecnologias-tablas";
import { TitularVista } from "./titular-vista";
import { titularTecnologias } from "./titulares";

/** Un capítulo de la vista: diez paneles seguidos no dicen por dónde se empieza. */
function Seccion({ id, titulo, children }: { id: string; titulo: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-4 pt-6">
      <h2 id={id} className="font-display text-tf-title font-semibold">
        {titulo}
      </h2>
      {children}
    </section>
  );
}

export default function TecnologiasView({ ancla }: { ancla?: string }) {
  const {
    data,
    items,
    filteredItems,
    volumeBar,
    importeBar,
    evolData,
    evolTechs,
    heatmapOrganos,
    heatmapCcaa,
    detalle,
    detalleLoading,
    detalleError,
    refetchDetalle,
    scoredItems,
    scoredLoading,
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

  // Cargando también ocupa su columna: si no, el gráfico se encogería al llegar.
  const hayPuntuadas = scoredLoading || scoredItems.length > 0;

  return (
    <div className="space-y-4">
      <TitularVista
        titular={isLoading ? null : titularTecnologias(data)}
        pregunta="Qué tecnologías se licitan en el ámbito actual"
        detalle="Una licitación puede llevar varias tecnologías."
      >
        <ExportPopover extraParams={{ recurso: "tecnologias" }} label="Exportar tecnologías" />
      </TitularVista>

      <TecnologiasKpis data={data} isLoading={isLoading} />
      <TecnologiasCobertura data={data} isLoading={isLoading} />
      <div
        className={cn(
          "grid grid-cols-1 items-start gap-4",
          hayPuntuadas && "lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]",
        )}
      >
        <TecnologiasBarras volumeBar={volumeBar} importeBar={importeBar} isLoading={isLoading} />
        {hayPuntuadas && <TecnologiasTopScore items={scoredItems} isLoading={scoredLoading} />}
      </div>

      <Seccion id="tecnologias-evolucion" titulo="Cómo evolucionan">
        <TecnologiasEvolucion
          data={evolData}
          techs={evolTechs}
          trendMetric={trendMetric}
          onTrendMetricChange={setTrendMetric}
          isLoading={isLoading}
        />
      </Seccion>

      {(heatmapCcaa || heatmapOrganos) && (
        <Seccion id="tecnologias-donde" titulo="Dónde y quién las pide">
          {heatmapCcaa && (
            <TecnologiasHeatmap
              heatmap={heatmapCcaa}
              title="Por comunidad autónoma"
              hint="Las comunidades con más licitaciones"
            />
          )}
          {heatmapOrganos && (
            <TecnologiasHeatmap heatmap={heatmapOrganos} title="Por órgano" hint="Los órganos con más licitaciones" />
          )}
        </Seccion>
      )}

      <Seccion id="tecnologias-detalle" titulo="Una a una">
        <TecnologiasDetalle
          items={items}
          selectedTech={selectedTech}
          onSelectTech={setSelectedTech}
          detalle={detalle}
          isLoading={detalleLoading}
          error={detalleError}
          onRetry={refetchDetalle}
        />
        <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
          <TecnologiasTabla filas={filteredItems} filter={filter} onFilterChange={setFilter} isLoading={isLoading} />
          <TecnologiasModulosSap filas={data?.modulos_sap ?? []} isLoading={isLoading} />
        </div>
      </Seccion>
    </div>
  );
}
