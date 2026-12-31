"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

/** La pregunta de `AvisoCambiosSinGuardar`. */
export function DialogoCambiosSinGuardar({ onQuedarse, onSalir }: { onQuedarse: () => void; onSalir: () => void }) {
  return (
    <Dialog open onOpenChange={(abierto) => (abierto ? undefined : onQuedarse())}>
      <DialogContent className="w-[420px] max-w-[calc(100vw-2rem)] p-5">
        <DialogTitle>Tienes cambios sin guardar</DialogTitle>
        <DialogDescription className="mt-1 mb-4">
          Si sales ahora se pierden. Puedes quedarte y guardarlos antes.
        </DialogDescription>
        <div className="flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onQuedarse}>
            Seguir editando
          </Button>
          <Button size="sm" onClick={onSalir}>
            Salir sin guardar
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
