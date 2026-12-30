/** Los `?vista=` retirados no pasan por ningún redirect: es la página la que tiene que entenderlos. */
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

import MercadoPage from "../page";

it.each([
  ["clusters", "vista tecnologías", "Tecnologías"],
  ["proyectos", "vista tecnologías en modulos-sap", "Tecnologías"],
  ["tecnologias", "vista tecnologías", "Tecnologías"],
  ["no-existe", "vista tiempo", "Tiempo"],
  ["", "vista tiempo", "Tiempo"],
])("`?vista=%s` abre «%s» con su pestaña marcada", async (vista, texto, pestana) => {
  consulta.vista = vista;
  render(<MercadoPage />);

  expect(await screen.findByText(texto)).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: pestana })).toHaveAttribute("aria-selected", "true");
});
