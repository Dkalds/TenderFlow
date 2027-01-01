/** Los repartos y los avisos de debajo del mapa. La tabla de los cortes tiene su propio test. */
import { expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("../company-cortes", () => ({
  CompanyCortes: ({ minimo }: { minimo: number }) => <p>cortes con mínimo {minimo}</p>,
}));

import type { CompanyProfileData } from "../company-profile-types";
import { Cambios, Comunidades, Cortes, Trabajos } from "../company-secciones";
import { PERFIL, reparto } from "./perfil-fixture";

function pintar(cambios: Partial<CompanyProfileData> = {}) {
  const profile = { ...PERFIL, ...cambios };
  render(
    <>
      <Comunidades profile={profile} />
      <Trabajos profile={profile} />
      <Cambios profile={profile} />
      <Cortes profile={profile} />
    </>,
    { wrapper: TooltipProvider },
  );
}

it("lo que la API no trae no sale, y un reparto vacío lo dice", () => {
  pintar();
  expect(screen.getByText("Ninguno de sus contratos dice su comunidad.")).toBeInTheDocument();
  expect(screen.getByText("Ninguno de sus contratos trae su código CPV.")).toBeInTheDocument();
  expect(screen.queryByText(/cortes con mínimo/)).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Cambios relevantes" })).not.toBeInTheDocument();
});

it("los repartos enseñan ocho filas y dicen que hay más, y el CPV va con el nombre de su familia", () => {
  pintar({
    por_cpv: [reparto("72", { codigo: "72" })],
    por_ccaa: Array.from({ length: 9 }, (_, i) => reparto(`Comunidad ${i + 1}`)),
  });
  const trabajos = within(screen.getByRole("list", { name: "Importe por tipo de trabajo" }));
  expect(trabajos.getByText("Servicios TI y consultoría tecnológica")).toBeInTheDocument();
  const comunidades = within(screen.getByRole("list", { name: "Importe por comunidad" }));
  expect(comunidades.getAllByRole("listitem")).toHaveLength(8);
  expect(screen.getByText("Los 8 mayores por importe.")).toBeInTheDocument();
});

it("de los cambios salen los cuatro primeros, y los cortes dicen desde cuántos contratos dan la baja", () => {
  pintar({
    corte_min_n: 8,
    por_tramo_importe: [{ clave: "Menos de 15.000 €", n: 9, baja_media: 0.1, importe_total: 1 }],
    movimientos: ["positive", "warning", "negative", "neutral", "neutral"].map((tone, i) => ({
      kind: "senal",
      title: `Movimiento ${i + 1}`,
      detail: "detalle",
      tone,
    })),
  });
  expect(screen.getByText("cortes con mínimo 8")).toBeInTheDocument();
  expect(screen.getByText("La baja media sale con 8 contratos o más en cada fila.")).toBeInTheDocument();
  const cambios = within(screen.getByRole("region", { name: "Cambios relevantes" }));
  expect(cambios.getAllByRole("listitem")).toHaveLength(4);
  expect(cambios.queryByText("Movimiento 5")).not.toBeInTheDocument();
});
