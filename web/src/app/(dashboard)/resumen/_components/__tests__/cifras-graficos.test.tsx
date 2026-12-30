import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { posicionEnReloj, Proporcion, PuntosUnidad, RelojCierre, TOPE_PUNTOS } from "../cifras-graficos";

describe("PuntosUnidad", () => {
  function pintar(n: number) {
    const { container } = render(<PuntosUnidad n={n} />);
    return { container, cuadrados: container.querySelectorAll(".h-2.w-2") };
  }

  it("pinta un cuadrado por elemento contado y, pasado el tope, dice el resto en texto", () => {
    expect(pintar(3).cuadrados).toHaveLength(3);

    const { container, cuadrados } = pintar(TOPE_PUNTOS + 7);
    expect(cuadrados).toHaveLength(TOPE_PUNTOS);
    expect(container).toHaveTextContent("+7");
  });

  it("con cero deja el carril en vez de desaparecer, y es decorativo", () => {
    const { container, cuadrados } = pintar(0);
    expect(cuadrados).toHaveLength(0);
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
    expect(container.firstElementChild?.childElementCount).toBe(1);
  });
});

describe("RelojCierre", () => {
  it("coloca cada plazo sobre las 48 horas y acota lo que se sale", () => {
    expect([0, 12, 48, 60].map(posicionEnReloj)).toEqual([0, 25, 100, 100]);
  });

  it("un punto por expediente, rojo en las últimas 24 horas", () => {
    const { container } = render(<RelojCierre horas={[3, 20, 30]} />);
    const puntos = [...container.querySelectorAll("circle")];
    expect(puntos.map((punto) => punto.getAttribute("cx"))).toEqual(["6.25%", "41.66666666666667%", "62.5%"]);
    expect(puntos.map((punto) => punto.classList.contains("fill-destructive"))).toEqual([true, true, false]);
  });
});

// Una parte diminuta no se redondea a cero; una nula sí es cero.
it.each([
  [28250, 124760, "22,6% del ámbito"],
  [12, 42100, "<0,1% del ámbito"],
  [0, 100, "0,0% del ámbito"],
])("Proporcion escribe %i de %i como «%s» junto a la barra", (parte, total, texto) => {
  const { container } = render(<Proporcion parte={parte} total={total} de="del ámbito" />);
  expect(container).toHaveTextContent(texto);
  expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
});
