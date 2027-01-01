import { describe, expect, it } from "vitest";

import { agrupar, curva, mesDeTecla } from "../formas";

describe("curva", () => {
  it("pasa por todos los puntos y no inventa un pico entre dos iguales", () => {
    const trazo = curva([
      [0, 10],
      [3, 0],
      [6, 0],
      [9, 10],
    ]);
    expect(trazo).toMatch(/^M0\.0 10\.0C/);
    for (const punto of ["3.0 0.0", "6.0 0.0", "9.0 10.0"]) expect(trazo).toContain(punto);
    // Entre (3,0) y (6,0) los dos puntos de control siguen en y = 0.
    expect(trazo.replace(/-0\.0/g, "0.0").split("C")[2]).toBe("4.0 0.0 5.0 0.0 6.0 0.0");
  });
});

describe("mesDeTecla", () => {
  it.each([
    ["ArrowRight", 3, 4],
    ["ArrowRight", 11, 11],
    ["ArrowLeft", 0, 0],
    ["Home", 7, 0],
    ["End", 7, 11],
    ["Enter", 7, null],
  ])("%s desde el %i lleva al %s", (tecla, mes, destino) => {
    expect(mesDeTecla(tecla, mes, 11)).toBe(destino);
  });
});

describe("agrupar", () => {
  it("corta por los huecos grandes, no a partes iguales", () => {
    expect(agrupar([47, 48, 49, 62, 63, 90], 3)).toEqual([[47, 48, 49], [62, 63], [90]]);
  });

  it("no pide más grupos que valores", () => {
    expect(agrupar([3, 9], 4)).toEqual([[3], [9]]);
    expect(agrupar([], 4)).toEqual([]);
  });
});
