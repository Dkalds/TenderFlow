import { describe, expect, it } from "vitest";
import type { TimelineItem } from "../types";
import { anchoImporte, fechaPublicacionCorta, ordenarPublicaciones, plazoAbierto } from "../ultimas-publicaciones-data";

describe("ordenarPublicaciones", () => {
  const fila = (id_externo: string, extra: Partial<TimelineItem>) => ({ id_externo, ...extra }) as TimelineItem;
  const POR_FUENTE = [
    fila("A", { fuente: "ted" }),
    fila("B", { fuente: "euskadi_rss" }),
    fila("C", { fuente: "placsp" }),
  ];
  const POR_IMPORTE = [fila("A", { importe: null }), fila("B", { importe: 5 }), fila("C", { importe: 9 })];
  const AHORA = new Date("2026-10-08T12:00:00+02:00");
  const POR_CIERRE = [
    fila("A", { estado: "PUB", fecha_limite: "2026-10-30" }),
    fila("B", { estado: "PUB", fecha_limite: "2026-10-01" }),
    fila("C", { estado: "PUB", fecha_limite: "2026-10-12" }),
  ];

  it.each([
    ["el origen por el nombre del portal, no por su clave interna", POR_FUENTE, "fuente", "asc", ["B", "C", "A"]],
    ["el importe de mayor a menor, sin valor al final", POR_IMPORTE, "importe", "desc", ["C", "B", "A"]],
    ["el importe de menor a mayor, sin valor al final", POR_IMPORTE, "importe", "asc", ["B", "C", "A"]],
    [
      "lo que antes cierra primero, y lo que ya no admite oferta al final",
      POR_CIERRE,
      "fecha_limite",
      "asc",
      ["C", "A", "B"],
    ],
  ] as const)("ordena %s, sin mutar la lista que recibe", (_caso, items, columna, sentido, ids) => {
    expect(ordenarPublicaciones(items, columna, sentido, AHORA).map((f) => f.id_externo)).toEqual(ids);
    expect(items.map((f) => f.id_externo)).toEqual(["A", "B", "C"]);
  });

  it.each([
    ["sin fecha límite", {}],
    ["con una API anterior, que no la manda", { fecha_limite: undefined }],
    ["resuelta, aunque la fecha no haya pasado", { estado: "RES", fecha_limite: "2026-10-20" }],
    ["con la fecha pasada", { estado: "PUB", fecha_limite: "2026-10-01" }],
  ])("plazoAbierto: %s no hay días que contar", (_caso, extra) => {
    expect(plazoAbierto(fila("A", extra), AHORA)).toBeNull();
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

const MEDIODIA = "2026-10-08T12:13:00+02:00";
// En UTC todavía es 7.
const MADRUGADA = "2026-10-08T00:10:00+02:00";
it.each([
  ["lo de hoy lleva la hora de Madrid", "2026-10-08T07:05:00+00:00", MEDIODIA, "hoy 09:05"],
  ["lo de ayer lleva la hora", "2026-10-07T17:32:00+02:00", MEDIODIA, "ayer 17:32"],
  ["sin hora publicada, el día a secas", "2026-10-08", MEDIODIA, "hoy"],
  ["una medianoche sin zona es una fecha sola", "2026-10-07T00:00:00", MEDIODIA, "ayer"],
  ["de madrugada, hoy es el día español", "2026-10-08", MADRUGADA, "hoy"],
  ["de madrugada, ayer es el día español", "2026-10-07", MADRUGADA, "ayer"],
  ["de madrugada, lo recién publicado es de hoy", "2026-10-07T22:05:00+00:00", MADRUGADA, "hoy 00:05"],
  ["lo anterior es la fecha", "2026-10-02T10:00:00+02:00", MEDIODIA, "2 oct 2026"],
  ["sin fecha es la raya de vacío", null, MEDIODIA, "—"],
  ["una fecha ilegible es la raya de vacío", "no es fecha", MEDIODIA, "—"],
])("fechaPublicacionCorta: %s", (_caso, fecha, ahora, texto) => {
  expect(fechaPublicacionCorta(fecha, new Date(ahora))).toBe(texto);
});
