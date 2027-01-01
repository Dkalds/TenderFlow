"use client";

import { useState } from "react";

import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { mesLargo, mil } from "../_lib/cifras";
import { curva, mesDeTecla } from "../_lib/formas";

const ANCHO = 1200;
const ALTO = 240;
const SUELO = 206;

/** El último año mes a mes sobre el anterior. Se recorre con el puntero, el dedo o las flechas. */
export function CurvaMensual({ meses, porMes }: { meses: readonly string[]; porMes: readonly number[] }) {
  const [elegido, setElegido] = useState<number | null>(null);
  const antes = porMes.slice(0, 12);
  const ahora = porMes.slice(12);
  const delAnio = meses.slice(12);
  // Con cuatro licitaciones al mes, la escala sola haría una montaña de cada una.
  const tope = Math.max(8, ...porMes);
  const x = (i: number) => (i / 11) * ANCHO;
  const y = (v: number) => SUELO - (v / tope) * 190;
  const linea = (valores: readonly number[]) => curva(valores.map((v, i) => [x(i), y(v)]));

  const pico = ahora.indexOf(Math.max(...ahora));
  const mes = elegido ?? pico;
  const sitio = (valor: number) => medidas({ left: `${(mes / 11) * 100}%`, top: `${(y(valor) / ALTO) * 100}%` });
  const bajoPuntero = (e: React.PointerEvent<HTMLDivElement>) => {
    const caja = e.currentTarget.getBoundingClientRect();
    setElegido(Math.min(11, Math.max(0, Math.round(((e.clientX - caja.left) / caja.width) * 11))));
  };

  return (
    <>
      <div className="text-tf-meta flex flex-wrap items-center gap-x-5 gap-y-1.5 px-4 pt-6 pb-3 md:px-6">
        <p className="text-tf-body mr-auto max-md:basis-full">
          Licitaciones publicadas cada mes. El que más, {mesLargo(delAnio[pico])}: {mil(ahora[pico])}.
        </p>
        <span className="flex items-center gap-1.5">
          <span aria-hidden="true" className="border-orilla bg-rio-4 h-2.5 w-4.5 border-t-2" />
          Último año
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden="true" className="bg-rail-muted h-0.5 w-4.5" />
          El anterior
        </span>
      </div>
      <div
        role="slider"
        tabIndex={0}
        aria-label="Licitaciones de cada mes"
        aria-valuemin={1}
        aria-valuemax={12}
        aria-valuenow={mes + 1}
        aria-valuetext={`${mesLargo(delAnio[mes])}: ${mil(ahora[mes])}, y ${mil(antes[mes])} un año antes`}
        onKeyDown={(e) => {
          const destino = mesDeTecla(e.key, mes, 11);
          if (destino == null) return;
          e.preventDefault();
          setElegido(destino);
        }}
        onPointerDown={bajoPuntero}
        onPointerMove={bajoPuntero}
        // Al levantar el dedo también «sale»: la cifra se queda hasta tocar fuera.
        onPointerLeave={(e) => e.pointerType === "mouse" && setElegido(null)}
        onBlur={() => setElegido(null)}
        className="relative mx-4 h-48 touch-pan-y focus-visible:outline-offset-4 md:mx-6 md:h-60"
      >
        <svg
          viewBox={`0 0 ${ANCHO} ${ALTO}`}
          preserveAspectRatio="none"
          aria-hidden="true"
          className="absolute inset-0 size-full"
        >
          <path d={`${linea(ahora)}V${ALTO}H0Z`} className="fill-rio-4" />
          <path
            d={linea(antes)}
            strokeWidth={2}
            vectorEffect="non-scaling-stroke"
            strokeLinejoin="round"
            className="stroke-rail-muted fill-none"
          />
          <path
            d={linea(ahora)}
            strokeWidth={2.5}
            vectorEffect="non-scaling-stroke"
            strokeLinejoin="round"
            className="stroke-orilla fill-none"
          />
        </svg>
        {delAnio.map((m, i) => (
          <span
            key={m}
            aria-hidden="true"
            ref={medidas({ left: `${(i / 11) * 100}%` })}
            className={cn(
              "text-tf-micro md:text-tf-meta text-rail-foreground pointer-events-none absolute bottom-1.5 -translate-x-1/2",
              i === 0 && "translate-x-2",
              i === 11 && "-translate-x-[calc(100%+0.5rem)]",
              i % 2 === 1 && i !== 11 && "@max-3xl:hidden",
              i === 10 && "@max-3xl:hidden",
            )}
          >
            {mesLargo(m).slice(0, 3)}
          </span>
        ))}
        {elegido != null && (
          <>
            <span
              aria-hidden="true"
              ref={medidas({ left: `${(mes / 11) * 100}%` })}
              className="bg-foreground/60 pointer-events-none absolute top-0 bottom-8 w-px"
            />
            <Punto ref={sitio(antes[mes])} className="bg-rail-muted" />
          </>
        )}
        <Punto ref={sitio(ahora[mes])} className="bg-orilla" />
        {elegido != null && (
          <div
            aria-hidden="true"
            ref={medidas({ left: `${(mes / 11) * 100}%` })}
            className={cn(
              "bg-rail-foreground text-rail text-tf-meta pointer-events-none absolute top-0 z-10 rounded-md px-3 py-1.5 whitespace-nowrap shadow-md",
              mes < 6 ? "translate-x-3.5" : "-translate-x-[calc(100%+0.875rem)]",
            )}
          >
            <span className="block font-semibold">
              {mil(ahora[mes])} en {mesLargo(delAnio[mes])}
            </span>
            {mil(antes[mes])} un año antes
          </div>
        )}
      </div>
    </>
  );
}

const Punto = ({ className, ref }: { className: string; ref: React.Ref<HTMLSpanElement> }) => (
  <span
    ref={ref}
    aria-hidden="true"
    className={cn(
      "border-rail pointer-events-none absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2",
      className,
    )}
  />
);
