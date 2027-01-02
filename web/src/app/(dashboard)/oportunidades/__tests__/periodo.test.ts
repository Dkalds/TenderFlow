import { describe, it, expect } from "vitest";
import { etiquetaPeriodo, PERIODO_POR_DEFECTO, periodoDeUrl, rangoDePeriodo } from "@/lib/periodo";

describe("periodoDeUrl", () => {
  it.each([
    ["12m", "12m"],
    ["anio", "anio"],
    ["historico", "historico"],
    // Ausencia o basura: el histórico, sin romperse.
    [null, "historico"],
    [undefined, "historico"],
    ["ayer", "historico"],
  ])("%s se lee como %s", (texto, periodo) => {
    expect(periodoDeUrl(texto)).toBe(periodo);
  });

  it("el valor por defecto es el histórico", () => {
    expect(PERIODO_POR_DEFECTO).toBe("historico");
  });
});

describe("rangoDePeriodo", () => {
  // «Hasta» queda abierto para no perder lo que ha pasado hoy.
  it.each([
    ["historico", null],
    ["12m", "2025-09-21T00:00:00.000Z"],
    ["anio", "2026-01-01T00:00:00.000Z"],
  ] as const)("%s va desde %s", (periodo, desde) => {
    expect(rangoDePeriodo(periodo, new Date("2026-09-21T15:42:07.123Z"))).toEqual({ desde, hasta: null });
  });

  it("el año pasado va entero y se cierra el 1 de enero, también mirado ese mismo día", () => {
    const entero = { desde: "2026-01-01T00:00:00.000Z", hasta: "2027-01-01T00:00:00.000Z" };
    for (const ahora of ["2027-01-01T08:00:00.000Z", "2027-09-21T15:42:07.123Z"]) {
      expect(rangoDePeriodo("anio_pasado", new Date(ahora))).toEqual(entero);
    }
  });

  it("dos instantes del mismo día dan la misma ventana", () => {
    // Entra en la `queryKey`: al milisegundo, React Query pediría en cada render.
    const manana = new Date("2026-09-21T06:00:00.000Z");
    const noche = new Date("2026-09-21T23:59:59.999Z");
    expect(rangoDePeriodo("12m", manana)).toEqual(rangoDePeriodo("12m", noche));
  });
});

describe("etiquetaPeriodo", () => {
  it("cada clave dice de qué universo habla", () => {
    expect(etiquetaPeriodo("12m")).toBe("Últimos 12 meses");
    expect(etiquetaPeriodo("anio")).toBe("Desde el 1 de enero");
    expect(etiquetaPeriodo("anio_pasado")).toBe("El año pasado, de enero a diciembre");
    expect(etiquetaPeriodo("historico")).toContain("Histórico completo");
  });
});
