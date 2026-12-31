"use client";

import * as React from "react";
import { Sitio } from "@/components/console/sitio";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import { cn } from "@/lib/utils";
import { GO_NO_GO } from "../../_lib/en-juego";
import {
  anchosDelRio,
  cauce,
  curvaDeNivel,
  dique,
  DIQUE_X,
  LIENZO,
  mar,
  rotulosQueCaben,
  type SitioBoya,
  sitiosDeBoyas,
  TOPE_BOYAS,
  TRAMO_DECISION,
} from "../../_lib/rio";

export interface Boya {
  id: number;
  nombre: string;
  detalle: string;
  /** Espera por ti: la decisión pendiente o lo que cierra hoy. */
  urgente: boolean;
  elegida: boolean;
}

/** De la orilla al fondo. */
const CAPAS = [
  [0, "fill-rio-1"],
  [13, "fill-rio-2"],
  [27, "fill-rio-3"],
  [42, "fill-rio-4"],
  [58, "fill-rio-5"],
] as const;
const CURVAS = [
  [20, 0.2],
  [44, 0.14],
  [74, 0.1],
  [110, 0.07],
  [154, 0.05],
] as const;

const FASE_DECISION = 2;

const enX = (x: number) => `${(x / LIENZO.ancho) * 100}%`;
const enY = (y: number) => `${(y / LIENZO.alto) * 100}%`;

/**
 * El río de «En juego»: el ancho es el importe de cada fase, el dique es el
 * Go/No-Go y cada boya, una oportunidad.
 *
 * Es un dibujo de lo que ya dicen las fases y las tarjetas, así que queda fuera
 * del árbol de accesibilidad y del tabulador; con el ratón, una boya lleva a su
 * tarjeta.
 */
export function RioDibujo({
  importes,
  espera,
  boyas,
  onElegir,
}: {
  /** Las cinco fases abiertas y lo ganado, que es el mar. */
  importes: readonly number[];
  /** Hay algo en «Decisión»: el tramo y el dique van en amarillo. */
  espera: boolean;
  /** Las boyas de cada fase abierta, lo que antes cierra primero. */
  boyas: readonly (readonly Boya[])[];
  onElegir: (id: number) => void;
}) {
  const anchos = useValoresAnimados(anchosDelRio(importes));
  const idTramo = React.useId();
  const orilla = [mar(), cauce(anchos)];
  const presa = dique(anchos);
  const flotan = boyas.flatMap((suyas, fase) => {
    const sitios = sitiosDeBoyas(anchos, fase, Math.min(suyas.length, TOPE_BOYAS));
    return sitios.map((sitio, i) => ({ boya: suyas[i], sitio, espera: fase === FASE_DECISION }));
  });
  // Primero la elegida y lo que espera decisión: si dos rótulos se pisan, se queda el suyo.
  const rotuladas = rotulosQueCaben(
    flotan
      .filter(({ boya, sitio }) => boya.elegida || (sitio.holgada && (boya.urgente || sitio.dentro)))
      .sort((a, b) => +b.boya.elegida - +a.boya.elegida || +b.espera - +a.espera)
      .map(({ sitio }) => sitio),
  );

  return (
    <div aria-hidden="true" className="absolute inset-0">
      <svg viewBox={`0 0 ${LIENZO.ancho} ${LIENZO.alto}`} preserveAspectRatio="none" className="absolute size-full">
        <clipPath id={idTramo}>
          <rect x={TRAMO_DECISION.x} y="0" width={TRAMO_DECISION.ancho} height={LIENZO.alto} />
        </clipPath>
        {CURVAS.map(([lejos, opacidad]) => (
          <path
            key={lejos}
            d={curvaDeNivel(anchos, lejos)}
            fill="none"
            className="stroke-orilla"
            strokeOpacity={opacidad}
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {orilla.map((d, i) => (
          <path
            key={i}
            d={d}
            fill="none"
            className="stroke-orilla"
            strokeWidth="4"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <path
          d={orilla[1]}
          fill="none"
          clipPath={`url(#${idTramo})`}
          className={espera ? "stroke-sol" : "stroke-orilla"}
          strokeWidth="6"
          vectorEffect="non-scaling-stroke"
        />
        <path d={orilla[0]} className="fill-rio-1" />
        <path d={orilla[1]} className="fill-rio-1" />
        <path d={mar(26)} className="fill-rio-2" />
        {CAPAS.slice(1).map(([hondo, clase]) => (
          <path key={hondo} d={cauce(anchos, hondo)} className={clase} />
        ))}
        <line
          x1={DIQUE_X}
          x2={DIQUE_X}
          y1={presa.y}
          y2={presa.y + presa.alto}
          className={espera ? "stroke-sol" : "stroke-orilla"}
          strokeWidth="8"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      </svg>

      <Sitio x={enX(DIQUE_X)} y={enY(presa.y)}>
        <span
          className={cn(
            "font-display text-tf-meta -mt-2 -translate-x-1/2 -translate-y-full font-semibold whitespace-nowrap",
            espera ? "text-sol" : "text-orilla",
          )}
        >
          {GO_NO_GO}
        </span>
      </Sitio>

      {flotan.map(({ boya, sitio }) => (
        <BoyaDeOportunidad
          key={boya.id}
          boya={boya}
          sitio={sitio}
          rotulada={rotuladas.has(sitio)}
          onElegir={onElegir}
        />
      ))}
    </div>
  );
}

function BoyaDeOportunidad({
  boya,
  sitio: { x, y, dentro, desde, bajoOrilla, holgada },
  rotulada,
  onElegir,
}: {
  boya: Boya;
  sitio: SitioBoya;
  /** Con el rótulo siempre a la vista; las demás lo enseñan al pasar por encima. */
  rotulada: boolean;
  onElegir: (id: number) => void;
}) {
  return (
    <Sitio x={enX(x)} y={enY(y)}>
      <button
        type="button"
        tabIndex={-1}
        onClick={() => onElegir(boya.id)}
        className="group/boya pointer-events-auto relative grid size-6 flex-none -translate-1/2 cursor-pointer place-items-center hover:z-10"
      >
        <span
          className={cn(
            "border-rail rounded-full border-2",
            boya.urgente ? "bg-sol size-4.5" : "bg-rail-foreground size-3.5",
            boya.elegida && "ring-foreground/45 ring-4",
          )}
        />
        <span
          className={cn(
            "text-tf-micro pointer-events-none absolute top-1/2 w-max leading-tight",
            boya.urgente ? "text-sol" : "text-foreground",
            // Dentro del agua, lo que queda hasta el dique; debajo, `ANCHO_ROTULO`.
            dentro
              ? ["left-full -translate-y-1/2 pl-0.5 text-left", holgada ? "max-w-28" : "max-w-20"]
              : ["max-w-30", desde < x - 12 ? "right-0 text-right" : "left-0 text-left"],
          )}
        >
          {/* Debajo del río no hay nada más; encima están el titular y el rótulo del dique. */}
          {dentro ? null : <svg width="0" height={bajoOrilla} />}
          <span
            className={cn(
              "flex flex-col rounded-sm",
              !rotulada && "bg-rail px-1.5 py-1 opacity-0 transition-opacity group-hover/boya:opacity-100",
            )}
          >
            <span className="truncate font-semibold">{boya.nombre}</span>
            <span className="tf-tnum truncate">{boya.detalle}</span>
          </span>
        </span>
      </button>
    </Sitio>
  );
}
