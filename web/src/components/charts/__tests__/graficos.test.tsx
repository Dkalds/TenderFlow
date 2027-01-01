import { cloneElement, type ReactElement } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { CalendarioDowChart, CalendarioMonthlyChart } from "@/components/charts/calendario-charts";
import { CalidadCompletenessChart } from "@/components/charts/calidad-datos-charts";
import { CompetidoresMapaChart, type PuntoMapaCompetidor } from "@/components/charts/competitors-charts";
import { OrganosMapaChart, type PuntoMapaOrgano } from "@/components/charts/organos-charts";
import { TecnologiasEvolutionChart } from "@/components/charts/tecnologias-charts";
import { WaterfallChart } from "@/components/charts/waterfall-chart";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";

// jsdom no mide: sin un tamaño fijo Recharts no dibuja nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: ReactElement<{ width: number; height: number }> }) =>
    cloneElement(children, { width: 600, height: 340 }),
}));

const nada = () => {};
type Medianas = [number, number] | [null, null];

function competidor(nombre: string, over: Partial<PuntoMapaCompetidor> = {}): PuntoMapaCompetidor {
  const punto = { nombre, x: 12, y: 75_000, cuota: 8, etiqueta: nombre, seleccionado: false, vigilada: false };
  const empresa = { nombre, count: 12, importe: 900_000, cuota: 8, contratos_por_anio: 3, importe_medio: 75_000 };
  const resto = { comparables: 5, n_organos: 4, pct_top_organo: 40, es_agrupacion: false };
  return { ...punto, empresa: { ...empresa, ...resto }, ...over };
}
const COMPETIDORES = [
  competidor("A", { seleccionado: true }),
  competidor("B", { x: 4, y: 20_000, vigilada: true }),
  competidor("C", { x: 6 }),
];
const mapaCompetidores = (lente: "precio" | "clientes", [x, y]: Medianas, puntos = COMPETIDORES) => (
  <CompetidoresMapaChart puntos={puntos} lente={lente} medianaX={x} medianaY={y} onEmpresaClick={nada} />
);

function organo(nombre: string, count: number, over: Partial<PuntoMapaOrgano> = {}): PuntoMapaOrgano {
  return { organo: nombre, count, importe: 61_400_000, etiqueta: "", seguido: false, seleccionado: false, ...over };
}
const ORGANOS = [
  organo("Servicio Andaluz de Salud", 148, { seleccionado: true, etiqueta: "SAS" }),
  organo("Aena", 90, { seguido: true }),
  organo("Consorci Sanitari", 2),
];
const mapaOrganos = ([x, y]: Medianas) => (
  <OrganosMapaChart puntos={ORGANOS} medianaCount={x} medianaImporte={y} onOrganoClick={nada} />
);

// Los tres tramos de color: >= 90, >= 70 y el resto.
const COMPLETITUD = [95, 78, 42].map((pct) => ({ columna: `columna ${pct}`, pct }));

const GRAFICOS: Record<string, ReactElement> = {
  "calendario por mes": <CalendarioMonthlyChart data={[{ mes: "2024-01", count: 12, importe: 100_000 }]} />,
  "calendario por día": <CalendarioDowChart data={[{ dia: "Lun", promedio: 4.5 }]} />,
  completitud: <CalidadCompletenessChart data={COMPLETITUD} />,
  "completitud sin datos": <CalidadCompletenessChart data={[]} />,
  "competidores por precio, con su eje logarítmico": mapaCompetidores("precio", [8, 47_500]),
  "competidores por clientes": mapaCompetidores("clientes", [3, 50]),
  "un competidor solo, sin medianas": mapaCompetidores("precio", [null, null], [competidor("A")]),
  "competidores sin puntos": mapaCompetidores("precio", [null, null], []),
  "mapa de órganos con medianas": mapaOrganos([96, 61_400_000]),
  "mapa de órganos sin medianas": mapaOrganos([null, null]),
};

it.each(Object.entries(GRAFICOS))("%s: se pinta sin caer en su frontera de error", (_nombre, grafico) => {
  render(grafico);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("en el mapa de órganos, los seguidos tapan al resto y el elegido a todos", () => {
  const { container } = render(mapaOrganos([90, 61_400_000]));
  const colores = [...container.querySelectorAll(".recharts-scatter-symbol path")].map((p) => p.getAttribute("fill"));
  expect(colores).toEqual([SERIE_RESTO, SERIE_PRINCIPAL, "hsl(var(--foreground))"]);
});

describe("TecnologiasEvolutionChart", () => {
  const data = [
    { mes: "2026-01", Otras: 9, IA: 5, Cloud: 3 },
    { mes: "2026-02", Otras: 7, IA: 8, Cloud: 6 },
  ];

  it.each(["count", "importe"] as const)("con %s, la leyenda sigue el orden recibido y «Otras» cierra", (metrica) => {
    const { container } = render(
      <TecnologiasEvolutionChart data={data} techs={["Otras", "IA", "Cloud"]} trendMetric={metrica} />,
    );
    const leyenda = [...container.querySelectorAll(".recharts-legend-item-text")].map((n) => n.textContent);
    expect(leyenda).toEqual(["IA", "Cloud", "Otras"]);
    expect(container.querySelectorAll(".recharts-area-area")).toHaveLength(3);
  });
});

describe("WaterfallChart", () => {
  it("shows an empty-state message when data is empty", () => {
    render(<WaterfallChart data={[]} aria-label="Variación" />);
    expect(screen.getByRole("status")).toHaveTextContent("No hay meses que comparar");
  });

  it("renders an accessible chart container when data is provided", () => {
    const data = [
      { period: "2023", delta: 100, cumulative: 100 },
      { period: "2024", delta: -30, cumulative: 70 },
    ];
    render(<WaterfallChart data={data} aria-label="Variación" />);
    expect(screen.getByRole("img", { name: "Variación" })).toBeInTheDocument();
  });
});
