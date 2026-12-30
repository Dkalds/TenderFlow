import type * as React from "react";
import { SUPERFICIE_PANEL, TONO_PANEL, type TonoPanel } from "@/components/console/panel";
import { cn } from "@/lib/utils";

/**
 * Un bloque de Ajustes: a la izquierda qué es y qué efectos tiene, a la derecha
 * los controles. Por debajo de `lg` se apilan.
 */
export function BloqueAjuste({
  titulo,
  explicacion,
  lateral,
  tono,
  id,
  children,
}: {
  titulo: string;
  explicacion?: React.ReactNode;
  /** Bajo la explicación: un estado, un enlace. */
  lateral?: React.ReactNode;
  tono?: TonoPanel;
  id?: string;
  children: React.ReactNode;
}) {
  return (
    <section
      id={id}
      className={cn(
        SUPERFICIE_PANEL,
        "grid scroll-mt-4 gap-x-10 gap-y-4 px-4 py-5 md:px-6 lg:grid-cols-[17rem_minmax(0,1fr)]",
        tono && TONO_PANEL[tono],
      )}
    >
      <div>
        <h2 className="font-display text-tf-lede font-semibold text-balance">{titulo}</h2>
        {explicacion && (
          <div className="text-tf-body text-muted-foreground mt-1.5 max-w-[62ch] space-y-2 text-pretty">
            {explicacion}
          </div>
        )}
        {lateral && <div className="mt-3">{lateral}</div>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}
