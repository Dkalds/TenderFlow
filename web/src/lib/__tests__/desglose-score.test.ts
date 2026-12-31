import { describe, expect, it } from "vitest";
import { filasDesglose, frasesDelDesglose } from "@/lib/desglose-score";

describe("filasDesglose", () => {
  it("mide cada dimensión contra su máximo y no contra 100", () => {
    const [importe, plazo] = filasDesglose({ plazo: 5, importe: 24 }, { importe: 25, plazo: 20 });
    expect(importe).toMatchObject({ dimension: "importe", maximo: 25, parte: 0.96 });
    expect(plazo).toMatchObject({ dimension: "plazo", maximo: 20, parte: 0.25 });
  });

  it("deja sin máximo el riesgo, que resta, y no le pinta barra negativa", () => {
    const [riesgo] = filasDesglose({ riesgo: -8 }, { importe: 25 });
    expect(riesgo).toMatchObject({ nombre: "Riesgo", puntos: -8, maximo: null, parte: 0 });
  });

  it("no divide por un peso a cero", () => {
    const [margen] = filasDesglose({ margen: 0 }, { margen: 0 });
    expect(margen).toMatchObject({ maximo: null, parte: 0 });
  });

  it("explica los dos ceros que no son una mala nota", () => {
    const filas = filasDesglose({ competencia: 0, margen: 0, riesgo: 0 }, { competencia: 0, margen: 20 });
    expect(filas.map((f) => f.nota)).toEqual(["No puntúa en tu perfil", null, "Sin penalización"]);
  });

  it("no llama «sin penalización» a un riesgo que resta", () => {
    expect(filasDesglose({ riesgo: -5 }, {})[0].nota).toBeNull();
  });

  it("enseña al final, con su clave, una dimensión que no conoce", () => {
    const filas = filasDesglose({ nueva: 3, riesgo: 0, importe: 1 });
    expect(filas.map((f) => f.nombre)).toEqual(["Importe", "Riesgo", "nueva"]);
  });
});

it("las frases del desglose dejan fuera la del total, que ya dice la cota", () => {
  expect(frasesDelDesglose(["Puntúa 81 sobre 100.", "Plazo cómodo."])).toEqual(["Plazo cómodo."]);
  expect(frasesDelDesglose(undefined)).toEqual([]);
});
