import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type * as React from "react";

const { notifyQueryError } = vi.hoisted(() => ({ notifyQueryError: vi.fn() }));

vi.mock("next-themes", () => ({ ThemeProvider: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("nuqs/adapters/next/app", () => ({ NuqsAdapter: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }));
vi.mock("@/lib/query-feedback", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/query-feedback")>()),
  notifyQueryError,
}));
// `SessionProvider` pide /api/v1/auth/me al montar.
vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("null", { status: 401 })));

import { QueryObserver } from "@tanstack/react-query";
import { crearQueryClient, Providers } from "@/components/providers";
import { analyticsKeys, pursuitKeys } from "@/lib/query-keys";

it("Providers pinta a sus hijos", () => {
  render(
    <Providers>
      <span>contenido</span>
    </Providers>,
  );
  expect(screen.getByText("contenido")).toBeInTheDocument();
});

describe("crearQueryClient — la política común de consultas", () => {
  it("conserva la caché 30 minutos; lo fresco lo sigue decidiendo `staleTime`", () => {
    // Con los 5 min de React Query, volver a una pantalla pintaba esqueletos y relanzaba sus agregados.
    const queries = crearQueryClient().getDefaultOptions().queries;
    expect(queries?.gcTime).toBe(30 * 60 * 1000);
    expect(queries?.staleTime).toBe(5 * 60 * 1000);
  });

  // Los agregados de mercado cambian a diario; lo que mueve el equipo, o avisa, en cualquier momento.
  it.each([
    [false, "los agregados", analyticsKeys.overview({ ccaa: "MD" })],
    [false, "el Radar", ["radar", "scoring", 7, null]],
    [false, "las métricas del pipeline", [...pursuitKeys.metrics, 7]],
    [true, "la agenda", [...pursuitKeys.agenda, { soloMios: false, tecnologia: null, ccaa: null }, 7]],
    [true, "los avisos", ["notifications"]],
    [true, "la lista de oportunidades", [...pursuitKeys.list({}), 7]],
    [true, "una oportunidad", [...pursuitKeys.detail("10"), 7]],
    [true, "sus tareas", [...pursuitKeys.tasks("10"), 7]],
    [true, "el reparto del equipo", pursuitKeys.direccionCarga(7)],
  ])("refrescar al volver a la pestaña: %s para %s", (refresca, _que, queryKey) => {
    expect(crearQueryClient().defaultQueryOptions({ queryKey }).refetchOnWindowFocus).toBe(refresca);
  });

  it("una consulta que falla llega al aviso de error, con el `meta` que decide si se calla", async () => {
    const error = new Error("sin red");
    const meta = { errorTitle: "No se pudo cargar" };
    await expect(
      crearQueryClient().fetchQuery({ queryKey: ["falla"], queryFn: () => Promise.reject(error), retry: false, meta }),
    ).rejects.toBe(error);

    expect(notifyQueryError.mock.calls).toEqual([[error, meta]]);
  });

  it("una consulta cancelada no llega al aviso de error", async () => {
    // Es la petición del filtro anterior: se queda sin observadores y React Query aborta su `signal`.
    const client = crearQueryClient();
    const observer = new QueryObserver(client, {
      queryKey: ["cancelable"],
      queryFn: ({ signal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(new DOMException("The operation was aborted.", "AbortError")));
        }),
    });
    observer.subscribe(() => {})();
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(notifyQueryError).not.toHaveBeenCalled();
    expect(client.getQueryState(["cancelable"])).toMatchObject({ status: "pending", fetchStatus: "idle" });
  });
});
