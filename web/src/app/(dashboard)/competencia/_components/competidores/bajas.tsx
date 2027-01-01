"use client";

/** Quién baja más y quién menos: cada empresa en su sitio de una línea de 0 a 30%. En el móvil, barras. */

import * as React from "react";

import { useMediaQuery } from "@/hooks/use-media-query";
import { medidas } from "@/lib/medidas";
import { cn, formatPercent } from "@/lib/utils";

import type { Competencia } from "../../_hooks/use-competencia";
import { type Bajas as DatosBajas, bajasDe, escalonar } from "../../_lib/mercado";
import { BASE_DE_LA_BAJA, bajaDe } from "../../_lib/resumen-empresa";
import { NombreEmpresa, PAPEL, Seccion } from "./piezas";

/** Alto de un renglón de rótulos, y lo que va de la línea a los porcentajes de debajo. */
const RENGLON = 27;
const PIE = 36;
const SIN_LISTA: DatosBajas["lista"] = [];

interface DibujoProps {
  bajas: DatosBajas;
  media: number | null;
  elegida: string | undefined;
  onPulsar: (nombre: string) => void;
}

export function Bajas({
  competencia: { empresas, elegida, data, tramo },
  onPulsar,
}: {
  competencia: Competencia;
  onPulsar: (nombre: string) => void;
}) {
  const ancha = useMediaQuery("(min-width: 64rem)");
  const bajas = React.useMemo(() => bajasDe(empresas, elegida?.nombre), [empresas, elegida?.nombre]);
  if (!bajas) return null;
  const Dibujo = ancha ? Linea : Barras;
  return (
    <Seccion
      titulo={bajas.titulo}
      nota={BASE_DE_LA_BAJA}
      extra={
        <p className="text-tf-body text-muted-foreground">Baja media {tramo.en}, con 5 o más contratos comparables</p>
      }
    >
      <Dibujo bajas={bajas} media={data ? bajaDe(data) : null} elegida={elegida?.nombre} onPulsar={onPulsar} />
    </Seccion>
  );
}

/** El ancho del nodo, para colocar rótulos que no se estiran con él. */
function useAncho() {
  const [ancho, setAncho] = React.useState(0);
  const ref = React.useCallback((nodo: HTMLElement | null) => {
    if (!nodo) return;
    const medir = () => setAncho(Math.round(nodo.getBoundingClientRect().width));
    medir();
    const observador = new ResizeObserver(medir);
    observador.observe(nodo);
    return () => observador.disconnect();
  }, []);
  return [ref, ancho] as const;
}

function Linea({ bajas: { lista, hasta }, media, elegida, onPulsar }: DibujoProps) {
  const [ref, ancho] = useAncho();
  const sitios = React.useMemo(() => escalonar(ancho ? lista : SIN_LISTA, hasta, ancho), [lista, hasta, ancho]);
  const niveles = Math.max(1, ...sitios.map((s) => s.nivel + 1));
  const marcas = Array.from({ length: hasta / 10 + 1 }, (_, i) => i * 10);
  return (
    <div className={cn(PAPEL, "px-14 pt-5 pb-4")}>
      <div ref={ref} className="relative">
        {/* Un renglón de más arriba para el rótulo de la media. */}
        <div ref={medidas({ height: `${(niveles + 1) * RENGLON + 14 + PIE}px` })} />
        {media != null ? (
          <div
            ref={medidas({ left: `${(media / hasta) * 100}%`, bottom: `${PIE}px` })}
            className="border-muted-foreground absolute top-0 border-l border-dashed"
          >
            <span className="text-tf-meta text-muted-foreground tf-tnum block pl-2 whitespace-nowrap">
              Media del mercado, {formatPercent(media)}
            </span>
          </div>
        ) : null}
        <div ref={medidas({ bottom: `${PIE}px` })} className="border-muted-foreground/60 absolute inset-x-0 border-t" />
        <ul aria-label="Baja media de cada empresa, de menos a más">
          {sitios.map(({ x, izquierda, nivel }, i) => {
            const empresa = lista[i];
            const activa = empresa.nombre === elegida;
            return (
              <li key={empresa.nombre}>
                <span
                  aria-hidden="true"
                  ref={medidas({ left: `${x}px`, bottom: `${PIE}px`, height: `${nivel * RENGLON + 12}px` })}
                  className="border-border absolute border-l"
                />
                <span
                  aria-hidden="true"
                  ref={medidas({ left: `${x - 6}px`, bottom: `${PIE - 6}px` })}
                  className={cn(
                    "absolute z-10 size-3 rounded-full border-2",
                    activa ? "bg-sol border-foreground z-20" : "bg-primary border-card",
                  )}
                />
                <span
                  ref={medidas({ left: `${izquierda}px`, bottom: `${PIE + 12 + nivel * RENGLON}px` })}
                  className="bg-card text-tf-body absolute z-10 px-0.5 whitespace-nowrap"
                >
                  <NombreEmpresa
                    onPulsar={() => onPulsar(empresa.nombre)}
                    className={cn("no-underline hover:underline", activa && "font-semibold")}
                  >
                    {empresa.corto}{" "}
                    <span className="text-muted-foreground tf-tnum font-normal">
                      {formatPercent(empresa.baja_media, 0)}
                    </span>
                  </NombreEmpresa>
                </span>
              </li>
            );
          })}
        </ul>
        <div aria-hidden="true" className="text-tf-meta text-muted-foreground tf-tnum absolute inset-x-0 bottom-0">
          {marcas.map((marca) => (
            <span
              key={marca}
              ref={medidas({ left: `${(marca / hasta) * 100}%` })}
              className="absolute bottom-0 -translate-x-1/2"
            >
              {marca}%
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function Barras({ bajas: { lista, hasta }, media, elegida, onPulsar }: DibujoProps) {
  return (
    <div className={cn(PAPEL, "px-4 py-3")}>
      <ul aria-label="Baja media de cada empresa, de más a menos" className="space-y-3">
        {lista.toReversed().map((empresa) => (
          <li key={empresa.nombre}>
            <div className="mb-1 flex items-baseline justify-between gap-3">
              <NombreEmpresa onPulsar={() => onPulsar(empresa.nombre)}>{empresa.corto}</NombreEmpresa>
              <span className="tf-tnum">{formatPercent(empresa.baja_media)}</span>
            </div>
            <div aria-hidden="true" className="bg-muted relative h-2 rounded-full">
              <div
                ref={medidas({ width: `${(Math.max(empresa.baja_media, 0) / hasta) * 100}%` })}
                className={cn("h-full rounded-full", empresa.nombre === elegida ? "bg-sol" : "bg-primary")}
              />
              {media != null ? (
                <div
                  ref={medidas({ left: `${(media / hasta) * 100}%` })}
                  className="border-foreground absolute -inset-y-1 border-l border-dashed"
                />
              ) : null}
            </div>
          </li>
        ))}
      </ul>
      {media != null ? (
        <p className="text-tf-meta text-muted-foreground tf-tnum mt-3">
          La línea de puntos es la media del mercado, {formatPercent(media)}.
        </p>
      ) : null}
    </div>
  );
}
