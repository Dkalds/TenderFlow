"use client";

import { useLayoutEffect, useRef } from "react";
import { X } from "lucide-react";
import { PanelError, PanelLoading, StatCell, StatStrip } from "@/components/console/panel";
import { FichaOrgano } from "@/components/ficha/ficha-cabecera";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCurrency, formatFechaExpediente } from "@/lib/utils";
import type { Licitacion } from "../_lib/en-plazo/filtros";

/**
 * El inspector desde el clic hasta que llega la ficha, con lo que ya sabe la fila y el mismo
 * sitio para cerrar. Si no llega, lo dice aquí, al lado de lo que se estaba mirando.
 */
export function DetalleFichaEnCamino({
  idExterno,
  fila,
  error,
  onReintentar,
  onClose,
}: {
  idExterno: string;
  /** La de la lista; `undefined` en un enlace a una que no está en ella. */
  fila: Licitacion | undefined;
  error: unknown;
  onReintentar: () => void;
  onClose: () => void;
}) {
  const panel = useRef<HTMLElement>(null);
  // Al llegar la ficha, o al reintentar, se quita lo que tenía el foco: pasa a lo que la sustituye.
  useLayoutEffect(() => {
    const suyo = panel.current!;
    return () => {
      if (!suyo.contains(document.activeElement)) return;
      queueMicrotask(() => document.querySelector<HTMLElement>('[aria-label="Cerrar ficha"]')?.focus());
    };
  }, []);
  return (
    <aside
      ref={panel}
      aria-label="Ficha de la licitación"
      aria-busy={!error}
      className="bg-card flex min-h-0 min-w-0 flex-1 flex-col"
    >
      <div className="border-divider flex flex-none items-center justify-end gap-2 border-b px-4 py-2">
        {!error && <Skeleton className="mr-auto h-5 w-24" />}
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onClose}
          aria-label="Cerrar ficha"
          className="text-muted-foreground"
        >
          <X aria-hidden="true" />
        </Button>
      </div>
      <div className="flex min-h-0 flex-col gap-4 overflow-y-auto p-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="font-display text-tf-title font-semibold text-pretty">{fila?.titulo ?? idExterno}</h2>
          {/* Sin la provincia: la lista la saca del código y la ficha dice la publicada, y podría cambiar al llegar. */}
          {fila && <FichaOrgano licitacion={{ organo_contratacion: fila.organo_contratacion, ccaa: fila.ccaa }} />}
        </div>
        {fila && (
          <StatStrip columns={2}>
            <StatCell label="Importe" value={formatCurrency(fila.importe)} />
            <StatCell label="Fecha límite" value={formatFechaExpediente(fila.fecha_limite)} />
          </StatStrip>
        )}
        {error ? (
          <PanelError title="No se pudo cargar la licitación" error={error} onRetry={onReintentar} />
        ) : (
          <>
            <PanelLoading height={84} />
            <PanelLoading height={320} />
          </>
        )}
      </div>
    </aside>
  );
}
