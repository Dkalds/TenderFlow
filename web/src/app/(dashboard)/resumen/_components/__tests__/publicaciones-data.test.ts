import { expect, it } from "vitest";
import { tramosFinDeSemana } from "@/app/(dashboard)/resumen/_components/publicaciones/publicaciones-data";

// Octubre de 2026: el 10 y el 17 son sábado; el 11 y el 18, domingo.
it.each([
  [
    "une el sábado y su domingo en una banda",
    ["2026-10-16", "2026-10-17", "2026-10-18", "2026-10-19"],
    [["2026-10-17", "2026-10-18"]],
  ],
  [
    "separa dos fines de semana, y uno sin barra el domingo es solo el sábado",
    ["2026-10-09", "2026-10-10", "2026-10-12", "2026-10-17", "2026-10-18"],
    [
      ["2026-10-10", "2026-10-10"],
      ["2026-10-17", "2026-10-18"],
    ],
  ],
  [
    "no une un domingo con el sábado siguiente",
    ["2026-10-11", "2026-10-17"],
    [
      ["2026-10-11", "2026-10-11"],
      ["2026-10-17", "2026-10-17"],
    ],
  ],
  ["no marca nada en una serie que no es diaria", ["2026-W41", "2026-W42"], []],
  ["no marca nada en una serie vacía", [], []],
])("tramosFinDeSemana: %s", (_caso, dias, tramos) => {
  expect(tramosFinDeSemana(dias)).toEqual(tramos.map(([desde, hasta]) => ({ desde, hasta })));
});
