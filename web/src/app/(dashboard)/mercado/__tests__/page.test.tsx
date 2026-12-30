/**
 * Cada `?vista=` pinta la suya: una clave sin vista caería en Tiempo sin avisar. Los
 * retirados no pasan por ningún redirect: es la página la que tiene que entenderlos.
 */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const consulta = vi.hoisted(() => ({ vista: "" }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(consulta.vista ? { vista: consulta.vista } : {}),
}));
vi.mock("../_components/tendencias-view", () => ({ default: () => <p>vista tiempo</p> }));
vi.mock("../_components/tecnologias-view", () => ({
  default: ({ ancla }: { ancla?: string }) => <p>vista tecnologías{ancla ? ` en ${ancla}` : ""}</p>,
}));
vi.mock("../_components/tendencias-cpv-view", () => ({ default: () => <p>vista cpv</p> }));
vi.mock("../_components/calendario-view", () => ({ default: () => <p>vista calendario</p> }));
vi.mock("../_components/geografia-view", () => ({ default: () => <p>vista geografía</p> }));
vi.mock("../_components/organos-view", () => ({ default: () => <p>vista órganos</p> }));
vi.mock("../_components/renovaciones-view", () => ({ default: () => <p>vista renovaciones</p> }));

import { SPACE_VIEWS } from "@/lib/space-views";
import MercadoPage from "../page";

it.each([
  // El texto de cada doble es su rótulo de pestaña en minúsculas.
  ...SPACE_VIEWS.mercado.map(({ key, label }) => [key, `vista ${label.toLowerCase()}`, label]),
  ["clusters", "vista tecnologías", "Tecnologías"],
  ["proyectos", "vista tecnologías en modulos-sap", "Tecnologías"],
  ["no-existe", "vista tiempo", "Tiempo"],
  ["", "vista tiempo", "Tiempo"],
])("`?vista=%s` abre «%s» con su pestaña marcada", async (vista, texto, pestana) => {
  consulta.vista = vista;
  render(<MercadoPage />);

  expect(await screen.findByText(texto)).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: pestana })).toHaveAttribute("aria-selected", "true");
});
