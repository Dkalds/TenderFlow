"use client";

/** Las piezas de los dibujos del Investigador: un trazo de granos, la malla y los rótulos en su sitio. */

import type { ReactNode } from "react";
import { Sitio } from "@/components/console/sitio";
import { cn } from "@/lib/utils";
import { trazo, type Grano } from "../_lib/criba";
import { ATENUADO_SOLO } from "./sobre-banda";

/** Todos los granos de un color, en un solo trazo. */
export function Granos({ granos, grosor, className }: { granos: readonly Grano[]; grosor: number; className: string }) {
  if (granos.length === 0) return null;
  return <path d={trazo(granos)} fill="none" strokeLinecap="round" strokeWidth={grosor} className={className} />;
}

/** El tamiz: lo que no pasa se queda encima. */
export function Malla({ d, abierta = false }: { d: string; abierta?: boolean }) {
  return (
    <path
      d={d}
      fill="none"
      className="stroke-orilla"
      {...(abierta ? { strokeWidth: 1.5, strokeOpacity: 0.45, strokeDasharray: "3 7" } : { strokeWidth: 2.5 })}
    />
  );
}

/**
 * El dibujo a lo ancho. En una pantalla que le queda grande se centra, y el titular sigue en el margen
 * de la página, con la caja y las listas. Un titular que no cabe encima baja el dibujo.
 */
export function Lienzo({
  titular,
  sitioTitular,
  deAntes = false,
  className,
  children,
}: {
  titular: ReactNode;
  /** Hasta dónde llega y, como relleno, el alto de lo que hay dibujado debajo. */
  sitioTitular: string;
  /** Es todavía el dibujo de la respuesta anterior. */
  deAntes?: boolean;
  /** Su proporción. */
  className: string;
  children: ReactNode;
}) {
  return (
    <div className="grid grid-cols-1 *:[grid-area:1/1]">
      {titular && (
        <div className={cn("pointer-events-none z-10 self-start [&_button]:pointer-events-auto", sitioTitular)}>
          {titular}
        </div>
      )}
      <div
        aria-busy={deAntes}
        className={cn("relative mx-auto w-full max-w-[92rem] self-end", ATENUADO_SOLO, className)}
      >
        {children}
      </div>
    </div>
  );
}

/** Un rótulo en un punto del dibujo. Va en HTML para medir lo mismo a cualquier ancho. */
export function Rotulo({
  x,
  y,
  ancho,
  alto,
  className,
  children,
}: {
  x: number;
  y: number;
  /** Las medidas del dibujo, para pasar a tanto por ciento. */
  ancho: number;
  alto: number;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Sitio x={`${(x / ancho) * 100}%`} y={`${(y / alto) * 100}%`}>
      <span className={cn("w-max flex-none", className)}>{children}</span>
    </Sitio>
  );
}

/** Una franja del dibujo, de arriba abajo: el pie de una columna, y su diana. */
export function Franja({ x, w, ancho, children }: { x: number; w: number; ancho: number; children: ReactNode }) {
  const hueco = (parte: number) => (
    <svg aria-hidden="true" width={`${Math.max(0, parte / ancho) * 100}%`} height="0" className="flex-none" />
  );
  return (
    <div className="pointer-events-none absolute inset-0 flex">
      {hueco(x)}
      <div className="min-w-0 flex-1">{children}</div>
      {hueco(ancho - x - w)}
    </div>
  );
}

/** Qué vale un grano, si no es un contrato. */
export function Escala({
  cada,
  donde,
  className,
}: {
  cada: number;
  /** De qué parte del dibujo, si cada una tiene la suya. */
  donde?: string;
  className?: string;
}) {
  if (cada === 1) return null;
  return (
    <p className={cn("text-tf-meta", className)}>
      {donde ? `${donde}, cada` : "Cada"} punto son {cada} contratos
    </p>
  );
}
