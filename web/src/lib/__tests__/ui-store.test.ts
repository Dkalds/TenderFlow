import { expect, it } from "vitest";
import { useUiStore } from "@/lib/ui-store";

const ui = () => useUiStore.getState();

it("la paleta de comandos empieza cerrada, se fija y se alterna", () => {
  expect(ui().commandOpen).toBe(false);
  ui().setCommandOpen(true);
  expect(ui().commandOpen).toBe(true);
  ui().setCommandOpen(false);
  expect(ui().commandOpen).toBe(false);
  ui().toggleCommand();
  expect(ui().commandOpen).toBe(true);
  ui().toggleCommand();
  expect(ui().commandOpen).toBe(false);
});

it("las vistas guardadas empiezan cerradas, y abrirlas cierra la paleta", () => {
  expect(ui().savedViewsOpen).toBe(false);
  ui().setSavedViewsOpen(true);
  expect(ui().savedViewsOpen).toBe(true);
  ui().setSavedViewsOpen(false);
  expect(ui().savedViewsOpen).toBe(false);

  ui().setCommandOpen(true);
  ui().openSavedViews();
  expect(ui()).toMatchObject({ savedViewsOpen: true, commandOpen: false });
});
