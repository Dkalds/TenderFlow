/**
 * recharts (y el redux que trae) no viaja en el First Load de /resumen: los dos
 * cortes que lo usan se doblan con una factoría que anota su descarga
 * (`vi.mock` la ejecuta la primera vez que algo importa el módulo).
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PublicacionesPanel } from "../publicaciones-panel";

const h = vi.hoisted(() => ({ descargados: new Set<string>(), cargando: true }));

vi.mock("../../_hooks/use-publicaciones", () => ({
  usePublicaciones: () => ({ serie: [], histograma: [], scatterData: [], leyenda: [], cargando: h.cargando }),
}));
vi.mock("../cifras-periodo", () => ({ CifrasPeriodo: () => null }));
vi.mock("../publicaciones/ritmo-chart", () => {
  h.descargados.add("ritmo");
  return { RitmoChart: () => <p>gráfico de ritmo</p> };
});
vi.mock("../publicaciones/dispersion-scatter", () => {
  h.descargados.add("dispersion");
  return { DispersionScatter: () => <p>nube de dispersión</p> };
});

// El primer import dinámico transforma el módulo: con la máquina cargada pasa
// de los 5 s por defecto, así que la espera y el test tienen margen propio.
const DESCARGA = { timeout: 15_000 };

describe("PublicacionesPanel", { timeout: 30_000 }, () => {
  it("mientras llega la serie ya se descarga el corte por defecto, y se pinta en el panel de su pestaña", async () => {
    const { container, rerender } = render(<PublicacionesPanel />);
    expect(container.querySelector(".tf-shimmer")).toBeInTheDocument();
    await vi.waitFor(() => expect(h.descargados).toContain("ritmo"), DESCARGA);

    h.cargando = false;
    rerender(<PublicacionesPanel />);
    expect(await screen.findByText("gráfico de ritmo", {}, DESCARGA)).toBeInTheDocument();
    const pestana = screen.getByRole("tab", { name: "Ritmo" });
    const panel = screen.getByRole("tabpanel");
    expect(pestana).toHaveAttribute("aria-controls", panel.id);
    expect(panel).toHaveAttribute("aria-labelledby", pestana.id);
  });

  it("Dispersión no se descarga hasta elegirla", async () => {
    h.cargando = false;
    render(<PublicacionesPanel />);
    expect(h.descargados).not.toContain("dispersion");

    fireEvent.click(screen.getByRole("tab", { name: "Dispersión" }));

    expect(await screen.findByText("nube de dispersión", {}, DESCARGA)).toBeInTheDocument();
  });

  it("Importes son barras de CSS: se pintan sin esperar a nada", () => {
    h.cargando = false;
    render(<PublicacionesPanel />);

    fireEvent.click(screen.getByRole("tab", { name: "Importes" }));

    expect(screen.getByText("Ningún expediente del periodo declara importe")).toBeInTheDocument();
  });
});
