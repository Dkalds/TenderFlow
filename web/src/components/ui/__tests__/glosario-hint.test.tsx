import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { GlosarioHint } from "../glosario-hint";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

it("GlosarioHint se abre y se cierra pulsándolo: en el móvil no hay hover", async () => {
  render(<GlosarioHint termino="ADJ" />, { wrapper: conProveedores() });
  const boton = screen.getByRole("button", { name: /Qué es/ });

  fireEvent.click(boton);
  expect(await screen.findByRole("tooltip")).toBeInTheDocument();

  fireEvent.click(boton);
  await vi.waitFor(() => expect(screen.queryByRole("tooltip")).not.toBeInTheDocument());
});
