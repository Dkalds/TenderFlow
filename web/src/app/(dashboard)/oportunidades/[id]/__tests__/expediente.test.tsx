/**
 * Expediente: qué contrato es, cuánto dura y a qué obliga si se gana.
 *
 * Las fechas y los años están probados en `vida-contrato-lib`; esto fija que lo
 * publicado se lee en su sitio y que lo que falta se dice.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { conPantalla } from "@/test/pantalla";
import { respuesta } from "@/test/respuesta-api";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => ({ id: "9" }),
}));

import { DESCARGA, LICITACION, montarFicha, pulsar, TEST_LENTO } from "./montar-ficha";

const EXPEDIENTE = {
  id_externo: "2026/0410",
  expediente: "0596/2026",
  estado: "PUB",
  organo_contratacion: "Empresa Metropolitana de Aguas",
  importe_con_iva: 188_131,
  tipo_contrato: "1",
  descripcion: "Suscripción de 40 licencias de analítica durante dos años.",
  fecha_publicacion: "2026-09-20",
  fecha_limite: "2026-10-20T10:00:00Z",
  fecha_inicio: "2027-01-15",
  fecha_fin: null,
  duracion_valor: 24,
  duracion_unidad: "MON",
  lotes: [],
};
const hecho = (description: string) => ({ description, confidence: 1, evidence: [] });
const PLIEGO = {
  licitacion_id: "2026/0410",
  status: "extracted",
  facts: {
    service_levels: [{ ...hecho("Resolver en 4 horas"), name: "Incidencia crítica", target: "4 horas" }],
    penalties: [{ ...hecho("0,6 € por cada 1.000 € y día de retraso"), amount_eur: null }],
    extensions: [hecho("Dos prórrogas de un año")],
  },
};

type Montaje = NonNullable<Parameters<typeof montarFicha>[0]>;

function montar({ licitacion = {}, api = {}, ...resto }: Montaje & { licitacion?: Partial<typeof EXPEDIENTE> } = {}) {
  return montarFicha({
    url: "?tab=expediente",
    ...resto,
    api: {
      [`GET ${LICITACION}`]: { ...EXPEDIENTE, ...licitacion },
      [`GET ${LICITACION}/condiciones-oficiales`]: { ambitos: [], indicios: [] },
      [`GET ${LICITACION}/ficha-pliego`]: PLIEGO,
      "GET /api/v1/meta/filters": {
        tipo_contrato: [{ codigo: "1", etiqueta: "Suministros", descripcion: "Contrato de suministro" }],
      },
      ...api,
    },
  });
}

const frase = (name: RegExp) => screen.findByRole("heading", { level: 2, name }, DESCARGA);
const vida = () => within(screen.getByRole("list", { name: "La vida del contrato" }));
const obliga = async () => within(await screen.findByRole("region", { name: "Durante el contrato" }, DESCARGA));

beforeEach(() => {
  conPantalla(1440);
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-01T10:00:00Z") });
});
afterEach(() => vi.useRealTimers());

describe("Expediente — la vida del contrato", TEST_LENTO, () => {
  it.each([1440, 800, 390])("a %i px, cada fecha y cada año salen en su orden", async (ancho) => {
    conPantalla(ancho);
    montar();

    await frase(/^24\smeses de contrato\.\s*Empieza el 15\sene\s2027\.$/);
    expect(
      vida()
        .getAllByRole("listitem")
        .map((fila) => fila.textContent),
    ).toEqual([
      expect.stringMatching(/^20\ssept?Publicada$/),
      expect.stringMatching(/^1\soctHoy$/),
      expect.stringMatching(/^20\soctCierra$/),
      expect.stringMatching(/^15\sene\s2027Empieza$/),
      "Año 1",
      "Año 2",
    ]);
  });

  it("sin duración publicada lo dice y no dibuja años", async () => {
    montar({ licitacion: { duracion_valor: undefined, duracion_unidad: undefined } });

    await frase(/^No dice cuánto dura\./);
    expect(vida().queryByText(/^Año/)).toBeNull();
  });
});

describe("Expediente — lo publicado", TEST_LENTO, () => {
  it("da el tipo de contrato con su nombre, el importe con IVA y la descripción", async () => {
    montar();

    expect(await screen.findByText("Suministros", undefined, DESCARGA)).toBeInTheDocument();
    expect(screen.getByText(/^188\.131/)).toBeInTheDocument();
    expect(screen.getByText(/40 licencias/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir la licitación" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2F0410",
    );
  });

  it("de una oportunidad por lote, avisa de que los importes son los del expediente completo", async () => {
    montar({ pursuit: { lote_numero: "3", lote_id: 12 } });
    expect(
      await screen.findByText("Del expediente completo, no solo del lote 3", undefined, DESCARGA),
    ).toBeInTheDocument();
  });

  it("omite la descripción que solo repite los metadatos del anuncio", async () => {
    montar({ licitacion: { descripcion: "Id licitación: 0596/2026; Importe: 188131.15 EUR; Estado: PUB" } });

    expect(await screen.findByText("0596/2026", undefined, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByText("Descripción")).toBeNull();
    expect(screen.queryByText(/Estado: PUB/)).toBeNull();
  });

  it("si no se puede cargar lo dice, y al reintentar sale", async () => {
    const { servidor } = montar({ api: { [`GET ${LICITACION}`]: respuesta(500, { detail: "caída" }) } });

    expect(await screen.findByText("No se pudo cargar el expediente", undefined, DESCARGA)).toBeInTheDocument();
    servidor.api[`GET ${LICITACION}`] = EXPEDIENTE;
    await pulsar("Reintentar");
    expect(await frase(/^24\smeses de contrato/)).toBeInTheDocument();
  });
});

describe("Expediente — a qué obliga", TEST_LENTO, () => {
  it("junta los niveles de servicio, las penalizaciones y las prórrogas del pliego", async () => {
    montar();

    const bloque = await obliga();
    expect(await bloque.findByText("Incidencia crítica")).toBeInTheDocument();
    expect(bloque.getByText(/día de retraso/)).toBeInTheDocument();
    expect(bloque.getByText("Dos prórrogas de un año")).toBeInTheDocument();
    // La casilla del anuncio no dice que no conste lo que el pliego sí trae.
    expect(screen.getByText("Dos prórrogas de un año (según el pliego)")).toBeInTheDocument();
  });

  it("sin leer el pliego, el bloque lo dice en vez de faltar", async () => {
    montar({ api: { [`GET ${LICITACION}/ficha-pliego`]: respuesta(404, { detail: "sin extraer" }) } });

    expect(await (await obliga()).findByText(/el pliego aún no se ha leído/)).toBeInTheDocument();
  });

  it("si no se pudo consultar, se puede reintentar", async () => {
    const { servidor } = montar({
      api: { [`GET ${LICITACION}/ficha-pliego`]: respuesta(500, { detail: "caída" }) },
    });

    const reintentar = await (await obliga()).findByRole("button", { name: "Reintentar" }, DESCARGA);
    servidor.api[`GET ${LICITACION}/ficha-pliego`] = PLIEGO;
    reintentar.click();
    expect(await (await obliga()).findByText("Incidencia crítica")).toBeInTheDocument();
  });
});
