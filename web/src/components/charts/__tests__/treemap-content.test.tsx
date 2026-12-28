import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { TreemapContent } from "@/components/charts/treemap-content";
import { CHART_SERIES } from "@/lib/chart-colors";

function pintar(props: React.ComponentProps<typeof TreemapContent>) {
  const { container } = render(
    <svg>
      <TreemapContent width={100} height={80} name="Test" value={42} {...props} />
    </svg>,
  );
  const textos = [...container.querySelectorAll("text")].map((t) => t.textContent);
  return { celda: container.querySelector("g"), rect: container.querySelector("rect"), textos };
}

describe("TreemapContent", () => {
  it.each([
    { width: 34, height: 50 },
    { width: 80, height: 21 },
    { width: 10, height: 10 },
  ])("no dibuja una celda de $width×$height", (medidas) => {
    expect(pintar(medidas).celda).toBeNull();
  });

  it.each([0, 2])("pinta la celda con el color de su serie (%i)", (index) => {
    expect(pintar({ index }).rect).toHaveAttribute("fill", CHART_SERIES[index]);
  });

  it("escribe el nombre entero y el importe cuando caben", () => {
    const { textos } = pintar({});
    expect(textos[0]).toBe("Test");
    expect(textos[1]).toContain("€");
  });

  it("recorta el nombre que no cabe", () => {
    // 60 px / (10 px de letra * 0,6) = 10 caracteres
    expect(pintar({ width: 60, name: "NombreDemasiadoLargo" }).textos[0]).toBe("NombreDema…");
  });

  it("no escribe el importe si la celda es baja", () => {
    expect(pintar({ height: 36 }).textos).toEqual(["Test"]);
  });
});
