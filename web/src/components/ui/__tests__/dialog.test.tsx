import * as React from "react";
import { it, expect } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";

it("Dialog: título y cierre en castellano, scrim único y superficie opaca de modal", () => {
  render(
    <Dialog open>
      <DialogContent>
        <DialogTitle>Comparar</DialogTitle>
        <DialogDescription>Dos expedientes</DialogDescription>
      </DialogContent>
    </Dialog>,
  );
  const dialogo = screen.getByRole("dialog", { name: "Comparar" });
  expect(screen.getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
  // El mismo scrim que la hoja: negro al 50 %.
  expect(document.querySelector(".fixed.inset-0.bg-scrim")).toBeInTheDocument();
  expect(dialogo).toHaveClass("bg-popover", "rounded-xl", "shadow-lg");
  expect(dialogo.className).not.toMatch(/tf-glass/);
  expect(screen.getByText("Comparar")).toHaveClass("text-tf-lede");
});

/** Un diálogo que abre un botón suelto, sin `DialogTrigger`: así son casi todos los de la consola. */
function Suelto({ botonSeVa = false }: { botonSeVa?: boolean }) {
  const [abierto, setAbierto] = React.useState(false);
  const [hecho, setHecho] = React.useState(false);
  const relevo = React.useRef<HTMLButtonElement>(null);
  return (
    <>
      {!hecho && <button onClick={() => setAbierto(true)}>Retirar</button>}
      <button ref={relevo}>Siguiente</button>
      <Dialog
        open={abierto}
        onOpenChange={() => {
          setAbierto(false);
          setHecho(botonSeVa);
        }}
      >
        <DialogContent sinOrigen={() => relevo.current}>
          <DialogTitle>Retirar</DialogTitle>
          <DialogDescription>Una</DialogDescription>
        </DialogContent>
      </Dialog>
    </>
  );
}

it.each([
  ["vuelve al botón que lo abrió", false, "Retirar"],
  ["y si ese botón ya no está, a donde diga quien lo pinta", true, "Siguiente"],
])("al cerrar, el foco %s", async (_caso, botonSeVa, destino) => {
  render(<Suelto botonSeVa={botonSeVa} />);
  const boton = screen.getByRole("button", { name: "Retirar" });
  boton.focus();
  fireEvent.click(boton);
  fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: destino })));
});
