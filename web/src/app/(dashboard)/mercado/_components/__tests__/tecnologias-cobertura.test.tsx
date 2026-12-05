import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("@/hooks/use-admin", () => ({ useAdmin: () => false }));

import { TecnologiasCobertura } from "../tecnologias-kpis";
import type { TecnologiasResponse } from "../../_hooks/use-tecnologias-view";

const ROTULO = "Licitaciones con tecnología identificada";

function datos(total: number, sinClasificar: number): TecnologiasResponse {
  return { total, sin_clasificar: sinClasificar } as TecnologiasResponse;
}

/**
 * El panel de cobertura solo sale cuando avisa de algo: con buena cobertura
 * repetía a todo el ancho la pista de «Tecnologías detectadas».
 */
describe("TecnologiasCobertura", () => {
  it("con buena cobertura no se pinta", () => {
    render(<TecnologiasCobertura data={datos(100, 5)} isLoading={false} />);
    expect(screen.queryByText(ROTULO)).not.toBeInTheDocument();
  });

  it("por debajo del 70 % avisa", () => {
    render(<TecnologiasCobertura data={datos(100, 40)} isLoading={false} />);
    expect(screen.getByText(ROTULO)).toBeInTheDocument();
    expect(screen.getByText(/las cifras de esta vista se quedan cortas/)).toBeInTheDocument();
  });

  it("sin total con que medirla, dice que no hay cifra en vez de callar", () => {
    render(<TecnologiasCobertura data={datos(0, 0)} isLoading={false} />);
    expect(screen.getByText(ROTULO)).toBeInTheDocument();
  });
});
