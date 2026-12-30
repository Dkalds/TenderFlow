/** Datos para los documentos de la oferta (CU-46): se guardan sin DNI, y quien no administra solo lee. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { DatosLicitadorCard } from "../datos-licitador-card";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  datos_licitador: { domicilio: "Calle Mayor, 1", pyme: true, firmante_nombre: "Persona Firmante" },
};

/** Pinta la tarjeta y devuelve los cuerpos de los `PUT` a los ajustes. */
function pintar({ canManage = true, estado = 200 } = {}) {
  const fetchMock = vi.fn(async (...call: unknown[]) =>
    callUrl(call).endsWith("/organizations/7/settings") ? jsonResponse(AJUSTES, estado) : jsonResponse({}, 404),
  );
  vi.stubGlobal("fetch", fetchMock);
  render(<DatosLicitadorCard organizationId={7} canManage={canManage} />, { wrapper: conProveedores() });
  return () =>
    fetchMock.mock.calls
      .filter((call) => callMethod(call) === "PUT")
      .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

const guardar = () => screen.getByRole("button", { name: "Guardar datos" });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatosLicitadorCard", () => {
  it("enseña lo guardado y guarda el conjunto entero, sin pedir el DNI", async () => {
    const puts = pintar();
    expect(await screen.findByLabelText("Domicilio")).toHaveValue("Calle Mayor, 1");
    expect(screen.getByLabelText("¿Es una pyme?")).toHaveTextContent("Sí");
    expect(screen.queryByLabelText(/DNI/)).not.toBeInTheDocument();
    expect(guardar()).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Cargo de quien firma"), { target: { value: "Gerencia" } });
    fireEvent.click(guardar());

    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toEqual({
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
    const puts = pintar();
    fireEvent.change(await screen.findByLabelText("Correo para notificaciones"), { target: { value: "ofertas" } });
    fireEvent.click(guardar());
    expect(await screen.findByText("Ese correo no parece válido.")).toBeInTheDocument();
    expect(puts()).toHaveLength(0);
  });

  it("quien no administra lo lee y no lo edita", async () => {
    pintar({ canManage: false });
    expect(await screen.findByLabelText("Domicilio")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar datos" })).not.toBeInTheDocument();
    expect(screen.getByText(/Solo un propietario o un administrador/)).toBeInTheDocument();
  });

  it("si no se pueden leer lo dice, sin un formulario vacío que los borraría", async () => {
    pintar({ estado: 500 });
    expect(await screen.findByText("No se pudieron cargar los datos para los documentos")).toBeInTheDocument();
    expect(screen.queryByLabelText("Domicilio")).not.toBeInTheDocument();
  });
});
