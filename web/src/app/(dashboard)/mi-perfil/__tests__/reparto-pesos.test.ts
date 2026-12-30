import { describe, expect, it } from "vitest";
import { partirLista, sumWeights } from "../_lib/pesos";
import { repartirPesos, topeDePeso } from "../_lib/reparto-pesos";

/** Casos con nombre; lo que vale para cualquier reparto está en `reparto-pesos.property.test.ts`. */

const PESOS = {
  importe: 20,
  plazo: 15,
  competencia: 20,
  margen: 20,
  afinidad: 15,
  senal_tecnica: 10,
  organo_anula_frecuente: 8,
};

describe("repartirPesos", () => {
  it("reparte la diferencia en proporción a lo que tenía cada dimensión", () => {
    // Importe pasa de 20 a 60: quedan 40 para las otras cinco, que sumaban 80.
    // 15 × 40/80 = 7,5 para plazo y para afinidad: el punto que sobra del
    // redondeo va a la que aparece antes.
    const esperado = { importe: 60, plazo: 8, competencia: 10, margen: 10, afinidad: 7, senal_tecnica: 5 };
    expect(repartirPesos(PESOS, "importe", 60)).toMatchObject(esperado);
  });

  it.each(["importe", "plazo", "competencia", "margen", "afinidad", "senal_tecnica"])(
    "suma 100 para cualquier valor de %s",
    (clave) => {
      for (let valor = 0; valor <= 100; valor += 1) {
        expect(sumWeights(repartirPesos(PESOS, clave, valor))).toBe(100);
      }
    },
  );

  it("no toca las fijadas y acota lo que puede tomar la que se mueve", () => {
    const fijadas = new Set(["plazo", "margen"]);
    const esperado = { importe: 65, plazo: 15, margen: 20, competencia: 0, afinidad: 0, senal_tecnica: 0 };

    expect(topeDePeso(PESOS, "importe", fijadas)).toBe(65);
    expect(repartirPesos(PESOS, "importe", 100, fijadas)).toMatchObject(esperado);
  });

  it("sin ninguna dimensión libre, la que se mueve se queda con lo único que cuadra", () => {
    const fijadas = new Set(["plazo", "competencia", "margen", "afinidad", "senal_tecnica"]);
    expect(repartirPesos(PESOS, "importe", 5, fijadas).importe).toBe(20);
  });

  it("si las demás estaban a cero, reparte a partes iguales", () => {
    const todoEnImporte = { importe: 100, plazo: 0, competencia: 0, margen: 0, afinidad: 0, senal_tecnica: 0 };
    const iguales = { importe: 50, plazo: 10, competencia: 10, margen: 10, afinidad: 10, senal_tecnica: 10 };
    expect(repartirPesos(todoEnImporte, "importe", 50)).toEqual(iguales);
  });
});

it("partirLista separa por comas, punto y coma o saltos de línea y descarta lo vacío", () => {
  expect(partirLista(" sap, s/4hana;abap\n\n  fiori  ,")).toEqual(["sap", "s/4hana", "abap", "fiori"]);
});
