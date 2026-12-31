/**
 * Equipo › Conexiones: a qué programas avisa Outvey, cuál no responde y cómo se arregla
 * (CU-33). Con los hooks reales y `fetch` doblado: importa la petición que sale.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Organization } from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, REAUTENTICACION, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ConexionesView } from "../conexiones-view";

const EQUIPO: Organization = { id: 12, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" };
const conexion = (id: number, name: string, resto: object = {}) => ({
  id,
  name,
  url: `https://${name.toLowerCase()}.example/avisos`,
  event_types: ["pursuit.state_changed"],
  active: true,
  organization_id: 12,
  formato: "json",
  failure_count: 0,
  last_status: 200,
  last_triggered_at: null,
  created_at: null,
  created_by: 3,
  ...resto,
});
const entrega = (id: number, status_code: number, estado: string | null, event_type = "pursuit.state_changed") => ({
  id,
  webhook_id: 5,
  event_type,
  status_code,
  success: status_code === 200,
  created_at: "2026-10-22T09:00:00",
  estado,
});
const SLACK = conexion(4, "Slack", { formato: "slack_blocks" });
const CRM = conexion(5, "CRM", { last_status: 401 });

let respuestas: Record<string, unknown>;
let conexiones: ReturnType<typeof conexion>[];
let fetchMock: ReturnType<typeof servir>;

beforeEach(() => {
  conexiones = [SLACK, CRM];
  respuestas = {
    "GET /api/v1/webhooks/event-types": {
      event_types: ["*", "pursuit.state_changed", "pursuit.decided", "plazo.recordatorio", "pursuit.commented"],
    },
    "GET /api/v1/webhooks/5/deliveries": [
      entrega(33, 401, "failed"),
      entrega(32, 401, "failed", "pursuit.commented"),
      entrega(31, 200, "delivered"),
    ],
    "GET /api/v1/organizations/12/api-keys": { items: [] },
    "GET /api/v1/organizations/12/members": [],
  };
  fetchMock = servir((url, metodo) => {
    const ruta = `${metodo} ${url.split("?")[0]}`;
    if (ruta === "GET /api/v1/webhooks") return conexiones;
    const doble = respuestas[ruta];
    if (doble instanceof Response) return doble.clone();
    return doble ?? (ruta.endsWith("/deliveries") ? [] : respuesta(404, { detail: "no" }));
  });
});

const pintar = (organizacion = EQUIPO) =>
  render(<ConexionesView organizacion={organizacion} />, { wrapper: conProveedores() });
const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const enchufe = (nombre: RegExp) => screen.findByRole("button", { name: nombre });
const escribir = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("lo que se ve al entrar", () => {
  it("dice cuál no responde y abre esa, con la causa y lo que la arregla", async () => {
    pintar();
    expect(await screen.findByRole("heading", { level: 2, name: /CRM no responde\./ })).toBeInTheDocument();
    expect(await enchufe(/^CRM crm\.example No responde$/)).toHaveAttribute("aria-pressed", "true");
    expect(await enchufe(/^Slack Canal de Slack Responde$/)).toHaveAttribute("aria-pressed", "false");
    expect(await screen.findByText(/Los 2 últimos no han llegado: CRM contesta que no nos conoce/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Llegaron 1 de 3" })).toBeInTheDocument();
    // Todo se pide con la organización: sin ella la API busca en la personal y responde 404.
    const sueltas = pedidas(fetchMock, "/webhooks").filter((p) => !/event-types|organization_id=12/.test(p));
    expect(sueltas).toEqual([]);
  });

  it("uno a uno, cada aviso dice qué era y si llegó", async () => {
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: "Ver uno a uno" }));
    const filas = within(screen.getByRole("list", { name: "Últimos avisos a CRM" })).getAllByRole("listitem");
    expect(filas).toHaveLength(3);
    expect(filas[1]).toHaveTextContent(/Alguien escribe en una oferta.*No llegó \(401\)/);
    expect(filas[2]).toHaveTextContent(/Llegó$/);
  });

  it("si la lista no se puede leer, lo dice y no promete que no haya ninguna", async () => {
    fetchMock = servir(() => respuesta(500, { detail: "x" }));
    pintar();
    expect(await screen.findByText("No se pudo leer a qué programas avisa Outvey")).toBeInTheDocument();
    expect(screen.queryByText(/ningún programa/)).not.toBeInTheDocument();
  });

  it("una organización personal no ofrece llaves: la API las rechaza", async () => {
    pintar({ ...EQUIPO, is_personal: true });
    await enchufe(/^CRM/);
    expect(screen.queryByText(/llave/)).not.toBeInTheDocument();
    expect(pedidas(fetchMock, "api-keys")).toEqual([]);
  });
});

describe("arreglar la que falla", () => {
  it("probar dice ahí mismo si ha llegado, y reenviar manda solo las perdidas", async () => {
    respuestas["POST /api/v1/webhooks/5/ping"] = { success: true, status_code: 200, attempts: 1 };
    respuestas["POST /api/v1/webhooks/5/deliveries/33/redeliver"] = respuesta(202, { status: "encolada" });
    // Entre tanto, otra persona ya la reenvió: las demás siguen.
    respuestas["POST /api/v1/webhooks/5/deliveries/32/redeliver"] = respuesta(409, { detail: "ya" });
    pintar();
    await enchufe(/^CRM/);
    conexiones = [SLACK, { ...CRM, last_status: 200 }];
    pulsar("Probar");
    expect(await screen.findByText("La prueba ha llegado.")).toBeInTheDocument();
    // Ya no es la que falla, pero sigue abierta: quien la arregla quiere ver el resultado.
    expect(await enchufe(/^CRM crm\.example Responde$/)).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(await screen.findByRole("button", { name: "Reenviar los 2 que faltan" }));
    expect(await screen.findByText(/En cola: un aviso sale/)).toBeInTheDocument();
    expect(escrituras(fetchMock).map(([metodo, url]) => `${metodo} ${url}`)).toEqual([
      "POST /api/v1/webhooks/5/ping?organization_id=12",
      "POST /api/v1/webhooks/5/deliveries/33/redeliver?organization_id=12",
      "POST /api/v1/webhooks/5/deliveries/32/redeliver?organization_id=12",
    ]);
  });

  it("si la prueba no llega por otra causa, dice esa y no la de antes", async () => {
    respuestas["POST /api/v1/webhooks/5/ping"] = { success: false, error: "x", attempts: 1 };
    pintar();
    await enchufe(/^CRM/);
    pulsar("Probar");
    expect(await screen.findByText("La prueba no ha llegado: CRM no contesta.")).toBeInTheDocument();
  });

  it("cambiar la clave pide confirmarlo y enseña la nueva una vez, aunque se abra otra conexión", async () => {
    respuestas["POST /api/v1/webhooks/5/rotate-secret"] = { id: 5, secret: "whsec_nuevo", rotated_at: "2026-10-23" }; // pragma: allowlist secret
    pintar();
    await enchufe(/^CRM/);
    // El de la causa y el de abajo hacen lo mismo.
    fireEvent.click(screen.getAllByRole("button", { name: "Cambiar la clave" })[0]);
    const pregunta = screen.getByRole("group", { name: /¿Cambiar la clave/ });
    expect(within(pregunta).getByRole("button", { name: "Cancelar" })).toHaveFocus();
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(within(pregunta).getByRole("button", { name: "Cambiar la clave" }));
    expect(await screen.findByText("whsec_nuevo")).toBeInTheDocument();
    expect(screen.getByText(/Ponla ya en CRM: la anterior ha dejado de valer/)).toBeInTheDocument();
    pulsar(/^Slack Canal/);
    expect(screen.getByText("whsec_nuevo")).toBeInTheDocument();
    pulsar("Ya la he guardado");
    expect(screen.queryByText("whsec_nuevo")).not.toBeInTheDocument();
    // Slack no comprueba la firma: ofrecer cambiar su clave no serviría de nada.
    expect(screen.queryByRole("button", { name: "Cambiar la clave" })).not.toBeInTheDocument();
  });

  it("con otra ya abierta cuando contesta la API, la clave nueva sale igual y el cable deja de probarse", async () => {
    const enEspera: ((cuerpo: unknown) => void)[] = [];
    const luego = () => new Promise((resuelve) => enEspera.push(resuelve));
    respuestas["POST /api/v1/webhooks/5/ping"] = luego();
    respuestas["POST /api/v1/webhooks/5/rotate-secret"] = luego();
    pintar();
    await enchufe(/^CRM/);
    pulsar("Probar");
    fireEvent.click(screen.getAllByRole("button", { name: "Cambiar la clave" })[0]);
    fireEvent.click(
      within(screen.getByRole("group", { name: /¿Cambiar la clave/ })).getByRole("button", {
        name: "Cambiar la clave",
      }),
    );
    pulsar(/^Slack Canal/);
    enEspera[0]({ success: true, status_code: 200, attempts: 1 });
    enEspera[1]({ id: 5, secret: "whsec_tarde", rotated_at: "2026-10-23" }); // pragma: allowlist secret

    expect(await screen.findByText("whsec_tarde")).toBeInTheDocument();
    pulsar(/^CRM/);
    await waitFor(() => expect(screen.getByRole("button", { name: "Probar" })).toBeEnabled());
  });

  it("quitarla avisa de que no se deshace; cancelar devuelve el foco y no pide nada", async () => {
    respuestas["DELETE /api/v1/webhooks/5"] = respuesta(204);
    pintar();
    await enchufe(/^CRM/);
    pulsar("Quitar");
    expect(screen.getByRole("group", { name: /no se puede deshacer/ })).toBeInTheDocument();
    pulsar("Cancelar");
    expect(screen.getByRole("button", { name: "Quitar" })).toHaveFocus();
    expect(escrituras(fetchMock)).toEqual([]);

    pulsar("Quitar");
    conexiones = [SLACK];
    fireEvent.click(
      within(screen.getByRole("group", { name: /¿Quitar CRM\?/ })).getByRole("button", { name: "Quitar" }),
    );
    await waitFor(() => expect(screen.queryByRole("button", { name: /^CRM/ })).not.toBeInTheDocument());
    expect(escrituras(fetchMock)[0][1]).toBe("/api/v1/webhooks/5?organization_id=12");
  });
});

describe("pausar, reanudar y cambiar", () => {
  it("parada por fallar, prueba y reanuda; y si quien la conectó se fue, lo dice", async () => {
    conexiones = [conexion(5, "CRM", { active: false, last_status: 0 })];
    const base = { organization_id: 12, created_at: "2026-01-01", updated_at: "2026-01-01" };
    respuestas["GET /api/v1/organizations/12/members"] = [
      { ...base, user_id: 3, role: "admin", status: "revoked", display_name: "Diego Paz", email: "d@acme.test" },
    ];
    respuestas["PATCH /api/v1/webhooks/5"] = conexion(5, "CRM", { last_status: 0 });
    pintar();
    expect(await screen.findByRole("heading", { level: 2, name: /CRM está parada/ })).toBeInTheDocument();
    pulsar("Reanudar");
    await waitFor(() =>
      expect(escrituras(fetchMock)).toEqual([["PATCH", "/api/v1/webhooks/5?organization_id=12", { active: true }]]),
    );
    expect(await screen.findByText(/La conectó Diego Paz, que ya no lleva el equipo/)).toBeInTheDocument();
  });

  it("cambiar solo el nombre no toca de qué avisa: una familia entera sigue siéndolo", async () => {
    conexiones = [conexion(5, "CRM", { event_types: ["pursuit.*"] })];
    respuestas["PATCH /api/v1/webhooks/5"] = conexiones[0];
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: "Cambiar" }));
    await waitFor(() => expect(screen.getByLabelText("Dirección que recibe los avisos")).toHaveFocus());
    escribir("Nombre", "CRM nuevo");
    pulsar("Guardar");
    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(escrituras(fetchMock)[0][2]).toEqual({
      name: "CRM nuevo",
      url: "https://crm.example/avisos",
      formato: "json",
    });
    expect(await screen.findByRole("button", { name: "Cambiar" })).toHaveFocus();
  });
});

describe("conectar un programa", () => {
  beforeEach(() => {
    conexiones = [];
  });

  it("sin ninguna, el formulario ya está abierto; vacío no crea nada", async () => {
    pintar();
    expect(await screen.findByRole("heading", { name: "¿Qué quieres conectar?" })).toBeInTheDocument();
    pulsar("Otro programa");
    pulsar(/^Cambia de fase/);
    pulsar("Se decide si ir a por ella");
    pulsar("Conectar y probar");
    expect(await screen.findByText("Escribe un nombre.")).toBeInTheDocument();
    expect(screen.getByLabelText("Dirección que recibe los avisos")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("group", { name: "Avisar cuando" })).toHaveAccessibleDescription(
      "Elige al menos un aviso.",
    );
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("Slack se conecta con su enlace, se prueba solo y no enseña ninguna clave", async () => {
    respuestas["POST /api/v1/webhooks"] = { ...SLACK, id: 9, secret: "whsec_1" }; // pragma: allowlist secret
    respuestas["POST /api/v1/webhooks/9/ping"] = { success: true, status_code: 200, attempts: 1 };
    pintar();
    fireEvent.change(await screen.findByLabelText("Enlace que te da Slack"), {
      target: { value: "https://hooks.slack.com/x" },
    });
    conexiones = [{ ...SLACK, id: 9 }];
    pulsar("Conectar y probar");
    expect(await screen.findByText("Conectada. La prueba ha llegado.")).toBeInTheDocument();
    expect(screen.queryByText("whsec_1")).not.toBeInTheDocument();
    const alta = {
      name: "Slack",
      url: "https://hooks.slack.com/x",
      formato: "slack_blocks",
      event_types: ["pursuit.state_changed", "pursuit.decided"],
      organization_id: 12,
    };
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/webhooks", alta],
      ["POST", "/api/v1/webhooks/9/ping?organization_id=12", undefined],
    ]);
  });

  it("otro programa necesita su clave de firma: se enseña aunque la prueba falle", async () => {
    respuestas["POST /api/v1/webhooks"] = { ...CRM, id: 9, secret: "whsec_1" }; // pragma: allowlist secret
    respuestas["POST /api/v1/webhooks/9/ping"] = respuesta(500, { detail: "x" });
    pintar();
    await screen.findByLabelText("Enlace que te da Slack");
    pulsar("Otro programa");
    escribir("Dirección que recibe los avisos", "https://crm.example/avisos");
    escribir("Nombre", "CRM");
    conexiones = [{ ...CRM, id: 9 }];
    pulsar("Conectar y probar");
    expect(await screen.findByText("whsec_1")).toBeInTheDocument();
    expect(screen.queryByText(/La prueba ha llegado/)).not.toBeInTheDocument();
  });

  it("una dirección que la API no admite se dice en su campo, y con la sesión antigua se vuelve a entrar", async () => {
    respuestas["POST /api/v1/webhooks"] = respuesta(422, { detail: "La URL del webhook no está permitida." });
    pintar();
    const enlace = await screen.findByLabelText("Enlace que te da Slack");
    fireEvent.change(enlace, { target: { value: "https://interna.example/x" } });
    pulsar("Conectar y probar");
    await waitFor(() => expect(enlace).toHaveAccessibleDescription(/no puede mandar avisos a esa dirección/));
    expect(enlace).toHaveFocus();

    respuestas["POST /api/v1/webhooks"] = respuesta(...REAUTENTICACION);
    fireEvent.change(enlace, { target: { value: "https://hooks.slack.com/x" } });
    pulsar("Conectar y probar");
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });
});
