/** Un importe que no se entiende no pisa el guardado (perfil de capacidad, S2.2). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { callMethod, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { toast } from "@/lib/toast";
import { OrganizacionCapacidadCard } from "../organizacion-capacidad-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const PERFIL = {
  organization_id: 7,
  updated_at: null,
  campos_incompletos: [],
  vigencias: [],
  referencias_sugeridas: [],
  certificaciones: [],
  facturacion: [
    { ejercicio: 2025, importe_eur: 2_000_000 },
    { ejercicio: 2024, importe_eur: 0 },
  ],
  referencias: [],
  perfiles_equipo: [],
};

const fetchMock = vi.fn(async () => jsonResponse(PERFIL));
const puts = () => (fetchMock.mock.calls as unknown[][]).filter((c) => callMethod(c) === "PUT");

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrganizacionCapacidadCard organizationId={7} canManage />
    </QueryClientProvider>,
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

it("con un importe ilegible no guarda, lo dice y lleva el foco al campo", async () => {
  const [importe] = await screen.findAllByLabelText("Importe (€)");
  fireEvent.change(importe, { target: { value: "1 200 000 euros" } });
  fireEvent.click(screen.getByRole("button", { name: "Guardar perfil" }));

  expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("no se entiende"));
  expect(importe).toHaveFocus();
  expect(puts()).toHaveLength(0);

  fireEvent.change(importe, { target: { value: "1.200.000" } });
  fireEvent.click(screen.getByRole("button", { name: "Guardar perfil" }));
  await waitFor(() => expect(puts()).toHaveLength(1));
  const [, init] = puts()[0] as [string, RequestInit];
  expect(JSON.parse(String(init.body)).facturacion[0]).toEqual({ ejercicio: 2025, importe_eur: 1_200_000 });
});

it("al quitar una fila, la siguiente no hereda el texto ilegible", async () => {
  const [importe] = await screen.findAllByLabelText("Importe (€)");
  fireEvent.change(importe, { target: { value: "ilegible" } });
  fireEvent.click(screen.getByRole("button", { name: "Quitar fila 1 de Facturación anual" }));

  expect(screen.getByLabelText("Ejercicio")).toHaveValue(2024);
  expect(screen.getByLabelText("Importe (€)")).toHaveValue("");
});
