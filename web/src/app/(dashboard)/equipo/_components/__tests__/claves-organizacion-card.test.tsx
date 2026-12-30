/** Equipo › Integraciones: claves de API de la organización (CU-41). */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ClavesOrganizacionCard } from "@/app/(dashboard)/equipo/_components/claves-organizacion-card";

const CREADA = { id: 32, name: "ERP", api_key: "tf_creada" }; // pragma: allowlist secret -- token de prueba

/** Pinta la tarjeta con esa respuesta al alta. */
function renderTarjeta(alta = respuesta(201, CREADA)) {
  const fetchMock = servir((_url, metodo) =>
    metodo === "POST" ? alta : respuestaDeContrato("/api/v1/organizations/{organization_id}/api-keys"),
  );
  render(<ClavesOrganizacionCard organizationId={21} />, { wrapper: conProveedores() });
  return fetchMock;
}

const crear = () => fireEvent.click(screen.getByRole("button", { name: "Crear clave" }));

function rellenar(permiso: string) {
  fireEvent.change(screen.getByLabelText("Nombre"), { target: { value: "ERP" } });
  fireEvent.click(screen.getByRole("checkbox", { name: permiso }));
}

describe("Claves de la organización", () => {
  it("dice qué abre cada clave, quién la creó y si ya no gestiona el equipo", async () => {
    renderTarjeta();
    const fila = (await screen.findByText("CRM")).closest("li")!;
    expect(fila).toHaveTextContent("Licitaciones y Radar, Crear y cambiar oportunidades");
    expect(fila).toHaveTextContent("Creada por Berta");
    expect(fila).toHaveTextContent("Quien la creó ya no gestiona el equipo: rótala");
  });

  it("no crea una clave sin nombre ni permisos", async () => {
    const fetchMock = renderTarjeta();
    crear();
    expect(await screen.findByText("Escribe un nombre.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Qué puede hacer" })).toHaveAccessibleDescription(
      "Elige al menos un permiso.",
    );
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("la crea con los permisos marcados y enseña el secreto una vez", async () => {
    const fetchMock = renderTarjeta();
    rellenar("Ver las oportunidades del equipo");
    crear();

    expect(await screen.findByText("tf_creada")).toBeInTheDocument();
    const alta = { name: "ERP", scopes: ["pursuits:read"], expires_days: 365 };
    expect(escrituras(fetchMock)).toEqual([["POST", "/api/v1/organizations/21/api-keys", alta]]);
    fireEvent.click(screen.getByRole("button", { name: "Ya la he guardado" }));
    expect(screen.queryByText("tf_creada")).not.toBeInTheDocument();
  });

  it("con la sesión antigua ofrece volver a entrar", async () => {
    const type = "https://licitaciones-sap/errors/reauthentication-required";
    renderTarjeta(respuesta(403, { type, detail: "Reauthenticate" }));
    rellenar("Empresas");
    crear();
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});
