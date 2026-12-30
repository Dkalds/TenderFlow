import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PrediccionBajaBlock } from "@/components/prediccion-baja";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

/** Sin `data`, la respuesta no ha llegado. */
function pintar(data?: object) {
  const client = crearQueryClientDePrueba();
  if (data) client.setQueryData(["prediccion-baja", "L1"], data);
  return render(<PrediccionBajaBlock licitacionId="L1" />, { wrapper: conProveedores(client) });
}

function visibles(...textos: (string | RegExp)[]) {
  for (const texto of textos) expect(screen.getByText(texto)).toBeInTheDocument();
}

const MODELO = { p10: 0.05, p50: 0.15, p90: 0.3, model_version: "3", serving: "modelo" };
const HISTORICA = { p10: 0.1, p50: 0.2, p90: 0.4, model_version: null, serving: "baseline" };

describe("PrediccionBajaBlock", () => {
  it("renders nothing when there is no prediction", () => {
    expect(pintar().container.firstChild).toBeNull();
  });

  it("renders the model interval with the model badge and the probability of an award without discount", () => {
    pintar({ ...MODELO, prob_sin_baja: 0.35, computed_at: "2025-01-15T10:00:00Z" });
    visibles("Baja esperada", "Modelo v3", "15,0%", "· intervalo 80%: 5,0% – 30,0%");
    visibles("Adjudicar sin baja", "35,0%", /^Calculado el/);
  });

  it("renders the baseline label, without the lines the response does not carry", () => {
    pintar(HISTORICA);
    visibles("Estimación histórica");
    expect(screen.queryByText("Adjudicar sin baja")).not.toBeInTheDocument();
    expect(screen.queryByText("Por lote")).not.toBeInTheDocument();
  });

  it("shows the per-lot breakdown next to the aggregate when lots were scored", () => {
    pintar({ ...MODELO, lotes: [{ ...HISTORICA, lote_id: 11, lote_numero: "1", p50: 0.28 }] });
    visibles("15,0%", "Por lote", "Lote 1", "28,0%", "· 10,0% – 40,0%");
  });

  it("compares estimated vs real baja for an awarded tender with prior estimate", () => {
    pintar({ ...MODELO, p50: 0.12, baja_real: 0.18, importe_adjudicado: 82000 });
    visibles("Baja estimada vs. real", "12,0%", "18,0%", "+6,0% vs. estimado");
  });

  it("renders only the real baja for an awarded tender with no prior estimate", () => {
    pintar({ baja_real: 0.2, importe_adjudicado: 40000 });
    visibles("Baja real", "20,0%", "Sin estimación del modelo previa a la adjudicación.");
  });
});
