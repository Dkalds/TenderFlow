import * as React from "react";
import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { BarrasRanking } from "@/components/charts/barras-ranking";

// `ResponsiveContainer` mide 0×0 en jsdom y no pintaría nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
    React.cloneElement(children, { width: 600, height: 300 }),
}));

const DATA = [
  { ccaa: "Madrid", importe: 400 },
  { ccaa: "Galicia", importe: 100 },
];

describe("BarrasRanking", () => {
  it("escribe la cifra de cada barra y al pulsar una devuelve su categoría", async () => {
    // Recharts pone los rótulos al terminar la animación: con movimiento reducido no hay que esperarla.
    vi.spyOn(window, "matchMedia").mockImplementation(
      (media) =>
        ({
          matches: media.includes("reduce"),
          media,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    );
    const onSelect = vi.fn();
    const { container } = render(
      <BarrasRanking
        data={DATA}
        categoria="ccaa"
        valor="importe"
        serie="Importe"
        formato={(v) => `${v} €`}
        onSelect={onSelect}
      />,
    );
    expect(await screen.findByText("400 €")).toBeInTheDocument();
    expect(screen.getByText("100 €")).toBeInTheDocument();

    fireEvent.click(container.querySelectorAll(".recharts-bar-rectangle")[1]!);
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("Galicia");
  });

  it("no recorta por letras un nombre que cabe en sus dos líneas", () => {
    const nombre = "Demo Sistemas y Soluciones de España S.L.U.";
    const { container } = render(
      <BarrasRanking data={[{ n: nombre, v: 1 }]} categoria="n" valor="v" serie="V" formato={String} />,
    );
    const lineas = [...container.querySelectorAll(".recharts-cartesian-axis-tick-value tspan")];
    expect(lineas.map((l) => l.textContent).join(" ")).toBe(nombre);
  });
});
