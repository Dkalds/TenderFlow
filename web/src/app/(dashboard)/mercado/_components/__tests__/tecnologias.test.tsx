import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

vi.mock("@/hooks/use-admin", () => ({ useAdmin: () => false }));

import type { TecnologiasResponse } from "../../_hooks/use-tecnologias-view";
import { TecnologiasBarras } from "../tecnologias-graficos";
import { TecnologiasCobertura, TecnologiasKpis } from "../tecnologias-kpis";
import { TecnologiasModulosSap } from "../tecnologias-modulos-sap";
import { TecnologiasTopScore } from "../tecnologias-tablas";

/** Solo sale cuando avisa de algo: con buena cobertura repetía la pista de «Tecnologías detectadas». */
describe("TecnologiasCobertura", () => {
  it.each([
    ["con buena cobertura no se pinta", 100, 5, false, false],
    ["por debajo del 70 % avisa", 100, 40, true, true],
    ["sin total con que medirla, dice que no hay cifra en vez de callar", 0, 0, true, false],
  ])("%s", (_caso, total, sin_clasificar, sePinta, avisa) => {
    render(<TecnologiasCobertura data={{ total, sin_clasificar } as TecnologiasResponse} isLoading={false} />);
    expect(screen.queryAllByText("Licitaciones con tecnología identificada")).toHaveLength(sePinta ? 1 : 0);
    if (avisa) expect(screen.getByText(/las cifras de esta vista se quedan cortas/)).toBeInTheDocument();
  });
});

it("TecnologiasKpis da el importe y las adjudicadas de la líder, y sin líder no inventa ceros", () => {
  const tecnologia = (nombre: string, importe: number, pct_adjudicado: number) => ({
    tecnologia: nombre,
    count: 1,
    importe,
    importe_medio: importe,
    pct: 1,
    pct_adjudicado,
  });
  const data = {
    n_tecnologias: 2,
    tecnologia_lider: "SAP",
    tecnologias: [tecnologia("Oracle", 1, 90), tecnologia("SAP", 78_800_000, 20.2)],
  } as TecnologiasResponse;
  const { rerender } = render(<TecnologiasKpis data={data} isLoading={false} />);
  expect(screen.getByText("20,2%")).toBeInTheDocument();
  expect(screen.getByText(/^78,8/)).toBeInTheDocument();
  expect(screen.getByText("De las de SAP")).toBeInTheDocument();

  rerender(<TecnologiasKpis data={{ ...data, tecnologia_lider: null, tecnologias: [] }} isLoading={false} />);
  expect(screen.getAllByText("—")).toHaveLength(2);
});

it("TecnologiasBarras cambia de licitaciones a importe en el mismo panel, y sin importes lo dice", async () => {
  const barra = { tecnologia: "SAP", count: 3, importe: 9, importe_medio: 3, pct: 1, pct_adjudicado: 1 };
  render(<TecnologiasBarras volumeBar={[barra]} importeBar={[]} isLoading={false} />);
  expect(screen.queryByText("Sin importes")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Importe" }));
  expect(await screen.findByText("Sin importes")).toBeInTheDocument();
});

const FILAS = [
  { modulo: "S/4HANA", count: 8, importe: 4_000_000, importe_medio: 500_000 },
  { modulo: "Ariba", count: 3, importe: 600_000, importe_medio: 200_000 },
  { modulo: "SuccessFactors", count: 2, importe: 1_800_000, importe_medio: 900_000 },
];

function nombres(): (string | null)[] {
  return within(screen.getByRole("table", { name: "Módulos SAP" }))
    .getAllByRole("row")
    .slice(1)
    .map((fila) => within(fila).getAllByRole("cell")[0].textContent);
}

describe("TecnologiasModulosSap", () => {
  it("entra por licitaciones y se ordena por la columna que se pulsa", () => {
    render(<TecnologiasModulosSap filas={FILAS} isLoading={false} />);
    expect(nombres()).toEqual(["S/4HANA", "Ariba", "SuccessFactors"]);

    fireEvent.click(screen.getByRole("button", { name: "Importe medio" }));
    expect(nombres()).toEqual(["SuccessFactors", "S/4HANA", "Ariba"]);
    expect(screen.getByRole("columnheader", { name: "Importe medio" })).toHaveAttribute("aria-sort", "descending");

    // El nombre entra en orden alfabético, no al revés.
    fireEvent.click(screen.getByRole("button", { name: "Módulo" }));
    expect(nombres()).toEqual(["Ariba", "S/4HANA", "SuccessFactors"]);
  });

  it("un módulo sin importe publicado va al final y no sale a 0 €", () => {
    const sinImporte = { modulo: "MM", count: 9, importe: 0, importe_medio: null };
    render(<TecnologiasModulosSap filas={[sinImporte, ...FILAS]} isLoading={false} />);

    const porMedio = screen.getByRole("button", { name: "Importe medio" });
    fireEvent.click(porMedio);
    expect(nombres().at(-1)).toBe("MM");
    fireEvent.click(porMedio);
    expect(nombres().at(-1)).toBe("MM");
    expect(within(screen.getByRole("row", { name: /^MM/ })).getAllByRole("cell")[2]).toHaveTextContent("—");
  });

  it("sin módulos lo dice; mientras carga, todavía no", () => {
    const { rerender } = render(<TecnologiasModulosSap filas={[]} isLoading={false} />);
    expect(screen.getByText("Ninguna licitación SAP del ámbito actual menciona un módulo.")).toBeInTheDocument();
    rerender(<TecnologiasModulosSap filas={[]} isLoading />);
    expect(screen.queryByText(/Ninguna licitación SAP/)).not.toBeInTheDocument();
  });
});

describe("TecnologiasTopScore", () => {
  // Del contrato: `ScoredOpportunity` trae `id_externo`, no `id`.
  const [OPORTUNIDAD] = respuestaDeContrato("/api/v1/analytics/scoring").opportunities ?? [];
  const montar = (cambios: Partial<typeof OPORTUNIDAD> = {}) =>
    render(<TecnologiasTopScore items={[{ ...OPORTUNIDAD, ...cambios }]} />, { wrapper: conProveedores() });

  it("enseña el expediente y enlaza el título a su ficha", () => {
    montar();
    expect(screen.getByText(OPORTUNIDAD.id_externo)).toBeInTheDocument();
    const enlace = screen.getByRole("link", { name: OPORTUNIDAD.titulo ?? "" });
    expect(enlace).toHaveAttribute("href", `/detalle?lic=${encodeURIComponent(OPORTUNIDAD.id_externo)}`);
  });

  it("pinta la banda del backend, no un umbral local del score", () => {
    // 79 con banda Caliente: con el umbral de 80 habría salido como secundaria.
    montar({ score: 79, band: "Caliente" });
    const cota = screen.getByText("79");
    expect(cota).toHaveAttribute("data-slot", "cota-score");
    expect(cota).toHaveClass("bg-cota-hot");
    expect(cota.parentElement).toHaveTextContent("Puntuación, banda Caliente: 79");
  });

  it("abre con cinco y enseña el resto a petición", () => {
    const items = Array.from({ length: 8 }, (_, i) => ({
      ...OPORTUNIDAD,
      id_externo: `L-${i}`,
      titulo: `Contrato ${i}`,
    }));
    render(<TecnologiasTopScore items={items} />, { wrapper: conProveedores() });
    expect(screen.getAllByRole("link")).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Ver las 8", expanded: false }));
    expect(screen.getAllByRole("link")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Ver solo 5", expanded: true }));
    expect(screen.getAllByRole("link")).toHaveLength(5);
  });

  it("sin título, el enlace lleva el expediente", () => {
    montar({ titulo: null });
    expect(screen.getByRole("link", { name: OPORTUNIDAD.id_externo })).toBeInTheDocument();
  });
});
