import * as React from "react";
import { describe, it, expect, vi } from "vitest";
import { render } from "@testing-library/react";

import { TecnologiasEvolutionChart } from "@/components/charts/tecnologias-charts";

// `ResponsiveContainer` mide 0×0 en jsdom y no pintaría nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
    React.cloneElement(children, { width: 600, height: 340 }),
}));

const DATA = [
  { mes: "2026-01", Otras: 9, IA: 5, Cloud: 3 },
  { mes: "2026-02", Otras: 7, IA: 8, Cloud: 6 },
];

describe("TecnologiasEvolutionChart", () => {
  it.each(["count", "importe"] as const)("con %s, la leyenda sigue el orden recibido y «Otras» cierra", (metrica) => {
    const { container } = render(
      <TecnologiasEvolutionChart data={DATA} techs={["Otras", "IA", "Cloud"]} trendMetric={metrica} />,
    );
    const leyenda = [...container.querySelectorAll(".recharts-legend-item-text")].map((n) => n.textContent);
    expect(leyenda).toEqual(["IA", "Cloud", "Otras"]);
    expect(container.querySelectorAll(".recharts-area-area")).toHaveLength(3);
  });
});
