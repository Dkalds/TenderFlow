import type { ComponentProps } from "react";
import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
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

  it.each([
    ["bottom", "bottom-0"],
    ["right", "right-0"],
  ] as const)("con side=%s sale por ese borde", (side, clase) => {
    render(hoja({ open: true }, side));
    expect(screen.getByRole("dialog")).toHaveClass(clase);
  });
});
