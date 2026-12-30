/** F1.6 — el selector de etiquetas de un objeto: lo que sale hacia la API, con la organización activa. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";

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
const stubApi = (etiquetas: unknown[], { fallaCrear = false } = {}) =>
  servir((url, metodo) => {
    if (metodo === "GET") return etiquetas;
    if (/\/etiquetas\/(aplicar|quitar)/.test(url)) return { cambiado: true };
    return fallaCrear ? respuesta(409, { detail: "Ya existe" }) : { id: 9, nombre: "Nueva", color: "#64748b" };
  });

function abrir(aplicadas: (typeof Q4)[] = []) {
  render(<EtiquetasEditor objetoTipo="favorito" objetoId="LIC-1" aplicadas={aplicadas} descripcion="Soporte SAP" />, {
    wrapper: conProveedores(),
  });
  fireEvent.click(screen.getByRole("button", { name: "Etiquetas de Soporte SAP" }));
}

describe("EtiquetasEditor", () => {
  it("diferido, el primer clic lo abre aunque su popover aún no haya llegado", async () => {
    stubApi([Q4]);
    render(<EtiquetasEditorDiferido objetoTipo="cuenta" objetoId="3" aplicadas={[Q4]} descripcion="Soporte SAP" />, {
      wrapper: conProveedores(),
    });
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
      ["POST", "/api/v1/etiquetas/quitar?organization_id=3", { etiqueta_id: 7, ...objeto }],
      ["POST", "/api/v1/etiquetas/aplicar?organization_id=3", { etiqueta_id: 8, ...objeto }],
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
    const aplicada = { etiqueta_id: 9, objeto_tipo: "favorito", objeto_id: "LIC-1" };
    expect(escrituras(fetch)).toEqual([
      ["POST", "/api/v1/etiquetas?organization_id=3", { nombre: "Nueva", color: "#dc2626" }],
      ["POST", "/api/v1/etiquetas/aplicar?organization_id=3", aplicada],
    ]);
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
