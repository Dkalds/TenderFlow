"use client";

import type { ReactNode } from "react";
import { ScrollEdge, useScrollEdgeState } from "@/components/layout/scroll-edge";
import { cn } from "@/lib/utils";

/**
 * Fondo sólido y no vidrio: el contenido se desplaza en `#main-content`, que es
 * hermano de la barra, y nunca pasa por debajo de ella. El corte con lo que se
 * desplaza lo dibuja el borde de scroll (`scroll-edge.tsx`).
 */
const CABECERA = "@container/barra flex h-[52px] flex-none items-center gap-2 bg-background max-md:h-12";

/** En el Resumen la barra es del mapa: lleva los colores del marco. */
const DEL_MAPA =
  "dark bg-background text-foreground [--background:var(--rail)] [--ring:var(--sol)] md:[&_[data-slot=ambito-desplazable]]:pl-7";

/**
 * Y desde `md` flota sobre él. Solo mientras el mapa existe (`data-carta`): si la
 * pantalla falla, el aviso de error no queda debajo.
 */
const FLOTA =
  "md:[body:has([data-carta])_&]:absolute md:[body:has([data-carta])_&]:inset-x-0 md:[body:has([data-carta])_&]:top-0 md:[body:has([data-carta])_&]:bg-transparent";

/** La caja de la barra de ámbito: su fila, lo que cuelga de ella y el borde con lo que se desplaza. */
export function MarcoAmbito({
  delMapa,
  flota,
  soloDesdeMd,
  children,
  debajo,
}: {
  /** Se pinta como parte del mapa del Resumen. */
  delMapa: boolean;
  /** Va encima del mapa. Con un aviso debajo, no: taparía el titular. */
  flota: boolean;
  /** En móvil no hay nada que pintar en la fila. */
  soloDesdeMd: boolean;
  children: ReactNode;
  debajo: ReactNode;
}) {
  // El separador con el contenido no es fijo: aparece sólo cuando hay algo
  // desplazado por debajo de la barra.
  const scrolled = useScrollEdgeState();
  return (
    <div className={cn("relative z-30 flex-none", delMapa && DEL_MAPA, flota && FLOTA)}>
      <header
        data-slot="barra-ambito"
        className={cn(
          CABECERA,
          soloDesdeMd && "max-md:hidden",
          flota && !scrolled && "md:[body:has([data-carta])_&]:bg-transparent",
        )}
      >
        {children}
      </header>
      {debajo}
      {/* Detrás de la franja: el borde separa el cromo de lo que se desplaza
          en `#main-content`, y mientras la franja se ve el cromo acaba en ella. */}
      <ScrollEdge active={scrolled} />
    </div>
  );
}
