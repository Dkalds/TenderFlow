/**
 * Cada `?vista=` de la Agenda pinta la suya, y los heredados aterrizan donde vive
 * hoy cada vista. El reenvío a otro espacio conserva el resto de la query —el
 * ámbito— y **sustituye** el `vista` viejo en vez de arrastrarlo.
 */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("../_components/agenda-view", () => ({ default: () => <p>vista pendiente</p> }));
vi.mock("../_components/renovaciones-view", () => ({ default: () => <p>vista renovaciones</p> }));
vi.mock("@/components/pursuits/calendario-suscripcion", () => ({
  CalendarioSuscripcion: () => <button>Calendario</button>,
}));

import MiPipelinePage from "@/app/(dashboard)/mi-pipeline/page";
import { irA, router } from "@/test/navegacion-superficial";

function renderCon(query: string) {
  irA(`/mi-pipeline?${query}`);
  render(<MiPipelinePage />);
}

it.each([
  ["", "vista pendiente", "Pendiente"],
  ["vista=agenda", "vista pendiente", "Pendiente"],
  ["vista=no-existe", "vista pendiente", "Pendiente"],
  ["vista=renovaciones&tecnologia=SAP", "vista renovaciones", "Renovaciones"],
  // Los nombres que tuvieron: la pantalla de plazos y el «Horizonte» de Mi Pipeline.
  ["vista=pipeline", "vista pendiente", "Pendiente"],
  ["vista=horizonte&tecnologia=SAP", "vista renovaciones", "Renovaciones"],
])("«?%s» monta «%s» con su pestaña marcada y no reenvía", async (query, texto, pestana) => {
  renderCon(query);

  expect(await screen.findByText(texto)).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: pestana })).toHaveAttribute("aria-selected", "true");
  expect(router.replace).not.toHaveBeenCalled();
});

it("el calendario suscrito es de lo pendiente, no de los contratos del mercado", async () => {
  renderCon("vista=agenda");
  expect(await screen.findByRole("button", { name: "Calendario" })).toBeInTheDocument();
});

it("Renovaciones no lo enseña", async () => {
  renderCon("vista=renovaciones");
  await screen.findByText("vista renovaciones");
  expect(screen.queryByRole("button", { name: "Calendario" })).toBeNull();
});

it.each([
  ["vista=embudo", "/oportunidades", { vista: ["rendimiento"] }],
  ["vista=cartera", "/oportunidades", { vista: ["cartera"] }],
  ["ccaa=MD&vista=cartera&origen=alerta", "/oportunidades", { vista: ["cartera"], ccaa: ["MD"], origen: ["alerta"] }],
])("«?%s» reenvía a %s sin montar la agenda", (query, pathname, esperada) => {
  renderCon(query);

  expect(screen.queryByText("vista pendiente")).toBeNull();
  expect(router.replace).toHaveBeenCalledTimes(1);
  const [ruta, search] = String(router.replace.mock.calls[0][0]).split("?");
  expect(ruta).toBe(pathname);
  // `getAll`: un `vista` duplicado sería justo el fallo del redirect con `has`.
  const reenviada = new URLSearchParams(search);
  expect(Object.fromEntries([...reenviada.keys()].map((k) => [k, reenviada.getAll(k)]))).toEqual(esperada);
});
