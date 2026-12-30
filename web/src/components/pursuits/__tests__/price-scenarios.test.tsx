import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ComponentProps } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const fetchWithAuth = vi.hoisted(() => vi.fn((_url: string) => Promise.resolve<unknown>({})));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));

// El pursuit de la ruta: de él sale el lote cuando el llamador no lo pasa.
const pursuit = vi.hoisted(() => ({
  data: null as { lote_id: number | null; lote_numero: string | null } | null,
}));
vi.mock("@/hooks/use-pursuits", () => ({ usePursuit: () => pursuit }));
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "42" }) }));
const competencia = vi.hoisted(() => ({
  data: undefined as { ofertas: { estimacion: number | null } } | undefined,
}));
vi.mock("@/hooks/use-competencia-esperada", () => ({ useCompetenciaEsperada: () => competencia }));

import { PriceScenariosPanel } from "@/components/pursuits/price-scenarios";

const CENTRAL = {
  name: "central",
  discount: 0.2,
  price_eur: 32000,
  basis: "mediana de la baja observada",
  margen_implicito: null,
};
const ESCENARIOS = {
  licitacion_id: "LIC-1",
  tender_amount_eur: 40000,
  tender_amount_base: "sin_iva",
  cohort: ["cpv4", "importe"],
  sample_quality: "indicativa",
  distribution: { n: 12 },
  scenarios: [CENTRAL],
  win_probability_gate: { available: false, blockers: [] },
  disclaimer: "Estos escenarios NO son una P(ganar) causal.",
};
const RUTA = "/api/v1/licitaciones/LIC-1/escenarios-precio";
const LOTE_2 = { lote_id: 7, lote_numero: "2" };

const renderPanel = (props: Partial<ComponentProps<typeof PriceScenariosPanel>> = {}) =>
  render(<PriceScenariosPanel licitacionId="LIC-1" {...props} />, { wrapper: conProveedores() });

// Solo las de escenarios: las tarifas del pliego piden la ficha por su cuenta.
const urls = () => fetchWithAuth.mock.calls.map(([url]) => url).filter((url) => url.includes("/escenarios-precio"));
const botonUsar = () => screen.queryByRole("button", { name: /como oferta prevista/ });

beforeEach(() => {
  fetchWithAuth.mockReset().mockResolvedValue(ESCENARIOS);
  pursuit.data = { lote_id: null, lote_numero: null };
  competencia.data = undefined;
});

describe("PriceScenariosPanel", () => {
  it("pide el escenario del lote cuando la oportunidad se abrió por lote", async () => {
    pursuit.data = LOTE_2;
    renderPanel();

    expect(await screen.findByText("Lote 2")).toBeInTheDocument();
    expect(screen.getByText(/presupuesto del lote 2/)).toBeInTheDocument();
    expect(urls()).toEqual([`${RUTA}?lote_id=7`]);
  });

  it("sin lote pide el del expediente", async () => {
    renderPanel();

    expect(await screen.findByText(/adjudicaciones comparables/)).toBeInTheDocument();
    expect(screen.queryByText(/^Lote /)).toBeNull();
    expect(urls()).toEqual([RUTA]);
  });

  it("un loteId explícito manda sobre el pursuit de la ruta", async () => {
    pursuit.data = LOTE_2;
    renderPanel({ loteId: null });

    await waitFor(() => expect(urls()).toEqual([RUTA]));
  });

  it("avisa cuando el lote de la oportunidad ya no está publicado", async () => {
    // Lo que devuelve el backend cuando el pliego deja de publicar ese lote.
    pursuit.data = { lote_id: null, lote_numero: "3" };
    renderPanel();

    expect(await screen.findByText(/ya no figura publicado/)).toBeInTheDocument();
    expect(fetchWithAuth).not.toHaveBeenCalled();
  });

  it("dice la cohorte y el cerrojo de la probabilidad sin jerga, y no ofrece acotar ni fijar sin motivo", async () => {
    renderPanel({ loteId: null });

    expect(await screen.findByText("Comparables por: mismo CPV (4 dígitos) · importe parecido")).toBeInTheDocument();
    expect(screen.getByText("Central")).toBeInTheDocument();
    expect(screen.getByText("Muestra de 12 adjudicaciones")).toBeInTheDocument();
    expect(screen.getByText(/Todavía no calculamos la probabilidad de ganar/)).toBeInTheDocument();
    expect(screen.queryByText(/outcomes|calibración|cpv4/)).not.toBeInTheDocument();
    // Sin estimación de ofertas ni a quién avisar.
    expect(screen.queryByRole("button", { name: /competencia esperada/ })).not.toBeInTheDocument();
    expect(botonUsar()).not.toBeInTheDocument();
  });
});

describe("PriceScenariosPanel — competencia esperada", () => {
  const conmutador = () => screen.findByRole("button", { name: /a la competencia esperada \(~3 ofertas\)/ });

  beforeEach(() => {
    competencia.data = { ofertas: { estimacion: 3 } };
  });

  it("acota la cohorte a la competencia esperada solo cuando se pide", async () => {
    fetchWithAuth.mockImplementation((u: string) =>
      Promise.resolve(
        u.includes("competencia_esperada") ? { ...ESCENARIOS, cohort: ["cpv4", "importe", "competencia"] } : ESCENARIOS,
      ),
    );
    renderPanel({ loteId: null });

    const boton = await conmutador();
    // Por defecto, los escenarios de siempre.
    expect(urls()).toEqual([RUTA]);
    expect(boton).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(boton);
    await waitFor(() => expect(urls()).toContain(`${RUTA}?competencia_esperada=3`));
    expect(await screen.findByText(/Comparables por: .*competencia parecida/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Acotado a la competencia esperada/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByText(/los escenarios no la usan/)).not.toBeInTheDocument();
  });

  it("con lote acota el del lote, y si con esa competencia no quedan comparables lo dice", async () => {
    pursuit.data = LOTE_2;
    renderPanel();

    fireEvent.click(await conmutador());
    expect(
      await screen.findByText("No hay bastantes adjudicaciones con esa competencia: los escenarios no la usan."),
    ).toBeInTheDocument();
    expect(urls()).toContain(`${RUTA}?lote_id=7&competencia_esperada=3`);
  });
});

describe("PriceScenariosPanel — de escenario a oferta prevista", () => {
  it("un escenario se fija como oferta prevista, en euros enteros", async () => {
    fetchWithAuth.mockResolvedValue({ ...ESCENARIOS, scenarios: [{ ...CENTRAL, price_eur: 32000.4 }] });
    const onUsarPrecio = vi.fn();
    renderPanel({ loteId: null, ofertaPrevista: null, onUsarPrecio });

    await screen.findByText("Central");
    fireEvent.click(botonUsar()!);
    expect(onUsarPrecio).toHaveBeenCalledWith(32000);
  });

  it.each([
    ["desconocido", /No consta el presupuesto sin IVA/],
    ["con_iva", /El presupuesto del expediente incluye IVA/],
  ])("con el presupuesto %s no enseña ni deja fijar escenarios, y duda de la oferta", async (base, motivo) => {
    fetchWithAuth.mockResolvedValue({ ...ESCENARIOS, tender_amount_base: base });
    renderPanel({ loteId: null, ofertaPrevista: 32000, onUsarPrecio: vi.fn() });

    expect(await screen.findByText(motivo)).toHaveTextContent(/Comprueba que tu oferta prevista no incluya IVA/);
    expect(screen.queryByText("Es la oferta prevista")).not.toBeInTheDocument();
    expect(screen.queryByText("Central")).not.toBeInTheDocument();
    expect(botonUsar()).not.toBeInTheDocument();
  });

  it("marca el escenario que ya es la oferta prevista, sin volver a ofrecerlo", async () => {
    renderPanel({ loteId: null, ofertaPrevista: 32000, onUsarPrecio: vi.fn() });

    expect(await screen.findByText("Es la oferta prevista")).toBeInTheDocument();
    expect(botonUsar()).not.toBeInTheDocument();
  });
});

it("con tarifas en el pliego pinta el margen techo que da el backend y la cita de cada fila", async () => {
  const facts = {
    rate_cards: [
      {
        role: "Consultor senior",
        max_rate_eur_hour: 65,
        estimated_hours: 400,
        evidence: [{ documento_id: 4, page_number: 12, quote: "Consultor senior: 65 €/h", ocr: false }],
      },
    ],
    budget_breakdown: [{ concept: "Personal", category: "salariales", amount_eur: 26000, pct: 65, evidence: [] }],
  };
  const margen_implicito = {
    coste_estimado_eur: 26000,
    margen_eur: 6000,
    margen_pct: 0.1875,
    perfiles: 1,
    fuente: "Tarifas máximas por perfil publicadas en el pliego; es un margen techo.",
  };
  fetchWithAuth.mockImplementation((u: string) =>
    Promise.resolve(
      u.endsWith("/ficha-pliego")
        ? { licitacion_id: "LIC-1", status: "extracted", facts }
        : { ...ESCENARIOS, scenarios: [{ ...CENTRAL, margen_implicito }] },
    ),
  );
  renderPanel();

  expect(await screen.findByText(/Margen techo/)).toHaveTextContent(/6\.?000/);
  expect(screen.getByText(/Coste estimado .* con 1 perfil\./)).toHaveTextContent(/margen techo/);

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
