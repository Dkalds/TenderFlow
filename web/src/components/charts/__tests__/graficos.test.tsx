import { cloneElement, type ReactElement } from "react";
import { it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { CalidadCompletenessChart } from "@/components/charts/calidad-datos-charts";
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

it("en el mapa de órganos, el punto dice cuántos tiene debajo con las mismas cifras", () => {
  const iguales = ["RTVE", "Renfe", "Adif"].map((nombre) => organo(nombre, 1));
  const { container } = render(
    <OrganosMapaChart
      puntos={[ORGANOS[0], ...iguales]}
      medianaCount={null}
      medianaImporte={null}
      onOrganoClick={nada}
    />,
  );
  fireEvent.mouseEnter(container.querySelector(".recharts-scatter-symbol")!);
  expect(screen.getByText(/^1 licitación, 61\.400\.000/)).toBeInTheDocument();
  expect(screen.getByText("y 2 más con las mismas cifras")).toBeInTheDocument();
});
