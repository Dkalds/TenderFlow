/**
 * Datos para los documentos de la oferta (CU-46): se guardan sin DNI, un correo
 * imposible se explica sin llamar a la API, y quien no administra solo lee.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { cuerpoDeAjustes } from "@/hooks/use-organization-settings";
import { respuestaDeContrato } from "@/test/contrato";
import { DatosLicitadorCard } from "../datos-licitador-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  tecnologias: ["SAP"],
  datos_licitador: { domicilio: "Calle Mayor, 1", pyme: true, firmante_nombre: "Persona Firmante" },
};

function pintar(canManage: boolean, estado = 200) {
  const fetchMock = vi.fn(async (...call: unknown[]) => {
    if (!callUrl(call).endsWith("/organizations/7/settings")) return jsonResponse({}, 404);
    return jsonResponse(estado === 200 ? AJUSTES : { detail: "no" }, estado);
  });
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <DatosLicitadorCard organizationId={7} canManage={canManage} />
    </QueryClientProvider>,
  );
  return () => fetchMock.mock.calls.filter((c) => callMethod(c) === "PUT");
}

afterEach(() => vi.unstubAllGlobals());

describe("DatosLicitadorCard", () => {
  it("enseña lo guardado y guarda el conjunto entero, sin pedir el DNI", async () => {
    const puts = pintar(true);
    expect(await screen.findByLabelText("Domicilio")).toHaveValue("Calle Mayor, 1");
    expect(screen.getByLabelText("¿Es una pyme?")).toHaveTextContent("Sí");
    expect(screen.queryByLabelText(/DNI/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar datos" })).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Cargo de quien firma"), { target: { value: "Gerencia" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar datos" }));

    await waitFor(() => expect(puts()).toHaveLength(1));
    const [, init] = puts()[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      tecnologias: ["SAP"],
      datos_licitador: {
        domicilio: "Calle Mayor, 1",
        persona_contacto: "",
        telefono: "",
        email: "",
        pyme: true,
        firmante_nombre: "Persona Firmante",
        firmante_cargo: "Gerencia",
      },
    });
  });

  it("un correo imposible se explica y no se manda", async () => {
    const puts = pintar(true);
    fireEvent.change(await screen.findByLabelText("Correo para notificaciones"), { target: { value: "ofertas" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar datos" }));
    expect(await screen.findByText("Ese correo no parece válido.")).toBeInTheDocument();
    expect(puts()).toHaveLength(0);
  });

  it("quien no administra lo lee y no lo edita", async () => {
    pintar(false);
    expect(await screen.findByLabelText("Domicilio")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar datos" })).not.toBeInTheDocument();
    expect(screen.getByText(/Solo un propietario o un administrador/)).toBeInTheDocument();
  });

  it("si no se pueden leer lo dice, sin un formulario vacío que los borraría", async () => {
    pintar(true, 500);
    expect(await screen.findByText("No se pudieron cargar los datos para los documentos")).toBeInTheDocument();
    expect(screen.queryByLabelText("Domicilio")).not.toBeInTheDocument();
  });

  it("guardar otro ajuste no reenvía estos datos desde la caché", () => {
    expect(cuerpoDeAjustes(AJUSTES, { objetivo_anual_eur: 5 })).toEqual({
      tecnologias: ["SAP"],
      objetivo_anual_eur: 5,
    });
  });
});
