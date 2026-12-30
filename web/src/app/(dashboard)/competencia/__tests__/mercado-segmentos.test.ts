/** Lecturas puras de «Mercado por segmento»: zonas del HHI, qué se puede preguntar y la base de importe. */
import { describe, expect, it } from "vitest";

import {
  consultasDeSegmento,
  escalaBajas,
  etiquetaHhi,
  filtrosNoAplicados,
  nombreSegmento,
  ordenarSegmentos,
  parametrosBajas,
  posicionEnEscala,
  textoBase,
  zonaHhi,
  type BajaAgregada,
  type HhiSegmento,
} from "../_hooks/mercado-segmentos";

const segmento = (s: string, hhi: number, importe: number): HhiSegmento => ({
  segmento: s,
  hhi,
  empresas: 3,
  contratos: 9,
  importe_total: importe,
});

const baja = (min: number | null, max: number | null): BajaAgregada => ({
  grupo: "A",
  contratos: 4,
  baja_media_pct: null,
  baja_min_pct: min,
  baja_max_pct: max,
  importe_total: 1,
  ofertas_medias: null,
});

it("las zonas del HHI usan los umbrales 1.500 y 2.500, con el umbral dentro de la zona de arriba", () => {
  expect([1499, 1500, 2499, 2500].map(zonaHhi)).toEqual(["competitivo", "moderado", "moderado", "concentrado"]);
  expect(etiquetaHhi(531)).toBe("Mercado competitivo");
  expect(etiquetaHhi(8347)).toBe("Mercado concentrado");
});

describe("segmentos", () => {
  it("por importe reordena sin tocar el orden de la API", () => {
    const api = [segmento("72", 8000, 10), segmento("48", 3333, 300), segmento("30", 900, 50)];
    expect(ordenarSegmentos(api, "concentracion").map((s) => s.segmento)).toEqual(["72", "48", "30"]);
    expect(ordenarSegmentos(api, "importe").map((s) => s.segmento)).toEqual(["48", "30", "72"]);
    expect(api.map((s) => s.segmento)).toEqual(["72", "48", "30"]);
  });

  it("nombra la división CPV con la tabla del perfil de empresa", () => {
    expect(nombreSegmento("cpv", "72")).toBe("72 · Servicios TI y consultoría tecnológica");
    expect(nombreSegmento("ccaa", "Galicia")).toBe("Galicia");
    expect(nombreSegmento("organo", null)).toBe("Sin identificar");
  });

  it.each([
    ["cpv", "72", { cuota: { cpv: "72" }, referencia: { cpv: "72" } }],
    ["ccaa", "Madrid", { cuota: { ccaa: "Madrid" }, referencia: null }],
    ["organo", "Ministerio X", { cuota: null, referencia: { organo: "Ministerio X" } }],
    ["tecnologia", "SAP", { cuota: null, referencia: null }],
    ["cpv", null, { cuota: null, referencia: null }],
    // Más largo que el max_length de la ruta: sería un 422.
    ["organo", "x".repeat(301), { cuota: null, referencia: null }],
    ["ccaa", "x".repeat(51), { cuota: null, referencia: null }],
  ] as const)("de %s = %s solo pide lo que cada endpoint sabe filtrar", (corte, valor, consultas) => {
    expect(consultasDeSegmento(corte, valor)).toEqual(consultas);
  });
});

describe("bajas", () => {
  it("de la barra global solo pasan comunidad, fechas e importe mínimo", () => {
    const aplicables = {
      ccaa: "Madrid,Galicia",
      fecha_desde: "2026-01-01",
      fecha_hasta: "2026-06-30",
      importe_min: "10000",
    };
    const barra = { q: "sap", ...aplicables, importe_max: "90000", tecnologia: "SAP" };
    expect(parametrosBajas(barra)).toEqual(aplicables);
    expect(filtrosNoAplicados(barra)).toEqual(["texto", "tecnología", "importe máximo"]);
    expect(filtrosNoAplicados({ ccaa: "Madrid" })).toEqual([]);
  });

  it("la escala parte de 0 o de la baja negativa más baja", () => {
    expect(escalaBajas([baja(5, 30), baja(2, 12)])).toEqual({ min: 0, max: 30 });
    expect(escalaBajas([baja(-10, 20)])).toEqual({ min: -10, max: 20 });
    // Sin rangos no hay división por cero.
    expect(escalaBajas([baja(null, null)])).toEqual({ min: 0, max: 1 });
    expect(posicionEnEscala(5, { min: -10, max: 20 })).toBe(50);
    expect(posicionEnEscala(99, { min: 0, max: 20 })).toBe(100);
  });

  it("dice sobre qué base de importe se calculó", () => {
    expect(textoBase("mixta")).toMatch(/^Base mixta/);
    expect(textoBase("sin_iva")).toMatch(/sin IVA declarada/);
    expect(textoBase(undefined)).toMatch(/Sin base de importe declarada/);
  });
});
