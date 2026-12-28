"use client";

import type * as React from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

/**
 * Antes de fijar como oferta prevista el precio de un escenario cuya base no
 * consta (ADR-032): la oferta se guarda sin IVA y con ella se calculan el margen
 * y la oferta económica, así que lo afirma una persona y no el botón.
 */
export function ConfirmarSinIva({
  precio,
  onCancelar,
  onConfirmar,
  volverA,
}: {
  /** El precio que espera confirmación; `null` = diálogo cerrado. */
  precio: number | null;
  onCancelar: () => void;
  onConfirmar: (precio: number) => void;
  /** Quién recibe el foco al cerrar: sin `DialogTrigger`, Radix lo deja en `body`. */
  volverA: React.RefObject<HTMLElement | null>;
}) {
  return (
    <Dialog open={precio != null} onOpenChange={(abierto) => !abierto && onCancelar()}>
      <DialogContent
        className="w-[min(30rem,calc(100vw-2rem))] p-5"
        onCloseAutoFocus={(evento) => {
          evento.preventDefault();
          volverA.current?.focus();
        }}
      >
        <DialogTitle className="pr-8">¿Este precio va sin IVA?</DialogTitle>
        <DialogDescription className="mt-1 mb-4">
          La oferta prevista se guarda sin IVA y la fuente no dice si el presupuesto lo lleva. Compruébalo en el pliego:
          si lo lleva, anota tú el importe sin IVA.
        </DialogDescription>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onCancelar}>
            Cancelar
          </Button>
          <Button size="sm" onClick={() => precio != null && onConfirmar(precio)}>
            Va sin IVA, usarlo
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
