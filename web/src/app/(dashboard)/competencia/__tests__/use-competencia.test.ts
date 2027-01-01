import { describe, expect, it } from "vitest";

import { enfoque } from "../_hooks/use-competencia";

const nombres = ({ opciones }: ReturnType<typeof enfoque>) => opciones.map((o) => o.label);

describe("enfoque", () => {
  it("sin tecnología en el ámbito mira lo que vende la organización, y deja ver todo el mercado", () => {
    const propio = enfoque("", [], ["SAP", "MICROSOFT"]);
    expect(nombres(propio)).toEqual(["Lo que vendes", "SAP", "Microsoft", "Todo el mercado"]);
    expect(propio.tecnologias).toEqual(["SAP", "MICROSOFT"]);
    expect(enfoque("MICROSOFT", [], ["SAP", "MICROSOFT"]).tecnologias).toEqual(["MICROSOFT"]);
    expect(enfoque("*", [], ["SAP", "MICROSOFT"]).tecnologias).toEqual([]);
  });

  it("si vende una sola, la nombra en vez de «Lo que vendes»", () => {
    expect(nombres(enfoque("", [], ["SAP"]))).toEqual(["SAP", "Todo el mercado"]);
  });

  it("la tecnología del ámbito manda sobre lo que vende", () => {
    expect(enfoque("", ["ORACLE"], ["SAP"])).toEqual({ opciones: [], elegido: "", tecnologias: ["ORACLE"] });
    const dos = enfoque("SAP", ["ORACLE", "SAP"], ["SAP"]);
    expect(nombres(dos)).toEqual(["Todo", "Oracle", "SAP"]);
    expect(dos.tecnologias).toEqual(["SAP"]);
  });

  it("lo elegido que ya no se ofrece deja de contar", () => {
    expect(enfoque("*", ["ORACLE", "SAP"], ["SAP"])).toMatchObject({ elegido: "", tecnologias: ["ORACLE", "SAP"] });
    expect(enfoque("", [], [])).toEqual({ opciones: [], elegido: "", tecnologias: [] });
  });
});
