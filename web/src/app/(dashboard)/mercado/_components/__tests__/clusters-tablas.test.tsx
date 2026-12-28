/**
 * Las tablas de Clusters: elegir uno con ratón o teclado avisa una sola vez, y
 * lo que la API no trae se pinta como ausente.
 */
import type * as React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { EMPTY } from "@/lib/utils";
import type { ClusterEntry } from "../../_hooks/use-clusters-view";
import { ClusterDetalleTabla, ClustersResumenTabla } from "../clusters-tablas";

const cluster = (cluster_id: number, cambios: Partial<ClusterEntry> = {}): ClusterEntry => ({
  cluster_id,
  label: `cluster ${cluster_id}`,
  n: 12,
  importe_medio: 1000,
  importe_total: 12_000,
  ...cambios,
});

const pintar = (ui: React.ReactElement) => render(ui, { wrapper: TooltipProvider });

describe("ClustersResumenTabla", () => {
  it("el botón y la fila eligen el cluster, cada uno una sola vez", () => {
    const onSelect = vi.fn();
    pintar(<ClustersResumenTabla clusters={[cluster(0), cluster(4)]} isLoading={false} onSelect={onSelect} />);
    const boton = screen.getByRole("button", { name: "cluster 4" });
    fireEvent.click(boton);
    expect(onSelect.mock.calls).toEqual([[4]]);
    fireEvent.click(boton.closest("tr")!);
    expect(onSelect.mock.calls).toEqual([[4], [4]]);
  });

  it("sin CPV ni órgano dominante deja la raya", () => {
    pintar(<ClustersResumenTabla clusters={[cluster(1)]} isLoading={false} onSelect={() => {}} />);
    expect(screen.getAllByText(EMPTY)).toHaveLength(2);
  });

  it("vacía lo dice; cargando, todavía no", () => {
    const { rerender } = render(<ClustersResumenTabla clusters={[]} isLoading={false} onSelect={() => {}} />);
    expect(screen.getByText("Ningún cluster con el ámbito actual.")).toBeInTheDocument();
    rerender(<ClustersResumenTabla clusters={[]} isLoading onSelect={() => {}} />);
    expect(screen.queryByText("Ningún cluster con el ámbito actual.")).toBeNull();
  });
});

describe("ClusterDetalleTabla", () => {
  it("un importe cero es un cero, y uno ausente, la raya", () => {
    const elegido = cluster(1, {
      items: [
        { id_externo: "A", titulo: "Con cero", importe: 0, organo_contratacion: "O", ccaa: "Madrid", estado: "PUB" },
        { id_externo: "B", titulo: "Sin importe", organo_contratacion: "O", ccaa: "Madrid", estado: "PUB" },
      ],
    });
    pintar(<ClusterDetalleTabla clusters={[elegido]} selected={elegido} onSelect={() => {}} />);
    const fila = (titulo: string) => within(screen.getByText(titulo).closest("tr")!);
    expect(fila("Con cero").queryByText(EMPTY)).toBeNull();
    expect(fila("Sin importe").getAllByText(EMPTY)).toHaveLength(1);
  });

  it("el selector cambia de cluster por su número", async () => {
    const onSelect = vi.fn();
    render(<ClusterDetalleTabla clusters={[cluster(0), cluster(4)]} selected={cluster(4)} onSelect={onSelect} />);
    expect(screen.getByText(/no tiene licitaciones con el ámbito actual/)).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Cluster" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Cluster 0: cluster 0" }));
    expect(onSelect).toHaveBeenCalledWith(0);
  });
});
