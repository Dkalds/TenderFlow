/**
 * Precio: a qué precio ir y de qué está hecho (CU-07).
 *
 * El cálculo está probado en Python; esto fija de qué precio se habla, qué se
 * dice cuando no lo hay y qué se guarda al elegirlo.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { conPantalla } from "@/test/pantalla";
import { respuesta } from "@/test/respuesta-api";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => ({ id: "9" }),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast }));

import { DESCARGA, FICHA, LICITACION, montarFicha, pulsar, TEST_LENTO } from "./montar-ficha";

const escenario = (name: string, discount: number, price_eur: number) => ({
  name,
  discount,
  price_eur,
  basis: "",
  margen_implicito: null,
});
const ESCENARIOS = {
  licitacion_id: "2026/0410",
  tender_amount_eur: 100_000,
  tender_amount_base: "sin_iva",
  cohort: ["cpv4", "importe"],
  sample_quality: "indicativa",
  distribution: {
    n: 12,
    p10_discount: 0.01,
    p25_discount: 0.04,
    p50_discount: 0.1,
    p75_discount: 0.14,
    p90_discount: 0.2,
    observed_interval: [0.01, 0.2],
  },
  scenarios: [
    escenario("defensivo", 0.04, 96_000),
    escenario("central", 0.1, 90_000.4),
    escenario("competitivo", 0.14, 86_000),
  ],
  win_probability_gate: { available: false, blockers: [] },
  disclaimer: "Son referencias descriptivas.",
};
const SIN_COSTE = {
  pursuit_id: 9,
  version: 0,
  lineas: [],
  resumen: null,
  presupuesto: { importe_eur: 100_000, base: "sin_iva", ambito: "expediente" },
  margenes: [],
  sugerencias: [],
};
const RUTA = `${LICITACION}/escenarios-precio`;

function montar({ api = {}, ...resto }: Parameters<typeof montarFicha>[0] = {}) {
  return montarFicha({
    url: "?tab=precio",
    ...resto,
    api: { [`GET ${RUTA}`]: ESCENARIOS, [`GET ${FICHA}/costes`]: SIN_COSTE, ...api },
  });
}

type Montada = ReturnType<typeof montar>;
const pedidas = ({ fetchMock }: Montada, trozo: string) =>
  fetchMock.mock.calls.map(([url]) => String(url)).filter((url) => url.includes(trozo));
const guardados = ({ fetchMock }: Montada) =>
  fetchMock.mock.calls
    .filter(([, init]) => init?.method === "PATCH")
    .map(([, init]) => JSON.parse(String(init?.body)) as unknown);

const tabla = () => screen.findByRole("table", { name: "Precio a precio" }, DESCARGA);
const hoja = () => within(screen.getByRole("region", { name: "Precio a precio" }));
const frase = () => screen.getByRole("heading", { level: 2, name: /^(A \d|Tu oferta|Sin oferta)/ });

beforeEach(() => {
  conPantalla(1440);
  toast.success.mockClear();
});

describe("Precio — de qué precio se habla", TEST_LENTO, () => {
  it("abre en el central, y la frase dice cuánto baja y dónde cae entre las ganadoras", async () => {
    const ficha = montar();

    expect(within(await tabla()).getByRole("button", { name: "Central" })).toHaveAttribute("aria-pressed", "true");
    expect(frase()).toHaveTextContent("bajas un 10,0%");
    expect(frase()).toHaveTextContent("Más barata que la mitad.");
    expect(screen.getByText(/Frente a 12 adjudicaciones parecidas/)).toBeInTheDocument();
    expect(pedidas(ficha, "/escenarios-precio")).toEqual([RUTA]);
  });

  it("elegir en el río, en los botones o en la tabla mueve los tres", async () => {
    montar();
    const filas = within(await tabla());

    const rio = within(screen.getByRole("group", { name: "Precio que miras" }));
    fireEvent.click(rio.getByRole("radio", { name: /^Competitivo: .*baja del 14,0%/ }));
    expect(filas.getByRole("button", { name: "Competitivo" })).toHaveAttribute("aria-pressed", "true");
    expect(frase()).toHaveTextContent("Más barata que 3 de cada 4.");

    fireEvent.click(filas.getByRole("button", { name: "Defensivo" }));
    expect(rio.getByRole("radio", { name: /^Defensivo/ })).toBeChecked();
    expect(frase()).toHaveTextContent("Más barata que 1 de cada 4.");
  });

  it("con lote pide sus precios y dice de qué lote son", async () => {
    const ficha = montar({ pursuit: { lote_id: 7, lote_numero: "2" } });

    await tabla();
    expect(hoja().getByText("Lote 2")).toBeInTheDocument();
    expect(pedidas(ficha, "/escenarios-precio")).toEqual([`${RUTA}?lote_id=7`]);
  });

  it("si el lote ya no se publica lo dice y no pide los precios de otro", async () => {
    const ficha = montar({ pursuit: { lote_id: null, lote_numero: "3" } });

    expect(await screen.findByText(/El lote 3 ya no figura publicado/, undefined, DESCARGA)).toBeInTheDocument();
    expect(pedidas(ficha, "/escenarios-precio")).toEqual([]);
  });
});

describe("Precio — guardarlo como oferta prevista", TEST_LENTO, () => {
  it("guarda el precio elegido en euros enteros, y ya no lo vuelve a ofrecer", async () => {
    const ficha = montar();
    await tabla();

    await pulsar(/^Guardar 90\.000/);
    await waitFor(() => expect(guardados(ficha)).toEqual([{ offer_price_eur: 90_000, expected_version: 4 }]));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Guardar / })).toBeNull());
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Oferta prevista: 90.000"));
    expect(frase()).toHaveTextContent("Tu oferta");
  });

  it("quien solo lee mueve la boya pero no guarda ni cambia el importe", async () => {
    montar({ rol: "viewer" });

    fireEvent.click(within(await tabla()).getByRole("button", { name: "Defensivo" }));
    expect(frase()).toHaveTextContent("bajas un 4,0%");
    expect(screen.queryByRole("button", { name: /^Guardar |importe$/ })).toBeNull();
  });

  it.each([
    ["con_iva", /El presupuesto del expediente \(121\.000 €\) incluye IVA/],
    ["desconocido", /La fuente no dice si el presupuesto del expediente \(121\.000 €\) lleva IVA/],
    ["sin_dato", /No consta el presupuesto del expediente/],
  ])("con el presupuesto %s no propone precios, y duda de la oferta", async (base, motivo) => {
    montar({
      pursuit: { offer_price_eur: 92_000 },
      api: {
        [`GET ${RUTA}`]: { ...ESCENARIOS, tender_amount_base: base, scenarios: [], distribution: null },
        [`GET ${FICHA}/costes`]: { ...SIN_COSTE, presupuesto: { importe_eur: 121_000, base, ambito: "expediente" } },
      },
    });

    const aviso = await screen.findByText(motivo, undefined, DESCARGA);
    expect(aviso).toHaveTextContent("Comprueba que tu oferta prevista no incluya IVA.");
    expect(screen.queryByRole("button", { name: /Central|^Guardar / })).toBeNull();
    // Tampoco hay presupuesto sin IVA del que medir la baja de lo ya escrito.
    expect(within(await tabla()).getByRole("row", { name: /Tu oferta prevista/ })).not.toHaveTextContent("%");
  });
});

describe("Precio — con qué muestra", TEST_LENTO, () => {
  it("dice las adjudicaciones comparables y que no es una probabilidad de ganar, sin jerga", async () => {
    montar();

    await tabla();
    expect(screen.getByText("Muestra indicativa: 12 adjudicaciones.")).toBeInTheDocument();
    expect(screen.getByText(/Comparables por: mismo CPV \(4 dígitos\) · importe parecido\./)).toBeInTheDocument();
    expect(screen.getByText(/Todavía no calculamos la probabilidad de ganar/)).toBeInTheDocument();
    expect(screen.queryByText(/outcomes|calibración|cpv4/)).toBeNull();
    // Sin estimación de ofertas no hay competencia a la que acotar.
    expect(screen.queryByRole("button", { name: /a la competencia esperada/ })).toBeNull();
  });

  it("con una muestra insuficiente enseña los precios, pero no se compara con ella", async () => {
    montar({
      api: {
        [`GET ${RUTA}`]: {
          ...ESCENARIOS,
          sample_quality: "insuficiente",
          distribution: { ...ESCENARIOS.distribution, n: 2 },
        },
      },
    });

    await tabla();
    expect(screen.getByText("Muestra insuficiente: 2 adjudicaciones.")).toBeInTheDocument();
    expect(frase()).not.toHaveTextContent("Más barata");
    expect(screen.queryByText(/Frente a 2/)).toBeNull();
  });

  it("acota a la competencia esperada solo cuando se pide, y avisa si con ella no quedan comparables", async () => {
    const ficha = montar({
      api: {
        [`GET ${LICITACION}/competencia-esperada`]: { ofertas: { estimacion: 3 }, rivales: { items: [] } },
      },
    });

    const boton = await screen.findByRole(
      "button",
      { name: "Acotar a la competencia esperada (~3 ofertas)" },
      DESCARGA,
    );
    expect(boton).toHaveAttribute("aria-pressed", "false");
    expect(pedidas(ficha, "/escenarios-precio")).toEqual([RUTA]);

    fireEvent.click(boton);
    await waitFor(() => expect(pedidas(ficha, "/escenarios-precio")).toContain(`${RUTA}?competencia_esperada=3`));
    expect(screen.getByRole("button", { name: /^Acotado a la competencia esperada/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    // `cohort` vuelve sin «competencia»: la API no la pudo usar.
    expect(
      await screen.findByText("No hay bastantes adjudicaciones con esa competencia: los escenarios no la usan."),
    ).toBeInTheDocument();
  });

  it("si no cargan lo dice en su sitio y deja reintentar", async () => {
    const { servidor } = montar({ api: { [`GET ${RUTA}`]: () => respuesta(500, { detail: "fallo" }) } });

    expect(
      await screen.findByText("No se pudieron cargar los escenarios de precio", undefined, DESCARGA),
    ).toBeInTheDocument();
    // La frase grande tampoco lo cuenta como si no hubiera con qué comparar.
    expect(frase()).toHaveTextContent("Sin oferta prevista. No se pudieron cargar los precios.");
    servidor.api[`GET ${RUTA}`] = ESCENARIOS;
    fireEvent.click(hoja().getByRole("button", { name: "Reintentar" }));
    expect(within(await tabla()).getByRole("button", { name: "Central" })).toBeInTheDocument();
  });
});

it(
  "sin tu coste, el margen es el techo que da la API con las tarifas del pliego, y cada tarifa enseña su cita",
  TEST_LENTO,
  async () => {
    const facts = {
      rate_cards: [
        {
          role: "Consultor sénior",
          max_rate_eur_hour: 65,
          estimated_hours: 400,
          evidence: [{ documento_id: 4, page_number: 12, quote: "Consultor sénior: 65 €/h", ocr: false }],
        },
      ],
      budget_breakdown: [{ concept: "Personal", category: "salariales", amount_eur: 26_000, pct: 65, evidence: [] }],
    };
    const margen_implicito = {
      coste_estimado_eur: 60_000,
      margen_eur: 30_000,
      margen_pct: 0.3333,
      perfiles: 1,
      fuente: "Tarifas máximas por perfil publicadas en el pliego; es un margen techo.",
    };
    montar({
      api: {
        [`GET ${RUTA}`]: { ...ESCENARIOS, scenarios: [{ ...ESCENARIOS.scenarios[1], margen_implicito }] },
        [`GET ${LICITACION}/ficha-pliego`]: { licitacion_id: "2026/0410", status: "extracted", facts },
      },
    });

    const precios = await tabla();
    expect(within(precios).getByRole("columnheader", { name: "Margen techo" })).toBeInTheDocument();
    expect(within(precios).getByRole("row", { name: /Central/ })).toHaveTextContent(/30\.000/);
    expect(screen.getByText(/Coste estimado .* con 1 perfil\./)).toHaveTextContent(/margen techo/);

    const tarifas = await screen.findByRole("table", { name: /Tarifas máximas por perfil/ });
    expect(tarifas).toHaveTextContent("Consultor sénior");
    expect(
      screen.getByRole("button", { name: "Ver la cita de Consultor sénior en el pliego, página 12" }),
    ).toBeInTheDocument();
    // Una partida sin cita lo dice en vez de inventar una.
    expect(screen.getByRole("table", { name: /Desglose del presupuesto/ })).toHaveTextContent("Sin cita");
  },
);

it("lo que da puntos sale en Precio, y lo que hace falta para presentarse, en Encaje", TEST_LENTO, async () => {
  const facts = {
    award_criteria: [{ name: "Oferta económica", weight_pct: 60, criterion_type: "price", evidence: [] }],
    guarantees: [{ description: "Garantía definitiva del 5 %", evidence: [] }],
  };
  montar({
    api: { [`GET ${LICITACION}/ficha-pliego`]: { licitacion_id: "2026/0410", status: "extracted", facts } },
  });
  expect(await screen.findByRole("heading", { name: "Con qué se gana" }, DESCARGA)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Para presentarte" })).toBeNull();

  fireEvent.click(screen.getByRole("tab", { name: /^Encaje/ }));
  expect(await screen.findByRole("heading", { name: "Para presentarte" }, DESCARGA)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Con qué se gana" })).toBeNull();
});
