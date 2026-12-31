import { describe, expect, it } from "vitest";
import { agruparPorDia } from "@/lib/agrupar-por-dia";

const en = (dia: number, hora = 10) => new Date(2026, 9, dia, hora, 0).toISOString();

function agrupar(fechas: Record<string, string | null>) {
  const eventos = Object.entries(fechas).map(([id, fecha]) => ({ id, fecha }));
  return agruparPorDia(eventos, new Date(2026, 9, 8, 12, 0)).map((g) => [g.etiqueta, g.eventos.map((e) => e.id)]);
}

describe("agruparPorDia", () => {
  it("agrupa por día con «Hoy» y «Ayer», y conserva el orden en que llegan", () => {
    expect(agrupar({ a: en(8, 11), b: en(8, 9), c: en(7), d: en(5) })).toEqual([
      ["Hoy", ["a", "b"]],
      ["Ayer", ["c"]],
      [expect.stringMatching(/^5/), ["d"]],
    ]);
  });

  it("lo que no trae fecha legible va al final, en su propio grupo", () => {
    expect(agrupar({ x: null, y: en(8), z: "nunca" })).toEqual([
      ["Hoy", ["y"]],
      ["Sin fecha", ["x", "z"]],
    ]);
  });
});
