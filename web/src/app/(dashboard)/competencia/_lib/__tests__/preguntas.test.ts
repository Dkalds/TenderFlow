import { describe, expect, it } from "vitest";

import type { Competitor, CompetitorsData } from "../../_hooks/competidores-types";
import { empresasDe, fraccion, respuestas } from "../preguntas";
import { pinta, tonoPorTamano } from "../tonos";

const empresa = (nombre: string, importe: number, count: number, mas: Partial<Competitor> = {}): Competitor => ({
  nombre,
  importe,
  count,
  cuota: 0,
  comparables: 0,
  contratos_por_anio: 0,
  es_agrupacion: false,
  importe_medio: importe / count,
  n_organos: 1,
  pct_top_organo: 0,
  ...mas,
});

// Las cifras de 2026 en SAP, Salesforce y Microsoft, redondeadas.
const MERCADO: CompetitorsData = {
  comparables: 400,
  hhi: 874,
  importe_total: 317.6e6,
  total_adjudicaciones: 529,
  total_empresas: 202,
  limite_filas: 5000,
  truncado: false,
  pct_oferta_unica: 28.6,
  pct_pyme: 0,
  competitors: [
    empresa("INDRA SOLUCIONES TI, S.L.", 57.8e6, 5, { anterior: { count: 6, importe: 1e6 } }),
    empresa("TELEFONICA SOLUCIONES, S.A.U.", 58.3e6, 17, {
      anterior: { count: 18, importe: 55e6 },
      comparables: 12,
      baja_media: 11.6,
    }),
    empresa("VODAFONE ESPAÑA, S.A.U.", 2e6, 18, {
      anterior: { count: 3, importe: 1e6 },
      comparables: 14,
      baja_media: 25.6,
    }),
    empresa("INFORMATICA EL CORTE INGLES, S.A.", 23.8e6, 22, { anterior: { count: 31, importe: 9e6 } }),
    empresa("TECHEDGE ESPAÑA, SL", 9.8e6, 9, { anterior: { count: 8, importe: 9e6 }, comparables: 6, baja_media: 7 }),
    empresa("ORANGE ESPAGNE, S.A.U.", 21e6, 38, {
      anterior: { count: 30, importe: 9e6 },
      comparables: 3,
      baja_media: 40,
    }),
  ],
  anterior: {
    desde: "2025-01-01",
    hasta: "2025-12-31",
    baja_media: 13.4,
    comparables: 210,
    cobertura_ofertas_pct: 71,
    hhi: 1147,
    importe_total: 209.4e6,
    pct_oferta_unica: 36.1,
    total_adjudicaciones: 538,
    total_empresas: 205,
    ya_no_ganan: [],
  },
};
const OPCIONES = { tecnologia: null, en: "en 2026", antes: "en 2025" };

describe("respuestas", () => {
  it("por importe, nombra a las dos que van a la par", () => {
    const r = respuestas(MERCADO, empresasDe(MERCADO, "importe"), "importe", OPCIONES);
    expect(r?.manda.titular).toEqual(["Telefónica e Indra se llevan", "más de un tercio del mercado."]);
    expect(r?.manda.corta).toEqual(["Telefónica, 18,4%", "Indra, 18,2%"]);
    expect(r?.reparto.titular).toEqual(["Cinco empresas se llevan", "más de la mitad del mercado."]);
    expect(r?.reparto.corta[1]).toBe("Reparto abierto");
  });

  it("por contratos, dice quién gana más", () => {
    const r = respuestas(MERCADO, empresasDe(MERCADO, "count"), "count", OPCIONES);
    expect(r?.manda.titular).toEqual(["Orange es quien más gana:", "38 contratos en 2026."]);
    expect(r?.reparto.titular[0]).toBe("Por contratos no manda nadie:");
  });

  it("por contratos no habla de dinero, y el índice dice que es por importe", () => {
    const concentrado = { ...MERCADO, hhi: 3000, total_adjudicaciones: 200 };
    const de = (tecnologia: string | null, data = concentrado) =>
      respuestas(data, empresasDe(data, "count"), "count", { ...OPCIONES, tecnologia })?.reparto;
    expect(de("SAP")?.titular).toEqual(["Cinco empresas se llevan", "más de la mitad de los contratos de SAP."]);
    expect(de(null)?.titular[1]).toBe("más de la mitad de los contratos.");
    expect(de("SAP")?.corta[1]).toBe("Por importe, muy concentrado");
    // Con un puñado de contratos el índice sale altísimo por casualidad.
    expect(de("SAP", { ...concentrado, total_adjudicaciones: 9 })?.corta[1]).toBe("Por importe, pocos datos");
    // Sin importes publicados el índice llega a cero, que no es un mercado repartido.
    expect(de("SAP", { ...concentrado, importe_total: 0, hhi: 0 })?.corta[1]).toBe("Sin importes publicados");
  });

  it("compara bajas solo entre quienes tienen datos suficientes", () => {
    const r = respuestas(MERCADO, empresasDe(MERCADO, "importe"), "importe", OPCIONES);
    expect(r?.baja.titular).toEqual(["Vodafone baja un 26%.", "Techedge, apenas un 7%."]);
  });

  it("dice quién crece y quién cae, también si ya no gana nada", () => {
    const empresas = empresasDe(MERCADO, "importe");
    expect(respuestas(MERCADO, empresas, "importe", OPCIONES)?.mueve.titular).toEqual([
      "Vodafone se dispara: de 3 a 18.",
      "El Corte Inglés cae: de 31 a 22.",
    ]);
    const anterior = { ...MERCADO.anterior!, ya_no_ganan: [{ nombre: "ATOS SPAIN, S.A.", count: 14, importe: 1 }] };
    expect(respuestas({ ...MERCADO, anterior }, empresas, "importe", OPCIONES)?.mueve.corta[1]).toBe("Atos, de 14 a 0");
  });

  it("sin periodo anterior o sin empresas no inventa una respuesta", () => {
    const sin = { ...MERCADO, anterior: null };
    const corta = (antes: string | null) =>
      respuestas(sin, empresasDe(sin, "importe"), "importe", { ...OPCIONES, antes })?.mueve.corta;
    expect(corta("en 2025")).toEqual(["Sin comparación", "con el periodo anterior"]);
    // Solo se pide acotar a quien mira el mercado entero.
    expect(corta(null)?.[1]).toBe("Acota el ámbito o las fechas");
    expect(respuestas({ ...MERCADO, competitors: [] }, [], "importe", OPCIONES)).toBeNull();
  });

  it("un contrato más no es dispararse", () => {
    const de = (count: number) => {
      const data = { ...MERCADO, competitors: [empresa("BETA, S.L.", 1e6, count)] };
      return respuestas(data, empresasDe(data, "importe"), "importe", OPCIONES)?.mueve.titular[0];
    };
    expect(de(1)).toBe("Beta crece: de 0 a 1.");
    expect(de(3)).toBe("Beta se dispara: de 0 a 3.");
  });
});

describe("pinta", () => {
  const empresas = empresasDe(MERCADO, "importe");
  const de = (nombre: string) => empresas.find((e) => e.corto === nombre)!;
  const tono = (modo: Parameters<typeof pinta>[0], nombre: string) =>
    pinta(modo, de(nombre), empresas[0].peso, "importe");

  it("responde a la pregunta activa", () => {
    expect(tono("manda", "Telefónica")).toMatchObject({ relleno: "fill-cumbre-media", cifra: "18,4%" });
    expect(tono("reparto", "Vodafone")).toMatchObject({ relleno: "fill-rio-5", cifra: "" });
    expect(tono("mueve", "El Corte Inglés")).toMatchObject({ relleno: "fill-territorio-cae", cifra: "31 → 22" });
  });

  it("calla una baja hecha de pocos contratos", () => {
    expect(tono("baja", "Orange").cifra).toBe("");
    expect(tono("baja", "Vodafone").cifra).toBe("25,6%");
  });
});

it("el tono va por el tamaño frente al mayor, y sin mayor es el más llano", () => {
  const rellenos = [100, 50, 20, 12, 3].map((valor) => tonoPorTamano(valor, 100).relleno);
  expect(new Set(rellenos).size).toBe(5);
  expect(rellenos[0]).toBe("fill-cumbre-media");
  expect(tonoPorTamano(0, 0).relleno).toBe(rellenos[4]);
});

it("fraccion usa la palabra solo cuando se acerca", () => {
  expect(fraccion(36.6)).toBe("más de un tercio");
  expect(fraccion(54.7)).toBe("más de la mitad");
  expect(fraccion(49)).toBe("casi la mitad");
  expect(fraccion(42)).toBe("el 42%");
});
