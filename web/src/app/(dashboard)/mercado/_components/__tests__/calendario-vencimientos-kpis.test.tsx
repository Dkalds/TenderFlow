/** El enlace del titular del Calendario lleva a lo que el titular cuenta, con el ámbito activo. */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { CalendarioVencimientosKpis, EnlaceSieteDias, ProximosSieteDias } from "../calendario-vencimientos-kpis";

const kpis = (vencen_7d: number) => ({
  en_plazo: 0,
  hoy: "2026-12-28",
  vencen_7d,
  vencen_hoy: 0,
  vencen_resto_mes: 0,
});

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
      // Los KPI cuentan también lo anulado, que en plazo no sale.
      historico: "1",
    });
  });

  it("sin cierres no promete un listado vacío", () => {
    render(<EnlaceSieteDias kpis={kpis(0)} />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("ProximosSieteDias", () => {
  it("cada día con cierres enlaza a los suyos, también los del año siguiente; el que no tiene, no", () => {
    render(
      <ProximosSieteDias
        dias={[
          { fecha: "2026-12-31", count: 0 },
          { fecha: "2027-01-01", count: 1 },
        ]}
      />,
    );
    expect(screen.getByText("Hoy")).toBeInTheDocument();
    const enlace = screen.getByRole("link", { name: /ene 1 cierre\. Ver licitaciones$/ });
    expect(enlace.getAttribute("href")).toContain("cierre_desde=2027-01-01&cierre_hasta=2027-01-01");
  });

  it("sin los siete días no pinta ceros", () => {
    const { container } = render(<ProximosSieteDias dias={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

it("«Vencen hoy» solo lleva el foco de la tira si vence algo", () => {
  const data = (vencen_hoy: number) => ({
    desde: "2026-01-01",
    hasta: "2026-12-31",
    dias: [],
    total: 0,
    despues: 0,
    dia_pico: null,
    kpis: { ...kpis(0), vencen_hoy },
  });
  const celda = () => screen.getByText("Vencen hoy").closest(".col-span-2")!;
  const { rerender } = render(<CalendarioVencimientosKpis data={data(3)} isLoading={false} />);
  const conFoco = celda().className;
  rerender(<CalendarioVencimientosKpis data={data(0)} isLoading={false} />);
  expect(conFoco).toMatch(/\bbg-/);
  expect(celda().className).not.toBe(conFoco);
});
