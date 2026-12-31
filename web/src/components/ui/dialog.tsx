"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

const Dialog = DialogPrimitive.Root;
const DialogClose = DialogPrimitive.Close;

/** El velo y la X los comparte la hoja lateral (`sheet.tsx`). */
function DialogOverlay() {
  return (
    <DialogPrimitive.Overlay className="bg-scrim data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 fixed inset-0 z-50" />
  );
}

function CerrarX() {
  return (
    <DialogPrimitive.Close className="ring-offset-background focus-visible:ring-ring absolute top-4 right-4 rounded-sm opacity-70 transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none">
      <X className="h-4 w-4" aria-hidden="true" />
      <span className="sr-only">Cerrar</span>
    </DialogPrimitive.Close>
  );
}

/**
 * Centered modal (comparator, confirmations). Unlike Sheet/DropdownMenu/
 * Popover, this is **not** origin-aware on purpose — a modal isn't anchored
 * to a trigger, it appears centered in the viewport, so the default
 * `transform-origin: center` is correct here (apple-design §7 / emil-design-eng:
 * "modals are exempt — they keep transform-origin: center").
 *
 * Al cerrarse, el foco vuelve a lo que lo tenía al abrirse. Radix solo lo hace
 * con un `DialogTrigger`, y casi todos los de aquí los abre un botón suelto: sin
 * esto, el foco acaba en el documento.
 */
function DialogContent({
  className,
  children,
  sinOrigen,
  onOpenAutoFocus,
  onCloseAutoFocus,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & {
  /** A dónde va el foco si lo que se hizo en el diálogo quitó de la pantalla el botón que lo abrió. */
  sinOrigen?: () => HTMLElement | null | undefined;
}) {
  const origen = React.useRef<Element | null>(null);
  return (
    <DialogPrimitive.Portal>
      <DialogOverlay />
      <DialogPrimitive.Content
        className={cn(
          "border-border bg-popover text-popover-foreground data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 fixed top-1/2 left-1/2 z-50 -translate-x-1/2 -translate-y-1/2 rounded-xl border p-5 shadow-lg focus:outline-none",
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95",
          className,
        )}
        onOpenAutoFocus={(event) => {
          origen.current = document.activeElement;
          onOpenAutoFocus?.(event);
        }}
        onCloseAutoFocus={(event) => {
          onCloseAutoFocus?.(event);
          if (event.defaultPrevented) return;
          const antes = origen.current;
          const destino = antes?.isConnected && antes !== document.body ? antes : sinOrigen?.();
          if (!(destino instanceof HTMLElement)) return;
          event.preventDefault();
          destino.focus();
        }}
        {...props}
      >
        {children}
        <CerrarX />
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

function DialogTitle({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Title>) {
  // `pr-8`: el hueco del aspa, que va en absoluto sobre esta esquina.
  return (
    <DialogPrimitive.Title className={cn("text-tf-lede text-foreground pr-8 font-semibold", className)} {...props} />
  );
}

function DialogDescription({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Description>) {
  return <DialogPrimitive.Description className={cn("text-muted-foreground text-sm", className)} {...props} />;
}

export { CerrarX, Dialog, DialogClose, DialogOverlay, DialogContent, DialogTitle, DialogDescription };
