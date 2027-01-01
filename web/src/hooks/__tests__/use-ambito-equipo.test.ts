/** A qué acota el equipo el Radar, en una línea: qué se nombra, qué se cuenta y cuándo no hay nada que decir. */
import { describe, expect, it } from "vitest";
import { ambitoEnTexto } from "../use-ambito-equipo";

// `Intl` separa la cifra y la unidad con espacios duros.
const texto = (ajustes: Parameters<typeof ambitoEnTexto>[0]) => ambitoEnTexto(ajustes)?.replace(/\s/g, " ") ?? null;

describe("ambitoEnTexto", () => {
  it("nombra cada recorte, y el importe como rango", () => {
    expect(
      texto({
        tecnologias: ["SAP", "MICROSOFT"],
        cpvs: ["72", "48"],
        ccaas: ["País Vasco", "Andalucía"],
        importe_min: 50_000,
        importe_max: 1_500_000,
      }),
    ).toBe("SAP y Microsoft · CPV 72 y CPV 48 · País Vasco y Andalucía · de 50 mil € a 1,5 M €");
  });

  it("con más de tres, las cuenta", () => {
    expect(texto({ tecnologias: ["SAP", "ORACLE", "IBM", "SAGE"], ccaas: ["Galicia"] })).toBe(
      "4 tecnologías · Galicia",
    );
  });

  it.each([
    [{ importe_min: 40_000 }, "desde 40 mil €"],
    [{ importe_max: 200_000 }, "hasta 200 mil €"],
    [{ tipos_organo: ["AGE"], procedimientos_excluidos: ["6", "7"] }, "1 tipo de órgano · sin 2 procedimientos"],
  ])("un solo límite también se dice: %j", (ajustes, esperado) => {
    expect(texto(ajustes)).toBe(esperado);
  });

  it("sin restricciones, o con todas vacías, no acota nada", () => {
    expect(texto({})).toBeNull();
    expect(texto({ tecnologias: [], cpvs: [], ccaas: [], importe_min: null, importe_max: null })).toBeNull();
  });
});
