/**
 * En un cruce, un cero por dato ausente se lee como una posición, el punto
 * pegado al eje: estos tests fijan dónde se decidió abstenerse.
 */
import { describe, it, expect } from "vitest";
import { buildHeatmap, buildMapa } from "../_hooks/competidores-cruces";
import { ACME, BETA, GAMMA, competitor } from "./competidores-fixtures";

describe("buildHeatmap", () => {
  const entries = [
    { empresa: "Acme", ccaa: "Madrid", count: 5, importe: 0 },
    { empresa: "Acme", ccaa: "Galicia", count: 3, importe: 0 },
    { empresa: "Beta", ccaa: "Madrid", count: 9, importe: 0 },
  ];

  it.each([undefined, []])("modelo vacío sin datos (%s)", (vacio) => {
    expect(buildHeatmap(vacio, "")).toEqual({ empresas: [], ccaas: [], matrix: {}, max: 0 });
  });

  it("empresas por total, CCAA alfabéticas y el máximo de una celda, no el total de una empresa", () => {
    // Acme suma 8 contratos, Beta 9: Beta va primero.
    expect(buildHeatmap(entries, "")).toEqual({
      empresas: ["Beta", "Acme"],
      ccaas: ["Galicia", "Madrid"],
      matrix: { Acme: { Madrid: 5, Galicia: 3 }, Beta: { Madrid: 9 } },
      max: 9,
    });
  });

  it("recorta a las diez empresas con más contratos", () => {
    const many = Array.from({ length: 14 }, (_, i) => ({
      empresa: `E${i}`,
      ccaa: "Madrid",
      count: i + 1,
      importe: 0,
    }));
    const { empresas } = buildHeatmap(many, "");
    expect(empresas).toHaveLength(10);
    expect(empresas).not.toContain("E0");
  });

  it("la búsqueda filtra por nombre de empresa", () => {
    expect(buildHeatmap(entries, "acme")).toMatchObject({ empresas: ["Acme"], max: 5 });
  });
});

describe("buildMapa", () => {
  const sinMarcas = { abierta: null, vigiladas: new Set<number>() };

  it.each([
    [
      "precio: baja media e importe medio",
      "precio",
      [
        ["Acme Sistemas", 20, 100_000, 40],
        ["Beta Consulting", 5, 100_000, 16],
      ],
    ],
    [
      "clientes: órganos distintos y peso del primero",
      "clientes",
      [
        ["Acme Sistemas", 6, 30, 40],
        ["Beta Consulting", 2, 75, 16],
      ],
    ],
  ] as const)("lente de %s, por cuota; a quien no trae el dato lo descarta y lo cuenta", (_caso, lente, esperados) => {
    const mapa = buildMapa([ACME, BETA, GAMMA], lente, sinMarcas);
    expect(mapa.puntos.map((p) => [p.nombre, p.x, p.y, p.cuota])).toEqual(esperados);
    expect(mapa.sinDato).toBe(1);
  });

  it.each([
    ["un importe medio a cero es el valor por defecto del backend, no un dato", 5, 0, 0],
    ["una baja media de 0 sí se dibuja: es un dato", 0, 5000, 1],
  ])("%s", (_caso, baja_media, importe_medio, dibujados) => {
    const z = competitor({ nombre: "Z", baja_media, importe_medio });
    expect(buildMapa([z], "precio", sinMarcas).puntos).toHaveLength(dibujados);
  });

  it("las medianas salen de los puntos dibujados, y con menos de dos no hay", () => {
    const tercero = competitor({ nombre: "Z", baja_media: 11, importe_medio: 40_000, cuota: 1 });
    // Gamma no se dibuja, así que no cuenta: bajas 20, 5 y 11.
    expect(buildMapa([ACME, BETA, tercero, GAMMA], "precio", sinMarcas)).toMatchObject({
      medianaX: 11,
      medianaY: 100_000,
    });
    expect(buildMapa([ACME], "precio", sinMarcas)).toMatchObject({ medianaX: null, medianaY: null });
    expect(buildMapa([], "precio", sinMarcas)).toEqual({ puntos: [], medianaX: null, medianaY: null, sinDato: 0 });
  });

  it("solo llevan nombre las seis de más cuota, la abierta y las vigiladas", () => {
    const muchas = Array.from({ length: 9 }, (_, i) =>
      competitor({ nombre: `E${i}`, empresa_id: 100 + i, cuota: 9 - i, baja_media: i, importe_medio: 1000 + i }),
    );
    const mapa = buildMapa(muchas, "precio", { abierta: "E7", vigiladas: new Set([108]) });
    const conNombre = mapa.puntos.filter((p) => p.etiqueta !== "").map((p) => p.nombre);
    expect(conNombre).toEqual(["E0", "E1", "E2", "E3", "E4", "E5", "E7", "E8"]);
  });

  it("marca la abierta y las vigiladas; una agrupación, si lo está cualquiera de sus identidades", () => {
    const grupo = competitor({ ...ACME, nombre: "Holding XY", empresa_id: 7, empresa_ids: [7, 8, 9] });
    const marcas = { abierta: "Beta Consulting", vigiladas: new Set([1, 9]) };
    expect(buildMapa([ACME, BETA, grupo], "precio", marcas).puntos.map((p) => [p.seleccionado, p.vigilada])).toEqual([
      [false, true],
      [true, false],
      [false, true],
    ]);
  });
});
