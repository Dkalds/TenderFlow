/** Los nombres del mapa en líneas: el SVG no parte el texto. */
import { describe, expect, it } from "vitest";
import { cajaDeLineas, partirRotulo, tramoEnPalabras } from "../rotulos";

describe("partirRotulo", () => {
  it.each([
    ["ENAIRE", ["ENAIRE"]],
    ["Ayto. de Vigo", ["Ayto. de Vigo"]],
    ["Autoridad Portuaria de Barcelona", ["Autoridad Portuaria", "de Barcelona"]],
    // No parte palabras: la que no cabe en una línea entera se corta con elipsis.
    ["Desoxirribonucleico-ácido SA", ["Desoxirribonucleico…", "SA"]],
    // Más de tres líneas: la tercera avisa de que sigue.
    [
      "Consorcio de Transportes del Área Metropolitana de la Bahía de Cádiz",
      ["Consorcio de", "Transportes del", "Área Metropolitana…"],
    ],
  ])("«%s»", (texto, lineas) => {
    expect(partirRotulo(texto)).toEqual(lineas);
  });
});

it("la caja mide lo que la línea más larga y todas las líneas", () => {
  const una = cajaDeLineas(["Ayto. de Vigo"]);
  const tres = cajaDeLineas(["de", "Ayto. de Vigo", "1,2 M €"]);
  expect(tres).toEqual({ ancho: una.ancho, alto: 3 * una.alto });
});

it.each([
  ["2027-01-08", "2027-01-12", "8 al 12 de enero"],
  ["2027-01-30", "2027-02-03", "30 de enero al 3 de febrero"],
  ["2026-12-31", "2027-01-04", "31 de diciembre al 4 de enero"],
  ["2027-01-08", "2027-01-08", "8 de enero"],
])("del %s al %s se lee «%s»", (desde, hasta, palabras) => {
  expect(tramoEnPalabras(desde, hasta)).toBe(palabras);
});
