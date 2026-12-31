/** Los indicios (CU-35): lo publicado, su artículo y hasta cuándo se puede recurrir el pliego. */
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { Indicios } from "@/components/ficha/requisitos-indicios";
import type { IndicioPliego } from "@/hooks/use-condiciones-oficiales";

const INDICIO: IndicioPliego = {
  codigo: "solvencia_economica_excesiva",
  lote_numero: "2",
  titulo: "Volumen de negocios por encima del tope legal",
  detalle: "Pide 600.000 € de volumen anual de negocios, 3,0 veces el valor estimado.",
  base_legal: "Art. 87.1.a) LCSP",
  cita: "Volumen anual de negocios del mejor ejercicio",
};
const plazo = (vence: string) => ({
  vence,
  desde: "2026-11-30",
  dias_habiles: 15,
  base_legal: "Art. 50.1.b) LCSP",
});

describe("Indicios", () => {
  it("van con su ámbito, lo publicado, su artículo y hasta cuándo se puede recurrir el pliego", () => {
    render(<Indicios indicios={[INDICIO]} plazo={plazo("2999-12-22")} />);

    const nota = within(screen.getByRole("note"));
    expect(nota.getByText("Una condición a revisar")).toBeInTheDocument();
    expect(nota.getByText(/· Lote 2/)).toBeInTheDocument();
    expect(nota.getByText(INDICIO.cita!)).toBeInTheDocument();
    expect(nota.getByText("Art. 87.1.a) LCSP")).toBeInTheDocument();
    expect(nota.getByText(/Puedes recurrir los pliegos hasta el 22 dic 2999/)).toBeInTheDocument();
    expect(nota.getByText(/15 días hábiles desde el anuncio de licitación/)).toHaveTextContent("30 nov 2026");
    expect(nota.getByText("Art. 50.1.b) LCSP")).toBeInTheDocument();
  });

  it("un indicio del expediente entero, sin cita ni plazo de recurso, se pinta igual", () => {
    render(<Indicios indicios={[{ ...INDICIO, lote_numero: null, cita: null }]} plazo={null} />);
    expect(screen.getByRole("note")).toHaveTextContent(INDICIO.detalle);
    expect(screen.queryByText(/recurrir los pliegos/)).not.toBeInTheDocument();
  });

  it("un plazo ya pasado se dice en condicional, sin darlo por cierto", () => {
    render(<Indicios indicios={[INDICIO]} plazo={plazo("2020-01-15")} />);
    expect(screen.getByText(/plazo para recurrir los pliegos habría vencido el 15 ene 2020/)).toBeInTheDocument();
  });

  it("sin indicios no pinta la nota, ni el plazo de recurso aunque la API lo traiga", () => {
    const { container } = render(<Indicios indicios={[]} plazo={plazo("2999-12-22")} />);
    expect(container).toBeEmptyDOMElement();
  });
});
