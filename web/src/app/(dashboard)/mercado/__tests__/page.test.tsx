import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

/**
 * Los `?vista=` de Clusters y Proyectos y módulos, retiradas el 2026-12-28: un
 * marcador o un enlace pegado no pasa por ningún redirect, así que es la página
 * la que tiene que entenderlos. Y que cada `?vista=` vigente pinta la suya: una
 * clave sin vista caería en Tiempo sin avisar.
 */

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

afterEach(cleanup);

describe("MercadoPage", () => {
  // El texto de cada doble es su rótulo de pestaña en minúsculas.
  it.each(SPACE_VIEWS.mercado)("`?vista=$key` pinta su propia vista", async ({ key, label }) => {
    consulta.vista = key;
    render(<MercadoPage />);

    expect(await screen.findByText(`vista ${label.toLowerCase()}`)).toBeInTheDocument();
  });

  it.each([
    ["clusters", "vista tecnologías"],
    ["proyectos", "vista tecnologías en modulos-sap"],
    ["tecnologias", "vista tecnologías"],
  ])("`?vista=%s` abre Tecnologías con su pestaña marcada", async (vista, texto) => {
    consulta.vista = vista;
    render(<MercadoPage />);

    expect(await screen.findByText(texto)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Tecnologías" })).toHaveAttribute("aria-selected", "true");
  });

  it("sin vista, o con una desconocida, abre Tiempo", async () => {
    consulta.vista = "no-existe";
    render(<MercadoPage />);

    expect(await screen.findByText("vista tiempo")).toBeInTheDocument();
  });
});
