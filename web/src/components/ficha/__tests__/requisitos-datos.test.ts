/** Las reglas que juntan anuncio, pliego y contraste en la misma fila. Lo que se pinta lo prueba `ficha-requisitos`. */
import { describe, expect, it } from "vitest";

import { contrasteDe, porAmbito, porPeso } from "@/components/ficha/requisitos-datos";
import type { Criterio, Requisito } from "@/components/ficha/requisitos-tipos";
import type { CondicionesAmbito } from "@/hooks/use-condiciones-oficiales";
import type { ChecklistFamiliaResultado } from "@/hooks/use-pursuit-checklist";

const lote = (numero: string | null, garantia: number): CondicionesAmbito =>
  ({ lote_numero: numero, lote_titulo: null, garantias: [{ orden: 1, porcentaje: garantia }] }) as CondicionesAmbito;

const garantias = (ambito: CondicionesAmbito): Requisito[] =>
  (ambito.garantias ?? []).map((g) => ({
    titulo: `${g.porcentaje}%`,
    datos: [],
    citas: [],
    contraste: { familia: "economic_solvency", texto: `Lote ${ambito.lote_numero} · ${g.porcentaje}%` },
  }));

describe("porAmbito", () => {
  it("junta los lotes que piden lo mismo aunque el contraste los nombre distinto, y separa el que no", () => {
    const grupos = porAmbito([lote("1", 5), lote("2", 5), lote("3", 4)], garantias);
    expect(grupos.map((g) => g.rotulo)).toEqual(["Lotes 1 y 2", "Lote 3"]);
  });

  it("lo del expediente entero no lleva rótulo, y un ámbito vacío no sale", () => {
    const vacio = { lote_numero: "9", garantias: [] } as unknown as CondicionesAmbito;
    expect(porAmbito([lote(null, 5), vacio], garantias).map((g) => g.rotulo)).toEqual([null]);
  });
});

describe("porPeso", () => {
  const criterio = (titulo: string, pct: number | null) => ({ titulo, pct }) as Criterio;

  it("ordena de mayor a menor, salvo que a alguno le falte el peso", () => {
    const titulos = (lista: Criterio[]) => porPeso(lista).map((c) => c.titulo);
    expect(titulos([criterio("a", 10), criterio("b", 60)])).toEqual(["b", "a"]);
    expect(titulos([criterio("a", 10), criterio("b", 60), criterio("c", null)])).toEqual(["a", "b", "c"]);
  });
});

describe("contrasteDe", () => {
  const familia = (...veredictos: string[]) =>
    [
      { familia: "certifications", items: veredictos.map((veredicto) => ({ requisito: "ISO 9001", veredicto })) },
    ] as unknown as ChecklistFamiliaResultado[];
  const requisito = {
    titulo: "ISO 9001",
    contraste: { familia: "certifications", texto: "ISO 9001" },
  } as Requisito;

  it("dos con el mismo nombre y veredicto distinto no se reparten a ojo", () => {
    expect(contrasteDe(requisito, familia("cumple", "cumple"))?.veredicto).toBe("cumple");
    expect(contrasteDe(requisito, familia("cumple", "no_cumple"))).toBeNull();
    expect(contrasteDe({ ...requisito, contraste: undefined }, familia("cumple"))).toBeNull();
  });
});
