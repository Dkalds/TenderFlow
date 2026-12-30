/** La anterior y la siguiente de la ficha abierta, en el orden de la página de la tabla (J/K y las flechas). */
import { expect, it } from "vitest";
import { pasosDeFicha } from "../_hooks/use-ficha-completa";

const FILAS = [{ id_externo: "A" }, { id_externo: "B" }, { id_externo: "C" }];
const [A, B, C] = FILAS.map((fila, indice) => ({ indice, id: fila.id_externo }));

it.each([
  ["en medio tiene las dos vecinas", "B", { posicion: { indice: 1, total: 3 }, anterior: A, siguiente: C }],
  ["en la primera falta la anterior", "A", { posicion: { indice: 0, total: 3 }, anterior: null, siguiente: B }],
  ["en la última falta la siguiente", "C", { posicion: { indice: 2, total: 3 }, anterior: B, siguiente: null }],
  // Abierta por permalink, puede no estar en la página.
  ["fuera de la página no tiene vecinas", "Z", { posicion: null, anterior: null, siguiente: null }],
  ["sin ficha abierta, tampoco", null, { posicion: null, anterior: null, siguiente: null }],
])("%s", (_, abierta, pasos) => {
  expect(pasosDeFicha(FILAS, abierta)).toEqual(pasos);
});
