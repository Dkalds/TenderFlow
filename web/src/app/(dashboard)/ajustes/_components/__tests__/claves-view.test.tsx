/** Ajustes › Claves: crear, rotar y revocar, y conectar el asistente propio (CU-14). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiDoble, REAUTENTICACION } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import ClavesView from "@/app/(dashboard)/ajustes/_components/claves-view";

const LISTAR = "GET /api/v1/me/keys";
const CREAR = "POST /api/v1/me/keys";
const ROTAR = "POST /api/v1/me/keys/rotate";
const REVOCAR = "DELETE /api/v1/me/keys/7";
const CLIENTES = "GET /api/v1/me/mcp-clients";
const ACTIVA = {
  id: 7,
  name: "CRM",
  tier: "standard",
  is_active: true,
  created_at: "2026-09-01T10:00:00+00:00",
  expires_at: "2099-01-01T00:00:00+00:00",
  last_used: "2026-10-10T08:00:00+00:00",
};
const REVOCADA = { ...ACTIVA, id: 8, name: "Vieja", is_active: false, last_used: null };
const rotada = (old_key_expires_at: string): [number, unknown] => [
  201,
  { new_token: "tf_nueva", message: "", old_key_expires_at },
];
let api: ReturnType<typeof apiDoble>;

beforeEach(() => {
  api = apiDoble({
    [LISTAR]: [200, { items: [ACTIVA, REVOCADA] }],
    [REVOCAR]: [204],
    [ROTAR]: rotada("2026-10-19T10:00:00+00:00"),
    [CREAR]: [201, { id: 9, name: "ERP", api_key: "tf_creada" }], // pragma: allowlist secret -- token de prueba
  });
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
});

const montar = () => render(<ClavesView />, { wrapper: conProveedores() });
const pulsar = (donde: HTMLElement, name: string) => fireEvent.click(within(donde).getByRole("button", { name }));
const fila = async (nombre: string) => (await screen.findByText(nombre)).closest("li")!;

/** Pulsa «Rotar» o «Revocar» en la clave viva y devuelve el diálogo que abre. */
async function abrir(accion: "Rotar" | "Revocar") {
  montar();
  pulsar(await fila("CRM"), accion);
  return screen.findByRole("dialog");
}

describe("Claves: listado", () => {
  it("dice el estado y el último uso de cada clave, y solo ofrece acciones a las vivas", async () => {
    montar();
    const activa = within(await fila("CRM"));
    expect(activa.getByText(/Último uso/)).toBeInTheDocument();
    expect(activa.getByRole("button", { name: "Rotar" })).toBeInTheDocument();
    expect(activa.getByRole("button", { name: "Revocar" })).toBeInTheDocument();

    const revocada = within(await fila("Vieja"));
    expect(revocada.getByText("Revocada")).toBeInTheDocument();
    expect(revocada.getByText(/Sin usar/)).toBeInTheDocument();
    expect(revocada.queryByRole("button")).not.toBeInTheDocument();
  });

  it("una clave caducada no se puede rotar: la API ya no la acepta", async () => {
    api.respuestas[LISTAR] = [200, { items: [{ ...ACTIVA, expires_at: "2020-01-01T00:00:00+00:00" }] }];
    montar();
    const caducada = within(await fila("CRM"));
    expect(caducada.getByText("Caducada")).toBeInTheDocument();
    expect(caducada.queryByRole("button", { name: "Rotar" })).not.toBeInTheDocument();
  });
});

describe("Claves: revocar", () => {
  it("pide confirmación y apaga la clave", async () => {
    const dialogo = await abrir("Revocar");
    expect(within(dialogo).getByText(/dejará de entrar al momento/)).toBeInTheDocument();
    pulsar(dialogo, "Revocar clave");

    await waitFor(() => expect(api.llamadas(REVOCAR)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // El listado se vuelve a pedir: la fila tiene que decir que ya no vale.
    await waitFor(() => expect(api.llamadas(LISTAR).length).toBeGreaterThan(1));
  });

  it("con la sesión antigua ofrece volver a entrar dentro del diálogo", async () => {
    api.respuestas[REVOCAR] = REAUTENTICACION;
    const dialogo = await abrir("Revocar");
    pulsar(dialogo, "Revocar clave");
    expect(await within(dialogo).findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});

describe("Claves: rotar", () => {
  it("entrega la clave nueva una sola vez y dice hasta cuándo vale la anterior", async () => {
    const dialogo = await abrir("Rotar");
    // Una semana de gracia por defecto, como la API.
    expect(within(dialogo).getByRole("button", { name: "Una semana" })).toHaveAttribute("aria-pressed", "true");
    pulsar(dialogo, "Un día");
    pulsar(dialogo, "Rotar clave");

    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("tf_nueva")).toBeInTheDocument();
    expect(within(aviso).getByText(/La anterior sigue valiendo hasta/)).toBeInTheDocument();
    expect(api.llamadas(ROTAR)[0].url).toBe("/api/v1/me/keys/rotate?key_id=7&grace_days=1");

    pulsar(aviso, "Ya la he guardado");
    expect(screen.queryByText("tf_nueva")).not.toBeInTheDocument();
  });

  it("sin gracia, dice que la anterior ya no vale", async () => {
    api.respuestas[ROTAR] = rotada("2026-10-12T10:00:00+00:00");
    const dialogo = await abrir("Rotar");
    pulsar(dialogo, "Ninguno");
    pulsar(dialogo, "Rotar clave");
    expect(await screen.findByText(/La anterior ya no vale/)).toBeInTheDocument();
  });
});

describe("Claves: conectar el asistente propio", () => {
  const CONECTADO = respuestaDeContrato("/api/v1/me/mcp-clients");

  it("da la URL, los pasos y lo que sale, y lista lo ya conectado con su organización", async () => {
    api.respuestas[CLIENTES] = [200, CONECTADO];
    montar();

    expect(await screen.findByLabelText("URL de conexión")).toHaveValue("https://mcp.example.test/equipo/mcp");
    pulsar(document.body, "Copiar");
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith("https://mcp.example.test/equipo/mcp"),
    );
    expect(screen.getByText(/Entra con Google/)).toBeInTheDocument();
    expect(screen.getByText(/No salen los precios de tus ofertas/)).toBeInTheDocument();

    const conexion = await fila("Claude");
    expect(conexion).toHaveTextContent(/Consulta Preventa SAP · Conectada el/);
    expect(within(conexion).getByRole("button", { name: "Desconectar Claude" })).toBeInTheDocument();
  });

  it("si el servidor no lo ofrece, no aparece ni promete nada", async () => {
    api.respuestas[CLIENTES] = [200, { ...CONECTADO, connect: null }];
    montar();
    await fila("CRM");
    await waitFor(() => expect(api.llamadas(CLIENTES)).toHaveLength(1));
    expect(screen.queryByText("Conecta tu asistente")).not.toBeInTheDocument();
    expect(screen.queryByText("Aplicaciones conectadas")).not.toBeInTheDocument();
  });

  it.each([
    ["other_provider", /entra con otro proveedor/],
    ["no_google_access", /no tiene concedido ese acceso/],
  ])("con la cuenta en %s lo dice en vez de mandar a un paso que falla", async (blocked_reason, motivo) => {
    api.respuestas[CLIENTES] = [200, { items: [], connect: { ...CONECTADO.connect, blocked_reason } }];
    montar();
    expect(await screen.findByText(motivo)).toBeInTheDocument();
    expect(screen.queryByLabelText("URL de conexión")).not.toBeInTheDocument();
  });
});

describe("Claves: crear", () => {
  async function crear(value: string, conFeed = false) {
    montar();
    fireEvent.change(await screen.findByLabelText("Nombre"), { target: { value } });
    if (conFeed) fireEvent.click(screen.getByRole("checkbox", { name: /Leer también mis alertas/ }));
    pulsar(document.body, "Crear");
  }

  it("con la sesión antigua ofrece volver a entrar en vez de un aviso mudo", async () => {
    api.respuestas[CREAR] = REAUTENTICACION;
    await crear("ERP");
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });

  it("sin marcar el feed nace con el scope por defecto y no enseña ninguna URL", async () => {
    await crear("ERP");
    expect(await screen.findByText("tf_creada")).toBeInTheDocument();
    expect(api.llamadas(CREAR)[0].cuerpo).toEqual({ name: "ERP" });
    expect(screen.queryByLabelText("URL del feed de tus alertas")).not.toBeInTheDocument();
  });

  it("con el feed pide watchlist:read y enseña la URL del feed con la clave dentro", async () => {
    await crear("Lector", true);
    const campo = await screen.findByLabelText("URL del feed de tus alertas");
    // Sin `data:read` la clave leería las alertas pero ya no el mercado.
    expect(api.llamadas(CREAR)[0].cuerpo).toEqual({ name: "Lector", scopes: "data:read,watchlist:read" });
    const url = `${window.location.origin}/api/v1/watchlist/feed.xml?token=tf_creada`;
    expect(campo).toHaveValue(url);

    pulsar(campo.closest<HTMLElement>("[role=status]")!, "Copiar");
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(url));
  });
});
