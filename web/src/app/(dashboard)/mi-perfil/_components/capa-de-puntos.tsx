"use client";

/** Lo que comparten los dos dibujos de Mi perfil: puntos dentro del SVG y la capa que dice cuál se señala. */

import type { PointerEvent, ReactNode } from "react";
import { Sitio } from "@/components/console/sitio";
import { cn } from "@/lib/utils";
import { puntoSenalado, trazoDePuntos, type Sitio as SitioPunto } from "../_lib/mar";

/** Un trazo de puntos y, debajo, su borde: separa los que se pisan. */
export function Puntos({ d, clase, grosor, borde }: { d: string; clase: string; grosor: number; borde?: number }) {
  const comun = { d, fill: "none", strokeLinecap: "round", vectorEffect: "non-scaling-stroke" } as const;
  return (
    <>
      {borde && <path {...comun} className="stroke-rio-5" strokeWidth={borde} />}
      <path {...comun} className={clase} strokeWidth={grosor} />
    </>
  );
}

/** El punto señalado, con su halo. */
export function PuntoSenalado({ sitio }: { sitio: SitioPunto | undefined }) {
  if (!sitio) return null;
  const d = trazoDePuntos([sitio]);
  return (
    <g>
      <g className="opacity-35">
        <Puntos d={d} clase="stroke-rail-foreground" grosor={26} />
      </g>
      <Puntos d={d} clase="stroke-rail-foreground" grosor={12} />
    </g>
  );
}

/**
 * Toda la superficie es la diana, y gana el punto más cercano: miden diez
 * píxeles. No es una parada del teclado; lo mismo se lee en la lista que cada
 * dibujo tiene al lado.
 */
export function CapaDePuntos({
  sitios,
  preferido,
  senalada,
  onSenalar,
  onElegir,
  children,
}: {
  sitios: readonly SitioPunto[];
  preferido: (i: number) => boolean;
  senalada: number;
  onSenalar: (i: number) => void;
  onElegir?: (i: number) => void;
  /** Qué dice el señalado. */
  children: ReactNode;
}) {
  const sitio = sitios[senalada];
  const buscar = (e: PointerEvent) => {
    const caja = e.currentTarget.getBoundingClientRect();
    return puntoSenalado(sitios, preferido, {
      x: e.clientX - caja.left,
      y: e.clientY - caja.top,
      ancho: caja.width,
      alto: caja.height,
    });
  };
  return (
    <>
      <button
        type="button"
        tabIndex={-1}
        aria-hidden="true"
        onPointerMove={(e) => onSenalar(buscar(e))}
        // Con el dedo no hay movimiento antes del toque.
        onPointerDown={(e) => onSenalar(buscar(e))}
        onPointerLeave={(e) => e.pointerType === "mouse" && onSenalar(-1)}
        onPointerUp={(e) => {
          const i = buscar(e);
          if (i >= 0) onElegir?.(i);
        }}
        className={cn("absolute inset-0", sitio && onElegir ? "cursor-pointer" : "cursor-default")}
      />
      {sitio && (
        <Sitio x={`${sitio.x / 10}%`} y={sitio.y}>
          <span
            className={cn(
              "border-border bg-popover text-popover-foreground text-tf-meta tf-tnum z-10 -translate-y-1/2 rounded-md border px-2 py-1 whitespace-nowrap shadow-md",
              // Se abre hacia el lado que tiene sitio.
              sitio.x > 500 ? "-translate-x-[calc(100%+1rem)]" : "translate-x-4",
            )}
          >
            <span className="block max-w-[40vw] truncate">{children}</span>
          </span>
        </Sitio>
      )}
    </>
  );
}
