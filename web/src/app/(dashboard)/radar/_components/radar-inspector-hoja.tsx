"use client";

import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { filaActiva } from "../_hooks/use-radar-teclado";

/** El inspector entre `md` y `xl`, encima de la lista. Trae Radix: lo carga `radar-inspector-panel`. */
export function RadarInspectorHoja({
  abierta,
  onAbiertaChange,
  children,
}: {
  abierta: boolean;
  onAbiertaChange: (abierta: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <Sheet open={abierta} onOpenChange={onAbiertaChange}>
      <SheetContent
        side="right"
        data-slot="radar-inspector"
        // Descartar desde aquí se lleva la fila que la abrió y deja la siguiente.
        sinOrigen={filaActiva}
        // `p-0` porque el inspector trae su propio ritmo de márgenes, y
        // `[&>button]:hidden` esconde la X que el Sheet pone en `right-4
        // top-4`: ahí ya está el score de la señal, y el inspector tiene su
        // propio cierre rotulado en español.
        className="flex w-[min(28rem,92vw)] flex-col gap-0 p-0 sm:max-w-none [&>button]:hidden"
        aria-describedby={undefined}
      >
        <SheetTitle className="sr-only">Ficha de la señal</SheetTitle>
        {children}
      </SheetContent>
    </Sheet>
  );
}
