/** Las tablas de Geografía: la de CCAA filtra el ámbito y la de provincias abre Detalle sin perderlo. */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("ccaa=Andaluc%C3%ADa&tecnologia=SAP"),
}));

import { GeografiaTablaCcaa, GeografiaTablaProvincias } from "../geografia-tablas";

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
  // Dos aplicaciones seguidas dejarían el ámbito como estaba.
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

  it("sin filas lo dice", () => {
    pintar({ filas: [] });
    expect(screen.getByText("Ninguna CCAA con licitaciones en el ámbito actual.")).toBeInTheDocument();
  });

  it("cargando no enseña ni tabla ni vacío", () => {
    pintar({ filas: [], isLoading: true });
    expect(screen.queryByRole("table")).toBeNull();
  });
});

it("cada provincia enlaza a Detalle con el ámbito activo, menos la comunidad", () => {
  render(
    <GeografiaTablaProvincias
      filas={[{ provincia: "Lugo", count: 12, importe: 3_000_000 }]}
      sortKey="count"
      sortDir="desc"
      onSort={() => {}}
      isLoading={false}
    />,
  );
  const enlace = screen.getByRole("link", { name: "Ver las licitaciones de Lugo" });
  const href = new URL(enlace.getAttribute("href")!, "http://x");
  expect(href.pathname).toBe("/detalle");
  // Lugo con «ccaa=Andalucía» no devolvería nada.
  expect(Object.fromEntries(href.searchParams)).toEqual({ provincia: "Lugo", tecnologia: "SAP", historico: "1" });
});
