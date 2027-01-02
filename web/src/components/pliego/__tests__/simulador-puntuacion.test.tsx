/**
 * F2.2 — simulador de puntuación: sin fórmula hay motivo y no cifras; con
 * fórmula, los puntos y el hueco son los de la API (nada se calcula aquí).
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));
// De la competencia esperada salen, como rivales, la baja del incumbente y la típica del ganador.
const competencia = vi.hoisted(() => ({ data: undefined as unknown }));
vi.mock("@/hooks/use-competencia-esperada", () => ({ useCompetenciaEsperada: () => competencia }));

import { registrarEvento } from "@/lib/analytics";
import {
  conTarifas,
  MOTIVOS_SIN_CALCULO,
  parsearBajaPct,
  SimuladorPuntuacion,
} from "@/components/pliego/simulador-puntuacion";
import type { TenderFactSheetRecord } from "@/hooks/use-tender-fact-sheet";
import type { PriceScenariosResult } from "@/lib/api-types";
import { apiResponde, callUrl, servir } from "@/test/respuesta-api";
import { fetchPorRuta, renderConQuery } from "./pliego-render";

const REFERENCIA = {
  licitacion_id: "LIC-1",
  formula_tipo: "proporcional_inversa",
  puntos_precio: 45,
  puntos_precio_origen: "pliego",
  escenarios: [
    { baja: 0.05, puntos: 9, temeraria: false },
    { baja: 0.25, puntos: 45, temeraria: true },
  ],
  hueco_vs_referencia: null,
  baja_referencia: null,
  sin_calculo: null,
};

const PROPIA = {
  ...REFERENCIA,
  escenarios: [{ baja: 0.12, puntos: 38, temeraria: false }],
  hueco_vs_referencia: -7,
  baja_referencia: 0.18,
};

/** Monta el simulador; `propia` responde a simular el 12 % y sin `parecidos` no hay p90. */
function montar({
  referencia = REFERENCIA,
  propia = PROPIA,
  parecidos,
  lote,
}: { referencia?: object; propia?: object; parecidos?: object; lote?: string } = {}) {
  const fetch = fetchPorRuta([/simulador\?.*baja=0\.12/, propia], [/simulador/, referencia]);
  renderConQuery(
    <SimuladorPuntuacion licitacionId="LIC-1" lote={lote} parecidos={parecidos as PriceScenariosResult | undefined} />,
  );
  const pedidas = () => fetch.mock.calls.map((c) => callUrl(c)).filter((u) => u.includes("/simulador"));
  return { pedidas, simulada: () => pedidas().find((u) => u.includes("baja=0.12")) };
}
const tabla = () => screen.findByRole("table");
const campo = (nombre: string) => screen.getByLabelText(`${nombre} (%)`);
const escribir = (nombre: string, value: string) => fireEvent.change(campo(nombre), { target: { value } });
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  competencia.data = undefined;
});

describe("conTarifas (F2.4)", () => {
  const ficha = (rate_cards: unknown[]) => ({ facts: { rate_cards } }) as unknown as TenderFactSheetRecord;

  it.each([
    ["con tarifa y horas, que es cuando el backend puede dar margen", [100], "si"],
    ["sin horas", [null], "no"],
    ["sin tarifas", [], "no"],
  ])("%s", (_caso, horas, esperado) => {
    const tarifas = horas.map((estimated_hours) => ({ role: "A", max_rate_eur_hour: 60, estimated_hours }));
    expect(conTarifas(ficha(tarifas))).toBe(esperado);
  });

  it("sin ficha cargada no se sabe y no se afirma nada", () => {
    expect(conTarifas(undefined)).toBeUndefined();
  });
});

describe("parsearBajaPct", () => {
  it.each([
    ["12", 0.12],
    ["12,5", 0.125],
    ["12.5 %", 0.125],
    ["0", 0],
    ["", null],
    ["abc", null],
    ["-1", null],
    ["101", null],
  ])("«%s» → %s", (texto, esperado) => {
    expect(parsearBajaPct(texto)).toBe(esperado);
  });
});

describe("SimuladorPuntuacion", () => {
  it("sin fórmula en el pliego dice por qué y no enseña cifras", async () => {
    montar({
      referencia: {
        licitacion_id: "LIC-1",
        escenarios: [],
        sin_calculo: "sin_formula",
        puntos_precio_origen: "desconocido",
      },
    });
    expect(await screen.findByText(/Fórmula no encontrada en el pliego/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Simular" })).not.toBeInTheDocument();
  });

  it("pinta los escenarios de la API, con el origen de los puntos y la temeridad", async () => {
    montar();
    expect(await tabla()).toBeInTheDocument();
    expect(screen.getByText(/reparte 45 puntos/)).toHaveTextContent("leídos del pliego");
    expect(screen.getByText("Proporcional a la baja")).toBeInTheDocument();
    expect(screen.getByText("Temeraria")).toBeInTheDocument();
    // Sin temeridad sobre la media no se pide la baja media.
    expect(screen.queryByLabelText("Baja media esperada (%)")).not.toBeInTheDocument();
  });

  it("dice con qué mejor oferta salen esos puntos, en la tabla y al simular sin rival", async () => {
    montar({
      referencia: { ...REFERENCIA, baja_mejor_oferta: 0.25 },
      propia: { ...PROPIA, baja_mejor_oferta: 0.12, baja_referencia: null, hueco_vs_referencia: null },
    });
    expect(await tabla()).toHaveAccessibleName("Lo que da cada baja si la mejor oferta baja un 25,0%.");
    escribir("Tu baja", "12");
    pulsar("Simular");
    expect((await screen.findByText(/Con una baja del 12,0% obtienes/)).closest("p")).toHaveTextContent(
      "obtienes 38 de 45 puntos de precio si nadie baja más que tú.",
    );
  });

  it("por tramos no hay supuesto que decir, y con rival el resultado ya lo nombra", async () => {
    montar({ propia: { ...PROPIA, baja_mejor_oferta: 0.18 } });
    expect(await tabla()).toHaveAccessibleName("Puntos de precio por baja de referencia");
    escribir("Tu baja", "12");
    pulsar("Simular");
    await screen.findByText(/Te faltan/);
    expect(screen.queryByText(/si nadie baja/)).not.toBeInTheDocument();
  });

  it("en una oportunidad de un lote pide la fórmula de ese lote, también al simular", async () => {
    const { pedidas } = montar({ lote: "2", referencia: { ...REFERENCIA, lote_numero: "2" } });
    await tabla();
    escribir("Tu baja", "12");
    pulsar("Simular");
    await screen.findByText(/Te faltan/);
    expect(pedidas()).toEqual([
      "/api/v1/licitaciones/LIC-1/simulador?lote_numero=2",
      "/api/v1/licitaciones/LIC-1/simulador?lote_numero=2&baja=0.12",
    ]);
    expect(screen.queryByText(/fórmula del lote|fórmulas de precio/)).not.toBeInTheDocument();
  });

  it.each([
    [undefined, { lote_numero: "1", otras_formulas: 2 }, "El pliego da 3 fórmulas de precio: usamos la del lote 1."],
    [undefined, { otras_formulas: 1 }, "El pliego da 2 fórmulas de precio: usamos la primera."],
    [undefined, { lote_numero: "6" }, "Es la fórmula del lote 6."],
    // El pliego puede rotularlo con la palabra.
    [undefined, { lote_numero: "Lote 2" }, "Es la fórmula del lote 2."],
    [
      "2",
      { lote_numero: "2", otras_formulas: 1 },
      "El pliego da 2 fórmulas de precio para este lote: usamos la primera.",
    ],
  ])("con lote %s y %o dice de cuál es la fórmula", async (lote, cual, texto) => {
    montar({ lote, referencia: { ...REFERENCIA, ...cual } });
    await tabla();
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("si falta la fórmula de ese lote no dice que el pliego no traiga ninguna", async () => {
    montar({ lote: "5", referencia: { ...REFERENCIA, escenarios: [], sin_calculo: "sin_formula" } });
    expect(await screen.findByText(/la fórmula de precio del lote 5/)).toBeInTheDocument();
    expect(screen.queryByText(/Fórmula no encontrada/)).not.toBeInTheDocument();
  });

  it("nombra la inversa al precio aparte de la proporcional a la baja", async () => {
    montar({ referencia: { ...REFERENCIA, formula_tipo: "inversa_precio" } });
    expect(await screen.findByText("Proporcionalidad inversa al precio")).toBeInTheDocument();
  });

  it("simula la baja propia contra la del rival y cuenta el uso una sola vez", async () => {
    const { simulada } = montar({
      parecidos: { sample_quality: "robusta", distribution: { n: 40, p90_discount: 0.18 } },
    });
    await tabla();

    escribir("Tu baja", "12");
    // La baja del rival sale de los contratos parecidos con un clic.
    fireEvent.click(await screen.findByRole("button", { name: /solo superó 1 de cada 10 \(18,0%\)/ }));
    expect(campo("Baja del rival")).toHaveValue("18");
    pulsar("Simular");

    expect(await screen.findByText(/Te faltan/)).toHaveTextContent("Te faltan 7 puntos de precio frente al rival");
    expect(screen.getByText(/Con una baja del 12,0% obtienes/)).toBeInTheDocument();
    expect(simulada()).toBe("/api/v1/licitaciones/LIC-1/simulador?baja=0.12&baja_referencia=0.18");

    await waitFor(() =>
      expect(registrarEvento).toHaveBeenCalledWith("simulador_usado", { formula_tipo: "proporcional_inversa" }),
    );
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("ofrece como rival la baja del incumbente y la típica del ganador del segmento", async () => {
    competencia.data = {
      incumbente: { baja_pct: 13.16, es_propia: false },
      puja: { baja_ganadora_mediana_pct: 12.5 },
    };
    montar();
    await tabla();

    pulsar("Usar como rival la baja del incumbente (13,2%)");
    expect(campo("Baja del rival")).toHaveValue("13,2");
    pulsar("Usar como rival la baja típica del ganador (12,5%)");
    expect(campo("Baja del rival")).toHaveValue("12,5");
  });

  it("si el contrato anterior lo ganó tu organización, no la ofrece como rival", async () => {
    competencia.data = { incumbente: { baja_pct: 13.16, es_propia: true }, puja: null };
    montar();
    await tabla();
    expect(screen.queryByRole("button", { name: /baja del incumbente|baja típica del ganador/ })).toBeNull();
  });

  it("con temeridad sobre la media pide la media y dice desde dónde empieza (art. 85)", async () => {
    const { simulada } = montar({
      referencia: { ...REFERENCIA, temeridad_sobre_media: true, umbral_temeridad: null },
      propia: { ...PROPIA, temeridad_sobre_media: true, baja_media: 0.1, umbral_temeridad: 0.2 },
    });
    await tabla();

    expect(screen.getByText(/sobre la baja media de las ofertas/)).toBeInTheDocument();
    escribir("Tu baja", "12");
    escribir("Baja media esperada", "10");
    pulsar("Simular");

    expect(await screen.findByText(/es temeraria la baja/)).toHaveTextContent(
      "Con una baja media del 10,0%, es temeraria la baja por encima del 20,0%.",
    );
    expect(simulada()).toBe("/api/v1/licitaciones/LIC-1/simulador?baja=0.12&baja_media=0.1");
  });

  it("si falla la simulación propia lo dice en línea y se puede reintentar", async () => {
    montar();
    await tabla();
    const fallo = apiResponde(500, { detail: "Tiempo de espera agotado" });
    escribir("Tu baja", "14");
    pulsar("Simular");

    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo simular tu baja");
    expect(fallo).toHaveBeenCalledTimes(1);
    pulsar("Reintentar");
    expect(fallo).toHaveBeenCalledTimes(2);
  });

  it("la primera vez avisa de que calcula; al recalcular, además, atenúa el resultado previo", async () => {
    montar();
    await tabla();
    const primera = Promise.withResolvers<object>();
    servir(() => primera.promise);
    escribir("Tu baja", "12");
    pulsar("Simular");
    expect(screen.getByRole("status")).toHaveTextContent("Calculando…");
    primera.resolve(PROPIA);
    const resultado = (await screen.findByText(/Con una baja del 12,0% obtienes/)).closest("p");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    servir(() => new Promise(() => {}));
    escribir("Tu baja", "14");
    pulsar("Simular");
    const aviso = screen.getByRole("status");
    expect(aviso).toHaveTextContent(/Calculando…/);
    expect(aviso.closest("[aria-busy='true']")).toBeNull();
    expect(resultado).toHaveClass("opacity-50");
    expect(resultado).toHaveAttribute("aria-busy", "true");
  });

  it("si la baja propia no se puede calcular dice el motivo", async () => {
    montar({ propia: { ...REFERENCIA, escenarios: [], sin_calculo: "formula_no_calculable" } });
    await tabla();
    escribir("Tu baja", "12");
    pulsar("Simular");
    expect(await screen.findByText("Sin puntos que simular")).toBeInTheDocument();
    expect(screen.getByText(MOTIVOS_SIN_CALCULO.formula_no_calculable)).toBeInTheDocument();
  });

  it("una baja fuera de rango no se envía y lo dice", async () => {
    montar();
    await tabla();
    escribir("Tu baja", "150");
    expect(screen.getByRole("alert")).toHaveTextContent("entre 0 y 100");
    expect(screen.getByRole("button", { name: "Simular" })).toBeDisabled();
  });
});
