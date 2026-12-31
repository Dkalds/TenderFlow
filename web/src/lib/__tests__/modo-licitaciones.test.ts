import { beforeEach, describe, expect, it, vi } from "vitest";
import { hrefEnPlazo, hrefHistorico } from "../enlaces-licitaciones";
import { pideHistorico } from "../modo-licitaciones";

const pide = (query: string) => {
  const search = new URLSearchParams(query);
  return pideHistorico((param) => search.get(param));
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  // Las 00:30 en Madrid: en UTC todavía es ayer.
  vi.setSystemTime(new Date("2026-12-31T00:30:00+01:00"));
});

describe("pideHistorico", () => {
  it.each(["historico=1", "estado=ADJ", "estado=PUB,RES", "cierre_hasta=2026-12-30"])("%s: el histórico", (query) => {
    expect(pide(query)).toBe(true);
  });

  it.each(["", "historico=0", "estado=PUB,EV", "cierre_hasta=2026-12-31", "cierre_hasta=ayer", "q=erp"])(
    "«%s»: lo que está en plazo",
    (query) => {
      expect(pide(query)).toBe(false);
    },
  );
});

describe("ir de una cara a la otra", () => {
  it("al histórico, con los mismos filtros", () => {
    expect(hrefHistorico({ q: "erp", ccaa: "Madrid" })).toBe("/detalle?q=erp&ccaa=Madrid&historico=1");
  });

  it("a lo que está en plazo, sin lo que solo existe en el histórico", () => {
    const comunes = { q: "erp", estado: "PUB,ADJ", cierre_hasta: "2026-01-01" };
    expect(hrefEnPlazo(comunes)).toBe("/detalle?q=erp&estado=PUB");
    expect(hrefEnPlazo({ estado: "ADJ" })).toBe("/detalle");
    expect(hrefEnPlazo({ cierre_hasta: "2027-01-15" })).toBe("/detalle?cierre_hasta=2027-01-15");
  });
});
