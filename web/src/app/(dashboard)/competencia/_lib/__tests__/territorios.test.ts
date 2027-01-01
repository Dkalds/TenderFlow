import { describe, expect, it } from "vitest";

import { LIENZO_ANCHO, LIENZO_ESTRECHO, mapaDeTerritorios, type Pieza } from "../territorios";

const piezas = (valores: number[]): Pieza[] =>
  valores.map((valor, i) => ({ id: `e${i}`, nombre: i === 0 ? "Telefónica" : `Empresa ${i}`, valor }));

// Reparto con la forma de un mercado: dos grandes, unas medianas y una cola larga.
const MERCADO = piezas([
  58,
  57,
  23,
  21,
  13,
  12.5,
  12,
  11,
  10.7,
  9.8,
  6.5,
  6.3,
  5.6,
  5,
  4,
  3.5,
  3,
  2.6,
  2.2,
  2,
  ...Array.from({ length: 40 }, (_, i) => 1.8 / (i + 1)),
]);

describe("mapaDeTerritorios", () => {
  it("da a cada empresa un área proporcional a lo que gana", () => {
    for (const lienzo of [LIENZO_ANCHO, LIENZO_ESTRECHO]) {
      const mapa = mapaDeTerritorios(MERCADO, lienzo);
      const celdas = mapa.paises.reduce((s, p) => s + p.celdas, 0);
      const valor = MERCADO.slice(0, lienzo.paises).reduce((s, p) => s + p.valor, 0);
      mapa.paises.forEach((pais, i) => {
        expect(Math.abs(pais.celdas / celdas - MERCADO[i].valor / valor)).toBeLessThan(0.004);
      });
    }
  });

  it("dibuja las que no caben en tierra como islas, sin perder ninguna", () => {
    const mapa = mapaDeTerritorios(MERCADO, LIENZO_ANCHO);
    expect(mapa.paises.map((p) => p.id)).toEqual(MERCADO.slice(0, 20).map((p) => p.id));
    expect(mapa.islas).toHaveLength(MERCADO.length - 20);
    expect(mapa.islas[0].r).toBeGreaterThan(mapa.islas[30].r);
  });

  it("es el mismo mapa con los mismos datos", () => {
    expect(mapaDeTerritorios(MERCADO, LIENZO_ESTRECHO)).toEqual(mapaDeTerritorios(MERCADO, LIENZO_ESTRECHO));
  });

  it("escribe el nombre de las grandes dentro del dibujo y calla el de las que no lo admiten", () => {
    const mapa = mapaDeTerritorios(MERCADO, LIENZO_ANCHO);
    const grande = mapa.paises[0].rotulo;
    expect(grande?.lineas.map((l) => l.texto).join(" ")).toBe("Telefónica");
    expect(grande?.x).toBeGreaterThan(0);
    expect(grande?.x).toBeLessThan(LIENZO_ANCHO.ancho);
    const largo = mapaDeTerritorios(
      MERCADO.map((p, i) => (i === 19 ? { ...p, nombre: "Unaempresaconnombrelarguísimo" } : p)),
      LIENZO_ANCHO,
    );
    expect(largo.paises[19].rotulo).toBeNull();
  });

  it("deja a cada empresa cerca de donde estaba al cambiar de medida", () => {
    const antes = mapaDeTerritorios(MERCADO, LIENZO_ANCHO);
    const otraMedida = [...MERCADO]
      .map((p, i) => ({ ...p, valor: p.valor * (i % 3 === 0 ? 0.8 : 1.1) }))
      .sort((a, b) => b.valor - a.valor);
    const despues = mapaDeTerritorios(otraMedida, LIENZO_ANCHO, { previos: antes.sitios });
    for (const id of ["e0", "e1", "e2"]) {
      const [x0, y0] = antes.sitios[id];
      const [x1, y1] = despues.sitios[id];
      expect(Math.hypot(x1 - x0, y1 - y0)).toBeLessThan(0.15);
    }
  });

  it("aguanta un mercado vacío, sin importes, de una empresa o de dos", () => {
    expect(mapaDeTerritorios([], LIENZO_ANCHO).paises).toEqual([]);
    expect(mapaDeTerritorios(piezas([0, 0]), LIENZO_ANCHO).paises).toEqual([]);
    expect(mapaDeTerritorios(piezas([5]), LIENZO_ANCHO).paises).toHaveLength(1);
    const dos = mapaDeTerritorios(piezas([3, 1]), LIENZO_ESTRECHO).paises;
    expect(dos[0].celdas / dos[1].celdas).toBeCloseTo(3, 1);
  });
});
