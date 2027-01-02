/** Datos para los documentos de la oferta (CU-46): se guardan sin DNI, y quien no administra solo lee. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, respuesta, servir } from "@/test/respuesta-api";
import { EditorDatos } from "../editor-datos";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  datos_licitador: { domicilio: "Calle Mayor, 1", pyme: true, firmante_nombre: "Persona Firmante" },
};

/** Pinta la tarjeta y devuelve los cuerpos de los `PUT` a los ajustes. */
function pintar({ canManage = true, estado = 200 } = {}) {
  const fetchMock = servir((url) =>
    url.endsWith("/organizations/7/settings") ? respuesta(estado, AJUSTES) : respuesta(404, {}),
  );
  render(<EditorDatos organizationId={7} canManage={canManage} onGuardado={vi.fn()} />, {
    wrapper: conProveedores(),
  });
  return () => cuerpos(fetchMock, "PUT");
}

const guardar = () => screen.getByRole("button", { name: "Guardar datos" });

describe("EditorDatos", () => {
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
