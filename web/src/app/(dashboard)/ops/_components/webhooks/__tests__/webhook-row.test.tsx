/** Un webhook en la lista global de Ops: de quién es y cómo le va, sin nada que tocar (CU-33). */
import { expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { pedidas, servir } from "@/test/respuesta-api";
import type { WebhookAmpliado } from "../../../_hooks/use-webhooks-ambito";
import { WebhookRow } from "../webhook-row";

const WEBHOOK = {
  id: 5,
  name: "Slack del equipo",
  url: "https://hooks.example.test/x",
  event_types: ["pursuit.*"],
  active: true,
  organization_id: 12,
  organization_name: "Acme",
  formato: "slack_blocks",
  failure_count: 0,
} as WebhookAmpliado;

const entrega = (id: number, event_type: string, status_code: number, estado: string | null) => ({
  id,
  webhook_id: 5,
  event_type,
  status_code,
  success: status_code === 200,
  created_at: "2026-10-22T09:00:00",
  estado,
});

// La lista global mezcla organizaciones: cada equipo gestiona las suyas en Equipo › Conexiones.
it.each([
  [true, "Activo"],
  [false, "Desactivado"],
])("(activo: %s) dice organización, «%s» y sus entregas, y no ofrece acciones", async (active, estado) => {
  const fetchMock = servir(() => [
    entrega(31, "pursuit.updated", 500, "failed"),
    entrega(32, "pursuit.created", 503, "pending"),
  ]);
  render(<WebhookRow webhook={{ ...WEBHOOK, active }} />, { wrapper: conProveedores() });
  expect(screen.getByText("Acme")).toBeInTheDocument();
  expect(screen.getByText(estado)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Ver entregas" }));
  expect(await screen.findByText("Fallo · 500")).toBeInTheDocument();
  // En cola todavía no está perdida.
  expect(screen.getByText("En cola · 503")).toBeInTheDocument();
  // Con su organización: sin ella la API busca en la personal y responde 404.
  expect(pedidas(fetchMock)).toEqual(["GET /api/v1/webhooks/5/deliveries?organization_id=12"]);
  expect(screen.getAllByRole("button")).toHaveLength(1);
});
