/** Pestaña «Identidad» del dossier: el maestro de cada identidad que suma. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));

import { ApiError } from "@/lib/api-client";
import { CompanyIdentidad } from "../company-identidad";

type Detalle = Schemas["EmpresaDetail"];

function detalle(empresa_id: number, nombre_canonico: string, parcial: Partial<Detalle> = {}): Detalle {
  const vacio = { nif_canonico: null, es_pyme: null, grupo: null, created_at: null, updated_at: null };
  const listas = { aliases: [], ute_miembros: [], participa_en_utes: [] };
  return { empresa_id, nombre_canonico, es_ute: 0, ...vacio, ...listas, ...parcial };
}

function alias(n: number, nif_variante: string): Detalle["aliases"] {
  const base = { nif_variante, fuente: "placsp", confianza: null };
  return Array.from({ length: n }, (_, i) => ({ ...base, alias_normalizado: `alias ${i}` }));
}

function renderIdentidad(porId: Record<number, Detalle | Error>) {
  fetchWithAuth.mockImplementation(async (url: string) => {
    const respuesta = porId[Number(url.split("/").at(-1))];
    if (respuesta instanceof Error) throw respuesta;
    return respuesta;
  });
  render(<CompanyIdentidad empresaIds={Object.keys(porId).map(Number)} />, { wrapper: conProveedores() });
}

afterEach(() => {
  fetchWithAuth.mockReset();
});

describe("CompanyIdentidad", () => {
  it("enseña el maestro de la empresa: NIF, alias, UTE y el enlace al maestro", async () => {
    renderIdentidad({
      7: detalle(7, "Ejemplo Digital", {
        nif_canonico: "NIF-7",
        grupo: "Ejemplo",
        aliases: [...alias(13, "NIF-7"), ...alias(1, "NIF-7B")],
        participa_en_utes: [{ empresa_id: 30, nombre_canonico: "UTE Ejemplo-Norte" }],
      }),
    });

    expect(await screen.findByRole("heading", { name: "Ejemplo Digital" })).toBeInTheDocument();
    expect(screen.getByText("NIF-7")).toBeInTheDocument();
    // El NIF de fuente distinto del canónico es lo que explica una agrupación.
    expect(screen.getByText("NIF-7B")).toBeInTheDocument();
    expect(screen.getByText("Grupo")).toBeInTheDocument();
    // Doce a la vista y el resto contado, no escondido sin decirlo.
    const rotuloAlias = screen.getByRole("heading", { name: "Alias vistos en fuente" });
    expect(within(rotuloAlias.parentElement!).getByText("14")).toBeInTheDocument();
    expect(screen.getByText("+2 más")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "UTE Ejemplo-Norte" })).toHaveAttribute("href", "/competencia/empresa/30");
    expect(screen.getByRole("link", { name: "Ver en el maestro" })).toHaveAttribute(
      "href",
      "/competencia?vista=empresas&q=NIF-7",
    );
    // Una sola identidad no necesita explicar ninguna suma.
    expect(screen.queryByText(/identidades del maestro/)).not.toBeInTheDocument();
  });

  it("una ficha agrupada dice cuántas identidades suma y enseña cada una", async () => {
    renderIdentidad({ 7: detalle(7, "Ejemplo Digital"), 8: detalle(8, "Ejemplo Digital Sociedad Limitada") });

    expect(await screen.findByRole("heading", { name: "Ejemplo Digital Sociedad Limitada" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ejemplo Digital" })).toBeInTheDocument();
    expect(screen.getByText(/suma 2 identidades del maestro/)).toBeInTheDocument();
    // Sin NIF, el maestro se busca por nombre.
    expect(screen.getAllByRole("link", { name: "Ver en el maestro" })[0]).toHaveAttribute(
      "href",
      "/competencia?vista=empresas&q=Ejemplo%20Digital",
    );
  });

  it("el fallo de una identidad es suyo: las demás se siguen viendo", async () => {
    renderIdentidad({
      7: detalle(7, "Ejemplo Digital"),
      8: new ApiError(404, "Not Found", undefined, "GET /api/v1/empresas/8"),
    });

    expect(await screen.findByRole("heading", { name: "Ejemplo Digital" })).toBeInTheDocument();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo cargar esta identidad");
    // Mensaje humano a la vista; la ruta, sólo en el detalle plegado.
    expect(alerta).toHaveTextContent("No existe o ya no está disponible.");
    expect(screen.getByText(/404 · GET \/api\/v1\/empresas\/8/).closest("details")).not.toBeNull();
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });
});
