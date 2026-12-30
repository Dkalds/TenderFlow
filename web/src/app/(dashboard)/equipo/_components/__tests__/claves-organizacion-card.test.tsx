/** Equipo › Integraciones: claves de API de la organización (CU-41). */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ClavesOrganizacionCard } from "@/app/(dashboard)/equipo/_components/claves-organizacion-card";

const CREADA = { id: 32, name: "ERP", api_key: "tf_creada" }; // pragma: allowlist secret -- token de prueba

/** Pinta la tarjeta con esa respuesta al alta y devuelve los cuerpos de las altas pedidas. */
function renderTarjeta(alta = jsonResponse(CREADA, 201)) {
  const fetchMock = vi.fn(async (...call: unknown[]) =>
    callMethod(call) === "POST"
      ? alta
      : jsonResponse(respuestaDeContrato("/api/v1/organizations/{organization_id}/api-keys")),
  );
  vi.stubGlobal("fetch", fetchMock);
  render(<ClavesOrganizacionCard organizationId={21} />, { wrapper: conProveedores() });
  return () =>
    fetchMock.mock.calls
      .filter((call) => callMethod(call) === "POST" && callUrl(call) === "/api/v1/organizations/21/api-keys")
      .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

const crear = () => fireEvent.click(screen.getByRole("button", { name: "Crear clave" }));

function rellenar(permiso: string) {
  fireEvent.change(screen.getByLabelText("Nombre"), { target: { value: "ERP" } });
  fireEvent.click(screen.getByRole("checkbox", { name: permiso }));
}

afterEach(() => {
  vi.unstubAllGlobals();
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
    const altas = renderTarjeta();
    crear();
    expect(await screen.findByText("Escribe un nombre.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Qué puede hacer" })).toHaveAccessibleDescription(
      "Elige al menos un permiso.",
    );
    expect(altas()).toHaveLength(0);
  });

  it("la crea con los permisos marcados y enseña el secreto una vez", async () => {
    const altas = renderTarjeta();
    rellenar("Ver las oportunidades del equipo");
    crear();

    expect(await screen.findByText("tf_creada")).toBeInTheDocument();
    expect(altas()).toEqual([{ name: "ERP", scopes: ["pursuits:read"], expires_days: 365 }]);
    fireEvent.click(screen.getByRole("button", { name: "Ya la he guardado" }));
    expect(screen.queryByText("tf_creada")).not.toBeInTheDocument();
  });

  it("con la sesión antigua ofrece volver a entrar", async () => {
    const type = "https://licitaciones-sap/errors/reauthentication-required";
    renderTarjeta(jsonResponse({ type, detail: "Reauthenticate" }, 403));
    rellenar("Empresas");
    crear();
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});
