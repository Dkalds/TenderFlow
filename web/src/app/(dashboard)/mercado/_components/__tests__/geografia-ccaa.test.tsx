/**
 * La tabla de CCAA filtra el ámbito: con el botón o con la fila, pero una vez
 * por clic (dos aplicaciones seguidas lo dejarían como estaba), y la cabecera
 * anuncia por qué columna se ordena.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GeografiaTablaCcaa } from "../geografia-tablas";

const FILAS = [
  { ccaa: "Madrid", count: 12, importe: 3000, pct: 60 },
  { ccaa: "Galicia", count: 8, importe: 2000, pct: 40 },
];

function pintar(cambios: Partial<Parameters<typeof GeografiaTablaCcaa>[0]> = {}) {
  const props = { onSort: vi.fn(), onToggleCcaa: vi.fn() };
  render(
    <GeografiaTablaCcaa
      filas={FILAS}
      sortKey="count"
      sortDir="desc"
      activeCcaa={new Set(["Galicia"])}
      isLoading={false}
      {...props}
      {...cambios}
    />,
  );
  return props;
}

describe("GeografiaTablaCcaa", () => {
  it("el botón y la fila filtran, cada uno una sola vez", () => {
    const { onToggleCcaa } = pintar();
    const boton = screen.getByRole("button", { name: "Madrid", pressed: false });
    fireEvent.click(boton);
    expect(onToggleCcaa.mock.calls).toEqual([["Madrid"]]);
    fireEvent.click(boton.closest("tr")!);
    expect(onToggleCcaa.mock.calls).toEqual([["Madrid"], ["Madrid"]]);
    expect(screen.getByRole("button", { name: "Galicia", pressed: true })).toBeInTheDocument();
  });

  it("anuncia la columna por la que se ordena y pide la que se pulsa", () => {
    const { onSort } = pintar();
    expect(screen.getByRole("columnheader", { name: "Licitaciones" })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByRole("columnheader", { name: "Importe" })).toHaveAttribute("aria-sort", "none");
    fireEvent.click(screen.getByRole("button", { name: "Importe" }));
    expect(onSort).toHaveBeenCalledWith("importe");
  });

  it("sin filas lo dice; cargando, todavía no hay tabla", () => {
    pintar({ filas: [] });
    expect(screen.getByText("Ninguna CCAA con licitaciones en el ámbito actual.")).toBeInTheDocument();
  });

  it("cargando no enseña ni tabla ni vacío", () => {
    pintar({ filas: [], isLoading: true });
    expect(screen.queryByRole("table")).toBeNull();
  });
});
