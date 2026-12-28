"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

const Sheet = DialogPrimitive.Root;
const SheetPortal = DialogPrimitive.Portal;

function SheetOverlay({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Overlay>) {
  return (
    <DialogPrimitive.Overlay
      className={cn(
        "bg-scrim data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 fixed inset-0 z-50",
        "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
        className,
      )}
      {...props}
    />
  );
}

interface SheetContentProps extends React.ComponentProps<typeof DialogPrimitive.Content> {
  side?: "top" | "right" | "bottom" | "left";
}

/** Symmetric enter/exit path per side (apple-design §7): a panel that slides
 *  in from an edge must dismiss back the same way, never a different one. */
const SIDE_TRANSITIONS: Record<NonNullable<SheetContentProps["side"]>, string> = {
  right: "data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right",
  left: "data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left",
  top: "data-[state=closed]:slide-out-to-top data-[state=open]:slide-in-from-top",
  bottom: "data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom",
};

/** Hueco de la muesca y del indicador de inicio (`viewport-fit=cover`) en las
 *  hojas laterales, que llegan a los bordes de la pantalla. Va en bordes
 *  transparentes y no en relleno porque los inspectores pasan `p-0` y lo
 *  anularían; el fondo de la hoja pinta debajo del borde y la X, absoluta, se
 *  sitúa dentro de él. Las hojas de abajo ya apartan su pie a mano. */
const HUECO_MUESCA = {
  right:
    "border-y-transparent border-r-transparent border-t-[length:env(safe-area-inset-top,0px)] border-b-[length:env(safe-area-inset-bottom,0px)] border-r-[length:env(safe-area-inset-right,0px)]",
  left: "border-y-transparent border-l-transparent border-t-[length:env(safe-area-inset-top,0px)] border-b-[length:env(safe-area-inset-bottom,0px)] border-l-[length:env(safe-area-inset-left,0px)]",
} as const;

function SheetContent({ className, side = "right", children, ...props }: SheetContentProps) {
  return (
    <SheetPortal>
      <SheetOverlay />
      <DialogPrimitive.Content
        className={cn(
          "bg-popover text-popover-foreground data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 fixed z-50 gap-4 p-6 shadow-lg focus:outline-none",
          // Curva de cajón en la entrada y en la salida: arranca rápido y se
          // posa sin rebote, como un panel que se desliza desde el borde.
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:anim-ease-drawer data-[state=closed]:anim-ease-drawer",
          SIDE_TRANSITIONS[side],
          side === "right" &&
            cn("border-border inset-y-0 right-0 h-full w-3/4 border-l sm:max-w-sm", HUECO_MUESCA.right),
          side === "left" && cn("border-border inset-y-0 left-0 h-full w-3/4 border-r sm:max-w-sm", HUECO_MUESCA.left),
          side === "top" && "border-border inset-x-0 top-0 border-b",
          side === "bottom" && "border-border inset-x-0 bottom-0 border-t",
          className,
        )}
        {...props}
      >
        {children}
        <DialogPrimitive.Close className="ring-offset-background focus-visible:ring-ring absolute top-4 right-4 rounded-sm opacity-70 transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none">
          <X className="h-4 w-4" aria-hidden="true" />
          <span className="sr-only">Cerrar</span>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </SheetPortal>
  );
}

const SheetHeader = ({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) => (
  <div className={cn("flex flex-col space-y-2 text-center sm:text-left", className)} {...props} />
);
SheetHeader.displayName = "SheetHeader";

function SheetTitle({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Title>) {
  return <DialogPrimitive.Title className={cn("text-tf-lede text-foreground font-semibold", className)} {...props} />;
}

function SheetDescription({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Description>) {
  return <DialogPrimitive.Description className={cn("text-muted-foreground text-sm", className)} {...props} />;
}

export { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription };
