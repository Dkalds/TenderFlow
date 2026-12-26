/** Equipo › Integraciones: claves de API de la organización (CU-41). */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { respuestaDeContrato } from "@/test/contrato";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ClavesOrganizacionCard } from "@/app/(dashboard)/equipo/_components/claves-organizacion-card";

const RUTA = "/api/v1/organizations/21/api-keys";
const fetchMock = vi.fn();
let alta: { status: number; body: unknown };

function altas() {
  return fetchMock.mock.calls
    .filter(([url, init]) => String(url) === RUTA && (init as RequestInit | undefined)?.method === "POST")
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

function renderTarjeta() {
  return render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <ClavesOrganizacionCard organizationId={21} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  alta = { status: 201, body: { id: 32, name: "ERP", api_key: "tf_creada" } }; // pragma: allowlist secret -- token de prueba
  fetchMock.mockImplementation((_url: unknown, init?: RequestInit) => {
    const r =
      init?.method === "POST"
        ? alta
        : { status: 200, body: respuestaDeContrato("/api/v1/organizations/{organization_id}/api-keys") };
    return Promise.resolve(
      new Response(JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("Claves de la organización", () => {
  it("dice qué abre cada clave, quién la creó y si ya no gestiona el equipo", async () => {
    renderTarjeta();
    const fila = (await screen.findByText("CRM")).closest("li")!;
    expect(fila).toHaveTextContent("Licitaciones y Radar, Crear y cambiar oportunidades");
    expect(fila).toHaveTextContent("Creada por Berta");
    expect(fila).toHaveTextContent("Quien la creó ya no gestiona el equipo: rótala");
  });

  it("no crea una clave sin nombre ni permisos", async () => {
    renderTarjeta();
    fireEvent.click(screen.getByRole("button", { name: "Crear clave" }));
    expect(await screen.findByText("Escribe un nombre.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Qué puede hacer" })).toHaveAccessibleDescription(
      "Elige al menos un permiso.",
    );
    expect(altas()).toHaveLength(0);
  });

  it("la crea con los permisos marcados y enseña el secreto una vez", async () => {
    renderTarjeta();
    fireEvent.change(screen.getByLabelText("Nombre"), { target: { value: "ERP" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Ver las oportunidades del equipo" }));
    fireEvent.click(screen.getByRole("button", { name: "Crear clave" }));

    expect(await screen.findByText("tf_creada")).toBeInTheDocument();
    expect(altas()).toEqual([{ name: "ERP", scopes: ["pursuits:read"], expires_days: 365 }]);
    fireEvent.click(screen.getByRole("button", { name: "Ya la he guardado" }));
    expect(screen.queryByText("tf_creada")).not.toBeInTheDocument();
  });

  it("con la sesión antigua ofrece volver a entrar", async () => {
    alta = {
      status: 403,
      body: { type: "https://licitaciones-sap/errors/reauthentication-required", detail: "Reauthenticate" },
    };
    renderTarjeta();
    fireEvent.change(screen.getByLabelText("Nombre"), { target: { value: "ERP" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Empresas" }));
    fireEvent.click(screen.getByRole("button", { name: "Crear clave" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Volver a entrar" })).toBeInTheDocument());
  });
});
