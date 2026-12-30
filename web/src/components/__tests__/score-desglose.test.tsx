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
