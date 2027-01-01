import { describe, expect, it } from "vitest";

import { comunidad, IBM, SAP, TODA } from "../../__tests__/datos";
import { comunidadesDe, resumenComunidad, titularTerritorio, valor, type Metrica } from "../territorio";

const llano = <T>(dicho: T): T => JSON.parse(JSON.stringify(dicho).replace(/\u00a0/g, " ")) as T;
const titular = (ambito: typeof TODA, metrica: Metrica) =>
  llano(titularTerritorio(ambito, comunidadesDe(ambito, TODA), metrica));

describe("Territorio", () => {
  it("están todas las comunidades, también las que no tienen nada de esa tecnología", () => {
    expect(comunidadesDe(SAP, TODA).map((c) => [c.ccaa, c.actual])).toEqual([
      ["Madrid", 35],
      ["Cataluña", 45],
      ["País Vasco", 2],
      ["Ceuta", 0],
    ]);
  });

  it("de una comunidad a medias no da ninguna cifra que comparar", () => {
    const vasco = TODA.comunidades!.find((c) => c.ccaa === "País Vasco")!;
    for (const metrica of ["licitaciones", "presupuesto", "ofertas"] as const) expect(valor(vasco, metrica)).toBeNull();
    expect(resumenComunidad(vasco, TODA)).toMatch(/^31 en la plataforma del Estado y 220 en la suya, .* comparar\.$/);
    expect(resumenComunidad(vasco, SAP)).toMatch(/^Su propia plataforma .* comparar\.$/);
  });

  it("explica la central de compras, que infla a Madrid", () => {
    expect(titular(TODA, "licitaciones")).toEqual({
      primera: "Madrid y Cataluña publican la mitad.",
      detalle:
        "3.309 de 6.678 licitaciones de tecnología. De las de Madrid, 730 son de la Junta de Contratación Centralizada, que compra para organismos de todo el Estado.",
    });
  });

  it("compara el precio y la competencia solo entre las que tienen bastantes", () => {
    expect(titular(TODA, "presupuesto")).toEqual({
      primera: "En Madrid, el presupuesto típico es de 118.682 €.",
      segunda: "En Cataluña, de 49.973 €.",
      detalle: "Entre las comunidades con 100 licitaciones o más.",
    });
    expect(titular(TODA, "ofertas")).toMatchObject({
      primera: "En Cataluña, el 57 % de los contratos recibe una sola oferta.",
      segunda: "En Madrid, el 51 %.",
    });
    expect(titular(SAP, "ofertas").primera).toBe("Aún no hay bastantes contratos por comunidad.");
    expect(titular(IBM, "licitaciones").segunda).toBe("Muy pocas para comparar comunidades.");
  });

  it("un 0 % de oferta única es un dato; cero licitaciones, no", () => {
    const sinSolas = comunidad("Murcia", 200, { una_oferta_pct: 0.3 });
    expect(valor(sinSolas, "ofertas")).toBe(0);
    expect(valor(comunidad("Ceuta", 0), "licitaciones")).toBeNull();
    const conMurcia = [...comunidadesDe(TODA, TODA), sinSolas];
    expect(llano(titularTerritorio(TODA, conMurcia, "ofertas")).segunda).toBe("En Murcia, el 0 %.");
  });

  it("resume la comunidad elegida, con la tecnología si hay una", () => {
    const [madrid, , , ceuta] = comunidadesDe(SAP, TODA);
    expect(resumenComunidad(madrid, SAP)).toBe("35 licitaciones de SAP en un año. Las mismas que el anterior.");
    expect(resumenComunidad(ceuta, SAP)).toBe("Ninguna licitación de SAP en un año.");
  });
});
