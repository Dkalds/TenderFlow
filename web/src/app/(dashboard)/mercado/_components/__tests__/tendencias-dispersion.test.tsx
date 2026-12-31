/** La nube de Tendencias: qué pide, qué dibuja y qué declara que se queda fuera. */
import * as React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
// jsdom no mide: sin un tamaño fijo Recharts no dibuja nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
    React.cloneElement(children, { width: 600, height: 300 }),
}));

import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";
import { diaISOEnDias } from "@/lib/utils";
import { TendenciasDispersion } from "../tendencias-dispersion";
import TendenciasView from "../tendencias-view";

const item = (id_externo: string, importe: number | null, estado = "PUB") => ({
  id_externo,
  importe,
  estado,
  titulo: `Título ${id_externo}`,
  fecha_publicacion: "2026-07-10",
});

function montar(ambito: string, contestar: () => unknown) {
  const fetchMock = servir(contestar);
  const vista = render(<TendenciasDispersion />, { wrapper: conAmbito(ambito, crearQueryClientDePrueba()) });
  const parametros = () =>
    Object.fromEntries(new URL(pedidas(fetchMock, "/resumen/timeline")[0].split(" ")[1], "http://x").searchParams);
  return { ...vista, parametros };
}

it("con el ámbito puesto pide esa ventana repartida, y declara la muestra y lo que no puede dibujar", async () => {
  const items = [item("A", 100), item("B", 5000, "ADJ"), item("C", 0), item("D", null)];
  const { container, parametros } = montar("?fecha_desde=2026-07-01&fecha_hasta=2026-07-31&ccaa=Madrid", () => ({
    items,
    muestreado: true,
    total: 29808,
  }));

  expect(await screen.findByText(/Muestra de/)).toHaveTextContent(
    "Muestra de 2 de 29.808 publicaciones, repartida por toda la ventana entre el 1 jul 2026 y el 31 jul 2026",
  );
  expect(screen.getByText(/2 no declaran importe/)).toBeInTheDocument();
  expect(container.querySelectorAll(".recharts-scatter-symbol")).toHaveLength(2);
  expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Publicada", "Adjudicada"]);
  expect(parametros()).toEqual({
    fecha_desde: "2026-07-01",
    fecha_hasta: "2026-07-31",
    ccaa: "Madrid",
    muestra: "true",
  });
});

it("sin fechas en el ámbito mide el último mes, y un punto abre su ficha", async () => {
  const pushState = vi.spyOn(window.history, "pushState");
  const { container, parametros } = montar("", () => ({ items: [item("EXP-1", 100)], muestreado: false, total: 1 }));

  expect(await screen.findByText(/sin recortar/)).toBeInTheDocument();
  expect(parametros()).toEqual({ fecha_desde: diaISOEnDias(-30), muestra: "true" });

  fireEvent.click(container.querySelector(".recharts-scatter-symbol")!);
  expect(String(pushState.mock.calls.at(-1)?.[2])).toContain("ver=EXP-1");
});

it("con solo la fecha de fin mide los 30 días anteriores a ella, no a hoy", async () => {
  const { parametros } = montar("?fecha_hasta=2026-07-31", () => ({ items: [item("A", 100)], total: 1 }));

  expect(await screen.findByText(/sin recortar/)).toHaveTextContent("entre el 1 jul 2026 y el 31 jul 2026");
  expect(parametros()).toEqual({ fecha_desde: "2026-07-01", fecha_hasta: "2026-07-31", muestra: "true" });
});

it("sin ningún importe lo dice, y un fallo se puede reintentar", async () => {
  let falla = true;
  montar("", () => (falla ? respuesta(500, {}) : { items: [item("C", null)], muestreado: false, total: 1 }));

  expect(await screen.findByText("No se pudieron cargar las publicaciones")).toBeInTheDocument();
  falla = false;
  fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
  expect(await screen.findByText("Sin publicaciones con importe en la ventana")).toBeInTheDocument();
});

it("Mercado › Tiempo la dibuja junto a sus series", async () => {
  servir((url) =>
    url.includes("/resumen/timeline")
      ? { items: [item("A", 100), item("B", 5000)], muestreado: false, total: 2 }
      : { series: [], items: [] },
  );
  const { container } = render(<TendenciasView />, { wrapper: conAmbito("?ccaa=Madrid") });

  expect(await screen.findByText(/Las 2 publicaciones/)).toBeInTheDocument();
  expect(screen.getByText("Publicaciones por fecha e importe")).toBeInTheDocument();
  expect(container.querySelectorAll(".recharts-scatter-symbol")).toHaveLength(2);
});
