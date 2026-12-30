import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useAdmin } from "@/hooks/use-admin";
import { SessionProvider, useSession } from "@/lib/auth";
import { conProveedores } from "@/test/proveedores";
import { apiResponde } from "@/test/respuesta-api";

afterEach(() => vi.unstubAllGlobals());

describe("useAdmin", () => {
  it.each([
    ["con is_admin es administrador", 200, { user_id: 1, is_admin: true }, true],
    // `/auth/me` no manda `role` (`UserInfo`): solo cuenta `is_admin`.
    ["con role=admin pero sin is_admin no", 200, { user_id: 1, is_admin: false, role: "admin" }, false],
    ["sin sesión no", 401, { detail: "Unauthorized" }, false],
  ])("%s", async (_caso, status, sesion, esperado) => {
    apiResponde(status, sesion);
    const Proveedores = conProveedores();
    const { result } = renderHook(() => ({ admin: useAdmin(), cargando: useSession().isLoading }), {
      wrapper: ({ children }) => (
        <Proveedores>
          <SessionProvider>{children}</SessionProvider>
        </Proveedores>
      ),
    });
    await waitFor(() => expect(result.current).toEqual({ admin: esperado, cargando: false }));
  });
});
