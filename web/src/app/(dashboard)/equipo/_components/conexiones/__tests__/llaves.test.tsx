/** Equipo › Conexiones: las claves de API de la organización, dibujadas como llaves (CU-41). */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { escrituras, REAUTENTICACION, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { Llaves } from "../llaves";

const LISTA = "/api/v1/organizations/21/api-keys";
const CREADA = { id: 32, name: "ERP", api_key: "tf_creada" }; // pragma: allowlist secret -- token de prueba

/** Pinta las llaves con esa respuesta a lo que se escriba. */
function pintar(escritura = respuesta(201, CREADA)) {
  const fetchMock = servir((_url, metodo) =>
    metodo === "GET" ? respuestaDeContrato("/api/v1/organizations/{organization_id}/api-keys") : escritura.clone(),
  );
  render(<Llaves organizationId={21} />, { wrapper: conProveedores() });
  return fetchMock;
}

const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const nombrar = (value: string) => fireEvent.change(screen.getByLabelText("Para qué programa"), { target: { value } });

describe("Llaves del equipo", () => {
  it("dice qué abre cada una, quién la creó y si ya no lleva el equipo", async () => {
    pintar();
    const fila = (await screen.findByRole("heading", { level: 3, name: "CRM" })).closest("li")!;
    expect(fila).toHaveTextContent("Licitaciones y Radar, Crear y cambiar oportunidades");
    expect(fila).toHaveTextContent("La creó Berta, que ya no lleva el equipo");
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(/alguien que ya no lleva el equipo/);
  });

  it("no crea una llave sin nombre ni nada que abrir", async () => {
    const fetchMock = pintar();
    pulsar("Crear una llave");
    await waitFor(() => expect(screen.getByLabelText("Para qué programa")).toHaveFocus());
    pulsar("Licitaciones y Radar");
    pulsar("Crear la llave");
    expect(await screen.findByText("Escribe un nombre.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Qué puede abrir" })).toHaveAccessibleDescription(
      "Elige al menos un permiso.",
    );
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("la crea con lo elegido y enseña el secreto una vez", async () => {
    const fetchMock = pintar();
    pulsar("Crear una llave");
    nombrar("ERP");
    pulsar("Un año");
    pulsar("Ver las oportunidades del equipo");
    pulsar("Crear la llave");
    expect(await screen.findByText("tf_creada")).toBeInTheDocument();
    const alta = { name: "ERP", scopes: ["data:read", "pursuits:read"], expires_days: 365 };
    expect(escrituras(fetchMock)).toEqual([["POST", LISTA, alta]]);
    // Una segunda no tapa a la primera mientras nadie diga que la ha guardado.
    fetchMock.mockImplementationOnce(async () => respuesta(201, { ...CREADA, id: 33, api_key: "tf_segunda" })); // pragma: allowlist secret
    pulsar("Crear una llave");
    nombrar("BI");
    pulsar("Crear la llave");
    expect(await screen.findByText("tf_segunda")).toBeInTheDocument();
    expect(screen.getByText("tf_creada")).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "Ya la he guardado" })[0]);
    expect(screen.queryByText("tf_creada")).not.toBeInTheDocument();
    expect(screen.getByText("tf_segunda")).toBeInTheDocument();
  });

  it("retirarla pide confirmarlo y va a la organización", async () => {
    const fetchMock = pintar(respuesta(204));
    await screen.findByRole("heading", { level: 3, name: "CRM" });
    pulsar("Retirar CRM");
    const dialogo = await screen.findByRole("dialog");
    expect(dialogo).toHaveTextContent(/dejará de entrar al momento/);
    expect(escrituras(fetchMock)).toEqual([]);
    fireEvent.click(within(dialogo).getByRole("button", { name: "Retirar la clave" }));
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(escrituras(fetchMock)[0].slice(0, 2)).toEqual(["DELETE", expect.stringMatching(`^${LISTA}/\\d+$`)]);
  });

  it("con la sesión antigua ofrece volver a entrar", async () => {
    pintar(respuesta(...REAUTENTICACION));
    pulsar("Crear una llave");
    nombrar("ERP");
    pulsar("Crear la llave");
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});
