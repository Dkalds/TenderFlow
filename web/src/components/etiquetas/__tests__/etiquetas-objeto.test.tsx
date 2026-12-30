/**
 * F1.6 — el selector de etiquetas de un objeto: poner, quitar, crear y el tope
 * de treinta. Se mira lo que sale hacia la API, con la organización activa: sin
 * ella el backend resolvería la personal, donde el equipo no tiene ninguna.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { crearQueryClientDePrueba } from "@/test/query-client";

const { toastError } = vi.hoisted(() => ({ toastError: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { error: toastError } }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 3,
}));

import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { EtiquetasEditor } from "@/components/etiquetas/etiquetas-objeto";

const Q4 = { id: 7, nombre: "Q4", color: "#2563eb" };
const URGENTE = { id: 8, nombre: "Urgente", color: "#dc2626" };

/** API doblada: la lista y las escrituras. `fallaCrear` simula el 409 del servidor. */
function stubApi(etiquetas: unknown[], { fallaCrear = false } = {}) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = callUrl([input, init]);
    if (callMethod([input, init]) === "GET") return jsonResponse(etiquetas);
    if (/\/etiquetas\/(aplicar|quitar)/.test(url)) return jsonResponse({ cambiado: true });
    if (fallaCrear) return jsonResponse({ detail: "Ya existe" }, 409);
    return jsonResponse({ id: 9, nombre: "Nueva", color: "#64748b" });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** Escrituras que salieron: ruta y cuerpo. */
function escrituras(fn: ReturnType<typeof stubApi>) {
  return fn.mock.calls
    .filter((llamada) => callMethod(llamada) !== "GET")
    .map((llamada) => ({ url: callUrl(llamada), cuerpo: JSON.parse(String(llamada[1]?.body)) as unknown }));
}

function abrir(aplicadas: (typeof Q4)[] = []) {
  render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <EtiquetasEditor objetoTipo="favorito" objetoId="LIC-1" aplicadas={aplicadas} descripcion="Soporte SAP" />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Etiquetas de Soporte SAP" }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  toastError.mockClear();
});

describe("EtiquetasEditor", () => {
  it("diferido, el primer clic lo abre aunque su popover aún no haya llegado", async () => {
    stubApi([Q4]);
    render(
      <QueryClientProvider client={crearQueryClientDePrueba()}>
        <EtiquetasEditorDiferido objetoTipo="cuenta" objetoId="3" aplicadas={[Q4]} descripcion="Soporte SAP" />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Etiquetas de Soporte SAP" }));
    expect(await screen.findByRole("checkbox", { name: "Q4" })).toBeChecked();
  });

  it("marca las aplicadas; pulsar una la quita y pulsar otra la pone", async () => {
    const fetch = stubApi([Q4, URGENTE]);
    abrir([Q4]);

    const q4 = await screen.findByRole("checkbox", { name: "Q4" });
    expect(q4).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Urgente" })).not.toBeChecked();

    fireEvent.click(q4);
    await waitFor(() => expect(escrituras(fetch)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Urgente" })).toBeEnabled());
    fireEvent.click(screen.getByRole("checkbox", { name: "Urgente" }));

    await waitFor(() => expect(escrituras(fetch)).toHaveLength(2));
    const objeto = { objeto_tipo: "favorito", objeto_id: "LIC-1" };
    expect(escrituras(fetch)).toEqual([
      { url: "/api/v1/etiquetas/quitar?organization_id=3", cuerpo: { etiqueta_id: 7, ...objeto } },
      { url: "/api/v1/etiquetas/aplicar?organization_id=3", cuerpo: { etiqueta_id: 8, ...objeto } },
    ]);
  });

  it("crear manda el nombre sin espacios sobrantes y el color elegido, y la aplica", async () => {
    const fetch = stubApi([]);
    abrir();
    expect(await screen.findByText(/aún no tiene etiquetas/)).toBeInTheDocument();

    const crear = screen.getByRole("button", { name: "Crear y aplicar" });
    const campo = screen.getByLabelText("Nueva etiqueta");
    fireEvent.change(campo, { target: { value: "   " } });
    expect(crear).toBeDisabled();

    fireEvent.change(campo, { target: { value: "  Nueva " } });
    fireEvent.click(screen.getByRole("radio", { name: "Color #dc2626" }));
    expect(screen.getByRole("radio", { name: "Color #dc2626" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(crear);

    await waitFor(() => expect(escrituras(fetch)).toHaveLength(2));
    expect(escrituras(fetch)[0]).toEqual({
      url: "/api/v1/etiquetas?organization_id=3",
      cuerpo: { nombre: "Nueva", color: "#dc2626" },
    });
    expect(escrituras(fetch)[1]).toEqual({
      url: "/api/v1/etiquetas/aplicar?organization_id=3",
      cuerpo: { etiqueta_id: 9, objeto_tipo: "favorito", objeto_id: "LIC-1" },
    });
    expect(campo).toHaveValue("");
  });

  it("si crear falla avisa, conserva lo escrito y no aplica nada", async () => {
    const fetch = stubApi([], { fallaCrear: true });
    abrir();
    const campo = await screen.findByLabelText("Nueva etiqueta");
    fireEvent.change(campo, { target: { value: "Q4" } });
    fireEvent.click(screen.getByRole("button", { name: "Crear y aplicar" }));

    await waitFor(() => expect(toastError).toHaveBeenCalledOnce());
    expect(campo).toHaveValue("Q4");
    expect(escrituras(fetch)).toHaveLength(1);
  });

  it("con treinta etiquetas no deja crear otra y explica por qué", async () => {
    stubApi(Array.from({ length: 30 }, (_, i) => ({ id: i + 1, nombre: `E${i + 1}`, color: "#64748b" })));
    abrir();
    expect(await screen.findByText(/tiene 30 etiquetas, el máximo/)).toBeInTheDocument();
    expect(screen.getByLabelText("Nueva etiqueta")).toBeDisabled();
  });
});
