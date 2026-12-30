/** `_hooks/vigilados.ts`: la geometría del carril de 30 días y el cruce por identidad con la tabla. */
import { describe, it, expect } from "vitest";

import type { Schemas } from "@/lib/api-types";

import { carrilesDeVigiladas, esVigilada, idsVigiladas, posicionEnVentana } from "../_hooks/vigilados";

import { ACME, GAMMA, competitor } from "./competidores-fixtures";

const MOVIMIENTOS: Schemas["MovimientosVigiladasResult"] = {
  desde: "2026-09-09",
  dias: 30,
  senales_truncadas: false,
  empresas: [
    { empresa_id: 7, nombre: "Ejemplo Digital", adjudicaciones: 3, importe: 1_200_000 },
    { empresa_id: 8, nombre: "Norte Sistemas", adjudicaciones: 0, importe: 0 },
  ],
  senales: [
    {
      tipo: "nueva_ccaa",
      empresa_id: 7,
      empresa: "Ejemplo Digital",
      titulo: "Ejemplo Digital entra en Galicia",
      detalle: "Primera adjudicación en Galicia.",
      licitacion_id: "LIC-1",
      fecha: "2026-09-24",
      importe: 400_000,
    },
    {
      tipo: "racha",
      empresa_id: 7,
      empresa: "Ejemplo Digital",
      titulo: "Ejemplo Digital encadena 3 adjudicaciones",
      detalle: "3 en 30 días.",
    },
  ],
};

describe("posicionEnVentana", () => {
  it.each([
    ["la mitad de la ventana cae en el 50 %", "2026-09-24", 50],
    ["acepta fecha con hora", "2026-09-24T10:30:00", 50],
    ["el primer día es el 0", "2026-09-09", 0],
    ["el último, el 100", "2026-10-09", 100],
    ["una fecha anterior a la ventana se queda en el borde", "2026-08-01", 0],
    ["y una posterior, en el otro", "2026-12-01", 100],
    // Una racha no ocurre un día: se lista debajo, no se clava en el carril.
    ["sin fecha no hay posición", null, null],
    ["ni con ella sin definir", undefined, null],
    ["ni con una ilegible", "no es una fecha", null],
  ])("%s", (_, fecha, posicion) => {
    expect(posicionEnVentana(fecha, "2026-09-09", 30)).toBe(posicion);
  });
});

describe("carrilesDeVigiladas", () => {
  it("un carril por empresa, con su actividad y solo las señales fechadas", () => {
    const marca = { tipo: "nueva_ccaa", x: 50, titulo: "Ejemplo Digital entra en Galicia", fecha: "2026-09-24" };
    expect(carrilesDeVigiladas(MOVIMIENTOS)).toMatchObject([
      { empresa_id: 7, nombre: "Ejemplo Digital", adjudicaciones: 3, importe: 1_200_000, marcas: [marca] },
      // La que no se ha movido sigue teniendo carril: se vigila igual.
      { nombre: "Norte Sistemas", marcas: [] },
    ]);
  });

  it("sin respuesta no hay carriles", () => {
    expect(carrilesDeVigiladas(undefined)).toEqual([]);
  });
});

describe("idsVigiladas y esVigilada", () => {
  const ids = idsVigiladas(MOVIMIENTOS);

  it("los ids de las empresas vigiladas", () => {
    expect([...ids]).toEqual([7, 8]);
    expect(idsVigiladas(undefined).size).toBe(0);
  });

  it.each([
    ["por la identidad principal", competitor({ nombre: "A", empresa_id: 7 }), true],
    ["por cualquiera del grupo", competitor({ nombre: "G", empresa_id: 1, empresa_ids: [1, 8] }), true],
    ["no con otra empresa", ACME, false],
    ["no sin identidad en el maestro", GAMMA, false],
  ])("cruza %s", (_, empresa, vigilada) => {
    expect(esVigilada(empresa, ids)).toBe(vigilada);
  });
});
