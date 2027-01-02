/**
 * El enlace público del dossier (CU-40): lo que saca datos de una oportunidad fuera del
 * equipo. Se fija que crear y revocar llegan a la API con su organización y su
 * enlace, y que la URL se enseña la única vez que existe.
 *
 * La API va doblada en `fetch` y los hooks son los de verdad.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { EnlaceCompartido } from "@/hooks/use-enlaces-compartidos";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";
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
  const api = servir((url, metodo) => {
    if (metodo === "POST") return { ...enlace(30, "Comité jueves"), token: "abc", path: "/compartido/abc" };
    if (metodo === "DELETE") {
      const id = Number(/enlaces-compartidos\/(\d+)/.exec(url)?.[1]);
      items = items.map((item) => (item.id === id ? { ...item, activo: false } : item));
      return respuesta(204);
    }
    return { items };
  });
  render(<CompartirComite pursuitId={12} />, { wrapper: conProveedores() });
  return api;
}

const abrir = () => fireEvent.click(screen.getByRole("button", { name: "Compartir dossier" }));

describe("CompartirComite", () => {
  it("no pide los enlaces hasta abrirlo, y los pide de su organización", async () => {
    const api = montar([enlace(20, "Socio UTE")]);
    expect(api).not.toHaveBeenCalled();

    abrir();
    await screen.findByText("Socio UTE");
    expect(pedidas(api)).toEqual([`GET ${RUTA}?organization_id=7`]);
  });

  it("antes de crearlo dice qué va a ver quien lo abra", () => {
    montar();
    abrir();

    expect(screen.getByPlaceholderText(/Etiqueta opcional/)).toHaveAccessibleDescription(
      /verá la oferta prevista, la decisión y su motivo, la etiqueta, y si tu empresa cumple la solvencia.*verá los nuevos/,
    );
  });

  it("crea el enlace con siete días de validez y enseña su URL completa una vez", async () => {
    const api = montar();
    abrir();
    fireEvent.change(screen.getByPlaceholderText(/Etiqueta opcional/), { target: { value: " Comité jueves " } });
    fireEvent.click(screen.getByRole("button", { name: "Crear" }));

    expect(await screen.findByText(`${window.location.origin}/compartido/abc`)).toBeInTheDocument();
    expect(screen.getByText("Cópialo ahora (no se vuelve a mostrar):")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Copiar/ })).toHaveFocus();
    expect(escrituras(api)).toEqual([
      ["POST", `${RUTA}?organization_id=7`, { etiqueta: "Comité jueves", dias_validez: 7 }],
    ]);
  });

  it("solo lista los enlaces que siguen abiertos", async () => {
    montar([enlace(20, "Socio UTE"), enlace(21, "Caducado", false), enlace(22, null)]);
    abrir();

    await screen.findByText("Socio UTE");
    expect(screen.getByText("Enlace #22")).toBeInTheDocument();
    expect(screen.queryByText("Caducado")).not.toBeInTheDocument();
  });

  it("revocar apaga ese enlace y no otro, y la lista se vuelve a pedir", async () => {
    const api = montar([enlace(20, "Socio UTE"), enlace(21, "Dirección")]);
    abrir();
    fireEvent.click(await screen.findByRole("button", { name: "Revocar Dirección" }));

    await waitFor(() => expect(screen.queryByText("Dirección")).not.toBeInTheDocument());
    expect(screen.getByText("Socio UTE")).toBeInTheDocument();
    expect(pedidas(api, "DELETE")).toEqual([`DELETE ${RUTA}/21?organization_id=7`]);
  });
});
