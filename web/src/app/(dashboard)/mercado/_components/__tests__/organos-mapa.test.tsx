/** Los ejes del mapa son logarítmicos: un órgano sin importe no se puede dibujar, y se dice cuántos faltan. */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { PuntoMapaOrgano } from "@/components/charts/organos-charts";
import { OrganosMapa } from "../organos-mapa";

vi.mock("next/dynamic", () => ({
  default: () =>
    function GraficoFalso({ puntos }: { puntos: PuntoMapaOrgano[] }) {
      return <p>dibujados: {puntos.map((p) => p.organo).join(", ")}</p>;
    },
}));

function pintar(
  medianas: { count: number; importe: number },
  organos: [organo: string, count: number, importe: number][],
) {
  const puntos = organos.map(([organo, count, importe]) => {
    return { organo, count, importe, medio: importe / count, etiqueta: "", seleccionado: false };
  });
  render(
    <OrganosMapa puntos={puntos} medianas={medianas} filtrado={false} isLoading={false} onOrganoClick={() => {}} />,
  );
}

it("no dibuja los órganos sin importe y dice cuántos quedan fuera", () => {
  pintar({ count: 4, importe: 0 }, [
    ["Correos", 96, 72_100_000],
    ["Consorci Sanitari", 2, 0],
    ["Ayuntamiento", 4, 0],
  ]);
  expect(screen.getByText("dibujados: Correos")).toBeInTheDocument();
  expect(screen.getByText("2 órganos sin importe conocido no aparecen en el mapa")).toBeInTheDocument();
  // Con la mediana de importe a 0 el gráfico no pinta cuadrantes: la leyenda tampoco los explica.
  expect(screen.queryByText(/Grandes compradores/)).not.toBeInTheDocument();
});

it("sin órganos fuera, no hay aviso", () => {
  pintar({ count: 122, importe: 66_750_000 }, [
    ["Correos", 96, 72_100_000],
    ["SAS", 148, 61_400_000],
  ]);
  expect(screen.queryByText(/no aparece/)).not.toBeInTheDocument();
  expect(screen.getByText(/Grandes compradores/)).toBeInTheDocument();
});
