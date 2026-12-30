import { describe, expect, it } from "vitest";
import { trimestreDe } from "@/lib/utils";

describe("trimestreDe", () => {
  it.each([
    [2026, 1, "2026-01-01T00:00:00", "2026-03-31T23:59:59"],
    [2026, 2, "2026-04-01T00:00:00", "2026-06-30T23:59:59"],
    [2026, 3, "2026-07-01T00:00:00", "2026-09-30T23:59:59"],
    [2026, 4, "2026-10-01T00:00:00", "2026-12-31T23:59:59"],
    [2024, 1, "2024-01-01T00:00:00", "2024-02-29T00:00:00"],
  ])("%i-Q%i va de %s a %s", (anio, trimestre, inicio, cierre) => {
    expect(trimestreDe(new Date(inicio))).toBe(`${anio}-Q${trimestre}`);
    expect(trimestreDe(new Date(cierre))).toBe(`${anio}-Q${trimestre}`);
  });

  // Vacía ordena antes que cualquier trimestre: nunca marca uno real como «con retraso».
  it.each([null, undefined, new Date("fecha-no-valida")])("devuelve cadena vacía para %s", (fecha) => {
    expect(trimestreDe(fecha)).toBe("");
  });
});
