"use client";

/** Lo primero de tu Radar con este perfil: es también la lista desde la que se llega a cada punto del mar. */

import { CotaScore } from "@/components/console/chip-banda";
import { EnlaceIr, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api-types";
import { RUTA_RADAR_PARA_TI } from "@/lib/radar-alertas";
import { cn } from "@/lib/utils";
import type { VistaPrevia } from "../../_hooks/use-vista-previa";
import { importeYPlazo } from "../../_lib/textos";

/** Cuánto sube con lo que se está cambiando. */
function movimiento({ posicion_actual }: Schemas["PrimeraParaTi"], puesto: number): string {
  if (posicion_actual === null) return "Nueva";
  return posicion_actual > puesto ? `Sube ${posicion_actual - puesto}` : "";
}

export function Primeras({
  previa,
  conCambios,
  elegida,
  onElegir,
}: {
  previa: VistaPrevia;
  conCambios: boolean;
  elegida: string | null;
  onElegir: (licitacionId: string) => void;
}) {
  const primeras = previa.data?.primeras ?? [];
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Lo primero de tu Radar"
        actions={
          primeras.length > 0 && !conCambios && <EnlaceIr href={RUTA_RADAR_PARA_TI}>Verlas en el Radar</EnlaceIr>
        }
      />
      {previa.error ? (
        <PanelError
          variant="inline"
          title="No se pudo calcular qué es para ti"
          error={previa.error}
          onRetry={previa.refetch}
        />
      ) : previa.cargando ? (
        <div aria-busy="true" className="space-y-3">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full rounded-md" />
          ))}
        </div>
      ) : primeras.length === 0 ? (
        <PanelEmpty
          size="linea"
          hint={
            // Sin abiertas en las que buscar, cambiar el perfil no trae ninguna.
            previa.data?.total_scored === 0
              ? "Ahora mismo no hay ninguna abierta en la que buscar."
              : "Con esto no sale ninguna. Añade una palabra o amplía el importe."
          }
        />
      ) : (
        <ol className={cn("-mx-2 transition-opacity", previa.desfasada && "opacity-60")}>
          {primeras.map((l, i) => {
            const sube = conCambios ? movimiento(l, i + 1) : "";
            return (
              <li key={l.id_externo}>
                <button
                  type="button"
                  aria-pressed={elegida === l.id_externo}
                  onClick={() => onElegir(l.id_externo)}
                  className="hover:bg-primary-hover aria-pressed:bg-primary-selected grid w-full cursor-pointer grid-cols-[3rem_minmax(0,1fr)] gap-3 rounded-md px-2 py-2 text-left transition-colors"
                >
                  <CotaScore score={l.score} banda={l.band} size="md" />
                  <span className="min-w-0">
                    <span className="text-tf-body block truncate font-semibold">
                      {l.organo_contratacion ?? "Órgano sin publicar"}
                    </span>
                    <span className="text-tf-meta text-muted-foreground block truncate">
                      <TituloLicitacion titulo={l.titulo ?? l.id_externo} />
                    </span>
                    <span className="text-tf-meta tf-tnum mt-0.5 flex justify-between gap-2">
                      {importeYPlazo(l.importe, l.fecha_limite)}
                      {sube && <span className="text-primary font-semibold">{sube}</span>}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}
