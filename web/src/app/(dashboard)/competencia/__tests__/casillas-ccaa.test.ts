import { describe, it, expect } from "vitest";
import { buildCasillas, casillaDe } from "../_hooks/casillas-ccaa";

const fila = (label: string, cuota_empresa_pct: number, contratos = 1) => ({ label, contratos, cuota_empresa_pct });

it.each([
  // Los nombres canónicos del backend…
  ["Madrid", "MD"],
  ["Comunidad Valenciana", "VC"],
  ["Castilla-La Mancha", "CM"],
  ["Baleares", "IB"],
  // …y las variantes con las que llegan de la fuente.
  ["Comunidad de Madrid", "MD"],
  ["COMUNITAT VALENCIANA", "VC"],
  ["Illes Balears", "IB"],
  ["Castilla y Leon", "CL"],
  ["Región de Murcia", "MC"],
  ["Extranjero", undefined],
  ["", undefined],
])("la casilla de «%s» es %s", (nombre, codigo) => {
  expect(casillaDe(nombre)?.codigo).toBe(codigo);
});

describe("buildCasillas", () => {
  it("pinta las diecinueve; la intensidad va en cinco pasos, relativa a la comunidad de más peso", () => {
    const { casillas } = buildCasillas([fila("Madrid", 41.5, 12), fila("Cataluña", 20), fila("Galicia", 2)]);
    expect(casillas).toHaveLength(19);
    // Sin adjudicaciones: casilla vacía, no el paso más claro.
    const conDato = casillas.filter((c) => c.paso > 0 || c.pct != null);
    expect(Object.fromEntries(conDato.map((c) => [c.codigo, c.paso]))).toEqual({ MD: 5, CT: 3, GA: 1 });
    expect(casillas.find((c) => c.codigo === "MD")).toMatchObject({ nombre: "Madrid", pct: 41.5, contratos: 12 });
  });

  it("una comunidad sin casilla no se pierde: va aparte, con su cifra", () => {
    const { casillas, sinCasilla } = buildCasillas([fila("Madrid", 70), fila("Extranjero", 30, 2)]);
    expect(sinCasilla).toEqual([{ nombre: "Extranjero", pct: 30, contratos: 2 }]);
    expect(casillas.filter((c) => c.pct != null)).toHaveLength(1);
  });

  it("sin datos, la rejilla entera queda vacía", () => {
    const { casillas, sinCasilla } = buildCasillas([]);
    expect(casillas.every((c) => c.paso === 0 && c.pct == null)).toBe(true);
    expect(sinCasilla).toEqual([]);
  });
});
