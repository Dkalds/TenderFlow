import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import { TooltipProvider } from "@/components/ui/tooltip";

import type { TopScoredItem } from "../../_hooks/use-organos-view";
import { MejorPuntuadas } from "../organo-perfil-secciones";

/**
 * «Mejor puntuadas» dice de dónde sale cuando el ranking no puntuó todo el
 * órgano: el backend solo puntúa las más recientes por encima de un tope
 * (`ranking_truncado`, ADR-026 camino 2). Sin la nota, el ranking de un órgano
 * grande se leería como el de todas sus licitaciones.
 */

const ITEMS: TopScoredItem[] = [
  { id_externo: "L-1", titulo: "Mantenimiento SAP", score: 82, banda: "Caliente" },
  { id_externo: "L-2", titulo: "Licencias Microsoft", score: 64, banda: "Atractiva" },
];

function pintar(props: Partial<Parameters<typeof MejorPuntuadas>[0]> = {}) {
  render(
    <TooltipProvider>
      <MejorPuntuadas items={ITEMS} {...props} />
    </TooltipProvider>,
  );
}

afterEach(cleanup);

describe("MejorPuntuadas", () => {
  it("sin corte no añade nota", () => {
    pintar();
    expect(screen.queryByText(/Puntuadas entre/)).toBeNull();
  });

  it("con corte dice desde qué fecha puntúa", () => {
    pintar({ truncado: true, corte: "2024-03-12" });
    expect(screen.getByText("Puntuadas entre las publicadas después del 12 mar 2024.")).toBeTruthy();
  });

  it("con el corte y sin ninguna puntuada lo declara igual", () => {
    pintar({ items: [], truncado: true, corte: "2024-03-12" });
    expect(screen.getByText("Ninguna puntuada en el tramo que entra en el ranking.")).toBeTruthy();
    expect(screen.getByText("Puntuadas entre las publicadas después del 12 mar 2024.")).toBeTruthy();
  });

  it("con el corte en las que no tienen fecha lo dice así", () => {
    pintar({ truncado: true, corte: null });
    expect(screen.getByText("Puntuadas entre las que tienen fecha de publicación.")).toBeTruthy();
  });
});
