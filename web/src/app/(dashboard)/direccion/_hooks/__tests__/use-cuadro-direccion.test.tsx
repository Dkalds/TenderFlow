/** El cuadro de Dirección (CU-24): qué ventana pide según `?periodo=` y para qué organización. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, callUrl } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA, router } from "@/test/navegacion-superficial";
import { useCuadroDireccion } from "../use-cuadro-direccion";

let fetchMock: ReturnType<typeof apiResponde>;

beforeEach(() => {
  // Solo la fecha: `waitFor` necesita los relojes de verdad.
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-03-05T10:00:00Z") });
  irA("/direccion");
  fetchMock = apiResponde(200, {});
});

const montar = (organizationId: OrganizacionActiva) =>
  renderHook(() => useCuadroDireccion(organizationId), { wrapper: conProveedores() });

/** Los parámetros de la última petición. */
function pedida(): URLSearchParams {
  const url = new URL(callUrl(fetchMock.mock.calls.at(-1)!), "http://x");
  expect(url.pathname).toBe("/api/v1/pursuits/direccion");
  return url.searchParams;
}

describe("useCuadroDireccion", () => {
  it.each([
    ["sin ?periodo=", "", "12m", "2025-03-05T00:00:00.000Z"],
    ["con ?periodo=historico", "?periodo=historico", "historico", null],
    ["con un ?periodo= que no existe", "?periodo=siempre", "12m", "2025-03-05T00:00:00.000Z"],
  ])("%s pide la ventana que toca, sin tope", async (_caso, search, periodo, desde) => {
    irA(`/direccion${search}`);
    const { result } = montar(7);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.periodo).toBe(periodo);
    expect(pedida().get("organization_id")).toBe("7");
    expect(pedida().get("period_from")).toBe(desde);
    expect(pedida().has("period_to")).toBe(false);
  });

  it("no pide nada mientras no se sabe la organización", () => {
    montar(undefined);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sin organización de equipo (null) pide la personal, sin organization_id", async () => {
    const { result } = montar(null);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(pedida().has("organization_id")).toBe(false);
  });

  it("cambiar el periodo pide su ventana y reescribe ?periodo= sin navegar; el de por defecto lo quita", async () => {
    const { result } = montar(7);

    act(() => result.current.cambiarPeriodo("anio"));
    await waitFor(() => expect(result.current.periodo).toBe("anio"));
    await waitFor(() => expect(pedida().get("period_from")).toBe("2026-01-01T00:00:00.000Z"));
    expect(window.location.search).toBe("?periodo=anio");

    act(() => result.current.cambiarPeriodo("12m"));
    await waitFor(() => expect(result.current.periodo).toBe("12m"));
    expect(window.location.search).toBe("");
    expect(router.push).not.toHaveBeenCalled();
    expect(router.replace).not.toHaveBeenCalled();
  });
});
