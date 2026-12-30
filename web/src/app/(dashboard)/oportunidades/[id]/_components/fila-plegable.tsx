"use client";

import * as React from "react";
import { ChevronRight } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { cn } from "@/lib/utils";

/**
 * Un tramo del Resumen: su titular y los bloques que lo componen, pegados entre
 * sí y separados del tramo siguiente.
 */
export function Tramo({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  const tituloId = React.useId();
  return (
    <section aria-labelledby={tituloId} className="flex min-w-0 flex-col gap-3">
      <h2 id={tituloId} className="font-display text-tf-title font-semibold">
        {titulo}
      </h2>
      {children}
    </section>
  );
}

/** Varias `FilaPlegable` en una sola superficie, con un filete entre ellas. */
export function FilasPlegables({ children }: { children: React.ReactNode }) {
  return <div className={cn(SUPERFICIE_PANEL, "divide-divider divide-y")}>{children}</div>;
}

/**
 * El único desplegable de la ficha: la fila entera abre y cierra, y el título no
 * cambia de nombre al hacerlo. El cuerpo se monta al abrir, así que lo que
 * cuelga de él ni se descarga ni se pide hasta entonces.
 */
export function FilaPlegable({
  id,
  titulo,
  pista,
  abierta,
  onAlternar,
  accion,
  aviso,
  children,
}: {
  /** Ancla de `llevarA`: la fila recibe el foco. */
  id?: string;
  titulo: string;
  pista?: React.ReactNode;
  abierta: boolean;
  onAlternar: (abierta: boolean) => void;
  /** Un segundo control de la fila; va al lado del botón y no dentro. */
  accion?: React.ReactNode;
  /** Lo que tiene que verse también con la fila plegada. */
  aviso?: React.ReactNode;
  children: React.ReactNode;
}) {
  const cuerpoId = React.useId();
  return (
    <section id={id} tabIndex={id ? -1 : undefined} aria-label={titulo} className="min-w-0">
      <div className="flex flex-wrap items-center gap-x-2 pr-2 md:pr-3">
        <button
          type="button"
          aria-expanded={abierta}
          // Solo con el cuerpo montado: plegado no existe el id al que apuntar.
          aria-controls={abierta ? cuerpoId : undefined}
          onClick={() => onAlternar(!abierta)}
          className="tf-pressable flex min-w-0 flex-1 basis-64 items-center gap-2 rounded-xl px-4 py-3 text-left max-md:flex-wrap max-md:gap-y-0.5 md:px-5"
        >
          <ChevronRight
            aria-hidden="true"
            className={cn(
              // `rotate-90` escribe `rotate`, no `transform`: la transición nombra esa.
              "text-muted-foreground h-4 w-4 flex-none transition-[rotate]",
              abierta && "rotate-90",
            )}
          />
          <span className="text-tf-body flex-none font-semibold">{titulo}</span>
          {/* En móvil, la pista entera debajo del título y no cortada. */}
          {pista ? (
            <span className="text-muted-foreground text-tf-meta min-w-0 truncate max-md:basis-full max-md:pl-6 max-md:whitespace-normal">
              {pista}
            </span>
          ) : null}
        </button>
        {accion}
      </div>
      {aviso}
      {abierta ? (
        <div id={cuerpoId} className="border-divider border-t px-4 py-4 md:px-5">
          {children}
        </div>
      ) : null}
    </section>
  );
}
