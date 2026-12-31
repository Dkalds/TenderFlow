/**
 * Los hooks de las tarjetas de Ops (cola de errores, revisión, feature flags):
 * qué piden, qué avisan y qué refrescan.
 */
import { expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { adminKeys, analyticsKeys, featureFlagKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

const { apiGet, apiMutate, toast } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  toast: { success: vi.fn(), info: vi.fn(), error: vi.fn() },
}));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
}));
vi.mock("@/lib/toast", () => ({ toast }));

import { useAdminUsers } from "../use-admin-users";
import { useDlq, useReencolarDlq } from "../use-dlq";
import { useGuardarFeatureFlags } from "../use-feature-flags";
import { useResolverDuplicado } from "../use-revision";
import { useDarAcceso } from "../use-solicitudes-acceso";

function montar<T>(hook: () => T) {
  const client = crearQueryClientDePrueba();
  const invalidar = vi.spyOn(client, "invalidateQueries");
  const clavesInvalidadas = () => invalidar.mock.calls.map(([filtro]) => filtro?.queryKey);
  return { client, clavesInvalidadas, ...renderHook(hook, { wrapper: conProveedores(client) }) };
}

it("useDarAcceso refresca también a las personas: su ficha dice si pueden entrar", async () => {
  apiMutate.mockResolvedValue({ status: "ok", notificado: true });
  const { result, clavesInvalidadas } = montar(() => useDarAcceso());

  act(() => result.current.mutate({ kind: "email", value: "ana@x.es" }));

  await waitFor(() => expect(clavesInvalidadas()).toContainEqual(adminKeys.users));
  expect(clavesInvalidadas()).toContainEqual(adminKeys.accessGrants);
});

it("reactivar una cuenta refresca a los invitados: su fila deja de pedirlo", async () => {
  apiGet.mockResolvedValue([]);
  apiMutate.mockResolvedValue({ status: "ok" });
  const { result, clavesInvalidadas } = montar(() => useAdminUsers());

  act(() => result.current.cambiarAcceso.mutate({ id: 3, action: "reactivate" }));

  await waitFor(() => expect(clavesInvalidadas()).toContainEqual(adminKeys.invitadosSinAcceso));
});

it("useDlq pide el estado elegido con su tope", async () => {
  apiGet.mockResolvedValue({ items: [], resumen: [], resumen_errores: [] });
  const { result } = montar(() => useDlq("agotadas"));
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(apiGet).toHaveBeenCalledWith("/api/v1/admin/dlq", { params: { query: { estado: "agotadas", limit: 50 } } });
});

it("useReencolarDlq: si no reencoló avisa en informativo, y refresca la cola y la calidad", async () => {
  apiMutate.mockResolvedValue({ reencolada: false, detalle: "Ya no estaba en la cola" });
  const { result, clavesInvalidadas } = montar(() => useReencolarDlq());
  await act(() => result.current.mutateAsync(7));
  expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/admin/dlq/7/reintentar");
  expect(toast.info).toHaveBeenCalledWith("Ya no estaba en la cola");
  expect(toast.success).not.toHaveBeenCalled();
  expect(clavesInvalidadas()).toEqual([adminKeys.dlq.all, analyticsKeys.quality]);
});

it("useResolverDuplicado manda la decisión como `aceptar` y, si falla, refresca la cola (otra persona ya decidió)", async () => {
  apiMutate.mockRejectedValue(new Error("404"));
  const { result, clavesInvalidadas } = montar(() => useResolverDuplicado());
  await act(async () => {
    await result.current.mutateAsync({ id: "placsp:1/2", aceptar: true }).catch(() => undefined);
  });
  expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/admin/revision/duplicados/placsp%3A1%2F2/resolver", {
    aceptar: true,
  });
  expect(clavesInvalidadas()).toEqual([adminKeys.revision.duplicados]);
  expect(toast.success).not.toHaveBeenCalled();
});

it("useGuardarFeatureFlags: lo guardado pasa a la caché antes de la relectura", async () => {
  apiMutate.mockResolvedValue(undefined);
  const { result, client } = montar(() => useGuardarFeatureFlags());
  const flag = { flag: "a", enabled: false, rollout_pct: 0, description: null, updated_at: null };
  const otro = { ...flag, flag: "b", enabled: true, rollout_pct: 100 };
  client.setQueryData(featureFlagKeys.list, [flag, otro]);
  await act(() => result.current.mutateAsync([{ flag: "a", enabled: true, rollout_pct: 40 }]));
  expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/feature-flags", {
    flags: [{ flag: "a", enabled: true, rollout_pct: 40 }],
  });
  expect(client.getQueryData(featureFlagKeys.list)).toEqual([{ ...flag, enabled: true, rollout_pct: 40 }, otro]);
  expect(toast.success).toHaveBeenCalledWith("Cambios guardados");
});
