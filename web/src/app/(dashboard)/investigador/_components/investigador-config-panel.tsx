"use client";

/**
 * La línea entre la caja y la lista: a la izquierda, el asistente (cuando hay
 * una búsqueda hecha); a la derecha, «Opciones avanzadas» —cuántos resultados
 * traer, con qué modelo responde el asistente y, solo cuando gobierna algo, qué
 * tipo de coincidencia pesa más.
 *
 * Una línea al pie del panel de la caja, y no un panel propio: cada uno que se
 * añade empuja el primer resultado hacia abajo. Las opciones van plegadas porque casi nadie las toca, con los
 * nombres de quien busca, no los del motor: «Resultados» y no `top_k`, «Tipo de
 * coincidencia» y no un peso numérico de la fusión. La API sigue recibiendo
 * `top_k` y `alpha` tal cual (`use-investigador.ts`).
 *
 * El plegado es estado de esta pieza: no lo mira nadie más. El cuerpo
 * (`investigador-config-cuerpo.tsx`) solo se monta desplegado y llega en un
 * chunk aparte: con él montado y oculto, Radix Select y Slider viajaban en el
 * First Load para un panel que arranca cerrado.
 */

import { lazy, Suspense, useId, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { InvestigadorConfigCuerpoProps } from "./investigador-config-cuerpo";

const InvestigadorConfigCuerpo = lazy(() =>
  import("./investigador-config-cuerpo").then((modulo) => ({ default: modulo.InvestigadorConfigCuerpo })),
);

interface Props extends InvestigadorConfigCuerpoProps {
  /** Lo que va a la izquierda de la línea. */
  children?: ReactNode;
}

export function InvestigadorConfigPanel({ children, ...props }: Props) {
  const [abierto, setAbierto] = useState(false);
  const idPanel = useId();

  return (
    <div className="border-divider mt-4 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        {children}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setAbierto((previo) => !previo)}
          aria-expanded={abierto}
          aria-controls={idPanel}
          className="ml-auto"
        >
          Opciones avanzadas
          {/* `rotate-*` escribe `rotate:`, no `transform:`: la transición tiene
              que nombrarlo o no anima. */}
          <ChevronDown
            className={cn("text-muted-foreground transition-[rotate]", abierto && "rotate-180")}
            aria-hidden="true"
          />
        </Button>
      </div>
      {/* El contenedor existe siempre para que `aria-controls` apunte a algo. */}
      <div id={idPanel} hidden={!abierto} className="border-divider mt-2 border-t pt-3 pb-1.5">
        {abierto && (
          <Suspense fallback={<Skeleton className="h-14 w-full" />}>
            <InvestigadorConfigCuerpo {...props} />
          </Suspense>
        )}
      </div>
    </div>
  );
}
