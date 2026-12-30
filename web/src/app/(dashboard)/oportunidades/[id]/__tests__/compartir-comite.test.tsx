/**
 * El enlace público del dossier: lo que saca datos de una oportunidad fuera del
 * equipo. Se fija que crear y revocar llegan a la API con su organización y su
 * enlace, y que la URL se enseña la única vez que existe.
 *
 * La API va doblada en `fetch` y los hooks son los de verdad.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { EnlaceCompartido } from "@/hooks/use-enlaces-compartidos";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { CompartirComite } from "../_components/compartir-comite";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock("@/hooks/use-organization", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-organization")>();
  return { ...actual, useActiveOrganizationId: () => 7 };
});

const RUTA = "/api/v1/pursuits/12/enlaces-compartidos";

function enlace(id: number, etiqueta: string | null, activo = true): EnlaceCompartido {
  return {
    id,
    pursuit_id: 12,
    etiqueta,
    activo,
    created_at: "2026-12-01T10:00:00Z",
    expires_at: "2026-12-08T10:00:00Z",
    revoked_at: null,
  };
}

function montar(iniciales: EnlaceCompartido[] = []) {
  let items = iniciales;
  const fetchMock = vi.fn((...call: unknown[]) => {
    const metodo = callMethod(call);
    if (metodo === "POST") {
      return Promise.resolve(jsonResponse({ ...enlace(30, "Comité jueves"), token: "abc", path: "/compartido/abc" }));
    }
    if (metodo === "DELETE") {
      const id = Number(/enlaces-compartidos\/(\d+)/.exec(callUrl(call))?.[1]);
      items = items.map((item) => (item.id === id ? { ...item, activo: false } : item));
      return Promise.resolve(new Response(null, { status: 204 }));
    }
    return Promise.resolve(jsonResponse({ items }));
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <CompartirComite pursuitId={12} />
    </QueryClientProvider>,
  );
  return (metodo: string) => fetchMock.mock.calls.filter((call) => callMethod(call) === metodo);
}

const abrir = () => fireEvent.click(screen.getByRole("button", { name: "Compartir dossier" }));

afterEach(() => vi.unstubAllGlobals());

describe("CompartirComite", () => {
  it("no pide los enlaces hasta abrirlo, y los pide de su organización", async () => {
    const llamadas = montar([enlace(20, "Socio UTE")]);
    expect(llamadas("GET")).toHaveLength(0);

    abrir();
    await screen.findByText("Socio UTE");
    expect(llamadas("GET").map(callUrl)).toEqual([`${RUTA}?organization_id=7`]);
  });

  it("crea el enlace con siete días de validez y enseña su URL completa una vez", async () => {
    const llamadas = montar();
    abrir();
    fireEvent.change(screen.getByPlaceholderText(/Etiqueta opcional/), { target: { value: " Comité jueves " } });
    fireEvent.click(screen.getByRole("button", { name: "Crear" }));

    expect(await screen.findByText(`${window.location.origin}/compartido/abc`)).toBeInTheDocument();
    expect(screen.getByText("Cópialo ahora (no se vuelve a mostrar):")).toBeInTheDocument();
    expect(llamadas("POST").map(callUrl)).toEqual([`${RUTA}?organization_id=7`]);
    expect(JSON.parse((llamadas("POST")[0][1] as RequestInit).body as string)).toEqual({
      etiqueta: "Comité jueves",
      dias_validez: 7,
    });
  });

  it("solo lista los enlaces que siguen abiertos", async () => {
    montar([enlace(20, "Socio UTE"), enlace(21, "Caducado", false), enlace(22, null)]);
    abrir();

    await screen.findByText("Socio UTE");
    expect(screen.getByText("Enlace #22")).toBeInTheDocument();
    expect(screen.queryByText("Caducado")).not.toBeInTheDocument();
  });

  it("revocar apaga ese enlace y no otro, y la lista se vuelve a pedir", async () => {
    const llamadas = montar([enlace(20, "Socio UTE"), enlace(21, "Dirección")]);
    abrir();
    fireEvent.click(await screen.findByRole("button", { name: "Revocar Dirección" }));

    await waitFor(() => expect(screen.queryByText("Dirección")).not.toBeInTheDocument());
    expect(screen.getByText("Socio UTE")).toBeInTheDocument();
    expect(llamadas("DELETE").map(callUrl)).toEqual([`${RUTA}/21?organization_id=7`]);
  });
});
