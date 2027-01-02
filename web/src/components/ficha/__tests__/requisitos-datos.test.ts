/** Las reglas que juntan anuncio, pliego y contraste en la misma fila. Lo que se pinta lo prueba `ficha-requisitos`. */
import { describe, expect, it } from "vitest";

import {
  APARTADOS,
  contrasteDe,
  CRITERIOS,
  filasContrastables,
  limiteDeLotes,
  porAmbito,
  porPeso,
  sinLoContrastado,
} from "@/components/ficha/requisitos-datos";
import type { Criterio, Requisito } from "@/components/ficha/requisitos-tipos";
import type { CondicionesAmbito } from "@/hooks/use-condiciones-oficiales";
import type { ChecklistFamiliaResultado } from "@/hooks/use-pursuit-checklist";
import type { TenderFactSheet } from "@/lib/api-types";

const lote = (numero: string | null, garantia: number): CondicionesAmbito =>
  ({ lote_numero: numero, lote_titulo: null, garantias: [{ orden: 1, porcentaje: garantia }] }) as CondicionesAmbito;

const garantias = (ambito: CondicionesAmbito): Requisito[] =>
  (ambito.garantias ?? []).map((g) => ({
    titulo: `${g.porcentaje}%`,
    datos: [],
    citas: [],
    contraste: { familia: "economic_solvency", texto: `Lote ${ambito.lote_numero} · ${g.porcentaje}%` },
  }));

describe("limiteDeLotes", () => {
  it.each([
    [2, null, "Puedes presentarte a 2 de los 5 lotes."],
    [2, 1, "Puedes presentarte a 2 de los 5 lotes y ganar 1 como mucho."],
    [2, 2, "Puedes presentarte a 2 de los 5 lotes."],
    [null, 2, "Puedes ganar 2 de los 5 lotes como mucho."],
    [5, 2, "Puedes ganar 2 de los 5 lotes como mucho."],
    // Publicar el total no limita nada, y sin dato no se dice nada.
    [5, 5, null],
    [99, null, null],
    [null, null, null],
  ])("con %s para ofertar y %s para ganar", (max_lotes_oferta, max_lotes_adjudicacion, dicho) => {
    expect(limiteDeLotes({ max_lotes_oferta, max_lotes_adjudicacion }, 5)).toBe(dicho);
  });
});

describe("porAmbito", () => {
  it("junta los lotes que piden lo mismo aunque el contraste los nombre distinto, y separa el que no", () => {
    const grupos = porAmbito([lote("1", 5), lote("2", 5), lote("3", 4)], garantias);
    expect(grupos.map((g) => g.rotulo)).toEqual(["Lotes 1 y 2", "Lote 3"]);
  });

  it("lo del expediente entero no lleva rótulo, y un ámbito vacío no sale", () => {
    const vacio = { lote_numero: "9", garantias: [] } as unknown as CondicionesAmbito;
    expect(porAmbito([lote(null, 5), vacio], garantias).map((g) => g.rotulo)).toEqual([null]);
  });

  it("lo que pide el expediente entero no se rotula con el lote que lo repite", () => {
    expect(porAmbito([lote(null, 5), lote("1", 5)], garantias).map((g) => g.rotulo)).toEqual([null]);
  });
});

describe("lo que publica el anuncio", () => {
  const leer = (titulo: string, ambito: Partial<CondicionesAmbito>) =>
    APARTADOS.find((apartado) => apartado.titulo === titulo)!.delAnuncio!(ambito as CondicionesAmbito);

  it("distingue las garantías por su tipo, que es lo único que cambia entre dos del 5 %", () => {
    const garantia = (orden: number, tipo_codigo: string) => ({ orden, tipo_codigo, porcentaje: 5 });
    const filas = leer("Garantías", { garantias: [garantia(1, "1"), garantia(2, "2"), garantia(3, "3")] });
    expect(filas.map((fila) => [fila.titulo, ...fila.datos])).toEqual([
      ["Garantía provisional", "5%"],
      ["Garantía definitiva", "5%"],
      ["Garantía exigida", "Tipo 3", "5%"],
    ]);
  });

  it("nombra la clasificación por su código y la solvencia con su umbral", () => {
    const filas = leer("Solvencia", {
      solvencia: [
        { orden: 1, clase: "economica", descripcion: "Volumen anual", umbral_importe: 480000, moneda: "EUR" },
        { orden: 2, clase: "clasificacion", tipo_codigo: "V2", descripcion: "Servicios TIC" },
      ],
    });
    expect(filas.map((fila) => fila.titulo)).toEqual(["Volumen anual", "V2 · Servicios TIC"]);
    expect(filas[0]?.datos.join(" ")).toMatch(/Económica Umbral 480\.000/);
  });

  it("una solvencia sin descripción se llama como en el checklist: si no, se quedaría sin veredicto", () => {
    const [fila] = leer("Solvencia", { lote_numero: "2", solvencia: [{ orden: 1, clase: "tecnica" }] });
    // `_SIN_DESCRIPCION_OFICIAL` en `services/go_no_go.py`.
    expect(fila?.contraste?.texto).toBe("Lote 2 · Solvencia técnica (publicación oficial)");
  });

  it("un subcriterio va dentro del suyo, con el peso publicado y sin «%»", () => {
    const [precio] = CRITERIOS.delAnuncio({
      criterios: [
        { orden: 1, descripcion: "Oferta económica", peso: 60, peso_pct: 60, es_precio: true },
        { orden: 2, padre_orden: 1, descripcion: "Precio hora", peso: 70, es_precio: true },
      ],
    } as CondicionesAmbito);
    expect(precio?.hijos).toEqual([{ texto: "Precio hora", peso: "Peso publicado: 70" }]);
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

  it("ni con el mismo veredicto por motivos distintos: uno leería el del otro", () => {
    const [certificaciones] = familia("no_cumple", "no_cumple");
    const items = certificaciones!.items!.map((item, i) => ({ ...item, motivo: `No llega a ${i}` }));
    expect(contrasteDe(requisito, [{ ...certificaciones!, items }])).toBeNull();
  });

  it("sin lo contrastado queda el resto, y el apartado que se vacía no dice que falte", () => {
    const hechos = {
      certifications: [
        { name: "ISO 9001", description: "ISO 9001", scope: "company", confidence: 1 },
        { name: "ISO 14001", description: "ISO 14001", scope: "company", confidence: 1 },
      ],
      guarantees: [{ description: "Definitiva del 5 %", confidence: 1 }],
    } as unknown as TenderFactSheet;
    const leido = { ambitos: null, hechos };
    const quedan = (...familias: ChecklistFamiliaResultado[]) =>
      sinLoContrastado(APARTADOS, familias, leido).flatMap((a) => a.delPliego(hechos).map((fila) => fila.titulo));
    expect(filasContrastables(leido).map((fila) => fila.titulo)).toEqual(["ISO 9001", "ISO 14001"]);
    expect(quedan(...familia("cumple"))).toEqual(["Definitiva del 5 %", "ISO 14001"]);
    const [dos] = familia("cumple", "cumple");
    dos!.items![1]!.requisito = "ISO 14001";
    expect(sinLoContrastado(APARTADOS, [dos!], leido).map((a) => a.titulo)).not.toContain("Certificaciones");
  });
});
