"use client";

/** El límite que se mueve sobre un dibujo: la baja mínima, o hasta qué mes. Al soltarlo se pregunta. */

import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from "react";
import * as SliderPrimitive from "@radix-ui/react-slider";

/** Con las flechas no se suelta nada: cada una da un valor, y se pregunta cuando se para. */
const PAUSA_TECLADO_MS = 400;

const porCiento = (parte: number) => `${Math.max(0, parte) * 100}%`;

/** Dónde va el deslizador en su dibujo, en partes de uno: el hueco lo hacen dos SVG vacíos, como en `Sitio`. */
export function Carril({
  desde,
  ancho,
  y,
  children,
}: {
  desde: number;
  ancho: number;
  y: number;
  children: ReactNode;
}) {
  return (
    <div className="pointer-events-none absolute inset-0 z-10 flex flex-col">
      <svg aria-hidden="true" width="0" height={porCiento(y)} className="flex-none" />
      <div className="flex -translate-y-1/2">
        <svg aria-hidden="true" width={porCiento(desde)} height="0" className="flex-none" />
        <div className="pointer-events-auto min-w-0 flex-1">{children}</div>
        <svg aria-hidden="true" width={porCiento(1 - desde - ancho)} height="0" className="flex-none" />
      </div>
    </div>
  );
}

export function Deslizador({
  etiqueta,
  valor,
  min,
  max,
  dice,
  onMover,
  onSoltar,
}: {
  etiqueta: string;
  valor: number;
  min: number;
  max: number;
  /** El valor, en palabras. */
  dice: string;
  onMover: (valor: number) => void;
  onSoltar: (valor: number) => void;
}) {
  const conTeclado = useRef(false);
  const [pendiente, setPendiente] = useState<number | null>(null);
  const alParar = useEffectEvent((ultimo: number) => {
    setPendiente(null);
    onSoltar(ultimo);
  });
  useEffect(() => {
    if (pendiente === null) return;
    const espera = setTimeout(() => alParar(pendiente), PAUSA_TECLADO_MS);
    return () => clearTimeout(espera);
  }, [pendiente]);

  return (
    <SliderPrimitive.Root
      value={[Math.min(max, Math.max(min, valor))]}
      min={min}
      max={max}
      step={1}
      onKeyDown={() => {
        conTeclado.current = true;
      }}
      onPointerDown={() => {
        conTeclado.current = false;
        setPendiente(null);
      }}
      onValueChange={([nuevo]) => onMover(nuevo)}
      onValueCommit={([nuevo]) => (conTeclado.current ? setPendiente(nuevo) : onSoltar(nuevo))}
      // Medio pulgar de más por cada lado: así su centro cae en el valor.
      className="relative -mx-3 flex h-11 touch-none items-center select-none"
    >
      {/* El eje ya está dibujado debajo. */}
      <SliderPrimitive.Track className="h-full w-full grow" />
      <SliderPrimitive.Thumb
        aria-label={etiqueta}
        aria-valuetext={dice}
        className="border-rail bg-rail-foreground focus-visible:ring-sol diana-tactil relative block h-8 w-6 cursor-grab rounded-md border-2 focus-visible:ring-2 focus-visible:outline-none active:cursor-grabbing"
      >
        <svg viewBox="0 0 20 28" aria-hidden="true" className="stroke-rail size-full">
          <path d="M8 6V22M12 6V22" strokeWidth="1.5" />
        </svg>
      </SliderPrimitive.Thumb>
    </SliderPrimitive.Root>
  );
}
