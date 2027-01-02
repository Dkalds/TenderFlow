"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { CerrarX, DialogOverlay, type SinOrigen, useVueltaDelFoco } from "@/components/ui/dialog";
import { salidaAlDesmontar } from "@/components/ui/salida-al-desmontar";
import { cn } from "@/lib/utils";

/** Cada hoja sale por el borde por el que entró (apple-design §7).
 *
 *  El hueco de la muesca y del indicador de inicio (`viewport-fit=cover`) lo
 *  lleva la hoja lateral, que llega a los bordes de la pantalla. Va en bordes
 *  transparentes y no en relleno porque los inspectores pasan `p-0` y lo
 *  anularían; el fondo de la hoja pinta debajo del borde y la X, absoluta, se
 *  sitúa dentro de él. Las hojas de abajo ya apartan su pie a mano. */
const LADO = {
  right: cn(
    "data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right",
    "border-border inset-y-0 right-0 h-full w-3/4 border-l sm:max-w-sm",
    "border-y-transparent border-r-transparent border-t-[length:env(safe-area-inset-top,0px)] border-b-[length:env(safe-area-inset-bottom,0px)] border-r-[length:env(safe-area-inset-right,0px)]",
  ),
  bottom:
    "data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom border-border inset-x-0 bottom-0 border-t",
};

function SheetContent({
  className,
  side = "right",
  children,
  onOpenAutoFocus,
  sinOrigen,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & { side?: keyof typeof LADO; sinOrigen?: SinOrigen }) {
  const foco = useVueltaDelFoco(sinOrigen);
  return (
    <DialogPrimitive.Portal>
      <DialogOverlay />
      <DialogPrimitive.Content
        ref={salidaAlDesmontar}
        className={cn(
          "bg-popover text-popover-foreground data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 fixed z-50 gap-4 p-6 shadow-lg focus:outline-none",
          // Curva de cajón en la entrada y en la salida: arranca rápido y se
          // posa sin rebote, como un panel que se desliza desde el borde.
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:anim-ease-drawer data-[state=closed]:anim-ease-drawer",
          LADO[side],
          className,
        )}
        {...foco}
        // Varias hojas eligen a dónde entra el foco: antes se anota de dónde venía.
        onOpenAutoFocus={(event) => {
          foco.onOpenAutoFocus();
          onOpenAutoFocus?.(event);
        }}
        {...props}
      >
        {children}
        <CerrarX />
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

function SheetHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col space-y-2 text-center sm:text-left", className)} {...props} />;
}

// Sin el `pr-8` de `DialogTitle`: en varias hojas el título va centrado o comparte fila.
function SheetTitle({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Title>) {
  return <DialogPrimitive.Title className={cn("text-tf-lede text-foreground font-semibold", className)} {...props} />;
}

export { SheetContent, SheetHeader, SheetTitle };
export { Dialog as Sheet, DialogDescription as SheetDescription } from "@/components/ui/dialog";
