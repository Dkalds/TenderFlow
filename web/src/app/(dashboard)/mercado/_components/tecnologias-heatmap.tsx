"use client";

/**
 * Mapa de calor de cada tecnología contra otra dimensión: comunidad u órgano.
 *
 * Es una rejilla CSS y no un gráfico: el cruce llega ya contado del backend y lo
 * único que se hace aquí es pintar la intensidad. El valor 0 se deja en blanco a
 * propósito — un «0» en cada celda vacía convierte la rejilla en ruido y no
 * añade información que el color no dé.
 */

import { Fragment } from "react";

import { Panel, PanelTitle } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { cn, formatNumber } from "@/lib/utils";

import type { HeatmapMatrix } from "../_hooks/use-tecnologias-view";
import { claseCalor, LeyendaCalor } from "./escala-calor";

export function TecnologiasHeatmap({ heatmap, title, hint }: { heatmap: HeatmapMatrix; title: string; hint: string }) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title={title} hint={hint} actions={<LeyendaCalor max={heatmap.maxVal} />} />
      <div
        role="region"
        aria-label={`Mapa de calor: ${title}`}
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- región con scroll sin controles: WCAG 2.1.1 exige que el teclado pueda desplazarla (axe scrollable-region-focusable)
        tabIndex={0}
        className="relative overflow-x-auto rounded-sm"
      >
        <div
          className="grid items-center gap-1"
          style={{
            // Tan ancha como sus columnas: si no, los rótulos fijos se quedan atrás al desplazarla.
            minWidth: `${7.5 + heatmap.columnas.length * 5.25}rem`,
            gridTemplateColumns: `7.5rem repeat(${heatmap.columnas.length}, minmax(5rem, 1fr))`,
          }}
        >
          {/* El anillo del color de la tarjeta tapa lo que pasa por detrás entre fila y fila. */}
          <div className="bg-card ring-card sticky left-0 z-10 h-full ring-2" />
          {/* Cabeceras y celdas con `Pista` y no con un disparador focusable: la
              rejilla no gana paradas de tabulación. El nombre va entero en el
              DOM y lo recorta el CSS, a dos líneas. */}
          {heatmap.columnas.map((columna) => (
            <Pista key={columna} contenido={columna}>
              <div className="flex items-end justify-center self-end px-1 pb-1">
                <span className="text-tf-micro text-muted-foreground line-clamp-2 text-center text-balance">
                  {columna}
                </span>
              </div>
            </Pista>
          ))}
          {heatmap.techs.map((tech) => (
            <Fragment key={tech}>
              <Pista contenido={tech}>
                <div className="bg-card ring-card text-tf-meta sticky left-0 z-10 truncate pr-2 leading-8 ring-2">
                  {tech}
                </div>
              </Pista>
              {heatmap.columnas.map((columna) => {
                const val = heatmap.cell.get(`${tech}||${columna}`) ?? 0;
                return (
                  <Pista key={columna} contenido={`${tech} · ${columna}: ${formatNumber(val)} licitaciones`}>
                    <div
                      className={cn(
                        "text-tf-meta tf-tnum flex h-8 items-center justify-center rounded-sm font-medium",
                        claseCalor(val, heatmap.maxVal),
                      )}
                    >
                      {val > 0 ? formatNumber(val) : ""}
                    </div>
                  </Pista>
                );
              })}
            </Fragment>
          ))}
        </div>
      </div>
    </Panel>
  );
}
