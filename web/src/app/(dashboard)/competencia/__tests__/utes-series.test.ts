/**
 * Las series de la vista de UTE (`_hooks/utes-series.ts`): dan forma a lo que
 * mandó la API —ordenar, buscar, medir una barra— y ninguna inventa una cifra.
 */
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api-types";
import { formatMonth } from "@/lib/utils";

import {
  FILAS_MARIPOSA,
  barrasImporteMedio,
  filasAlianzas,
  filasMariposa,
  serieEvolucion,
} from "../_hooks/utes-series";

const UTES: Schemas["UTEMiembro"][] = [
  { nombre: "UTE Norte Sistemas - Sur Consultoría", count: 4, importe: 8_000_000 },
  { nombre: "UTE Ejemplo Digital - Informática Ágil", count: 10, importe: 2_000_000 },
  { nombre: "UTE Centro Redes - Este Datos", count: 4, importe: 16_000_000 },
];

describe("filasMariposa", () => {
  it("ordena por adjudicaciones y luego importe, y mide cada ala contra su propio máximo visible", () => {
    const filas = filasMariposa(UTES, "");
    expect(filas.map((f) => [f.puesto, f.nombre, f.count, f.pctCount, f.importe, f.pctImporte])).toEqual([
      [1, "UTE Ejemplo Digital - Informática Ágil", 10, 100, 2_000_000, 12.5],
      [2, "UTE Centro Redes - Este Datos", 4, 40, 16_000_000, 100],
      [3, "UTE Norte Sistemas - Sur Consultoría", 4, 40, 8_000_000, 50],
    ]);
  });

  it("el buscador filtra sin distinguir mayúsculas ni tildes, y la escala pasa a lo que queda", () => {
    const filas = filasMariposa(UTES, "CONSULTORIA");
    expect(filas).toHaveLength(1);
    // El puesto es el del ranking entero, no el de la búsqueda.
    const norte = { nombre: "UTE Norte Sistemas - Sur Consultoría", puesto: 3, pctCount: 100, pctImporte: 100 };
    expect(filas[0]).toMatchObject(norte);
  });

  it("se queda con las primeras filas del ranking", () => {
    const muchas = Array.from({ length: 20 }, (_, i) => ({
      nombre: `UTE ${String(i).padStart(2, "0")}`,
      count: 20 - i,
      importe: 1_000,
    }));
    const filas = filasMariposa(muchas, "");
    expect(filas).toHaveLength(FILAS_MARIPOSA);
    expect(filas.at(-1)?.nombre).toBe("UTE 11");
  });

  it("sin importes no hay ala derecha, en vez de una división por cero", () => {
    const [fila] = filasMariposa([{ nombre: "UTE Sin Importe", count: 2, importe: 0 }], "");
    expect(fila).toMatchObject({ pctCount: 100, pctImporte: 0 });
  });

  it("tolera la lista todavía sin cargar", () => {
    expect(filasMariposa(undefined, "")).toEqual([]);
    expect(filasMariposa([], "algo")).toEqual([]);
  });
});

describe("filasAlianzas", () => {
  const PARES: Schemas["UTESocioPar"][] = [
    { empresa_a: "BETA", empresa_b: "GAMMA", contratos: 3, importe: 900_000 },
    { empresa_a: "ACME", empresa_b: "BETA", contratos: 9, importe: 31_200_000 },
    { empresa_a: "ACME", empresa_b: "GAMMA", contratos: 3, importe: 4_000_000 },
    { empresa_a: "DELTA", empresa_b: "EPSILON", contratos: 5, importe: 2_500_000 },
  ];

  it("sin empresa elegida lista los pares, del más repetido al menos, y cada uno elige a su primera", () => {
    const filas = filasAlianzas(PARES, null);
    expect(filas.map((f) => [f.nombre, f.empresa, f.contratos, f.importe])).toEqual([
      ["ACME + BETA", "ACME", 9, 31_200_000],
      ["DELTA + EPSILON", "DELTA", 5, 2_500_000],
      // Mismas UTE: delante el de más importe.
      ["ACME + GAMMA", "ACME", 3, 4_000_000],
      ["BETA + GAMMA", "BETA", 3, 900_000],
    ]);
    expect(filas[0].pct).toBe(100);
    expect(filas[1].pct).toBeCloseTo((5 / 9) * 100, 5);
    expect(new Set(filas.map((f) => f.clave)).size).toBe(filas.length);
  });

  it("con una empresa elegida deja sólo a sus socios, la tenga el par delante o detrás", () => {
    const filas = filasAlianzas(PARES, "BETA");
    expect(filas.map((f) => [f.nombre, f.empresa, f.contratos])).toEqual([
      ["ACME", "ACME", 9],
      ["GAMMA", "GAMMA", 3],
    ]);
    // La escala es la de sus alianzas, no la del ámbito.
    expect(filas[0].pct).toBe(100);
    expect(filas[1].pct).toBeCloseTo((3 / 9) * 100, 5);
  });

  it("tolera la lista todavía sin cargar", () => {
    expect(filasAlianzas(undefined, null)).toEqual([]);
    expect(filasAlianzas([], "ACME")).toEqual([]);
  });
});

describe("serieEvolucion", () => {
  const EVOLUCION = [
    { period: "2026-02", contratos: 9, importe: 5_000_000 },
    { period: "2025-12", contratos: 3, importe: 20_000_000 },
    { period: "2026-01", contratos: 0, importe: 0 },
  ];

  it("ordena por mes, lo rotula y mide cada columna contra el máximo de su propia medida", () => {
    const { columnas, maxContratos, maxImporte } = serieEvolucion(EVOLUCION);
    expect(columnas.map((c) => [c.period, c.etiqueta, c.contratos, c.importe, c.pctImporte])).toEqual([
      ["2025-12", formatMonth("2025-12", true), 3, 20_000_000, 100],
      ["2026-01", formatMonth("2026-01", true), 0, 0, 0],
      ["2026-02", formatMonth("2026-02", true), 9, 5_000_000, 25],
    ]);
    expect(columnas[0].etiqueta).toContain("2025");
    expect(maxContratos).toBe(9);
    expect(maxImporte).toBe(20_000_000);
    expect(columnas[0].pctContratos).toBeCloseTo((3 / 9) * 100, 5);
    expect(columnas.slice(1).map((c) => c.pctContratos)).toEqual([0, 100]);
  });

  const mesesSeguidos = (cuantos: number) =>
    Array.from({ length: cuantos }, (_, i) => ({
      period: `${2024 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`,
      contratos: i + 1,
      importe: 1_000,
    }));

  it.each([
    ["a saltos regulares, empezando por el primer mes", 24, [0, 6, 12, 18]],
    // De cuatro en cuatro: el último (12) se saldría del panel.
    ["menos el mes al que no le queda sitio a la derecha", 13, [0, 4, 8]],
  ])("rotula el eje %s", (_, cuantos, rotulados) => {
    const { columnas } = serieEvolucion(mesesSeguidos(cuantos));
    expect(columnas.flatMap((c, i) => (c.enEje ? [i] : []))).toEqual(rotulados);
  });

  it("con pocos meses reserva hueco para que las columnas no se ensanchen", () => {
    expect(serieEvolucion(EVOLUCION).relleno).toBe(9);
    expect(serieEvolucion(mesesSeguidos(30)).relleno).toBe(0);
  });

  it("sin meses no hay serie ni máximos", () => {
    expect(serieEvolucion(undefined)).toEqual({ columnas: [], maxContratos: null, maxImporte: null, relleno: 0 });
    expect(serieEvolucion([]).columnas).toEqual([]);
  });
});

describe("barrasImporteMedio", () => {
  const barras = (ute: number, individual: number) =>
    barrasImporteMedio({
      total_ute: 148,
      importe_ute: 282_500_000,
      ticket_medio_ute: ute,
      ticket_medio_individual: individual,
      empresas_distintas: 61,
    });

  it("pinta las dos cifras de la API, cada barra a escala de la mayor", () => {
    expect(barras(1_900_000, 475_000)).toEqual([
      { clave: "ute", etiqueta: "En UTE", valor: 1_900_000, pct: 100 },
      { clave: "solitario", etiqueta: "En solitario", valor: 475_000, pct: 25 },
    ]);
    expect(barras(500_000, 2_000_000).map((b) => b.pct)).toEqual([25, 100]);
  });

  it("un importe medio de cero es la falta de contratos: se queda sin barra ni cifra, igual que sin KPIs", () => {
    expect(barras(0, 560_000)).toMatchObject([
      { clave: "ute", valor: null, pct: 0 },
      { clave: "solitario", valor: 560_000, pct: 100 },
    ]);
    expect(barrasImporteMedio(undefined)).toMatchObject([
      { valor: null, pct: 0 },
      { valor: null, pct: 0 },
    ]);
  });
});
