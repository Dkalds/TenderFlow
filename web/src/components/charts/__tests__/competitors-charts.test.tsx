import { describe, it, expect } from "vitest";
import { ladosDe, sinChoques } from "@/components/charts/cuadrantes";

describe("ladosDe", () => {
  // En `ReferenceArea` el lado que falta se va al borde del lienzo: los de
  // arriba van de su suelo (y2) al borde superior; los de abajo, de su techo (y1) al inferior.
  it.each([
    ["arribaDerecha", { x1: 10, y2: 500 }],
    ["arribaIzquierda", { x2: 10, y2: 500 }],
    ["abajoDerecha", { x1: 10, y1: 500 }],
    ["abajoIzquierda", { x2: 10, y1: 500 }],
  ] as const)("%s", (cuadrante, lados) => {
    expect(ladosDe(cuadrante, 10, 500)).toEqual(lados);
  });
});

describe("sinChoques", () => {
  const p = (etiqueta: string, x: number, y: number, seleccionado = false) => ({ etiqueta, x, y, seleccionado });
  const sitio = ({ x, y }: { x: number; y: number }) => ({ x, y });
  const nombres = (puntos: ReturnType<typeof p>[]) => sinChoques(puntos, sitio).map((punto) => punto.etiqueta);

  it("calla el nombre que caería encima de otro y deja los que caben", () => {
    expect(nombres([p("Ministerio", 0, 0), p("Consejería", 1, 1), p("Diputación", 100, 100)])).toEqual([
      "Ministerio",
      "",
      "Diputación",
    ]);
  });

  it("no tapa una burbuja sin nombre: cambia de lado o se calla", () => {
    // La vecina está a la derecha: el nombre pasa a la izquierda.
    const [cambia] = sinChoques([p("Diputación", 50, 50), p("", 60, 50), p("", 0, 0), p("", 100, 100)], sitio);
    expect(cambia).toMatchObject({ etiqueta: "Diputación", aLaIzquierda: true });
    // Hay vecina a los dos lados: se calla.
    expect(nombres([p("Diputación", 50, 50), p("", 60, 50), p("", 40, 50), p("", 0, 0), p("", 100, 100)])[0]).toBe("");
  });

  it("junto al borde derecho pone el nombre a la izquierda", () => {
    const colocados = sinChoques([p("Ministerio", 0, 0), p("Diputación", 100, 100)], sitio);
    expect(colocados.map((punto) => punto.aLaIzquierda)).toEqual([false, true]);
  });

  it("el punto seleccionado conserva su nombre aunque vaya después", () => {
    expect(nombres([p("Ministerio", 0, 0), p("Consejería", 1, 1, true), p("Diputación", 100, 100)])).toEqual([
      "",
      "Consejería",
      "Diputación",
    ]);
  });
});
