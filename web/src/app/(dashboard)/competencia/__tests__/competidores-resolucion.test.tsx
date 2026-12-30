/** El aviso de cobertura del maestro en la pantalla de las cuotas, con el umbral compartido con Empresas. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ fetchWithAuth }));

import { empresasKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { CompetidoresResolucion } from "../_components/competidores-resolucion";

afterEach(() => {
  fetchWithAuth.mockReset();
});

describe("CompetidoresResolucion", () => {
  it("por debajo del umbral avisa de las cuotas y lleva a la cola de revisión", async () => {
    fetchWithAuth.mockResolvedValue({ pct_importe: 91.8 });
    render(<CompetidoresResolucion />, { wrapper: conProveedores() });

    const aviso = await screen.findByRole("note");
    expect(aviso).toHaveTextContent("Cuotas aproximadas");
    expect(aviso).toHaveTextContent("Solo el 91,8% del importe adjudicado");
    expect(aviso).toHaveTextContent("el umbral es el 95%");
    expect(screen.getByRole("link", { name: "Revisar coincidencias" })).toHaveAttribute(
      "href",
      "/competencia?vista=revision",
    );
    expect(fetchWithAuth).toHaveBeenCalledWith("/api/v1/empresas/stats");
  });

  it.each([
    ["en el umbral no dice nada", "success", async () => ({ pct_importe: 95 })],
    ["si la cobertura no llega, no inventa un aviso", "error", () => Promise.reject(new Error("503"))],
  ])("%s", async (_, estado, respuesta) => {
    fetchWithAuth.mockImplementation(respuesta);
    const client = crearQueryClientDePrueba();
    render(<CompetidoresResolucion />, { wrapper: conProveedores(client) });

    await waitFor(() => expect(client.getQueryState(empresasKeys.stats)?.status).toBe(estado));
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("si el dato llegó antes de hidratar, casa con el HTML vacío del servidor y luego avisa", async () => {
    const arbol = (client: QueryClient) => {
      const Proveedores = conProveedores(client);
      return (
        <Proveedores>
          <CompetidoresResolucion />
        </Proveedores>
      );
    };
    const contenedor = document.createElement("div");
    document.body.append(contenedor);
    contenedor.innerHTML = renderToString(arbol(new QueryClient()));
    const conDato = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    conDato.setQueryData(empresasKeys.stats, { pct_importe: 91.8 });
    const alRecuperar = vi.fn();

    const raiz = await act(async () => hydrateRoot(contenedor, arbol(conDato), { onRecoverableError: alRecuperar }));

    expect(alRecuperar).not.toHaveBeenCalled();
    expect(screen.getByRole("note")).toHaveTextContent("Cuotas aproximadas");
    await act(async () => raiz.unmount());
    contenedor.remove();
  });
});
