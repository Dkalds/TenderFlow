import { it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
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
