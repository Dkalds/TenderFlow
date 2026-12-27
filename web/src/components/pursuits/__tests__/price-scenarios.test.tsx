import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ComponentProps } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

/**
 * S3.1 — la oportunidad abierta por lote pide el escenario **de su lote**.
 *
 * Lo que se vigila aquí es la URL: el panel pintaba tres precios calculados
 * sobre el presupuesto del expediente entero aunque la oportunidad fuera de un
 * único lote, que es el objeto de contrato que nadie iba a firmar.
 */

const fetchWithAuth = vi.hoisted(() => vi.fn((_url: string) => Promise.resolve<unknown>({})));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));

// El pursuit de la ruta: de él sale el lote cuando el llamador no lo pasa.
const pursuit = vi.hoisted(() => ({
  data: null as { lote_id: number | null; lote_numero: string | null } | null,
  isLoading: false,
}));
vi.mock("@/hooks/use-pursuits", () => ({ usePursuit: () => pursuit }));
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "42" }) }));
// La competencia esperada de la ficha: sin ella el panel no ofrece acotar.
const competencia = vi.hoisted(() => ({
  data: undefined as { ofertas: { estimacion: number | null } } | undefined,
}));
vi.mock("@/hooks/use-competencia-esperada", () => ({ useCompetenciaEsperada: () => competencia }));

import { PriceScenariosPanel } from "@/components/pursuits/price-scenarios";

const escenarios = {
  licitacion_id: "LIC-1",
  tender_amount_eur: 40000,
  tender_amount_base: "sin_iva",
  expected_competition: null,
  cohort: ["cpv4", "importe"],
  sample_quality: "indicativa",
  distribution: {
    n: 12,
    p10_discount: 0.1,
    p25_discount: 0.15,
    p50_discount: 0.2,
    p75_discount: 0.25,
    p90_discount: 0.3,
    observed_interval: [0.1, 0.3],
  },
  scenarios: [
    {
      name: "central",
      discount: 0.2,
      price_eur: 32000,
      basis: "mediana de la baja observada",
      margen_implicito: null,
    },
  ],
  win_probability_gate: { available: false, blockers: [] },
  methodology: "Distribución empírica.",
  disclaimer: "Estos escenarios NO son una P(ganar) causal.",
};

function renderPanel(props: ComponentProps<typeof PriceScenariosPanel>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <PriceScenariosPanel {...props} />
    </QueryClientProvider>,
  );
}

const url = () => fetchWithAuth.mock.calls[0]?.[0];

beforeEach(() => {
  fetchWithAuth.mockReset();
  fetchWithAuth.mockResolvedValue(escenarios);
  pursuit.data = { lote_id: null, lote_numero: null };
  pursuit.isLoading = false;
  competencia.data = undefined;
});

describe("PriceScenariosPanel", () => {
  it("pide el escenario del lote cuando la oportunidad se abrió por lote", async () => {
    pursuit.data = { lote_id: 7, lote_numero: "2" };
    renderPanel({ licitacionId: "LIC-1" });

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalled());
    expect(url()).toBe("/api/v1/licitaciones/LIC-1/escenarios-precio?lote_id=7");
    expect(await screen.findByText("Lote 2")).toBeInTheDocument();
    expect(screen.getByText(/presupuesto del lote 2/)).toBeInTheDocument();
  });

  it("sin lote pide el del expediente, exactamente como antes", async () => {
    renderPanel({ licitacionId: "LIC-1" });

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalled());
    expect(url()).toBe("/api/v1/licitaciones/LIC-1/escenarios-precio");
    expect(await screen.findByText(/adjudicaciones comparables/)).toBeInTheDocument();
    expect(screen.queryByText(/^Lote /)).toBeNull();
  });

  it("un loteId explícito manda sobre el pursuit de la ruta", async () => {
    pursuit.data = { lote_id: 7, lote_numero: "2" };
    renderPanel({ licitacionId: "LIC-1", loteId: null });

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalled());
    expect(url()).toBe("/api/v1/licitaciones/LIC-1/escenarios-precio");
  });

  it("avisa cuando el lote de la oportunidad ya no está publicado", async () => {
    // `lote_id` NULL con `lote_numero` vivo es exactamente lo que devuelve el
    // backend cuando el pliego deja de publicar ese lote (v110): el escenario
    // pasa a ser el del expediente y hay que decirlo.
    pursuit.data = { lote_id: null, lote_numero: "3" };
    renderPanel({ licitacionId: "LIC-1" });

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalled());
    expect(url()).toBe("/api/v1/licitaciones/LIC-1/escenarios-precio");
    expect(await screen.findByText(/ya no figura publicado/)).toBeInTheDocument();
  });
});

describe("PriceScenariosPanel — competencia esperada", () => {
  // Solo las de escenarios: las tarifas del pliego piden la ficha por su cuenta.
  const urls = () =>
    fetchWithAuth.mock.calls.map((llamada) => String(llamada[0])).filter((u) => u.includes("/escenarios-precio"));
  const conmutador = () => screen.findByRole("button", { name: /a la competencia esperada \(~3 ofertas\)/ });

  it("sin estimación de ofertas no ofrece acotar", async () => {
    renderPanel({ licitacionId: "LIC-1", loteId: null });
    await screen.findByText("Central");
    expect(screen.queryByRole("button", { name: /competencia esperada/ })).not.toBeInTheDocument();
  });

  it("acota la cohorte a la competencia esperada solo cuando se pide", async () => {
    competencia.data = { ofertas: { estimacion: 3 } };
    fetchWithAuth.mockImplementation((u: string) =>
      Promise.resolve(
        u.includes("competencia_esperada")
          ? { ...escenarios, cohort: ["cpv4", "importe", "competencia"] }
          : escenarios,
      ),
    );
    renderPanel({ licitacionId: "LIC-1", loteId: null });

    const boton = await conmutador();
    // Por defecto, los escenarios de siempre.
    expect(urls()).toEqual(["/api/v1/licitaciones/LIC-1/escenarios-precio"]);
    expect(boton).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(boton);
    await waitFor(() =>
      expect(urls()).toContain("/api/v1/licitaciones/LIC-1/escenarios-precio?competencia_esperada=3"),
    );
    expect(await screen.findByText(/Comparables por: .*competencia parecida/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Acotado a la competencia esperada/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByText(/los escenarios no la usan/)).not.toBeInTheDocument();
  });

  it("si con esa competencia no quedan comparables, lo dice", async () => {
    competencia.data = { ofertas: { estimacion: 3 } };
    renderPanel({ licitacionId: "LIC-1", loteId: null });

    fireEvent.click(await conmutador());
    expect(
      await screen.findByText("No hay bastantes adjudicaciones con esa competencia: los escenarios no la usan."),
    ).toBeInTheDocument();
  });

  it("con lote, acota el escenario del lote", async () => {
    pursuit.data = { lote_id: 7, lote_numero: "2" };
    competencia.data = { ofertas: { estimacion: 3 } };
    renderPanel({ licitacionId: "LIC-1" });

    fireEvent.click(await conmutador());
    await waitFor(() =>
      expect(urls()).toContain("/api/v1/licitaciones/LIC-1/escenarios-precio?lote_id=7&competencia_esperada=3"),
    );
  });
});

describe("PriceScenariosPanel — de escenario a oferta prevista", () => {
  it("un escenario se fija como oferta prevista, en euros enteros", async () => {
    fetchWithAuth.mockResolvedValue({
      ...escenarios,
      scenarios: [{ ...escenarios.scenarios[0], price_eur: 32000.4 }],
    });
    const onUsarPrecio = vi.fn();
    renderPanel({ licitacionId: "LIC-1", loteId: null, ofertaPrevista: null, onUsarPrecio });

    fireEvent.click(await screen.findByRole("button", { name: /como oferta prevista/ }));
    expect(onUsarPrecio).toHaveBeenCalledWith(32000);
  });

  it("si no consta la base del presupuesto, no guarda el precio sin que alguien la confirme", async () => {
    fetchWithAuth.mockResolvedValue({ ...escenarios, tender_amount_base: "desconocido" });
    const onUsarPrecio = vi.fn();
    renderPanel({ licitacionId: "LIC-1", loteId: null, onUsarPrecio });

    const usar = await screen.findByRole("button", { name: /como oferta prevista/ });
    fireEvent.click(usar);
    expect(onUsarPrecio).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "¿Este precio va sin IVA?" })).toHaveTextContent(
      /la fuente no dice si el presupuesto lo lleva/,
    );
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(onUsarPrecio).not.toHaveBeenCalled();
    await waitFor(() => expect(usar).toHaveFocus());

    fireEvent.click(usar);
    fireEvent.click(screen.getByRole("button", { name: "Va sin IVA, usarlo" }));
    expect(onUsarPrecio).toHaveBeenCalledExactlyOnceWith(32000);
  });

  it("si el presupuesto lleva IVA, no ofrece usar el precio y dice por qué", async () => {
    fetchWithAuth.mockResolvedValue({ ...escenarios, tender_amount_base: "con_iva" });
    renderPanel({ licitacionId: "LIC-1", loteId: null, onUsarPrecio: vi.fn() });

    expect(await screen.findByText(/Estos precios llevan IVA/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /como oferta prevista/ })).not.toBeInTheDocument();
  });

  it("si la oferta prevista ya copió un precio con IVA, lo dice en vez de darlo por bueno", async () => {
    fetchWithAuth.mockResolvedValue({ ...escenarios, tender_amount_base: "con_iva" });
    renderPanel({ licitacionId: "LIC-1", loteId: null, ofertaPrevista: 32000, onUsarPrecio: vi.fn() });

    expect(await screen.findByText("Tu oferta prevista es este precio, con IVA: corrígela.")).toBeInTheDocument();
    expect(screen.queryByText("Es la oferta prevista")).not.toBeInTheDocument();
  });

  it("marca el escenario que ya es la oferta prevista, sin volver a ofrecerlo", async () => {
    renderPanel({ licitacionId: "LIC-1", loteId: null, ofertaPrevista: 32000, onUsarPrecio: vi.fn() });

    expect(await screen.findByText("Es la oferta prevista")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /como oferta prevista/ })).not.toBeInTheDocument();
  });

  it("sin a quién avisar no ofrece fijar nada", async () => {
    renderPanel({ licitacionId: "LIC-1", loteId: null });
    await screen.findByText("Central");
    expect(screen.queryByRole("button", { name: /como oferta prevista/ })).not.toBeInTheDocument();
  });

  it("dice la cohorte y el cerrojo de la probabilidad sin jerga", async () => {
    renderPanel({ licitacionId: "LIC-1", loteId: null });

    expect(await screen.findByText("Comparables por: mismo CPV (4 dígitos) · importe parecido")).toBeInTheDocument();
    expect(screen.getByText("Muestra de 12 adjudicaciones")).toBeInTheDocument();
    expect(screen.getByText(/Todavía no calculamos la probabilidad de ganar/)).toBeInTheDocument();
    expect(screen.queryByText(/outcomes|calibración|cpv4/)).not.toBeInTheDocument();
  });
});

describe("PriceScenariosPanel — tarifas y margen implícito (F2.4)", () => {
  const cita = { documento_id: 4, page_number: 12, quote: "Consultor senior: 65 €/h", ocr: false };
  const ficha = {
    licitacion_id: "LIC-1",
    status: "extracted",
    evidence_count: 3,
    field_count: 3,
    extraction_version: "v1",
    updated_at: "2026-09-01T00:00:00Z",
    facts: {
      rate_cards: [
        {
          role: "Consultor senior",
          max_rate_eur_hour: 65,
          estimated_hours: 400,
          description: "Tarifa del consultor senior",
          confidence: 0.9,
          evidence: [cita],
        },
      ],
      budget_breakdown: [
        {
          concept: "Personal",
          category: "salariales",
          amount_eur: 26000,
          pct: 65,
          description: "Costes de personal",
          confidence: 0.8,
          evidence: [],
        },
      ],
    },
  };

  beforeEach(() => {
    fetchWithAuth.mockImplementation((u: string) => {
      if (u.endsWith("/ficha-pliego")) return Promise.resolve(ficha);
      if (u.includes("/escenarios-precio")) {
        return Promise.resolve({
          ...escenarios,
          scenarios: [
            {
              ...escenarios.scenarios[0],
              margen_implicito: {
                coste_estimado_eur: 26000,
                margen_eur: 6000,
                margen_pct: 0.1875,
                perfiles: 1,
                fuente: "Tarifas máximas por perfil publicadas en el pliego; es un margen techo.",
              },
            },
          ],
        });
      }
      return Promise.reject(new Error(`sin doble para ${u}`));
    });
  });

  it("pinta el margen que da el backend, con su coste y su fuente", async () => {
    renderPanel({ licitacionId: "LIC-1" });
    expect(await screen.findByText(/Margen techo/)).toHaveTextContent(/6\.?000/);
    expect(screen.getByText(/Coste estimado .* con 1 perfil\./)).toHaveTextContent(/margen techo/);
  });

  it("enseña las tarifas y el desglose del pliego con la cita de cada fila", async () => {
    renderPanel({ licitacionId: "LIC-1" });
    const tabla = await screen.findByRole("table", { name: /Tarifas máximas por perfil/ });
    expect(tabla).toHaveTextContent("Consultor senior");
    expect(tabla).toHaveTextContent("/h");
    expect(
      screen.getByRole("button", { name: "Ver la cita de Consultor senior en el pliego, página 12" }),
    ).toBeInTheDocument();
    const desglose = screen.getByRole("table", { name: /Desglose del presupuesto/ });
    expect(desglose).toHaveTextContent("Costes salariales");
    // Una partida sin cita lo dice en vez de inventar una.
    expect(desglose).toHaveTextContent("Sin cita");
  });
});
