/**
 * Tests for web/src/hooks/use-admin.ts
 *
 * Covers: admin detection via SessionContext, non-admin state.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SessionProvider, useSession } from "@/lib/auth";
import { useAdmin } from "@/hooks/use-admin";

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
    },
  });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <SessionProvider>{children}</SessionProvider>
      </QueryClientProvider>
    );
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useAdmin", () => {
  it("returns true when user has is_admin flag", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({
          user_id: 1,
          email: "admin@test.com",
          is_admin: true,
        }),
      }),
    );
    const { result } = renderHook(() => useAdmin(), { wrapper: createWrapper() });
    await waitFor(() => expect(result.current).toBe(true));
  });

  it.each([
    // `/auth/me` no manda `role` (`UserInfo`): solo cuenta `is_admin`.
    {
      caso: "un `role` que la API no manda",
      status: 200,
      body: { user_id: 1, email: "admin@test.com", is_admin: false, role: "admin" },
    },
    { caso: "un usuario corriente", status: 200, body: { user_id: 2, email: "user@test.com", is_admin: false } },
    { caso: "una sesión rechazada", status: 401, body: { detail: "Unauthorized" } },
  ])("$caso no da permisos de administrador", async ({ status, body }) => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: status === 200, status, json: vi.fn().mockResolvedValue(body) }),
    );
    const { result } = renderHook(() => ({ admin: useAdmin(), cargando: useSession().isLoading }), {
      wrapper: createWrapper(),
    });
    // Mientras `/auth/me` no contesta ya es `false`: hay que esperar a la respuesta.
    await waitFor(() => expect(result.current.cargando).toBe(false));
    expect(result.current.admin).toBe(false);
  });
});
