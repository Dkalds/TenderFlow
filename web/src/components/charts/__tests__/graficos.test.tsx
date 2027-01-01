import { cloneElement, type ReactElement } from "react";
import { it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { CalidadCompletenessChart } from "@/components/charts/calidad-datos-charts";
import { CompetidoresMapaChart, type PuntoMapaCompetidor } from "@/components/charts/competitors-charts";
import { OrganosMapaChart, type PuntoMapaOrgano } from "@/components/charts/organos-charts";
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
