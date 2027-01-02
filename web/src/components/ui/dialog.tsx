"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { salidaAlDesmontar } from "@/components/ui/salida-al-desmontar";
import { cn } from "@/lib/utils";

const Dialog = DialogPrimitive.Root;
const DialogClose = DialogPrimitive.Close;

/** El velo y la X los comparte la hoja lateral (`sheet.tsx`). */
function DialogOverlay() {
  return (
    <DialogPrimitive.Overlay
      ref={salidaAlDesmontar}
      className="bg-scrim data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 fixed inset-0 z-50"
    />
  );
}

function CerrarX() {
  return (
    <DialogPrimitive.Close className="ring-offset-background focus-visible:ring-ring absolute top-4 right-4 rounded-sm opacity-70 transition-opacity after:absolute after:-inset-1 after:content-[''] hover:opacity-100 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none pointer-coarse:after:-inset-3.5">
      <X className="h-4 w-4" aria-hidden="true" />
      <span className="sr-only">Cerrar</span>
    </DialogPrimitive.Close>
  );
}

/** Lo que tiene el foco. Si es la opción de un menú, que se va con él, el botón que lo abrió. */
function disparador(): HTMLElement | null {
  const activo = document.activeElement;
  const menu = activo?.closest('[role="menu"]');
  if (menu) return document.getElementById(menu.getAttribute("aria-labelledby") ?? "");
  return activo instanceof HTMLElement ? activo : null;
}

/** A dónde va el foco si, al cerrar, lo que abrió la hoja o el diálogo ya no está, o no lo hubo. */
type SinOrigen = () => HTMLElement | null | undefined;

/**
 * Al cerrarse un diálogo o una hoja, el foco vuelve a lo que lo tenía al abrirse.
 * Radix solo lo hace con un `DialogTrigger`, y casi todos los de aquí los abre un
 * botón suelto: sin esto, el foco acaba en el documento. Si ya está en otro sitio
 * (una hoja que no es modal), ahí se queda.
 */
function useVueltaDelFoco(sinOrigen?: SinOrigen) {
  const origen = React.useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      origen.current = disparador();
    },
    onCloseAutoFocus: () => {
      const antes = origen.current;
      if (document.activeElement !== document.body) return;
      // Sin desplazar: junto a una hoja que no es modal, la página puede ir ya por otro sitio.
      if (antes?.isConnected && antes !== document.body) antes.focus({ preventScroll: true });
      else sinOrigen?.()?.focus();
    },
  };
}

/**
 * Centered modal (comparator, confirmations). Unlike Sheet/DropdownMenu/
 * Popover, this is **not** origin-aware on purpose — a modal isn't anchored
 * to a trigger, it appears centered in the viewport, so the default
 * `transform-origin: center` is correct here (apple-design §7 / emil-design-eng:
 * "modals are exempt — they keep transform-origin: center").
 */
function DialogContent({
  className,
  children,
  sinOrigen,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & { sinOrigen?: SinOrigen }) {
  const foco = useVueltaDelFoco(sinOrigen);
  return (
    <DialogPrimitive.Portal>
      <DialogOverlay />
      <DialogPrimitive.Content
        ref={salidaAlDesmontar}
        className={cn(
          "border-border bg-popover text-popover-foreground data-[state=open]:anim-duration-300 data-[state=closed]:anim-duration-200 fixed top-1/2 left-1/2 z-50 -translate-x-1/2 -translate-y-1/2 rounded-xl border p-5 shadow-lg focus:outline-none",
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95",
          className,
        )}
        {...foco}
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
export { useVueltaDelFoco, type SinOrigen };
