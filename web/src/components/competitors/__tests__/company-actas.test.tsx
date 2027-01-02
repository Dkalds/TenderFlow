import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { CompanyActas } from "../company-actas";
import { lecturaActas, type CompanyActaScores } from "../company-profile-types";

/** Sin media, el eje tiene dos actas: por debajo del mínimo de tres. */
function acta(precio: number | null, tecnica: number | null, excluida = 0): CompanyActaScores {
  const eje = (pct_medio: number | null) => ({ actas: pct_medio == null ? 2 : 4, pct_medio });
  return { actas: 4, excluida, min_actas: 3, precio: eje(precio), tecnica: eje(tecnica) };
}

describe("lecturaActas", () => {
  it("dice con qué compite cuando una media pesa claramente más", () => {
    expect(lecturaActas(acta(95, 50))).toMatch(/oferta económica/);
    expect(lecturaActas(acta(40, 90))).toMatch(/propuesta técnica/);
    expect(lecturaActas(acta(70, 64))).toBe("Puntúa parecido en precio y en lo técnico.");
  });

  it("sin las dos medias no compara", () => {
    expect(lecturaActas(acta(95, null))).toBeNull();
  });
});

describe("CompanyActas", () => {
  it("pinta las medias, las actas y la lectura", () => {
    render(<CompanyActas acta={acta(95, 50, 1)} />);
    expect(screen.getByText("Puntos de precio").closest("div")?.parentElement).toHaveTextContent("95");
    expect(screen.getByText("Excluida en 1")).toBeInTheDocument();
    expect(screen.getByText(/oferta económica/)).toBeInTheDocument();
  });

  it("dice a quién perdió, por cuánto, y qué ofertó solo si el acta lo dice", () => {
    const perdida = { organo: "Ayuntamiento X", lote_numero: null, fecha_adjudicacion: null, excluida: false };
    const ultimas_perdidas = [
      {
        ...perdida,
        licitacion_id: "A",
        titulo: "Soporte",
        ganadoras: ["Alfa SL"],
        oferta: 61000,
        importe_adjudicado: 52406,
      },
      {
        ...perdida,
        licitacion_id: "B",
        titulo: null,
        ganadoras: ["Alfa SL", "Beta SA"],
        oferta: null,
        importe_adjudicado: null,
      },
    ];
    render(<CompanyActas acta={{ ...acta(95, 50), ultimas_perdidas }} />);
    expect(screen.getByRole("link", { name: "Soporte" })).toHaveAttribute("href", "/detalle?lic=A");
    expect(screen.getByText(/^Ganó Alfa SL por 52\.406\s€ · ofertó 61\.000\s€$/)).toBeInTheDocument();
    expect(screen.getByText("Ganaron Alfa SL, Beta SA")).toBeInTheDocument();
  });

  it("bajo el mínimo no inventa la media", () => {
    render(<CompanyActas acta={acta(null, null)} />);
    expect(screen.getAllByText("Solo 2 actas")).toHaveLength(2);
    expect(screen.queryByText(/compite/)).toBeNull();
  });
});
