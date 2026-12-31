/** El rótulo del eje de bajas del mapa dice dónde empieza el eje que se dibuja. */
import { cloneElement, type ReactElement } from "react";
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { CompetidoresMapaChart } from "@/components/charts/competitors-charts";
import { ACME } from "./competidores-fixtures";

// Sin medidas en el DOM de pruebas, Recharts no dibuja nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: ReactElement<{ width: number; height: number }> }) =>
    cloneElement(children, { width: 600, height: 340 }),
}));

const COLETILLA = "Baja media (el eje no empieza en 0)";

it.each([
  ["la más baja está cerca de 0: el eje arranca ahí y no lo desmiente", [2, 15], "Baja media"],
  ["todas lejos de 0: el eje arranca más allá y lo avisa", [12, 16], COLETILLA],
  ["una baja negativa conserva su sitio", [-3, 15], COLETILLA],
])("%s", (_caso, bajas, rotulo) => {
  const puntos = bajas.map((x, i) => ({
    nombre: `Empresa ${i}`,
    x,
    y: 75_000,
    cuota: 8,
    etiqueta: "",
    seleccionado: false,
    vigilada: false,
    empresa: ACME,
  }));
  render(
    <CompetidoresMapaChart puntos={puntos} lente="precio" medianaX={null} medianaY={null} onEmpresaClick={() => {}} />,
  );
  expect(screen.getByText(/^Baja media/)).toHaveTextContent(rotulo);
  if (rotulo !== COLETILLA) expect(screen.queryByText(COLETILLA)).toBeNull();
});
