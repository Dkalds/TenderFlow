import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { Paginacion } from "../paginacion";

function pintar(paginaActual: number, total: number) {
  render(<Paginacion base="/cpv/45000000" paginaActual={paginaActual} total={total} porPagina={50} />);
}

const enlace = (nombre: string) => screen.queryByRole("link", { name: nombre });

describe("Paginacion", () => {
  it("la última página enlazada es la última que la API sirve, y dice cuántas se quedan fuera", () => {
    pintar(201, 1_000_000);

    expect(screen.getByText("Página 201 de 201 · las 10.050 primeras de 1.000.000 licitaciones")).toBeInTheDocument();
    expect(enlace("201")).toHaveAttribute("aria-current", "page");
    expect(enlace("Anterior")).toHaveAttribute("href", "/cpv/45000000?p=200");
    expect(enlace("Siguiente")).not.toBeInTheDocument();
  });

  it("un hub que cabe entero se enlaza hasta el final", () => {
    pintar(1, 120);

    expect(screen.getByText("Página 1 de 3 · 120 licitaciones")).toBeInTheDocument();
    expect(enlace("3")).toHaveAttribute("href", "/cpv/45000000?p=3");
    expect(enlace("4")).not.toBeInTheDocument();
    expect(enlace("Siguiente")).toHaveAttribute("href", "/cpv/45000000?p=2");
  });
});
