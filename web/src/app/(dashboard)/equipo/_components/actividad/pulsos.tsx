"use client";

import * as React from "react";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import type { Actividad } from "../../_hooks/use-actividad";
import { nombreOferta, type OfertaPulso } from "../../_lib/personas";
import {
  ALTO,
  ANCHO,
  cuandoFue,
  DIAS,
  queHizo,
  quienFue,
  rotulosDias,
  sitio,
  trazo,
  ultimoDe,
} from "../../_lib/pulsos";

/** Las que se ven de entrada; con más, el resto se pide. */
const A_LA_VISTA = 12;
const FILA =
  "grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 px-3 md:grid-cols-[17rem_minmax(0,1fr)_7.5rem] md:items-center";

/** Cada oferta como un pulso: un latido por día con movimiento y, si se paró, la línea en amarillo. */
export function Pulsos({
  actividad,
  desde,
  onElegir,
}: {
  actividad: Actividad;
  desde: string;
  onElegir: (oferta: number, dia?: number) => void;
}) {
  const { ofertas, oferta: abierta, momento, persona } = actividad;
  const [todas, setTodas] = React.useState(false);
  const visibles = todas ? ofertas : ofertas.slice(0, A_LA_VISTA);
  return (
    <div className="px-1 pb-5 md:px-4">
      <div aria-hidden="true" className={cn(FILA, "text-tf-meta text-rail-muted h-7 max-md:hidden")}>
        <span />
        <span className="relative h-5">
          {rotulosDias(desde).map(({ dia, texto }) => (
            <span
              key={dia}
              className={cn(
                "absolute -translate-x-1/2 whitespace-nowrap",
                dia === DIAS - 1 && "text-rail-foreground font-semibold",
              )}
              ref={medidas({ left: `${sitio(dia) * 100}%` })}
            >
              {texto}
            </span>
          ))}
        </span>
        <span />
      </div>
      <ul aria-label="Ofertas abiertas">
        {visibles.map((oferta) => (
          <Fila
            key={oferta.pursuit_id}
            oferta={oferta}
            dia={oferta.pursuit_id === abierta?.pursuit_id ? (momento?.dia ?? null) : undefined}
            persona={persona?.user_id}
            onElegir={onElegir}
          />
        ))}
      </ul>
      {ofertas.length > A_LA_VISTA ? (
        <Button variant="link" className="h-11 px-3 md:h-9" aria-expanded={todas} onClick={() => setTodas(!todas)}>
          {todas ? "Ver menos" : `Ver las ${formatNumber(ofertas.length)}`}
        </Button>
      ) : null}
    </div>
  );
}

function Fila({
  oferta,
  dia,
  persona,
  onElegir,
}: {
  oferta: OfertaPulso;
  /** El día que cuenta la ficha si es la abierta (`null` si no tiene ninguno); si no, nada. */
  dia: number | null | undefined;
  persona: number | undefined;
  onElegir: (oferta: number, dia?: number) => void;
}) {
  const { pursuit_id: id, titulo, organo, responsable, quieta, momentos = [] } = oferta;
  const { latidos, resto } = trazo(momentos);
  const abierta = dia !== undefined;
  return (
    <li
      className={cn(
        FILA,
        "has-[>button:hover]:bg-rail-hover relative rounded-md py-2 transition-colors md:h-13 md:py-0",
        abierta && "bg-rail-hover",
      )}
    >
      <button
        type="button"
        aria-pressed={abierta}
        onClick={() => onElegir(id)}
        className="text-tf-body flex min-w-0 cursor-pointer items-center gap-3 text-left after:absolute after:inset-0 after:rounded-md"
      >
        <span
          aria-hidden="true"
          className="bg-rail-foreground text-rail text-tf-meta grid size-8 flex-none place-items-center rounded-full font-semibold max-md:hidden"
        >
          {responsable ? iniciales(responsable) : "–"}
        </span>
        <span className="min-w-0">
          <strong className="block truncate font-semibold">{nombreOferta(oferta)}</strong>
          {organo ? <span className="text-tf-meta text-rail-muted block truncate">{titulo}</span> : null}
          <span className="sr-only">
            . {responsable ? `La lleva ${responsable}` : "No la lleva nadie"}. Lo último: {ultimoDe(oferta)}.
          </span>
        </span>
      </button>
      <span className="relative h-10 max-md:order-last max-md:col-span-2 md:h-full">
        <svg
          viewBox={`0 0 ${ANCHO} ${ALTO}`}
          preserveAspectRatio="none"
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 size-full fill-none [&>path]:[vector-effect:non-scaling-stroke]"
        >
          <path d={resto} strokeWidth={quieta ? 4 : 2} className={quieta ? "stroke-sol" : "stroke-rail-line"} />
          <path
            d={latidos}
            strokeWidth={2.5}
            strokeLinejoin="round"
            className={quieta ? "stroke-rail-muted" : "stroke-cumbre-media"}
          />
        </svg>
        {/* Con el dedo no hay sitio para catorce días: se recorren desde la ficha. */}
        {momentos.map((momento) => (
          <button
            key={momento.dia}
            type="button"
            aria-pressed={dia === momento.dia}
            aria-label={`${nombreOferta(oferta)}, ${cuandoFue(momento)}. ${quienFue(momento)}: ${queHizo(momento)}`}
            onClick={() => onElegir(id, momento.dia)}
            className={cn(
              "hover:ring-rail-foreground absolute inset-y-1 z-10 -translate-x-1/2 cursor-pointer rounded-md hover:ring-1 max-md:hidden",
              dia === momento.dia
                ? "bg-rail-hover ring-rail-foreground ring-2"
                : persona != null && momento.actor_user_id === persona && "ring-orilla ring-1",
            )}
            ref={medidas({ left: `${sitio(momento.dia) * 100}%`, width: `${(1 / DIAS) * 100}%` })}
          />
        ))}
      </span>
      <span
        aria-hidden="true"
        className={cn(
          "tf-tnum text-tf-body text-right whitespace-nowrap",
          quieta ? "text-sol font-semibold" : "text-rail-foreground",
        )}
      >
        {ultimoDe(oferta)}
      </span>
    </li>
  );
}
