import type * as React from "react";
import { cn } from "@/lib/utils";

/** Va en una lista con `divide-y`: qué es, cómo está y su acción. Lo que la acción abre sale debajo. */
export function Fila({
  id,
  titulo,
  detalle,
  espera = false,
  accion,
  children,
}: {
  id?: string;
  titulo: React.ReactNode;
  detalle?: React.ReactNode;
  /** El detalle pide que hagas algo. */
  espera?: boolean;
  accion?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <li id={id} className="scroll-mt-4 py-3 first:pt-0 last:pb-0">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-tf-body flex flex-wrap items-center gap-x-2 gap-y-1 font-medium break-words">{titulo}</p>
          {detalle && (
            <p className={cn("text-tf-meta mt-0.5 text-pretty", espera ? "text-warning" : "text-muted-foreground")}>
              {detalle}
            </p>
          )}
        </div>
        {accion && <div className="flex flex-none flex-wrap justify-end gap-2">{accion}</div>}
      </div>
      {children && <div className="mt-3">{children}</div>}
    </li>
  );
}

/** La lista de `Fila` de una tarjeta. */
export const LISTA_FILAS = "divide-divider divide-y";
