"use client";

import { useState } from "react";

import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { cambio, corto, mesLargo, mil, type Ambito } from "../_lib/cifras";
import { curva, mesDeTecla } from "../_lib/formas";

const ANCHO = 1000;
/** Lo que baja la última fila para dejar sitio a los años. */
const PIE = 30;

/**
 * Los dos años de cada tecnología, una cresta por fila y todas a la misma escala. Con el
 * puntero o las flechas se lee un mes entero; el nombre abre el panorama de esa tecnología.
 */
export function Relieve({
  filas,
  meses,
  encendidas,
  onElegir,
}: {
  filas: readonly Ambito[];
  meses: readonly string[];
  /** Las que van en claro mientras no se señala ninguna. */
  encendidas: readonly string[];
  /** Ausente si las filas no se abren (los códigos CPV). */
  onElegir?: (codigo: string) => void;
}) {
  const [mes, setMes] = useState<number | null>(null);
  const [fila, setFila] = useState<string | null>(null);
  const pocas = filas.length <= 8;
  const paso = pocas ? 74 : 46;
  const cresta = pocas ? 128 : 96;
  const suelo = (i: number) => cresta + 8 + i * paso;
  const alto = suelo(filas.length - 1) + PIE;
  const tope = Math.max(1, ...filas.flatMap((a) => a.por_mes));
  const x = (i: number) => (i / 23) * ANCHO;
  const luce = (codigo: string) => (fila ? fila === codigo : encendidas.includes(codigo));
  const actual = mes ?? 23;
  const delMes = (i: number) => `${mesLargo(meses[i])} de ${meses[i].slice(0, 4)}`;

  const bajoPuntero = (e: React.PointerEvent<HTMLDivElement>) => {
    const caja = e.currentTarget.getBoundingClientRect();
    const cual = Math.floor((e.clientY - caja.top - suelo(0) + paso) / paso);
    setMes(Math.min(23, Math.max(0, Math.round(((e.clientX - caja.left) / caja.width) * 23))));
    setFila(filas[Math.min(filas.length - 1, Math.max(0, cual))].codigo);
  };
  const soltar = () => {
    setMes(null);
    setFila(null);
  };
  const enFila = (i: number) => medidas({ top: `${suelo(i) - paso}px`, height: `${paso}px` });

  return (
    <div
      onPointerLeave={(e) => e.pointerType === "mouse" && soltar()}
      className="grid grid-cols-[7rem_minmax(0,1fr)_4.5rem] gap-x-2 @3xl:grid-cols-[13rem_minmax(0,1fr)_11rem] @3xl:gap-x-4"
    >
      <p className="text-tf-body text-rail-foreground col-span-2">Licitaciones publicadas cada mes</p>
      <p aria-hidden="true" className="text-tf-meta text-rail-foreground grid items-end text-right @3xl:grid-cols-2">
        <span>{mes == null ? "en un año" : `${mesLargo(meses[mes]).slice(0, 3)} ${meses[mes].slice(0, 4)}`}</span>
        <span className="@max-3xl:hidden">{mes == null && "frente al anterior"}</span>
      </p>

      <ul className="relative" ref={medidas({ height: `${alto}px` })}>
        {filas.map((a, i) => {
          const clase = cn(
            "text-tf-meta @3xl:text-tf-body line-clamp-2 text-left font-medium text-pretty",
            luce(a.codigo) ? "text-foreground" : "text-rail-foreground",
          );
          return (
            <li key={a.codigo} ref={enFila(i)} className="absolute inset-x-0 flex flex-col justify-end">
              {onElegir ? (
                <button
                  type="button"
                  onClick={() => onElegir(a.codigo)}
                  onPointerEnter={() => setFila(a.codigo)}
                  className={cn(clase, "diana-tactil cursor-pointer underline-offset-4 hover:underline")}
                >
                  {corto(a)}
                </button>
              ) : (
                <span className={clase}>{corto(a)}</span>
              )}
            </li>
          );
        })}
      </ul>

      <div
        role="slider"
        tabIndex={0}
        aria-label="Licitaciones de cada mes"
        aria-valuemin={1}
        aria-valuemax={24}
        aria-valuenow={actual + 1}
        aria-valuetext={`${delMes(actual)}: ${filas.map((a) => `${corto(a)}, ${mil(a.por_mes[actual])}`).join("; ")}`}
        onKeyDown={(e) => {
          const destino = mesDeTecla(e.key, actual, 23);
          if (destino == null) return;
          e.preventDefault();
          setMes(destino);
        }}
        onPointerDown={bajoPuntero}
        onPointerMove={bajoPuntero}
        onBlur={soltar}
        className="relative touch-pan-y"
      >
        <svg
          viewBox={`0 0 ${ANCHO} ${alto}`}
          preserveAspectRatio="none"
          aria-hidden="true"
          className="absolute inset-0 size-full"
        >
          <path d={`M${ANCHO / 2} 0V${alto - 24}`} vectorEffect="non-scaling-stroke" className="stroke-rail-line" />
          {filas.map((a, i) => {
            const linea = curva(a.por_mes.map((v, j) => [x(j), suelo(i) - (v / tope) * cresta]));
            const on = luce(a.codigo);
            return (
              <g key={a.codigo}>
                <path
                  d={`${linea}V${suelo(i)}H0Z`}
                  className={cn("transition-colors duration-110", on ? "fill-rio-1" : "fill-cumbre-oferta")}
                />
                <path
                  d={linea}
                  strokeWidth={on ? 2.5 : 1.5}
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  className={cn("fill-none transition-colors duration-110", on ? "stroke-orilla" : "stroke-orilla/55")}
                />
              </g>
            );
          })}
          {mes != null && (
            <path d={`M${x(mes)} 0V${alto - 24}`} vectorEffect="non-scaling-stroke" className="stroke-foreground/70" />
          )}
        </svg>
        <span
          aria-hidden="true"
          className="text-tf-meta text-rail-foreground pointer-events-none absolute bottom-0 left-0"
        >
          {meses[0].slice(0, 4)}
        </span>
        <span
          aria-hidden="true"
          className="text-tf-meta text-rail-foreground pointer-events-none absolute bottom-0 left-1/2 pl-2"
        >
          {meses[12].slice(0, 4)}
        </span>
      </div>

      <ul className="relative">
        {filas.map((a, i) => (
          <li
            key={a.codigo}
            ref={enFila(i)}
            className="absolute inset-x-0 grid content-end items-baseline text-right @3xl:grid-cols-2"
          >
            <span className="font-display text-tf-lede leading-tight font-semibold">
              {mil(mes == null ? a.actual : a.por_mes[mes])}
            </span>
            <span className="text-tf-micro @3xl:text-tf-body text-rail-foreground">{mes == null && cambio(a)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
