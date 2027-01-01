import { expect, it } from "vitest";

import { ACME, BETA, competitor, GAMMA, mercado } from "../../__tests__/competidores-fixtures";
import { empresasDe } from "../preguntas";
import { cambioDe, ordenar, primerSentido } from "../tabla";

const empresas = empresasDe(
  mercado({
    competitors: [
      { ...ACME, anterior: { count: 12, importe: 1 }, ultima: "2026-11-02" },
      { ...BETA, anterior: { count: 1, importe: 1 }, ultima: "2026-12-01" },
      GAMMA,
      competitor({ nombre: "Ñandú Redes", count: 1, importe: 100, comparables: 5, baja_media: 30 }),
    ],
  }),
  "importe",
);
const puestos = (...argumentos: [Parameters<typeof ordenar>[1], Parameters<typeof ordenar>[2]]) =>
  ordenar(empresas, ...argumentos).map((e) => e.puesto);

it.each([
  ["por importe", "importe", "desc", [1, 2, 3, 4]],
  ["por contratos", "count", "asc", [4, 2, 3, 1]],
  ["por nombre, con la eñe en su sitio", "nombre", "asc", [1, 2, 3, 4]],
  // Gamma y Ñandú no ganaban nada antes: son contratos de más, no un hueco.
  ["por lo que ha cambiado", "cambio", "desc", [3, 2, 4, 1]],
  // La baja de Beta sale de tres contratos: no compite con las demás, y Gamma no tiene.
  ["por baja, sin dato al final", "baja", "desc", [4, 1, 2, 3]],
  ["por baja al revés, sin dato también al final", "baja", "asc", [1, 4, 2, 3]],
  ["por fecha, sin dato al final", "ultima", "desc", [2, 1, 3, 4]],
] as const)("ordena %s", (_, columna, sentido, orden) => {
  expect(puestos(columna, sentido)).toEqual(orden);
});

it("un nombre se ordena primero de la A a la Z y una cifra de más a menos", () => {
  expect(primerSentido("nombre")).toBe("asc");
  expect(primerSentido("importe")).toBe("desc");
});

it("sin periodo anterior no hay cambio que enseñar", () => {
  const [acme] = empresasDe(mercado({ anterior: null }), "importe");
  expect(cambioDe(acme)).toBeNull();
});
