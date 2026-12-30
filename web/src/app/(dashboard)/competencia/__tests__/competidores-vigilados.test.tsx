/** El panel de vigiladas: un carril por empresa, sus señales y lo mismo dicho a quien no ve el carril. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiGet }));

import { CompetidoresVigilados } from "../_components/competidores-vigilados";

type Movimientos = Schemas["MovimientosVigiladasResult"];

const EMPRESAS: Movimientos["empresas"] = [
  { empresa_id: 7, nombre: "Ejemplo Digital", adjudicaciones: 3, importe: 1_200_000 },
  { empresa_id: 8, nombre: "Norte Sistemas", adjudicaciones: 1, importe: 90_000 },
  { empresa_id: 9, nombre: "Sur Consultoría", adjudicaciones: 0, importe: 0 },
];

const ENTRADA_EN_GALICIA: NonNullable<Movimientos["senales"]>[number] = {
  tipo: "nueva_ccaa",
  empresa_id: 7,
  empresa: "Ejemplo Digital",
  titulo: "Ejemplo Digital entra en Galicia",
  detalle: "Primera adjudicación en Galicia: Servicio de soporte.",
  licitacion_id: "LIC-1",
  fecha: "2026-09-10",
  importe: 400_000,
};

function renderPanel(movimientos: Partial<Movimientos> = {}) {
  apiGet.mockResolvedValue({
    desde: "2026-08-26",
    dias: 45,
    senales_truncadas: false,
    empresas: EMPRESAS,
    senales: [],
    ...movimientos,
  });
  render(<CompetidoresVigilados />, { wrapper: conProveedores() });
}

afterEach(() => {
  apiGet.mockReset();
});

describe("CompetidoresVigilados", () => {
  it("lista las vigiladas, cada una hacia su ficha y con lo que ha ganado, aunque no haya señales", async () => {
    renderPanel();

    const lista = within(await screen.findByRole("list", { name: "Empresas vigiladas" }));
    expect(lista.getByRole("link", { name: "Ejemplo Digital" })).toHaveAttribute("href", "/competencia/empresa/7");
    expect(lista.getByText(/^3 adjudicaciones · 1\.200\.000/)).toBeInTheDocument();
    expect(lista.getByText(/^1 adjudicación · 90\.000/)).toBeInTheDocument();
    // La que no se ha movido sigue en la lista: se vigila igual.
    expect(lista.getByRole("link", { name: "Sur Consultoría" })).toBeInTheDocument();
    expect(lista.getByText("sin adjudicaciones")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByText("Sin movimientos destacables en este periodo.")).toBeInTheDocument();
    // La ventana es la que manda la API, no una constante de la pantalla.
    expect(screen.getByText("últimos 45 días, sobre adjudicaciones")).toBeInTheDocument();
  });

  it("el carril dice sus movimientos fechados, y las señales van debajo con su licitación", async () => {
    renderPanel({ senales: [ENTRADA_EN_GALICIA] });

    // Quien no ve la marca en el carril lee lo mismo: qué pasó y cuándo.
    expect(await screen.findByRole("img", { name: /^Ejemplo Digital: Territorio nuevo el / })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Norte Sistemas: sin movimientos fechados en la ventana" }),
    ).toBeInTheDocument();

    const movimientos = within(screen.getByRole("list", { name: "Movimientos" }));
    expect(movimientos.getByText("Ejemplo Digital entra en Galicia")).toBeInTheDocument();
    expect(movimientos.getByText("Territorio nuevo")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver la licitación LIC-1" })).toHaveAttribute("href", "/detalle?lic=LIC-1");
  });

  it("sin vigiladas explica cómo empezar a vigilar", async () => {
    renderPanel({ empresas: [] });

    expect(await screen.findByText(/No vigilas ninguna empresa/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Empresas vigiladas" })).not.toBeInTheDocument();
  });
});
