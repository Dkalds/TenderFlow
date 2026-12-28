import { describe, expect, it } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { TecnologiasModulosSap } from "../tecnologias-modulos-sap";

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

/** Lo que se conservó de la vista «Proyectos y módulos» al retirarla. */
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

  it("sin módulos lo dice, sin tabla de ceros", () => {
    render(<TecnologiasModulosSap filas={[]} isLoading={false} />);
    expect(screen.getByText("Ninguna licitación SAP del ámbito actual menciona un módulo.")).toBeInTheDocument();
  });

  it("mientras carga no afirma que no hay ninguno", () => {
    render(<TecnologiasModulosSap filas={[]} isLoading />);
    expect(screen.queryByText(/Ninguna licitación SAP/)).not.toBeInTheDocument();
  });
});
