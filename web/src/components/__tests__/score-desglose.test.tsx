/**
 * El resto del desglose (orden, barras, avisos) lo ejercita el test de la página
 * del Radar; aquí, contra qué dice que se midió la afinidad (S2.4).
 */
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ScoreDesglose } from "@/components/score-desglose";

const SIN_AFINIDAD = { importe: 18.4, plazo: 15, competencia: 12.5, margen: 10, senal_tecnica: 5 };
const DESGLOSE = { ...SIN_AFINIDAD, afinidad: 7.5 };

describe("ScoreDesglose · origen de la afinidad", () => {
  it.each([
    ["organizacion", /capacidad declarada de tu organización/i],
    ["perfil", /tu perfil personal/i],
  ])("dice cuándo viene de «%s»", (origen, texto) => {
    render(<ScoreDesglose desglose={DESGLOSE} afinidadOrigen={origen} />);
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("explica el caso sin perfil ni capacidad en vez de callarlo", () => {
    // Sin origen la fila «Afinidad» ni aparece: el hueco silencioso se lee como una avería.
    render(<ScoreDesglose desglose={SIN_AFINIDAD} afinidadOrigen="ninguno" />);
    expect(screen.queryByText("Afinidad")).not.toBeInTheDocument();
    expect(screen.getByText(/no mide encaje/i)).toBeInTheDocument();
  });

  // Contrato aditivo: ante un origen nuevo del backend calla en vez de rotularlo mal.
  it.each([undefined, "federacion_de_gremios"])("no inventa procedencia con origen %s", (origen) => {
    const { container } = render(<ScoreDesglose desglose={DESGLOSE} afinidadOrigen={origen} />);
    expect(container.querySelector('[data-slot="afinidad-origen"]')).toBeNull();
  });
});

describe("ScoreDesglose · ceros con explicación", () => {
  it("dice qué significa el cero en vez de enseñar la cifra o una barra vacía", () => {
    render(<ScoreDesglose desglose={{ competencia: 0, riesgo: 0 }} pesos={{ competencia: 0 }} />);
    expect(screen.getByText("No puntúa en tu perfil")).toBeInTheDocument();
    expect(screen.getByText("Sin penalización")).toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("deja la cifra y la barra en un cero que sí es una mala nota", () => {
    render(<ScoreDesglose desglose={{ competencia: 0 }} pesos={{ competencia: 20 }} />);
    expect(screen.getByText(/de 20/)).toBeInTheDocument();
    // En la rampa de la puntuación: el verde es de las acciones (DESIGN.md).
    expect(screen.getByRole("progressbar").innerHTML).toContain("--score-");
  });
});
