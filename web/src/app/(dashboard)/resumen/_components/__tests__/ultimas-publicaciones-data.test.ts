import { describe, expect, it } from "vitest";
import type { TimelineItem } from "../types";
import { anchoImporte, fechaPublicacionCorta, ordenarPublicaciones } from "../ultimas-publicaciones-data";

describe("ordenarPublicaciones", () => {
  const fila = (id_externo: string, extra: Partial<TimelineItem>) => ({ id_externo, ...extra }) as TimelineItem;
  const POR_FUENTE = [
    fila("A", { fuente: "ted" }),
    fila("B", { fuente: "euskadi_rss" }),
    fila("C", { fuente: "placsp" }),
  ];
  const POR_IMPORTE = [fila("A", { importe: null }), fila("B", { importe: 5 }), fila("C", { importe: 9 })];

  it.each([
    ["el origen por el nombre del portal, no por su clave interna", POR_FUENTE, "fuente", "asc", ["B", "C", "A"]],
    ["el importe de mayor a menor, sin valor al final", POR_IMPORTE, "importe", "desc", ["C", "B", "A"]],
    ["el importe de menor a mayor, sin valor al final", POR_IMPORTE, "importe", "asc", ["B", "C", "A"]],
  ] as const)("ordena %s, sin mutar la lista que recibe", (_caso, items, columna, sentido, ids) => {
    expect(ordenarPublicaciones(items, columna, sentido).map((f) => f.id_externo)).toEqual(ids);
    expect(items.map((f) => f.id_externo)).toEqual(["A", "B", "C"]);
  });
});

it.each([
  [null, 0],
  [0, 0],
  [100, 2],
  [10_000, 40],
  [10_000_000, 100],
  [50_000_000, 100],
])("anchoImporte: %s € ocupa el %s por ciento en escala logarítmica de 100 € a 10 M€", (importe, ancho) => {
  expect(anchoImporte(importe)).toBeCloseTo(ancho, 10);
});

it.each([
  ["lo de hoy lleva la hora", new Date(2026, 9, 8, 9, 5).toISOString(), "hoy 09:05"],
  ["lo de ayer lleva la hora", new Date(2026, 9, 7, 17, 32).toISOString(), "ayer 17:32"],
  ["lo anterior es la fecha", new Date(2026, 9, 2, 10, 0).toISOString(), /^(?!hoy|ayer).*2026/],
  ["sin fecha es la raya de vacío", null, "—"],
  ["una fecha ilegible es la raya de vacío", "no es fecha", "—"],
])("fechaPublicacionCorta: %s", (_caso, fecha, texto) => {
  expect(fechaPublicacionCorta(fecha, new Date(2026, 9, 8, 12, 13))).toEqual(
    texto instanceof RegExp ? expect.stringMatching(texto) : texto,
  );
});
