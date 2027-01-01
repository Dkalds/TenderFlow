import { useState, type ComponentProps } from "react";
import { describe, it, expect } from "vitest";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";

const hoja = (props: ComponentProps<typeof Sheet>, side?: ComponentProps<typeof SheetContent>["side"]) => (
  <Sheet {...props}>
    <SheetContent side={side}>
      <SheetHeader>
        <SheetTitle>Panel</SheetTitle>
        <SheetDescription>Descripción</SheetDescription>
      </SheetHeader>
    </SheetContent>
  </Sheet>
);

describe("Sheet", () => {
  it("cerrada no pinta nada; abierta lleva título, descripción, scrim y un cierre en castellano", () => {
    const { rerender } = render(hoja({}));
    expect(screen.queryByText("Panel")).not.toBeInTheDocument();

    rerender(hoja({ open: true }));
    expect(screen.getByRole("dialog", { name: "Panel" })).toHaveAccessibleDescription("Descripción");
    expect(screen.getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
    // El hueco del aspa es del diálogo: aquí descentraría el título.
    expect(screen.getByText("Panel")).not.toHaveClass("pr-8");
    // Un solo scrim para diálogo, hoja y paleta: negro al 50 %.
    expect(document.querySelector(".fixed.inset-0.bg-scrim")).toBeInTheDocument();

    rerender(hoja({ open: false }));
    expect(screen.queryByText("Panel")).not.toBeInTheDocument();
  });

  it("closes on Escape", () => {
    render(hoja({ defaultOpen: true }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByText("Panel")).not.toBeInTheDocument();
  });

  describe("el foco al cerrar", () => {
    /** La abre un botón suelto, sin `DialogTrigger`, y al entrar lleva el foco a donde quiere. */
    function Suelta({ modal = true }: { modal?: boolean }) {
      const [abierta, setAbierta] = useState(false);
      return (
        <>
          <button onClick={() => setAbierta(true)}>Filtros</button>
          <button>Otro sitio</button>
          <Sheet open={abierta} onOpenChange={setAbierta} modal={modal}>
            <SheetContent
              onInteractOutside={(evento) => evento.preventDefault()}
              onOpenAutoFocus={(evento) => {
                evento.preventDefault();
                (evento.currentTarget as HTMLElement).focus();
              }}
            >
              <SheetTitle>Panel</SheetTitle>
              <SheetDescription>Descripción</SheetDescription>
            </SheetContent>
          </Sheet>
        </>
      );
    }
    const abrir = () => {
      const boton = screen.getByText("Filtros");
      act(() => boton.focus());
      fireEvent.click(boton);
      expect(screen.getByRole("dialog")).toHaveFocus();
    };

    it.each([true, false])("vuelve al botón que la abrió (modal: %s)", async (modal) => {
      render(<Suelta modal={modal} />);
      abrir();
      fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
      await waitFor(() => expect(screen.getByText("Filtros")).toHaveFocus());
    });

    it.each([
      ["desde la opción de un menú, al botón del menú", "Ver todas", "Campana"],
      ["sin nada que la abriera, a donde diga quien la pinta", null, "Relevo"],
    ])("vuelve, %s", async (_caso, desde, destino) => {
      const conMenu = (abierta: boolean) => (
        <>
          <button id="campana">Campana</button>
          <button id="relevo">Relevo</button>
          {/* El menú sigue en pantalla mientras se va, con el foco en su opción. */}
          <div role="menu" aria-labelledby="campana">
            <button>Ver todas</button>
          </div>
          <Sheet open={abierta}>
            <SheetContent sinOrigen={() => document.getElementById("relevo")}>
              <SheetTitle>Panel</SheetTitle>
              <SheetDescription>Descripción</SheetDescription>
            </SheetContent>
          </Sheet>
        </>
      );
      const { rerender } = render(conMenu(false));
      if (desde) act(() => screen.getByText(desde).focus());
      rerender(conMenu(true));
      rerender(conMenu(false));
      await waitFor(() => expect(screen.getByText(destino)).toHaveFocus());
    });

    it("si no es modal y se está ya en otro sitio, no se lo quita", async () => {
      render(<Suelta modal={false} />);
      abrir();
      act(() => screen.getByText("Otro sitio").focus());
      fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
      // Radix devuelve el foco en el siguiente turno.
      await act(() => new Promise((resolver) => setTimeout(resolver, 20)));
      expect(screen.getByText("Otro sitio")).toHaveFocus();
    });
  });

  it.each([
    ["bottom", "bottom-0"],
    ["right", "right-0"],
  ] as const)("con side=%s sale por ese borde", (side, clase) => {
    render(hoja({ open: true }, side));
    expect(screen.getByRole("dialog")).toHaveClass(clase);
  });
});
