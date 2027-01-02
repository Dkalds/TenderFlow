import { beforeEach, describe, expect, it, vi } from "vitest";
import { hrefAbiertas, hrefTodas, plazoDe } from "../plazo-licitaciones";

const pide = (query: string) => {
  const search = new URLSearchParams(query);
  return plazoDe((param) => search.get(param));
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  // Las 00:30 en Madrid: en UTC todavía es ayer.
  vi.setSystemTime(new Date("2026-12-31T00:30:00+01:00"));
});

describe("el plazo que pide la URL", () => {
  it.each(["historico=1", "estado=ADJ", "estado=PUB,RES", "cierre_hasta=2026-12-30"])(
    "«%s» no existe entre las abiertas: todas",
    (query) => {
      expect(pide(query)).toBe("todas");
    },
  );

  it.each(["", "historico=0", "estado=PUB,EV", "cierre_hasta=2026-12-31", "cierre_hasta=ayer", "q=erp", "plazo=otra"])(
    "«%s»: las abiertas",
    (query) => {
      expect(pide(query)).toBe("abiertas");
    },
  );

  it("los enlaces de antes al histórico podían pedir, dentro de él, solo las abiertas", () => {
    expect(pide("historico=1&solo_abiertas=true")).toBe("abiertas");
    // Es también del ámbito de las demás pantallas: con un estado cerrado saldría vacía.
    expect(pide("solo_abiertas=true&estado=ADJ")).toBe("todas");
  });

  it("si lo dice, manda sobre lo que se deduciría", () => {
    expect(pide("plazo=cerradas")).toBe("cerradas");
    expect(pide("plazo=abiertas&estado=ADJ&historico=1")).toBe("abiertas");
  });
});

describe("enlaces a Licitaciones", () => {
  it("a todas, con los mismos filtros", () => {
    expect(hrefTodas({ q: "erp", ccaa: "Madrid" })).toBe("/detalle?q=erp&ccaa=Madrid&plazo=todas");
  });

  it("a las abiertas, sin lo que solo cumplen las cerradas", () => {
    const comunes = { q: "erp", estado: "PUB,ADJ", cierre_hasta: "2026-01-01" };
    expect(hrefAbiertas(comunes)).toBe("/detalle?q=erp&estado=PUB");
    expect(hrefAbiertas({ estado: "ADJ" })).toBe("/detalle");
    expect(hrefAbiertas({ cierre_hasta: "2027-01-15" })).toBe("/detalle?cierre_hasta=2027-01-15");
  });
});
