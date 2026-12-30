/** El enlace del titular del Calendario lleva a lo que el titular cuenta, con el ámbito activo. */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { EnlaceSieteDias } from "../calendario-vencimientos-kpis";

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
