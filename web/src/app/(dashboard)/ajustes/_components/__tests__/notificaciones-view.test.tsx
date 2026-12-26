/**
 * Ajustes › Notificaciones (CU-19): solo se ofrece lo que la API dice que tiene
 * efecto, el webhook va aparte porque es del equipo, y quien llega desde el
 * enlace de baja de un correo lo ve confirmado.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { respuestaDeContrato } from "@/test/contrato";
import { irA } from "@/test/navegacion-superficial";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import NotificacionesView from "@/app/(dashboard)/ajustes/_components/notificaciones-view";

const fetchMock = vi.fn();

function renderVista() {
  return render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <NotificacionesView />
    </QueryClientProvider>,
  );
}

function guardados() {
  return fetchMock.mock.calls
    .filter(([, init]) => (init as RequestInit | undefined)?.method === "PUT")
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

beforeEach(() => {
  irA("/ajustes?vista=notificaciones");
  fetchMock.mockImplementation(() =>
    Promise.resolve(
      new Response(JSON.stringify(respuestaDeContrato("/api/v1/me/notification-preferences")), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("Notificaciones", () => {
  it("agrupa los avisos y pinta lo fijado o, si nadie lo tocó, el defecto", async () => {
    renderVista();
    const grupo = await screen.findByRole("region", { name: "Tus oportunidades" });
    expect(within(grupo).getByRole("switch", { name: "Te asignan una oportunidad: en la aplicación" })).toBeChecked();
    expect(within(grupo).getByRole("combobox", { name: "Te asignan una oportunidad: correo" })).toHaveTextContent(
      "Al momento",
    );
    expect(within(grupo).getByRole("combobox", { name: "Te mencionan en un comentario: correo" })).toHaveTextContent(
      "No avisar",
    );
  });

  it("no ofrece un canal por el que ese aviso no sale", async () => {
    renderVista();
    const fila = (await screen.findByText("Informe semanal de oportunidades")).closest("li")!;
    expect(within(fila).getAllByRole("switch")).toHaveLength(1);
    expect(within(fila).getByText("En la aplicación: no disponible")).toBeInTheDocument();
  });

  it("el webhook va en su sección, con a quién afecta", async () => {
    renderVista();
    expect(await screen.findByRole("switch", { name: "Te mencionan en un comentario: webhook" })).toBeChecked();
    expect(screen.getByText(/el envío es de todo el equipo/)).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Te asignan una oportunidad: webhook" })).not.toBeInTheDocument();
  });

  it("guarda solo lo que se tocó", async () => {
    renderVista();
    fireEvent.click(await screen.findByRole("switch", { name: "Te asignan una oportunidad: en la aplicación" }));
    await waitFor(() =>
      expect(guardados()).toEqual([
        [{ tipo: "pursuit.assigned", canal: "in_app", frecuencia: "off", organization_id: null }],
      ]),
    );
  });

  it("confirma la baja a quien llega desde el correo y limpia la URL", async () => {
    irA("/ajustes?vista=notificaciones&baja=1");
    renderVista();
    expect(await screen.findByText("Ya no recibirás ese correo")).toBeInTheDocument();
    await waitFor(() => expect(window.location.search).toBe("?vista=notificaciones"));
    expect(screen.getByText("Ya no recibirás ese correo")).toBeInTheDocument();
  });
});
