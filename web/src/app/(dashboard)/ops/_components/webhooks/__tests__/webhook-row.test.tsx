/**
 * Ficha de webhook: eliminarlo, rotar su secreto y reenviar una entrega fallida
 * (CU-33). Con los hooks reales y `fetch` doblado: importa la petición que sale.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { WebhookRow } from "../webhook-row";
import type { WebhookAmpliado } from "../../../_hooks/use-webhooks-ambito";

const WEBHOOK = {
  id: 5,
  name: "Slack del equipo",
  url: "https://hooks.example.test/x",
  event_types: ["pursuit.*"],
  active: true,
  organization_id: 12,
  formato: "slack_blocks",
  failure_count: 0,
} as WebhookAmpliado;

// Con su organización: sin ella la API busca en la personal y responde 404.
const ELIMINAR = "DELETE /api/v1/webhooks/5?organization_id=12";
const ROTAR = "POST /api/v1/webhooks/5/rotate-secret?organization_id=12";
const ENTREGAS = "GET /api/v1/webhooks/5/deliveries?organization_id=12";
const REENVIAR = "POST /api/v1/webhooks/5/deliveries/31/redeliver?organization_id=12";

const entrega = (id: number, event_type: string, status_code: number, estado: string | null) => ({
  id,
  webhook_id: 5,
  event_type,
  status_code,
  success: status_code === 200,
  created_at: "2026-10-22T09:00:00",
  estado,
});

let respuestas: Record<string, () => Response>;
let peticiones: string[];

function pintar(cambios: Partial<WebhookAmpliado> = {}, editable = true) {
  render(<WebhookRow webhook={{ ...WEBHOOK, ...cambios }} editable={editable} />, { wrapper: conProveedores() });
}

const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  peticiones = [];
  respuestas = {
    [ELIMINAR]: () => new Response(null, { status: 204 }),
    [ROTAR]: () => jsonResponse({ id: 5, secret: "whsec_nuevo", rotated_at: "2026-10-23T10:00:00+00:00" }), // pragma: allowlist secret
    [ENTREGAS]: () =>
      jsonResponse([
        entrega(31, "pursuit.updated", 500, "failed"),
        entrega(32, "pursuit.created", 503, "pending"),
        entrega(33, "ping", 0, null),
        entrega(34, "pursuit.won", 200, "delivered"),
      ]),
    [REENVIAR]: () => jsonResponse({ status: "encolada" }, 202),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (...call: unknown[]) => {
      const peticion = `${callMethod(call)} ${callUrl(call)}`;
      peticiones.push(peticion);
      return respuestas[peticion]?.() ?? jsonResponse({ detail: "no" }, 404);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("WebhookRow: lo que rompe la integración pide confirmación", () => {
  it.each([
    ["Eliminar Slack del equipo", /Confirmar la eliminación de Slack del equipo/, /no se puede deshacer/],
    ["Rotar el secreto de Slack del equipo", /Confirmar la rotación/, /deja de firmar en el acto/],
  ])("«%s» avisa con el foco en «Cancelar», y cancelar no pide nada", (boton, grupo, aviso) => {
    pintar();
    pulsar(boton);

    expect(within(screen.getByRole("group", { name: grupo })).getByText(aviso)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus();

    pulsar("Cancelar");
    expect(screen.queryByRole("group", { name: grupo })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: boton })).toHaveFocus();
    expect(peticiones).toEqual([]);
  });

  it("«Sí, eliminar» borra ese webhook en su organización", async () => {
    pintar();
    pulsar("Eliminar Slack del equipo");
    pulsar("Sí, eliminar");

    await waitFor(() => expect(peticiones.filter((p) => p.startsWith("DELETE"))).toEqual([ELIMINAR]));
    await waitFor(() => expect(screen.queryByRole("group", { name: /Confirmar la eliminación/ })).toBeNull());
  });

  it("«Sí, rotar» rota en su organización y enseña el secreto una vez", async () => {
    pintar();
    pulsar("Rotar el secreto de Slack del equipo");
    pulsar("Sí, rotar");

    expect(await screen.findByText("whsec_nuevo")).toBeInTheDocument();
    expect(peticiones.filter((p) => p === ROTAR)).toHaveLength(1);
    expect(screen.getByText(/El secreto anterior ya no firma/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /Confirmar la rotación/ })).not.toBeInTheDocument();

    pulsar("Ya lo he guardado");
    expect(screen.queryByText("whsec_nuevo")).not.toBeInTheDocument();
  });
});

describe("WebhookRow: reenviar una entrega", () => {
  it("solo las fallidas se reenvían, y la petición va a su webhook y su organización", async () => {
    pintar();
    pulsar("Ver entregas");

    // La `pending` ya está en cola, el ping no guarda cuerpo y la entregada no falló.
    fireEvent.click(await screen.findByRole("button", { name: /Reenviar la entrega/ }));
    expect(screen.getByText("En cola · 503")).toBeInTheDocument();

    await waitFor(() => expect(peticiones.filter((p) => p === REENVIAR)).toHaveLength(1));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/en cola/i)));
    // El historial se vuelve a pedir para que la fila diga que está en cola.
    await waitFor(() => expect(peticiones.filter((p) => p === ENTREGAS).length).toBeGreaterThan(1));
  });

  it("un 409 dice que esa entrega ya no se puede reenviar", async () => {
    respuestas[REENVIAR] = () => jsonResponse({ detail: "La entrega ya se completó." }, 409);
    pintar();
    pulsar("Ver entregas");
    fireEvent.click(await screen.findByRole("button", { name: /Reenviar la entrega/ }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("No se pudo reenviar la entrega", {
        description: "Esa entrega ya se completó o no se puede reenviar",
      }),
    );
  });
});

// La lista global mezcla organizaciones y no lleva interruptor.
it.each([
  [true, "Activo"],
  [false, "Desactivado"],
])("de solo lectura (activo: %s) dice organización y «%s», y no ofrece acciones", async (active, estado) => {
  pintar({ active, organization_name: "Acme" }, false);
  expect(screen.getByText("Acme")).toBeInTheDocument();
  expect(screen.getByText(estado)).toBeInTheDocument();

  pulsar("Ver entregas");
  expect(await screen.findByText("pursuit.updated")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Eliminar|Rotar el secreto|Reenviar/ })).not.toBeInTheDocument();
});
