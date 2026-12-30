/** El enlace del titular del Calendario lleva a lo que el titular cuenta, con el ámbito activo. */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { EnlaceSieteDias, ProximosSieteDias } from "../calendario-vencimientos-kpis";

const kpis = (vencen_7d: number) => ({ hoy: "2026-12-28", vencen_7d, vencen_hoy: 0, vencen_resto_mes: 0 });

beforeEach(() => irA("/mercado?ccaa=Madrid"));

describe("EnlaceSieteDias", () => {
  it("abarca hoy y los seis días siguientes", () => {
    render(<EnlaceSieteDias kpis={kpis(4)} />);
    const destino = new URL(screen.getByRole("link", { name: "Verlas" }).getAttribute("href")!, "http://x");
    expect(destino.pathname).toBe("/detalle");
    expect(Object.fromEntries(destino.searchParams)).toMatchObject({
      cierre_desde: "2026-12-28",
      cierre_hasta: "2027-01-03",
      ccaa: "Madrid",
    });
  });

  it("sin cierres no promete un listado vacío", () => {
    render(<EnlaceSieteDias kpis={kpis(0)} />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("ProximosSieteDias a caballo de dos años", () => {
  const dia = (dateStr: string, esHoy = false) => ({ dateStr, count: 1, esHoy, proximos7: true });

  it("nombra el año donde caen los que faltan, se mire el que acaba o el que empieza", () => {
    const { rerender } = render(<ProximosSieteDias weeks={[{ days: [dia("2026-12-30", true), dia("2026-12-31")] }]} />);
    expect(screen.getByText("Los demás caen en 2027")).toBeInTheDocument();
    rerender(<ProximosSieteDias weeks={[{ days: [dia("2027-01-01"), dia("2027-01-02")] }]} />);
    expect(screen.getByText("Los demás caen en 2026")).toBeInTheDocument();
  });
});
