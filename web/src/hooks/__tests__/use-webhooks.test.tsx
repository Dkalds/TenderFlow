import { expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));

import { useCreateWebhook, usePingWebhook, useUpdateWebhook, useWebhookEventTypes } from "@/hooks/use-webhooks";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, callUrl, escrituras } from "@/test/respuesta-api";

it("toma los tipos de evento del backend, no de una lista local", async () => {
  const fetchMock = apiResponde(200, { event_types: ["*", "watchlist_match"] });

  const { result } = renderHook(() => useWebhookEventTypes(), { wrapper: conProveedores() });
  await waitFor(() => expect(result.current.data).toEqual(["*", "watchlist_match"]));

  expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/webhooks/event-types");
});

it("el alta devuelve el secret, que solo viaja esta vez", async () => {
  const alta = { name: "n", url: "https://x.test", event_types: ["*"] };
  apiResponde(200, { id: 7, ...alta, secret: "shhh" }); // pragma: allowlist secret (literal de stub)

  const { result } = renderHook(() => useCreateWebhook(), { wrapper: conProveedores() });
  await expect(act(() => result.current.mutateAsync(alta))).resolves.toMatchObject({ secret: "shhh" }); // pragma: allowlist secret (literal de stub)
});

// Sin `organization_id` la API busca el webhook de un equipo en la organización personal: 404.
it("probar un webhook de equipo y activarlo o desactivarlo mandan su organización", async () => {
  const fetchMock = apiResponde(200, { success: true, status_code: 200, attempts: 1 });
  const { result } = renderHook(() => ({ probar: usePingWebhook(12), cambiar: useUpdateWebhook(12) }), {
    wrapper: conProveedores(),
  });

  await act(() => result.current.probar.mutateAsync(5));
  await act(() => result.current.cambiar.mutateAsync({ id: 5, active: false }));

  expect(escrituras(fetchMock)).toEqual([
    ["POST", "/api/v1/webhooks/5/ping?organization_id=12", undefined],
    ["PATCH", "/api/v1/webhooks/5?organization_id=12", { active: false }],
  ]);
});

it.each([
  ["correcta se confirma", { success: true, status_code: 200, attempts: 1 }, "success", "Entrega correcta (HTTP 200)"],
  [
    "fallida informa del motivo",
    { success: false, error: "connection refused", attempts: 3 },
    "warning",
    "La entrega falló tras 3 intento(s): connection refused",
  ],
] as const)("ping de prueba: una entrega %s", async (_caso, cuerpo, nivel, mensaje) => {
  apiResponde(200, cuerpo);

  const { result } = renderHook(() => usePingWebhook(), { wrapper: conProveedores() });
  await act(() => result.current.mutateAsync(1));

  expect(toast[nivel]).toHaveBeenCalledWith(mensaje);
});
