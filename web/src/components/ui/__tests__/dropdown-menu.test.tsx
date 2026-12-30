import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu";

/** Monta el menú y devuelve cómo pulsar su disparador: Radix abre al bajar el puntero, no con el clic. */
function montar() {
  render(
    <DropdownMenu>
      <DropdownMenuTrigger>Abrir menú</DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem>Editar</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem>Borrar</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>,
  );
  const disparador = screen.getByText("Abrir menú");
  return () => fireEvent.pointerDown(disparador, { button: 0, pointerId: 1, pointerType: "mouse" });
}

describe("DropdownMenu", () => {
  it("cerrado no monta nada; el disparador lo abre con sus opciones y lo vuelve a cerrar", () => {
    const pulsar = montar();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    pulsar();
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(screen.getAllByRole("menuitem").map((opcion) => opcion.textContent)).toEqual(["Editar", "Borrar"]);
    pulsar();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("closes on Escape", () => {
    montar()();
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});
