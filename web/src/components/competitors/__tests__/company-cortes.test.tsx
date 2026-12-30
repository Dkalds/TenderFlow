// F3.5 — los cortes por procedimiento y tamaño del perfil de competidor.
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { CompanyCortes } from "../company-cortes";

describe("CompanyCortes", () => {
  it("pinta n y baja (de tanto por uno a %) por celda, y no inventa la media bajo el mínimo", () => {
    const con = { n: 6, baja_media: 0.2, importe_total: 480000 };
    render(
      <CompanyCortes
        porProcedimiento={[
          { clave: "Abierto", ...con },
          { clave: "Negociado sin publicidad", n: 2, baja_media: null, importe_total: null },
        ]}
        porTramo={[{ clave: "60k-140k", ...con }]}
        minimo={5}
      />,
    );

    const procedimiento = within(screen.getByRole("table", { name: "Por procedimiento" }));
    const abierto = procedimiento.getByText("Abierto").closest("tr");
    expect(abierto).toHaveTextContent("6");
    expect(abierto).toHaveTextContent("20,0%");
    expect(procedimiento.getByText("Negociado sin publicidad").closest("tr")).toHaveTextContent("menos de 5");
    expect(screen.getByRole("table", { name: "Por tamaño" })).toHaveTextContent("60k-140k");
  });

  it("un corte vacío lo dice", () => {
    render(<CompanyCortes porProcedimiento={[]} porTramo={[]} minimo={5} />);
    expect(screen.getAllByText("Sin datos para este corte")).toHaveLength(2);
  });
});
