import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { AuditoriaCard } from "../_components/administracion/auditoria-card";

/** Lo que hacen los administradores se registraba y solo se leía en la base. */
const accion = (id: number, extra: object = {}) => ({
  id,
  ts: "2026-12-01T10:00:00+00:00",
  event_type: "user.admin_changed",
  actor_user_id: 1,
  actor: "Ana",
  outcome: "success",
  resource: "user:7",
  detail: "is_admin=True",
  ...extra,
});

function montar(verificacion: object = { valid: true, checked: 12000, first_tampered_id: null, error: null }) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    if (url.includes("/audit/verify")) return Promise.resolve(jsonResponse(verificacion));
    if (url.includes("/admin/users")) {
      return Promise.resolve(jsonResponse([{ id: 7, email: "luis@tf.es", is_admin: true }]));
    }
    return Promise.resolve(
      jsonResponse(
        url.includes("offset=2")
          ? {
              // La 2 vuelve: alguien hizo algo entre las dos páginas.
              items: [accion(2, { actor: null, actor_user_id: 9 }), accion(1, { event_type: "tipo.nuevo" })],
              total: 4,
              offset: 2,
              limit: 10,
            }
          : {
              items: [
                accion(3),
                accion(2, { actor: null, actor_user_id: 9, resource: "user:8", detail: '{"sesiones": 2}' }),
              ],
              total: 3,
              offset: 0,
              limit: 10,
            },
      ),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider>
        <AuditoriaCard />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AuditoriaCard", () => {
  it("dice quién hizo qué, sin inventar el nombre de una cuenta anonimizada", async () => {
    montar();

    expect(await screen.findByText("Ana")).toBeInTheDocument();
    expect(screen.getByText("Usuario #9")).toBeInTheDocument();
    expect(screen.getAllByText("Cambió el rol de administrador")).toHaveLength(2);
  });

  it("nombra a la persona afectada y enseña el detalle sin JSON", async () => {
    montar();

    expect(await screen.findByText("luis@tf.es")).toBeInTheDocument();
    expect(screen.getByText("user:8")).toBeInTheDocument();
    expect(screen.getByText("sesiones: 2")).toBeInTheDocument();
  });

  it("carga la página siguiente sin repetir filas, y un evento sin nombre sale tal cual", async () => {
    montar();

    fireEvent.click(await screen.findByRole("button", { name: "Cargar más" }));
    expect(await screen.findByText("tipo.nuevo")).toBeInTheDocument();
    expect(screen.getAllByText("Usuario #9")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
  });

  it("comprueba el registro solo cuando se pide", async () => {
    const fetchMock = montar();
    await screen.findByText("Ana");
    expect(fetchMock.mock.calls.some((c) => callUrl(c).includes("/audit/verify"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Comprobar integridad" }));
    expect(await screen.findByText(/El registro está íntegro: 12\.000 eventos/)).toBeInTheDocument();
  });

  it("distingue un registro alterado de uno que no se pudo comprobar", async () => {
    montar({ valid: false, checked: 5, first_tampered_id: 4, error: null });
    fireEvent.click(await screen.findByRole("button", { name: "Comprobar integridad" }));
    expect(await screen.findByText("El registro no cuadra")).toBeInTheDocument();
    cleanup();

    montar({ valid: null, checked: 0, first_tampered_id: null, error: "Hash chain no disponible" });
    fireEvent.click(await screen.findByRole("button", { name: "Comprobar integridad" }));
    expect(await screen.findByText("No se pudo comprobar el registro")).toBeInTheDocument();
    expect(screen.queryByText("El registro no cuadra")).not.toBeInTheDocument();
  });
});
