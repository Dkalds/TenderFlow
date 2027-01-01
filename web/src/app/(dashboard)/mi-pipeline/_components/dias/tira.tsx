"use client";

/**
 * Los próximos catorce días de un vistazo, en dos filas de siete: cada día dice
 * cuánto tiene, y pulsarlo lleva a su bloque de la lista.
 *
 * Es una sola parada de tabulador que se recorre con las flechas. En estrecho
 * sale solo la primera fila, con las cifras sin palabra y la leyenda debajo.
 */

import * as React from "react";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import { contar, delDia, DIAS_TIRA, type Recuento } from "./reparto";
import { diaDeLaTira, rangoDeFechas } from "./texto";

const SEMANA = 7;

const PASO: Record<string, (dia: number) => number> = {
  ArrowRight: (dia) => dia + 1,
  ArrowLeft: (dia) => dia - 1,
  ArrowDown: (dia) => dia + SEMANA,
  ArrowUp: (dia) => dia - SEMANA,
  Home: () => 0,
  End: () => DIAS_TIRA - 1,
};

const CHIP =
  "block rounded-sm px-1.5 font-semibold whitespace-nowrap @max-2xl:min-w-4 @max-2xl:px-1 @max-2xl:text-center";

/** `sr-only` es lo que el dibujo abrevia: el nombre del botón sale de su propio texto. */
function Hay({ hay, esHoy }: { hay: Recuento; esHoy: boolean }) {
  const cifras = [
    {
      n: hay.decidir,
      antes: "por",
      palabra: "decidir",
      // En hoy el fondo ya es amarillo: el recuadro va en pino.
      color: cn(CHIP, esHoy ? "bg-sol-foreground text-sol" : "bg-sol text-sol-foreground"),
    },
    {
      n: hay.presentar,
      palabra: hay.presentar === 1 ? "oferta" : "ofertas",
      despues: "por presentar",
      color: cn(CHIP, "bg-orilla text-sol-foreground"),
    },
    { n: hay.tarea, palabra: hay.tarea === 1 ? "tarea" : "tareas" },
    { n: hay.plazo, palabra: hay.plazo === 1 ? "plazo" : "plazos", despues: "del pliego" },
  ].filter(({ n }) => n > 0);
  if (cifras.length === 0) return <span className="sr-only">nada</span>;
  return (
    <span className="text-tf-micro @5xl:text-tf-meta flex gap-1 @2xl:flex-col @2xl:items-start">
      {cifras.map(({ n, antes, palabra, despues, color }, indice) => (
        <span key={palabra} className={cn("tf-tnum whitespace-nowrap", color)}>
          {indice > 0 && <span className="sr-only">,</span>} {n}{" "}
          <span className="@max-2xl:sr-only">
            {antes && <span className="sr-only">{antes}</span>} {palabra}{" "}
            {despues && <span className="sr-only">{despues}</span>}
          </span>
        </span>
      ))}
    </span>
  );
}

export function Tira({
  filas,
  ahora,
  elegido,
  onIr,
}: {
  filas: readonly PipelineAgendaItem[];
  ahora: Date;
  /** El día cuyo bloque está marcado en la lista. */
  elegido: number | null;
  onIr: (dia: number) => void;
}) {
  const [parada, setParada] = React.useState(0);
  const [lasDos, setLasDos] = React.useState(false);
  const raiz = React.useRef<HTMLDivElement>(null);

  const alPulsarTecla = (event: React.KeyboardEvent, dia: number) => {
    const paso = PASO[event.key];
    // Con un modificador es del navegador: Alt+← vuelve atrás.
    if (!paso || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    raiz.current?.querySelector<HTMLElement>(`[data-dia="${paso(dia)}"]`)?.focus();
  };

  return (
    <div ref={raiz}>
      <div
        role="group"
        aria-label="Los próximos 14 días"
        className="grid gap-x-5 gap-y-3 px-4 pt-5 md:px-6 @2xl:pt-6 @6xl:grid-cols-2"
      >
        {[0, SEMANA].map((desde) => (
          <div key={desde} className={cn("min-w-0", desde > 0 && !lasDos && "@max-2xl:hidden")}>
            <p className="text-tf-meta text-rail-foreground mb-2 font-medium">
              {rangoDeFechas(desde, desde + SEMANA - 1, ahora)}
            </p>
            <div className="grid grid-cols-7 gap-1">
              {Array.from({ length: SEMANA }, (_, indice) => {
                const dia = desde + indice;
                const hay = contar(delDia(filas, dia));
                const { corta, larga, numero, mes } = diaDeLaTira(dia, ahora);
                const ocupado = hay.decidir + hay.presentar + hay.tarea + hay.plazo > 0;
                const esHoy = dia === 0;
                return (
                  <button
                    key={dia}
                    type="button"
                    data-dia={dia}
                    tabIndex={dia === parada ? 0 : -1}
                    aria-current={esHoy ? "date" : undefined}
                    onFocus={() => setParada(dia)}
                    onKeyDown={(event) => alPulsarTecla(event, dia)}
                    onClick={() => onIr(dia)}
                    className={cn(
                      "relative flex min-h-18 min-w-0 flex-col items-center gap-1 rounded-md border border-transparent p-1.5 transition-colors @2xl:min-h-24 @2xl:items-stretch @2xl:p-2 @2xl:text-left",
                      esHoy
                        ? "bg-sol text-sol-foreground hover:bg-sol/90"
                        : ocupado
                          ? "bg-rail-hover text-rail-foreground hover:bg-rail-line"
                          : "border-rail-line text-rail-foreground hover:bg-rail-hover",
                      elegido === dia && "ring-rail-foreground ring-2",
                    )}
                  >
                    <span className="text-tf-micro @5xl:text-tf-meta flex flex-col items-center whitespace-nowrap @2xl:flex-row @2xl:items-baseline @2xl:gap-1.5">
                      <span aria-hidden="true">{corta}</span>
                      <span className="sr-only">{larga}</span>{" "}
                      <span
                        className={cn(
                          "tf-tnum font-display text-tf-lede @2xl:text-tf-title font-semibold",
                          !esHoy && (ocupado ? "text-foreground" : "text-rail-muted"),
                        )}
                      >
                        {numero}
                      </span>{" "}
                      <span className="sr-only">de {mes}:</span>
                    </span>{" "}
                    <Hay hay={hay} esHoy={esHoy} />
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <div className="text-tf-micro text-rail-foreground flex items-center gap-3 px-4 pt-2 @2xl:hidden">
        <span aria-hidden="true" className="flex items-center gap-1.5">
          <span className="bg-sol size-2 rounded-xs" />
          decidir
        </span>
        <span aria-hidden="true" className="flex items-center gap-1.5">
          <span className="bg-orilla size-2 rounded-xs" />
          presentar
        </span>
        <button
          type="button"
          aria-expanded={lasDos}
          onClick={() => {
            setLasDos(!lasDos);
            // La parada del tabulador no puede quedarse en un día que se esconde.
            setParada(0);
          }}
          className="text-tf-meta text-orilla ml-auto min-h-11 font-medium underline underline-offset-4"
        >
          {lasDos ? "Solo 7 días" : "7 días más"}
        </button>
      </div>
    </div>
  );
}
