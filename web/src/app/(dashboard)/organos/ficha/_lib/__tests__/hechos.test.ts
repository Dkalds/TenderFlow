/** Los hechos del año de un órgano y cómo se reparten en la línea de doce meses. */
import { describe, expect, it } from "vitest";

import { respuestaDeContrato } from "@/test/contrato";
import { diaISOEnDias } from "@/lib/utils";
import { hechosDe, marcasDe, type Hecho } from "../hechos";

const ficha = respuestaDeContrato("/api/v1/organos/ficha");
const LINEA = { diasPorColumna: 7, alto: 118 };

/** `cuantos` vencimientos dentro de `dias` días. */
const vencen = (dias: number, cuantos: number): Hecho[] =>
  hechosDe({
    ...ficha,
    plazos: [],
    vencimientos: {
      ...ficha.vencimientos,
      total: cuantos,
      items: Array.from({ length: cuantos }, (_, i) => ({
        ...ficha.vencimientos.items![0],
        licitacion_id: `${dias}-${i}`,
        fecha_fin: diaISOEnDias(dias),
      })),
    },
  });

describe("hechosDe", () => {
  it("junta plazos y vencimientos por fecha, con el plazo delante si caen el mismo día", () => {
    const dia = diaISOEnDias(30);
    const hechos = hechosDe({
      ...ficha,
      plazos: [
        { ...ficha.plazos[0], licitacion_id: "TARDE", fecha: diaISOEnDias(90) },
        { ...ficha.plazos[0], licitacion_id: "MISMO", fecha: `${dia}T14:00:00+01:00` },
      ],
      vencimientos: { ...ficha.vencimientos, items: [{ ...ficha.vencimientos.items![0], fecha_fin: dia }] },
    });
    expect(hechos.map((h) => h.licitacionId)).toEqual(["MISMO", "DCT-2023-118", "TARDE"]);
  });

  it("un contrato con varios adjudicatarios es un solo vencimiento", () => {
    const [uno] = ficha.vencimientos.items!;
    const de = (empresa: string, importe_adjudicado: number) => ({
      ...uno,
      empresa,
      empresa_id: null,
      importe_adjudicado,
    });
    const con = (...items: (typeof uno)[]) =>
      hechosDe({ ...ficha, plazos: [], vencimientos: { ...ficha.vencimientos, items } });
    // Una UTE: la fuente da a cada socia el importe entero.
    expect(con(de("Una SA", 90), de("Otra SL", 90))).toMatchObject([{ empresa: "Una SA", otras: 1, importe: 90 }]);
    // Por lotes: el del contrato no lo da la API, y sumarlo aquí sería inventarlo.
    expect(con(de("Una SA", 90), de("Otra SL", 40), de("Tercera SL", 10))).toMatchObject([
      { empresa: "Una SA", otras: 2, importe: "varios" },
    ]);
  });

  it("la empresa que gana varios lotes cuenta una vez", () => {
    const [uno] = ficha.vencimientos.items!;
    const de = (empresa_id: number | null, empresa: string, importe_adjudicado: number) => ({
      ...uno,
      empresa_id,
      empresa,
      importe_adjudicado,
    });
    const items = [de(1, "Una SA", 90), de(1, "UNA S.A.", 40), de(2, "Otra SL", 40), de(2, "Otra SL", 10)];
    items.push(de(null, "Sin Id SL", 5), de(null, "Sin Id SL", 7));
    const [contrato] = hechosDe({ ...ficha, plazos: [], vencimientos: { ...ficha.vencimientos, items } });
    expect(contrato).toMatchObject({ empresa: "Una SA", otras: 2, importe: "varios" });
  });

  it("el importe de un lote no pasa por el del contrato, aunque los dos valgan lo mismo", () => {
    const [uno] = ficha.vencimientos.items!;
    const lotes = (importe_adjudicado: number | null) =>
      hechosDe({
        ...ficha,
        plazos: [],
        vencimientos: { ...ficha.vencimientos, items: [1, 2].map(() => ({ ...uno, importe_adjudicado })) },
      });
    expect(lotes(90)).toMatchObject([{ otras: 0, importe: "varios" }]);
    expect(lotes(null)).toMatchObject([{ otras: 0, importe: null }]);
  });

  it("solo es firme la fecha de fin publicada", () => {
    expect(hechosDe(ficha).find((h) => h.tipo === "vencimiento")?.estimada).toBe(true);
    const real = [{ ...ficha.vencimientos.items![0], fecha_fin_origen: "real" }];
    const hechos = hechosDe({ ...ficha, vencimientos: { ...ficha.vencimientos, items: real } });
    expect(hechos.find((h) => h.tipo === "vencimiento")?.estimada).toBe(false);
  });
});

describe("marcasDe", () => {
  it("los de la misma semana se apilan y los de otra van en su columna", () => {
    const { marcas, agrupadas } = marcasDe([...vencen(2, 2), ...vencen(200, 1)], LINEA);
    expect(agrupadas).toBe(false);
    expect(marcas).toHaveLength(3);
    expect(marcas[0].x).toBe(marcas[1].x);
    expect(marcas[1].desde).toBeLessThan(marcas[0].desde);
    expect(marcas[2].x).toBeGreaterThan(marcas[0].x);
  });

  it("lo que cae más allá de los doce meses no se dibuja, y el último día sí", () => {
    expect(marcasDe([...vencen(364, 1), ...vencen(400, 1)], LINEA).marcas).toHaveLength(1);
  });

  it("cuando una semana no cabe punto a punto, una barra por semana y el dibujo no se sale", () => {
    const { marcas, agrupadas } = marcasDe([...vencen(3, 600), ...vencen(100, 62)], LINEA);
    expect(agrupadas).toBe(true);
    expect(marcas.map((m) => m.hechos.length)).toEqual([600, 62]);
    const altura = (i: number) => marcas[i].desde - marcas[i].hasta;
    expect(altura(0)).toBeGreaterThan(altura(1));
    expect(Math.min(...marcas.map((m) => m.hasta))).toBeGreaterThanOrEqual(0);
  });
});
