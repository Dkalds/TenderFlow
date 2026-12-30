/** Las fechas de un cierre: qué se propone, qué se rechaza y qué viaja. */
import { describe, expect, it } from "vitest";

import type { Pursuit } from "@/hooks/use-pursuits";
import { cambiosDeFechas, errorDeFechas, fechasGuardadas, fechasPropuestas } from "@/lib/fechas-cierre";

const HOY = "2026-09-20";

function oportunidad(extra: Partial<Pursuit>): Pursuit {
  return { submitted_at: null, closed_at: null, tender_deadline: null, ...extra } as Pursuit;
}

describe("fechasPropuestas", () => {
  it("sin adjudicación publicada propone hoy; con ella, su fecha", () => {
    expect(fechasPropuestas(oportunidad({}), HOY)).toEqual({ cierre: HOY, presentacion: "" });
    const adjudicada = oportunidad({ adjudicacion: { fecha_adjudicacion: "2026-06-15" } as Pursuit["adjudicacion"] });
    expect(fechasPropuestas(adjudicada, HOY).cierre).toBe("2026-06-15");
  });

  it("si la presentación se apuntó después de la adjudicación, propone el último día del plazo", () => {
    const tarde = oportunidad({
      submitted_at: "2026-09-19T10:00:00Z",
      tender_deadline: "2026-04-30T13:00:00Z",
      adjudicacion: { fecha_adjudicacion: "2026-06-15" } as Pursuit["adjudicacion"],
    });
    expect(fechasPropuestas(tarde, HOY)).toEqual({ cierre: "2026-06-15", presentacion: "2026-04-30" });
  });
});

describe("fechasGuardadas", () => {
  it("lee el día de Madrid, no el de UTC", () => {
    expect(fechasGuardadas(oportunidad({ closed_at: "2026-06-30T22:30:00Z" })).cierre).toBe("2026-07-01");
  });
});

describe("errorDeFechas", () => {
  it("ni futuras, ni cambiadas de orden, ni sin cierre", () => {
    const nada = { presentacion: "", cierre: "" };
    expect(errorDeFechas({ presentacion: "2026-05-01", cierre: HOY }, nada, HOY)).toBeNull();
    expect(errorDeFechas({ presentacion: "", cierre: "2026-09-21" }, nada, HOY)).toMatch(/futura/);
    expect(errorDeFechas({ presentacion: "2026-07-01", cierre: "2026-06-01" }, nada, HOY)).toMatch(
      /antes de presentarla/,
    );
    expect(errorDeFechas({ presentacion: "", cierre: "" }, nada, HOY)).toMatch(/Pon la fecha/);
  });

  it("vaciar una presentación que ya constaba se avisa; si no constaba, puede faltar", () => {
    const vacia = { presentacion: "", cierre: HOY };
    expect(errorDeFechas(vacia, { presentacion: "2026-05-01", cierre: "" }, HOY)).toBe(
      "Pon la fecha en que se presentó.",
    );
    expect(errorDeFechas(vacia, { presentacion: "", cierre: "" }, HOY)).toBeNull();
  });
});

describe("cambiosDeFechas", () => {
  it("un cierre de hoy sin tocar nada no manda ninguna fecha", () => {
    const base = { presentacion: "2026-05-01", cierre: HOY };
    expect(cambiosDeFechas(base, base)).toEqual({});
    expect(cambiosDeFechas({ ...base, cierre: "2026-06-01" }, base)).toEqual({ fecha_cierre: "2026-06-01" });
  });

  it("la presentación corregida viaja, sola o con el cierre; vaciarla no manda nada", () => {
    const base = { presentacion: "2026-05-01", cierre: HOY };
    expect(cambiosDeFechas({ ...base, presentacion: "2026-04-28" }, base)).toEqual({
      fecha_presentacion: "2026-04-28",
    });
    expect(cambiosDeFechas({ presentacion: "2026-04-28", cierre: "2026-06-01" }, base)).toEqual({
      fecha_presentacion: "2026-04-28",
      fecha_cierre: "2026-06-01",
    });
    expect(cambiosDeFechas({ ...base, presentacion: "" }, base)).toEqual({});
  });
});
