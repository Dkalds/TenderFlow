import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SessionProvider } from "@/lib/auth";
import { TooltipProvider } from "@/components/ui/tooltip";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { respuestaDeContrato } from "@/test/contrato";

/**
 * Usuarios de la instancia: quién es administrador y quién sigue teniendo acceso.
 *
 * «Hacer administrador» se ejecutaba al primer clic, sin confirmación, mientras
 * reencolar una entrada de la cola de errores sí la pedía. La columna «Estado»
 * decía siempre «Activo» porque la lista no traía a los desactivados, y la
 * baja no tenía botón aunque la API la ofrece desde hace meses.
 */

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/ops",
  useSearchParams: () => new URLSearchParams(),
}));

import { UsuariosCard } from "../_components/administracion/usuarios-card";

// yo@tf.es (id 1, administrador), ana@tf.es (id 2) y baja@tf.es (id 3, desactivada).
const USUARIOS = respuestaDeContrato("/api/v1/admin/users");
// La sesión es la de yo@tf.es: `user_id` llega como número, igual que `id` en la lista.
const YO = respuestaDeContrato("/api/v1/auth/me");

function montar(usuarios: unknown = USUARIOS) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    if (url.startsWith("/api/v1/auth/me")) {
      return Promise.resolve(jsonResponse(YO));
    }
    if (callMethod(call) !== "GET") return Promise.resolve(jsonResponse({ status: "ok" }));
    return Promise.resolve(jsonResponse(usuarios));
  });
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <TooltipProvider>
          <UsuariosCard />
        </TooltipProvider>
      </SessionProvider>
    </QueryClientProvider>,
  );
  return fetchMock;
}

async function fila(email: string): Promise<HTMLElement> {
  const tr = (await screen.findByText(email)).closest("tr");
  if (!tr) throw new Error(`sin fila para ${email}`);
  return tr;
}

function escrituras(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchMock.mock.calls.filter((c) => callMethod(c) !== "GET");
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("UsuariosCard", () => {
  it("pide también a los desactivados y los marca", async () => {
    const fetchMock = montar();

    expect(within(await fila("baja@tf.es")).getByText("Desactivado")).toBeInTheDocument();
    const lista = fetchMock.mock.calls.find((c) => callUrl(c).startsWith("/api/v1/admin/users"));
    expect(lista && callUrl(lista)).toContain("include_deactivated=true");
  });

  it("hacer administrador no se ejecuta al primer clic", async () => {
    const fetchMock = montar();
    const ana = await fila("ana@tf.es");

    fireEvent.click(within(ana).getByRole("button", { name: "Hacer administrador a ana@tf.es" }));
    expect(escrituras(fetchMock)).toHaveLength(0);

    fireEvent.click(
      within(ana).getByRole("button", { name: "Confirmar: hacer administrador a ana@tf.es" }),
    );
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    const [put] = escrituras(fetchMock);
    expect(callMethod(put)).toBe("PUT");
    expect(callUrl(put)).toBe("/api/v1/admin/users/2/admin");
    expect(JSON.parse(String((put[1] as RequestInit).body))).toEqual({ is_admin: true });
  });

  it("cancelar deja la fila como estaba", async () => {
    const fetchMock = montar();
    const ana = await fila("ana@tf.es");

    fireEvent.click(within(ana).getByRole("button", { name: "Hacer administrador a ana@tf.es" }));
    fireEvent.click(within(ana).getByRole("button", { name: "Cancelar" }));

    expect(within(ana).getByRole("button", { name: "Hacer administrador a ana@tf.es" })).toBeInTheDocument();
    expect(escrituras(fetchMock)).toHaveLength(0);
  });

  it("tu propia fila no ofrece acciones que la API va a rechazar", async () => {
    montar();
    const yo = await fila("yo@tf.es");

    expect(within(yo).getByText("Tu cuenta")).toBeInTheDocument();
    expect(within(yo).queryByRole("button")).not.toBeInTheDocument();
  });

  it("desactiva tras confirmar, con la acción que espera la API", async () => {
    const fetchMock = montar();
    const ana = await fila("ana@tf.es");

    fireEvent.click(within(ana).getByRole("button", { name: "Desactivar a ana@tf.es" }));
    fireEvent.click(within(ana).getByRole("button", { name: "Confirmar: desactivar a ana@tf.es" }));

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    const [post] = escrituras(fetchMock);
    expect(callUrl(post)).toBe("/api/v1/admin/users/2/deactivate");
    expect(JSON.parse(String((post[1] as RequestInit).body))).toEqual({ action: "deactivate" });
  });

  it("a quien está de baja le ofrece reactivar, no desactivar", async () => {
    const fetchMock = montar();
    const baja = await fila("baja@tf.es");

    expect(within(baja).queryByRole("button", { name: /Desactivar a/ })).not.toBeInTheDocument();
    fireEvent.click(within(baja).getByRole("button", { name: "Reactivar a baja@tf.es" }));
    fireEvent.click(within(baja).getByRole("button", { name: "Confirmar: reactivar a baja@tf.es" }));

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(JSON.parse(String((escrituras(fetchMock)[0][1] as RequestInit).body))).toEqual({
      action: "reactivate",
    });
  });

  it("anonimizar solo se ofrece sobre una cuenta desactivada, y avisa de que no se deshace", async () => {
    const fetchMock = montar();
    const ana = await fila("ana@tf.es");
    const baja = await fila("baja@tf.es");

    expect(within(ana).queryByRole("button", { name: /Anonimizar/ })).not.toBeInTheDocument();
    fireEvent.click(within(baja).getByRole("button", { name: "Anonimizar a baja@tf.es" }));
    expect(within(baja).getByText(/no se puede deshacer/)).toBeInTheDocument();
    expect(escrituras(fetchMock)).toHaveLength(0);

    fireEvent.click(within(baja).getByRole("button", { name: "Confirmar: anonimizar a baja@tf.es" }));
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(JSON.parse(String((escrituras(fetchMock)[0][1] as RequestInit).body))).toEqual({
      action: "anonymize",
    });
  });

  it("una cuenta anonimizada se nombra por su número y no ofrece acciones", async () => {
    montar([
      { ...(USUARIOS as object[])[2], id: 8, email: null, display_name: null },
    ]);

    const anonima = await fila("Cuenta anonimizada #8");
    expect(within(anonima).queryByRole("button")).not.toBeInTheDocument();
  });

  it("dice a quién no se le escribe y por qué, y deja volver a escribirle", async () => {
    const [yo, ana, baja] = USUARIOS as object[];
    const fetchMock = montar([yo, { ...ana, correo_suspendido: "rebote" }, baja]);
    const fana = await fila("ana@tf.es");

    expect(within(fana).getByText("Correo suspendido: su dirección rebota")).toBeInTheDocument();
    expect(screen.getAllByText(/Correo suspendido/)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Volver a escribir a/ })).toHaveLength(1);

    fireEvent.click(within(fana).getByRole("button", { name: "Volver a escribir a ana@tf.es" }));
    fireEvent.click(within(fana).getByRole("button", { name: "Confirmar: volver a escribir a ana@tf.es" }));
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    const [post] = escrituras(fetchMock);
    expect(callUrl(post)).toBe("/api/v1/admin/users/2/deactivate");
    expect(JSON.parse(String((post[1] as RequestInit).body))).toEqual({ action: "restore_email" });
  });

  it("dice con qué entra cada persona", async () => {
    montar();

    expect(within(await fila("ana@tf.es")).getByText("Google")).toBeInTheDocument();
    expect(within(await fila("yo@tf.es")).getByText("Contraseña")).toBeInTheDocument();
  });

  it("busca por correo o por nombre", async () => {
    montar();
    await fila("ana@tf.es");

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "ANA" } });
    expect(screen.getByText("ana@tf.es")).toBeInTheDocument();
    expect(screen.queryByText("yo@tf.es")).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "nadie" } });
    expect(screen.getByText("Nadie coincide con la búsqueda.")).toBeInTheDocument();
  });
});
