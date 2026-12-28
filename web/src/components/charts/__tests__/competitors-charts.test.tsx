import { describe, it, expect, vi } from "vitest";
import { render } from "@testing-library/react";
import { CompetidoresMapaChart, type PuntoMapaCompetidor } from "@/components/charts/competitors-charts";
import { ladosDe, sinChoques } from "@/components/charts/cuadrantes";

const empresa = (nombre: string): PuntoMapaCompetidor["empresa"] => ({
  nombre,
  count: 12,
  importe: 900_000,
  cuota: 8,
  contratos_por_anio: 3,
  importe_medio: 75_000,
  n_organos: 4,
  pct_top_organo: 40,
  es_agrupacion: false,
});

const punto = (nombre: string, over: Partial<PuntoMapaCompetidor> = {}): PuntoMapaCompetidor => ({
  nombre,
  x: 12,
  y: 75_000,
  cuota: 8,
  etiqueta: nombre,
  seleccionado: false,
  vigilada: false,
  empresa: empresa(nombre),
  ...over,
});

describe("ladosDe", () => {
  // En `ReferenceArea` el lado que falta se va al borde del lienzo. Con `y1`
  // en los de arriba, el tinte y los rótulos «Contratos grandes…» se pintaban
  // por debajo de la mediana: el cuadrante al revés.
  it("un cuadrante de arriba va de su suelo (y2) al borde superior", () => {
    expect(ladosDe("arribaDerecha", 10, 500)).toEqual({ x1: 10, y2: 500 });
    expect(ladosDe("arribaIzquierda", 10, 500)).toEqual({ x2: 10, y2: 500 });
  });

  it("un cuadrante de abajo va de su techo (y1) al borde inferior", () => {
    expect(ladosDe("abajoDerecha", 10, 500)).toEqual({ x1: 10, y1: 500 });
    expect(ladosDe("abajoIzquierda", 10, 500)).toEqual({ x2: 10, y1: 500 });
  });
});

describe("sinChoques", () => {
  const p = (etiqueta: string, x: number, y: number, seleccionado = false) => ({ etiqueta, x, y, seleccionado });
  const nombres = (puntos: ReturnType<typeof p>[]) =>
    sinChoques(puntos, ({ x, y }) => ({ x, y })).map((punto) => punto.etiqueta);

  it("calla el nombre que caería encima de otro y deja los que caben", () => {
    expect(nombres([p("Ministerio", 0, 0), p("Consejería", 1, 1), p("Diputación", 100, 100)])).toEqual([
      "Ministerio",
      "",
      "Diputación",
    ]);
  });

  it("no tapa una burbuja sin nombre: cambia de lado o se calla", () => {
    const sitio = ({ x, y }: { x: number; y: number }) => ({ x, y });
    // La vecina está a la derecha: el nombre pasa a la izquierda.
    const [cambia] = sinChoques([p("Diputación", 50, 50), p("", 60, 50), p("", 0, 0), p("", 100, 100)], sitio);
    expect(cambia).toMatchObject({ etiqueta: "Diputación", aLaIzquierda: true });
    // Hay vecina a los dos lados: se calla.
    const [calla] = sinChoques(
      [p("Diputación", 50, 50), p("", 60, 50), p("", 40, 50), p("", 0, 0), p("", 100, 100)],
      sitio,
    );
    expect(calla.etiqueta).toBe("");
  });

  it("junto al borde derecho pone el nombre a la izquierda", () => {
    const colocados = sinChoques([p("Ministerio", 0, 0), p("Diputación", 100, 100)], ({ x, y }) => ({ x, y }));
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

describe("CompetidoresMapaChart", () => {
  const puntos = [punto("A", { seleccionado: true }), punto("B", { x: 4, y: 20_000, vigilada: true })];

  it("pinta la lente de precio, con su eje logarítmico", () => {
    expect(() =>
      render(
        <CompetidoresMapaChart
          puntos={puntos}
          lente="precio"
          medianaX={8}
          medianaY={47_500}
          onEmpresaClick={vi.fn()}
        />,
      ),
    ).not.toThrow();
  });

  it("pinta la lente de clientes", () => {
    expect(() =>
      render(
        <CompetidoresMapaChart puntos={puntos} lente="clientes" medianaX={3} medianaY={50} onEmpresaClick={vi.fn()} />,
      ),
    ).not.toThrow();
  });

  it("sin medianas no parte el plano, pero dibuja los puntos", () => {
    expect(() =>
      render(
        <CompetidoresMapaChart
          puntos={[punto("A")]}
          lente="precio"
          medianaX={null}
          medianaY={null}
          onEmpresaClick={vi.fn()}
        />,
      ),
    ).not.toThrow();
  });

  it("no revienta sin puntos", () => {
    expect(() =>
      render(
        <CompetidoresMapaChart puntos={[]} lente="precio" medianaX={null} medianaY={null} onEmpresaClick={vi.fn()} />,
      ),
    ).not.toThrow();
  });
});
