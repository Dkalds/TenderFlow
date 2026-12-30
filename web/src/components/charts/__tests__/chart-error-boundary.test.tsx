import { it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";

let falla = true;
function Grafico() {
  if (falla) throw new Error("chart blew up");
  return <span>recovered</span>;
}

it("ChartErrorBoundary: avisa del fallo del gráfico y «Reintentar» lo vuelve a pintar", () => {
  // React escribe en la consola el error que captura la frontera.
  vi.spyOn(console, "error").mockImplementation(() => {});
  render(
    <ChartErrorBoundary>
      <Grafico />
    </ChartErrorBoundary>,
  );
  expect(screen.getByRole("alert")).toBeInTheDocument();

  falla = false;
  fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
  expect(screen.getByText("recovered")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  vi.restoreAllMocks();
});
