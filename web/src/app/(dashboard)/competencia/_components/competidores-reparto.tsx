"use client";

/**
 * El reparto del mercado en una barra al 100 %: las primeras empresas con su
 * nombre y el resto en un solo tramo.
 *
 * Sustituye a la tarta y al treemap, que dibujaban la misma columna de cuota de
 * dos maneras. Una barra se lee de izquierda a derecha y deja comparar tramos
 * contiguos; en una tarta de once porciones eso no se ve.
 *
 * La barra es el dibujo; la leyenda de debajo es la lista real, con un botón
 * por empresa: el teclado y el lector de pantalla recorren ahí lo que la barra
 * solo ofrece al ratón.
 */

import { Panel, PanelEmpty, PanelTitle } from "@/components/console/panel";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatPercent } from "@/lib/utils";

import { EMPRESAS_REPARTO, type TramoReparto } from "../_hooks/competidores-series";
import type { Metrica } from "../_hooks/competidores-types";
import { Muestra } from "@/components/console/dibujos";

/**
 * Los pasos de `primary-ramp`, del más oscuro al más claro: la primera destaca
 * y las demás se aclaran con el puesto. El reparto se lee como «quién manda y
 * cuánto deja», no como una paleta; el nombre y la cuota van escritos. El
 * segundo es 0.5 y no el 0.55 de la rampa: con ese, el texto de dentro baja de
 * 4,5:1 en oscuro.
 */
const PASOS = [0.9, 0.5, 0.5, 0.35, 0.35, 0.2];

export function colorDePuesto(indice: number): string {
  return `hsl(var(--primary) / ${PASOS[Math.min(indice, PASOS.length - 1)]})`;
}

/** El gris de «el resto», aclarado: macizo pesaba más que la segunda empresa. */
export const COLOR_RESTO = "hsl(var(--chart-8) / 0.4)";

const colorDe = (tramo: TramoReparto, indice: number) => (tramo.esOtros ? COLOR_RESTO : colorDePuesto(indice));

/** Alto de la barra; debajo queda sitio para la marca de la abierta. */
const ALTO = 60;

/** La rejilla de la leyenda, la misma cargando que con datos: si no, la página salta al llegar. */
const LEYENDA = "mt-3 grid grid-cols-1 gap-x-8 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5";

export function CompetidoresReparto({
  tramos,
  metrica,
  isLoading,
  onEmpresaClick,
}: {
  tramos: TramoReparto[];
  metrica: Metrica;
  isLoading: boolean;
  onEmpresaClick: (nombre: string) => void;
}) {
  const medida = metrica === "importe" ? "del importe adjudicado" : "de las adjudicaciones";
  // Dónde empieza cada tramo: la suma de los anteriores.
  const inicios = tramos.map((_, i) => tramos.slice(0, i).reduce((suma, t) => suma + t.pct, 0));
  return (
    <Panel>
      <PanelTitle
        title="Reparto del mercado"
        hint={`cuota ${medida} · las primeras y el resto · pulsa una para abrir su perfil`}
      />
      {isLoading ? (
        <>
          <Skeleton className="h-[4.25rem] w-full" />
          <div className={LEYENDA}>
            {Array.from({ length: EMPRESAS_REPARTO + 1 }, (_, i) => (
              <div key={i} className="text-tf-body py-1 max-md:py-1.5">
                <Skeleton className="h-[1lh] w-full" />
              </div>
            ))}
          </div>
        </>
      ) : tramos.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="Sin reparto que dibujar"
          hint="Ningún competidor con adjudicaciones en el ámbito actual. Amplía las fechas o quita filtros."
        />
      ) : (
        <>
          {/* Sin `viewBox`: los anchos van en %, así que el texto no se deforma
              y la barra no necesita `style`. */}
          <svg aria-hidden="true" className="h-[4.25rem] w-full overflow-hidden rounded-md">
            {tramos.map((tramo, i) => {
              const x = `${inicios[i]}%`;
              const width = `${tramo.pct}%`;
              return (
                <g
                  key={tramo.nombre}
                  className={tramo.esOtros ? undefined : "cursor-pointer"}
                  onClick={tramo.esOtros ? undefined : () => onEmpresaClick(tramo.nombre)}
                >
                  {/* El filete del color de la tarjeta es el hueco entre tramos. */}
                  <rect
                    x={x}
                    y="0"
                    width={width}
                    height={ALTO}
                    fill={colorDe(tramo, i)}
                    stroke="hsl(var(--card))"
                    strokeWidth="2"
                  />
                  <foreignObject x={x} y="0" width={width} height={ALTO}>
                    <div className="@container h-full">
                      <div
                        className={cn(
                          "flex h-full flex-col justify-center px-2.5 @max-[4.25rem]:hidden",
                          i === 0 ? "text-primary-foreground" : "text-foreground",
                        )}
                      >
                        <span className="text-tf-meta truncate font-medium">{tramo.nombre}</span>
                        <span className="font-display tf-tnum text-tf-lede font-semibold">
                          {formatPercent(tramo.pct)}
                        </span>
                      </div>
                    </div>
                  </foreignObject>
                  {/* La abierta se subraya: el color ya lo usa el puesto. */}
                  {tramo.seleccionado && (
                    <rect x={x} y={ALTO + 4} width={width} height="3" fill="hsl(var(--foreground))" />
                  )}
                </g>
              );
            })}
          </svg>
          <ul aria-label="Reparto del mercado" className={LEYENDA}>
            {tramos.map((tramo, i) => (
              <li key={tramo.nombre} className="text-tf-body flex min-w-0 items-center gap-2">
                <Muestra color={colorDe(tramo, i)} />
                {tramo.esOtros ? (
                  <span className="text-muted-foreground min-w-0 flex-1 truncate py-1">{tramo.nombre}</span>
                ) : (
                  <Pista contenido={tramo.nombre}>
                    <button
                      type="button"
                      aria-pressed={tramo.seleccionado}
                      onClick={() => onEmpresaClick(tramo.nombre)}
                      className={cn(
                        "hover:text-primary min-w-0 flex-1 cursor-pointer truncate py-1 text-left transition-colors max-md:py-1.5",
                        tramo.seleccionado ? "text-primary font-semibold" : "font-medium",
                      )}
                    >
                      {tramo.nombre}
                    </button>
                  </Pista>
                )}
                <span className="tf-tnum flex-none font-semibold">{formatPercent(tramo.pct)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}
