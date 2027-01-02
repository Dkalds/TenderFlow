/** Mi perfil › Mi cuenta › Conexiones: claves de API y feed (CU-14), y el asistente propio (CU-50). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiDoble, REAUTENTICACION } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { Conexiones } from "../conexiones";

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
    [CLIENTES]: [200, { items: [], connect: null }],
    [REVOCAR]: [204],
    [ROTAR]: rotada("2026-10-19T10:00:00+00:00"),
    [CREAR]: [201, { id: 9, name: "ERP", api_key: "tf_creada" }], // pragma: allowlist secret -- token de prueba
  });
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
});

const montar = () => render(<Conexiones />, { wrapper: conProveedores() });
const pulsar = (donde: HTMLElement, name: string) => fireEvent.click(within(donde).getByRole("button", { name }));
const fila = async (nombre: string) => (await screen.findByText(nombre)).closest("li")!;

/** Pulsa «Cambiar» o «Retirar» en la clave viva y devuelve el diálogo que abre. */
async function abrir(accion: "Cambiar" | "Retirar") {
  montar();
  pulsar(await fila("CRM"), accion);
  return screen.findByRole("dialog");
}

describe("Claves: listado", () => {
  it("dice el estado y el último uso de cada clave, y solo ofrece acciones a las vivas", async () => {
    montar();
    const activa = within(await fila("CRM"));
    expect(activa.getByText(/Último uso/)).toBeInTheDocument();
    expect(activa.getByRole("button", { name: "Cambiar" })).toBeInTheDocument();
    expect(activa.getByRole("button", { name: "Retirar" })).toBeInTheDocument();

    const revocada = within(await fila("Vieja"));
    expect(revocada.getByText("Retirada")).toBeInTheDocument();
    expect(revocada.getByText(/Sin usar/)).toBeInTheDocument();
    expect(revocada.queryByRole("button")).not.toBeInTheDocument();
  });

  it("una clave caducada no se puede rotar: la API ya no la acepta", async () => {
    api.respuestas[LISTAR] = [200, { items: [{ ...ACTIVA, expires_at: "2020-01-01T00:00:00+00:00" }] }];
    montar();
    const caducada = within(await fila("CRM"));
    expect(caducada.getByText("Caducada")).toBeInTheDocument();
    expect(caducada.queryByRole("button", { name: "Cambiar" })).not.toBeInTheDocument();
  });
});

describe("Claves: revocar", () => {
  it("pide confirmación y apaga la clave", async () => {
    const dialogo = await abrir("Retirar");
    expect(within(dialogo).getByText(/dejará de entrar al momento/)).toBeInTheDocument();
    pulsar(dialogo, "Retirar la clave");

    await waitFor(() => expect(api.llamadas(REVOCAR)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // El listado se vuelve a pedir: la fila tiene que decir que ya no vale.
    await waitFor(() => expect(api.llamadas(LISTAR).length).toBeGreaterThan(1));
  });

  it("con la sesión antigua ofrece volver a entrar dentro del diálogo", async () => {
    api.respuestas[REVOCAR] = REAUTENTICACION;
    const dialogo = await abrir("Retirar");
    pulsar(dialogo, "Retirar la clave");
    expect(await within(dialogo).findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});

describe("Claves: rotar", () => {
  it("entrega la clave nueva una sola vez y dice hasta cuándo vale la anterior", async () => {
    const dialogo = await abrir("Cambiar");
    // Una semana de gracia por defecto, como la API.
    expect(within(dialogo).getByRole("button", { name: "Una semana" })).toHaveAttribute("aria-pressed", "true");
    pulsar(dialogo, "Un día");
    pulsar(dialogo, "Cambiar la clave");

    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("tf_nueva")).toBeInTheDocument();
    expect(within(aviso).getByText(/La anterior sigue valiendo hasta/)).toBeInTheDocument();
    expect(api.llamadas(ROTAR)[0].url).toBe("/api/v1/me/keys/rotate?key_id=7&grace_days=1");

    pulsar(aviso, "Ya la he guardado");
    expect(screen.queryByText("tf_nueva")).not.toBeInTheDocument();
  });

  it("sin gracia, dice que la anterior ya no vale", async () => {
    api.respuestas[ROTAR] = rotada("2026-10-12T10:00:00+00:00");
    const dialogo = await abrir("Cambiar");
    pulsar(dialogo, "Ninguno");
    pulsar(dialogo, "Cambiar la clave");
    expect(await screen.findByText(/La anterior ya no vale/)).toBeInTheDocument();
  });
});

describe("Conectar el asistente propio", () => {
  const CONECTADO = respuestaDeContrato("/api/v1/me/mcp-clients");
  const abrirPasos = async () => fireEvent.click(await screen.findByRole("button", { name: "Conectar un asistente" }));

  it("da la URL, los pasos y lo que sale, y lista lo ya conectado con su organización", async () => {
    api.respuestas[CLIENTES] = [200, CONECTADO];
    montar();
    await abrirPasos();

    expect(screen.getByLabelText("URL de conexión")).toHaveValue("https://mcp.example.test/equipo/mcp");
    pulsar(document.body, "Copiar");
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith("https://mcp.example.test/equipo/mcp"),
    );
    expect(screen.getByText(/Entra con Google/)).toBeInTheDocument();
    expect(screen.getByText(/No salen los precios de tus ofertas/)).toBeInTheDocument();
    expect(await fila("Claude")).toHaveTextContent(/Consulta Preventa SAP · Conectada el/);
  });

  it("desconectar una aplicación la quita y vuelve a pedir la lista", async () => {
    api.respuestas[CLIENTES] = [200, CONECTADO];
    api.respuestas["DELETE /api/v1/me/mcp-clients/cliente-claude"] = [200, { status: "ok" }];
    montar();
    pulsar(await fila("Claude"), "Desconectar Claude");
    await waitFor(() => expect(api.llamadas("DELETE /api/v1/me/mcp-clients/cliente-claude")).toHaveLength(1));
    await waitFor(() => expect(api.llamadas(CLIENTES).length).toBeGreaterThan(1));
  });

  it("si el servidor no lo ofrece, no aparece ni promete nada", async () => {
    montar();
    await fila("CRM");
    await waitFor(() => expect(api.llamadas(CLIENTES)).toHaveLength(1));
    expect(screen.queryByText(/asistente/)).not.toBeInTheDocument();
  });

  it("mientras lo pregunta reserva su sitio en la lista", async () => {
    const { container } = montar();
    expect(container.querySelectorAll("li[aria-busy=true]")).toHaveLength(1);
    await waitFor(() => expect(container.querySelector("li[aria-busy=true]")).toBeNull());
  });

  it.each([
    ["other_provider", /entra con otro proveedor/],
    ["no_google_access", /no tiene concedido ese acceso/],
  ])("con la cuenta en %s lo dice en vez de mandar a un paso que falla", async (blocked_reason, motivo) => {
    api.respuestas[CLIENTES] = [200, { items: [], connect: { ...CONECTADO.connect, blocked_reason } }];
    montar();
    await abrirPasos();
    expect(screen.getByText(motivo)).toBeInTheDocument();
    expect(screen.queryByLabelText("URL de conexión")).not.toBeInTheDocument();
  });
});

describe("Claves: crear", () => {
  async function crear(value: string) {
    montar();
    await fila("CRM");
    pulsar(document.body, "Nueva clave");
    fireEvent.change(screen.getByLabelText("Nombre"), { target: { value } });
    pulsar(document.body, "Crear");
  }

  it("pide un nombre para reconocerla después", async () => {
    await crear("  ");
    expect(screen.getByText("Ponle un nombre para reconocerla después.")).toBeInTheDocument();
    expect(api.llamadas(CREAR)).toHaveLength(0);
  });

  it("con la sesión antigua ofrece volver a entrar en vez de un aviso mudo", async () => {
    api.respuestas[CREAR] = REAUTENTICACION;
    await crear("ERP");
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });

  it("nace con el scope por defecto y enseña la clave una sola vez", async () => {
    await crear("ERP");
    const aviso = await screen.findByRole("alert");
    expect(within(aviso).getByText("tf_creada")).toBeInTheDocument();
    // Es la única vez que se ve: el foco va a copiarla.
    expect(within(aviso).getByRole("button", { name: "Copiar" })).toHaveFocus();
    expect(api.llamadas(CREAR)[0].cuerpo).toEqual({ name: "ERP" });
    pulsar(aviso, "Ya la he guardado");
    expect(screen.queryByText("tf_creada")).not.toBeInTheDocument();
  });

  it("el enlace RSS nace con su propia clave, que solo lee tus alertas", async () => {
    montar();
    pulsar(await fila("Alertas por RSS"), "Crear enlace");
    const campo = await screen.findByLabelText("URL del feed de tus alertas");
    expect(api.llamadas(CREAR)[0].cuerpo).toEqual({ name: "Alertas por RSS", scopes: "watchlist:read" });
    const url = `${window.location.origin}/api/v1/watchlist/feed.xml?token=tf_creada`;
    expect(campo).toHaveValue(url);

    pulsar(campo.closest<HTMLElement>("[role=status]")!, "Copiar");
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(url));
  });
});
