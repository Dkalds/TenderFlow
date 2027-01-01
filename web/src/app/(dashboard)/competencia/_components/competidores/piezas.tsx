"use client";

/**
 * Lo que repiten Competidores y el análisis de una empresa: el titular de una sección y su
 * papel, los renglones de las tarjetas y el nombre que se pulsa.
 */

import * as React from "react";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { medidas } from "@/lib/medidas";
import { nombreCortoTecnologia } from "@/lib/tecnologias";
import { cn } from "@/lib/utils";

export const PAPEL = cn(SUPERFICIE_PANEL, "min-w-0");
export const CABECERA = "text-tf-meta text-muted-foreground px-3 py-2.5 font-normal whitespace-nowrap";
export const CELDA = "px-3 py-2.5";

/** Un renglón de una tarjeta (dentro de un `dl`): qué es, cuánto y frente a qué. */
export function Dato({ rotulo, valor, nota }: { rotulo: string; valor: string; nota?: string | null }) {
  return (
    <div className="border-divider flex items-baseline gap-2 border-t py-1.5">
      <dt className="text-tf-body text-muted-foreground w-24 flex-none">{rotulo}</dt>
      <dd className="tf-tnum flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-2">
        <strong className="font-semibold">{valor}</strong>
        {nota ? <span className="text-tf-meta text-muted-foreground min-w-0">{nota}</span> : null}
      </dd>
    </div>
  );
}

export function Apartado({
  titulo,
  nota,
  children,
}: {
  titulo: string;
  nota?: string | null;
  children: React.ReactNode;
}) {
  return (
    <section className="border-divider text-tf-body border-t py-2">
      <h4 className="text-muted-foreground flex items-baseline justify-between gap-2 font-normal">
        {titulo}
        {nota ? <span className="text-tf-meta">{nota}</span> : null}
      </h4>
      {children}
    </section>
  );
}

const TONOS = ["bg-primary", "bg-primary-ramp-3", "bg-primary-ramp-2", "bg-muted-foreground/40"];

/** Con qué tecnologías gana una empresa. `orden` fija el tono de cada una. */
export function ConQueGana({
  titulo,
  partes,
  orden,
}: {
  titulo: string;
  partes: readonly { valor: string; peso: number; cifra: string }[];
  orden: readonly string[];
}) {
  if (!partes.length) return null;
  const ordenadas = [...partes].sort((a, b) => orden.indexOf(a.valor) - orden.indexOf(b.valor));
  const tono = (valor: string) => TONOS[Math.min(Math.max(orden.indexOf(valor), 0), TONOS.length - 1)];
  return (
    <Apartado titulo={titulo}>
      <div aria-hidden="true" className="my-1.5 flex h-2 gap-0.5">
        {ordenadas.map(({ valor, peso }) => (
          <span key={valor} ref={medidas({ "flex-grow": String(peso) })} className={cn("rounded-sm", tono(valor))} />
        ))}
      </div>
      <ul className="tf-tnum flex flex-wrap gap-x-4">
        {ordenadas.map(({ valor, cifra }) => (
          <li key={valor} className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("size-2.5 rounded-sm", tono(valor))} />
            {nombreCortoTecnologia(valor)} {cifra}
          </li>
        ))}
      </ul>
    </Apartado>
  );
}

export function Seccion({
  titulo,
  nota,
  extra,
  className,
  children,
}: {
  titulo: string;
  nota?: string | null;
  /** A la derecha del titular: un conmutador, un buscador, de qué habla el dibujo. */
  extra?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className={cn("min-w-0", className)}>
      <div className="mb-3.5 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        {/* Crece y parte en dos líneas antes que mandar lo de la derecha a otra fila. */}
        <div className="max-w-3xl flex-1 basis-80">
          <h2 id={id} className="font-display text-tf-title md:text-tf-display font-semibold text-balance">
            {titulo}
          </h2>
          {nota ? <p className="text-muted-foreground mt-1">{nota}</p> : null}
        </div>
        {extra}
      </div>
      {children}
    </section>
  );
}

/** El nombre de una empresa: la lleva al resumen de arriba. */
export function NombreEmpresa({
  children,
  onPulsar,
  className,
}: {
  children: React.ReactNode;
  onPulsar: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onPulsar}
      className={cn(
        "diana-tactil decoration-muted-foreground/60 hover:decoration-foreground cursor-pointer text-left font-medium underline underline-offset-4 transition-colors",
        className,
      )}
    >
      {children}
    </button>
  );
}
