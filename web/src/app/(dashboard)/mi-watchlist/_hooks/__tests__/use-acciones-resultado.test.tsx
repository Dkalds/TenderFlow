/** Las acciones de un resultado de las reglas: descartar con vuelta atrás y abrir oportunidad. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, cuerpoEnviado, pedidas, servir } from "@/test/respuesta-api";

const { toast, push, rol } = vi.hoisted(() => ({
  rol: { activo: "member" as string | undefined },
  // El fallo lo avisa el global de mutaciones, con `toast.error`.
  toast: Object.assign(vi.fn(), { error: vi.fn() }),
  push: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/hooks/use-organization", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
  useRolActivo: () => rol.activo,
}));

import { useAccionesResultado } from "../use-acciones-resultado";

const ITEM = { id_externo: "EXP-1", titulo: "Implantación" } as Parameters<
  ReturnType<typeof useAccionesResultado>["descartar"]
>[0];

let fetchMock: ReturnType<typeof servir>;

beforeEach(() => {
  fetchMock = servir((url) => (url.includes("/pursuits") ? { id: 5, organization_id: 7 } : { ids: ["EXP-1"] }));
});
const montar = () => renderHook(() => useAccionesResultado(), { wrapper: conProveedores() });

describe("useAccionesResultado", () => {
  it.each([
    ["member", true],
    [undefined, true],
    ["viewer", false],
  ])("con el rol %s, ¿ofrece las acciones? %s", (activo, puede) => {
    rol.activo = activo;
    expect(montar().result.current.puede).toBe(puede);
    rol.activo = "member";
  });

  it("ofrece «Deshacer» aunque descartar el último resultado desmonte la lista", async () => {
    const { result, unmount } = montar();
    act(() => void result.current.descartar(ITEM));
    unmount();

    await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
    const { action } = toast.mock.calls[0][1] as { action: { label: string; onClick: () => void } };
    expect(action.label).toBe("Deshacer");

    action.onClick();
    await waitFor(() =>
      expect(pedidas(fetchMock)).toContain("DELETE /api/v1/radar/dismissals/EXP-1?organization_id=7"),
    );
  });

  it("posponer manda el plazo, dice cuándo vuelve y se puede deshacer", async () => {
    const { result } = montar();
    await act(async () => void (await result.current.posponer(ITEM)));
    expect(cuerpoEnviado(fetchMock)).toMatchObject({
      id_externo: "EXP-1",
      accion: "posponer",
      dias: 7,
    });
    expect(toast).toHaveBeenCalledWith(
      "Te lo recordamos en 7 días",
      expect.objectContaining({ action: expect.objectContaining({ label: "Deshacer" }) }),
    );
  });

  it("si el descarte falla no dice que se descartó", async () => {
    apiResponde(500, { detail: "no" });
    const { result } = montar();
    await act(async () => void (await result.current.descartar(ITEM)));
    expect(toast).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it("abrir crea la oportunidad y lleva a ella", async () => {
    const { result } = montar();
    act(() => result.current.abrir(ITEM));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/5"));
  });
});
