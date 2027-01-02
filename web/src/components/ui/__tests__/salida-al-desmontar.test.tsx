/** Un overlay que React se lleva abierto sale con su animación; el que Radix cierra, como siempre. */
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";

let acabar: () => void;
const original = Element.prototype.getAnimations;

beforeEach(() => {
  const finished = new Promise<void>((resolve) => (acabar = resolve));
  Element.prototype.getAnimations = () => [{ finished } as unknown as Animation];
});
afterEach(() => {
  Element.prototype.getAnimations = original;
});

const dialogo = (open: boolean) => (
  <Dialog open={open}>
    <DialogContent>
      <DialogTitle>Retirar</DialogTitle>
      <DialogDescription>Una</DialogDescription>
    </DialogContent>
  </Dialog>
);
const saliendo = () => document.querySelectorAll("[data-saliendo]");

it("desmontado abierto, se queda cerrándose y sin vida hasta que acaba su animación", async () => {
  const { rerender } = render(dialogo(true));
  await act(async () => rerender(<p>Fuera</p>));

  // El velo y el contenido.
  expect(saliendo()).toHaveLength(2);
  for (const nodo of saliendo()) {
    expect(nodo).toHaveAttribute("data-state", "closed");
    expect(nodo.closest("[inert]")).not.toBeNull();
  }
  expect(document.body.style.pointerEvents).not.toBe("none");

  await act(async () => acabar());
  expect(saliendo()).toHaveLength(0);
  expect(screen.queryByText("Retirar")).toBeNull();
});

it("si Radix lo vuelve a montar porque deja de ser modal, no sale otro encima", async () => {
  const hoja = (modal: boolean) => (
    <Sheet open modal={modal}>
      <SheetContent aria-describedby={undefined}>
        <SheetTitle>Ficha</SheetTitle>
      </SheetContent>
    </Sheet>
  );
  const { rerender } = render(hoja(true));
  await act(async () => rerender(hoja(false)));
  expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1);
  await act(async () => acabar());
});

it("si lo cierra Radix, no se copia nada", async () => {
  const { rerender } = render(dialogo(true));
  await act(async () => rerender(dialogo(false)));
  expect(saliendo()).toHaveLength(0);
});
