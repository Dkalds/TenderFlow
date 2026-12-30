import { expect, it } from "vitest";
import { documentosNuevos } from "@/lib/documento-nuevo";

const AHORA = Date.parse("2026-09-19T12:00:00Z");

it.each([
  ["no marca el primer lote de un expediente recién publicado", "2026-09-18T10:00:00Z", "2026-09-18T10:05:00Z", []],
  ["marca el que llegó tras el primer lote, dentro de 7 días", "2026-08-01T10:00:00Z", "2026-09-15T10:00:00Z", [2]],
  ["deja de marcarlo pasados siete días", "2026-08-01T10:00:00Z", "2026-09-10T10:00:00Z", []],
  ["ignora fechas ausentes o ilegibles", null, "x", []],
])("documentosNuevos %s", (_caso, primero, segundo, nuevos) => {
  const documentos = [
    { id: 1, created_at: primero },
    { id: 2, created_at: segundo },
  ];
  expect([...documentosNuevos(documentos, AHORA)]).toEqual(nuevos);
});
