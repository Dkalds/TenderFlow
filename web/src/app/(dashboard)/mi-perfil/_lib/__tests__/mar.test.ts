/** El mar de «Qué busco»: dónde cae cada licitación y qué dice el deslizador. */
import { describe, expect, it } from "vitest";
import {
  importeEnPosicion,
  LIENZO,
  PASOS_IMPORTE,
  posicionDeImporte,
  posicionVecina,
  puntoSenalado,
  trazoDePuntos,
  xDeImporte,
  yDeScore,
} from "../mar";

describe("el eje del importe", () => {
  it("va de 1.000 € a 100 M €, y cada paso vuelve a su sitio", () => {
    expect(posicionDeImporte(1e3)).toBe(0);
    expect(posicionDeImporte(1e8)).toBe(100);
    for (const paso of PASOS_IMPORTE.slice(1, -1)) {
      expect(importeEnPosicion(posicionDeImporte(paso), "importe_min")).toBe(paso);
      expect(importeEnPosicion(posicionDeImporte(paso), "importe_max")).toBe(paso);
    }
  });

  it("cada tope se quita en su extremo, y en el contrario se queda en el último paso", () => {
    expect(importeEnPosicion(0, "importe_min")).toBeNull();
    expect(importeEnPosicion(100, "importe_max")).toBeNull();
    expect(importeEnPosicion(100, "importe_min")).toBe(5e7);
    expect(importeEnPosicion(0, "importe_max")).toBe(2e3);
  });

  it("con el teclado salta al paso siguiente, también desde un importe intermedio", () => {
    const desde = (importe: number, signo: 1 | -1) =>
      importeEnPosicion(posicionVecina(posicionDeImporte(importe), signo), "importe_max");
    expect(desde(5e4, 1)).toBe(75e3);
    expect(desde(5e4, -1)).toBe(4e4);
    expect(desde(62_000, 1)).toBe(75e3);
    expect(desde(5e7, 1)).toBeNull();
    expect(posicionVecina(100, 1)).toBe(100);
  });
});

describe("los puntos", () => {
  it("quedan siempre dentro del dibujo, y sin importe van a la orilla izquierda", () => {
    expect(xDeImporte(null)).toBe(9);
    expect(xDeImporte(5e9)).toBeLessThan(LIENZO.ancho);
    expect(yDeScore(0)).toBeGreaterThan(0);
    expect(yDeScore(100)).toBeLessThan(LIENZO.alto);
    // Más puntuación, más hondo.
    expect(yDeScore(80)).toBeGreaterThan(yDeScore(60));
  });

  it("se pintan en un solo trazo", () => {
    expect(
      trazoDePuntos([
        { x: 1, y: 2 },
        { x: 30.25, y: 4 },
      ]),
    ).toBe("M1.0 2.0h.01M30.3 4.0h.01");
  });

  it("gana el más cercano, con ventaja para el que es para ti, y lejos de todos ninguno", () => {
    const sitios = [
      { x: 100, y: 100 },
      { x: 110, y: 100 },
    ];
    const en = (x: number, y = 100, preferido = -1) =>
      puntoSenalado(sitios, (i) => i === preferido, { x, y, ancho: LIENZO.ancho, alto: LIENZO.alto });
    expect(en(103)).toBe(0);
    expect(en(103, 100, 1)).toBe(1);
    expect(en(200)).toBe(-1);
  });

  it("mide la distancia en píxeles de pantalla, no en unidades del dibujo", () => {
    // A la mitad de ancho, el punto de x=500 está en el píxel 250.
    expect(puntoSenalado([{ x: 500, y: 100 }], () => false, { x: 250, y: 100, ancho: 500, alto: LIENZO.alto })).toBe(0);
  });
});
