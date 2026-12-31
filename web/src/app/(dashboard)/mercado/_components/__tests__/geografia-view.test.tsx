/**
 * El endpoint de geografía reparte todas las comunidades aunque el ámbito tenga
 * alguna elegida: con una, la vista lo dice en vez de titular con las demás.
 */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({ vista: {} as Record<string, unknown> }));

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams("ccaa=Galicia") }));
vi.mock("../../_hooks/use-geografia-view", () => ({ useGeografiaView: () => h.vista }));
vi.mock("@/components/export-popover", () => ({ ExportPopover: () => null }));
vi.mock("../geografia-graficos", () => ({ GeografiaRanking: () => null, GeografiaReparto: () => null }));
vi.mock("../geografia-mapa", () => ({ GeografiaMapa: () => null }));
vi.mock("../geografia-tablas", () => ({
  GeografiaTablaCcaa: () => null,
  GeografiaTablaProvincias: () => null,
}));

import GeografiaView from "../geografia-view";

beforeEach(() => {
  h.vista = {
    items: ["Madrid", "Cataluña", "Andalucía", "Galicia"].map((ccaa) => ({ ccaa, count: 12, importe: 0, pct: 25 })),
    top3Concentration: 61,
    ccaaMayorTicket: "Madrid",
    activeCcaa: new Set<string>(),
  };
});

describe("GeografiaView", () => {
  it("sin comunidad elegida titula con la concentración", () => {
    render(<GeografiaView />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Madrid, Cataluña y Andalucía concentran");
  });

  it("con una elegida titula con ella, enlaza a las suyas y dice que las cifras cuentan todas", () => {
    h.vista.activeCcaa = new Set(["Galicia"]);
    render(<GeografiaView />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      /^Galicia: 12 licitaciones, el 25,0% del total$/,
    );
    // Sin cifra: el listado no cuenta el mismo universo que esta vista.
    expect(screen.getByRole("link", { name: "Ver sus licitaciones" })).toHaveAttribute(
      "href",
      "/detalle?ccaa=Galicia&historico=1",
    );
    expect(screen.getByText(/Las cifras cuentan todas las comunidades/)).toBeInTheDocument();
  });

  it("con varias no suma: deja la pregunta y el enlace sin cifra", () => {
    h.vista.activeCcaa = new Set(["Galicia", "Madrid"]);
    render(<GeografiaView />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Dónde se licita en el ámbito actual");
    expect(screen.getByRole("link", { name: "Ver sus licitaciones" })).toBeInTheDocument();
  });
});
