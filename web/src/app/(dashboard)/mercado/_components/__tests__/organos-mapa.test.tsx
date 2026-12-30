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

function pintar(organos: [organo: string, count: number, importe: number][]) {
  const puntos = organos.map(([organo, count, importe]) => {
    return { organo, count, importe, medio: importe / count, etiqueta: "", seleccionado: false };
  });
  const medianas = { count: 4, importe: 0 };
  render(
    <OrganosMapa puntos={puntos} medianas={medianas} filtrado={false} isLoading={false} onOrganoClick={() => {}} />,
  );
}

it("no dibuja los órganos sin importe y dice cuántos quedan fuera", () => {
  pintar([
    ["Correos", 96, 72_100_000],
    ["Consorci Sanitari", 2, 0],
    ["Ayuntamiento", 4, 0],
  ]);
  expect(screen.getByText("dibujados: Correos")).toBeInTheDocument();
  expect(screen.getByText("2 órganos sin importe conocido no aparecen en el mapa")).toBeInTheDocument();
});

it("sin órganos fuera, no hay aviso", () => {
  pintar([
    ["Correos", 96, 72_100_000],
    ["SAS", 148, 61_400_000],
  ]);
  expect(screen.queryByText(/no aparece/)).not.toBeInTheDocument();
});
