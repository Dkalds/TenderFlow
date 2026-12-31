"use client";

import type * as React from "react";
import { FraseBanda } from "@/app/(dashboard)/oportunidades/_components/banda";
import { MARCO } from "@/components/layout/marco";
import { cn } from "@/lib/utils";
import { FaroDibujo } from "./faro-dibujo";

/** La columna de la derecha, donde acaban los haces: una fila por haz, a su altura. Más estrecho, debajo del texto. */
export const COLUMNA_PLACAS =
  "relative grid gap-x-8 gap-y-3 px-4 pb-6 sm:grid-cols-2 md:px-7 lg:grid-cols-3 xl:absolute xl:top-[2.3%] xl:right-2.5 xl:bottom-[4.2%] xl:left-[83.4%] xl:auto-rows-fr xl:grid-cols-1 xl:gap-0 xl:p-0";

/** La banda que abre las dos pestañas: qué hay, qué hacer y, desde `xl`, el faro. */
export function BandaFaro({
  frase,
  texto,
  acciones,
  children,
  ...dibujo
}: {
  frase: React.ComponentProps<typeof FraseBanda>;
  texto?: React.ReactNode;
  acciones: React.ReactNode;
  /** Lo que va en la columna de las placas (`COLUMNA_PLACAS`). */
  children?: React.ReactNode;
} & React.ComponentProps<typeof FaroDibujo>) {
  return (
    <div className={cn(MARCO, "relative flex-none overflow-hidden xl:h-[25.25rem] xl:[@media(max-height:52rem)]:h-80")}>
      <FaroDibujo {...dibujo} />
      <div className="relative px-4 pt-4 pb-6 md:px-7 xl:w-[45%]">
        <FraseBanda {...frase} />
        {texto && <p className="text-tf-lede mt-2 max-w-[46ch] font-normal text-pretty">{texto}</p>}
        <div className="mt-4 flex flex-wrap items-center gap-2">{acciones}</div>
      </div>
      {children}
    </div>
  );
}
