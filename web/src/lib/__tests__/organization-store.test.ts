/** La organización que trae el enlace de un aviso push (`?org=`) se elige al cargar. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const elegida = async (ruta: string) => {
  window.history.replaceState(null, "", ruta);
  const { useOrganizationStore } = await import("@/lib/organization-store");
  return useOrganizationStore.getState().activeOrganizationId;
};

beforeEach(async () => {
  vi.resetModules();
  localStorage.clear();
  const { useOrganizationStore } = await import("@/lib/organization-store");
  useOrganizationStore.getState().setActiveOrganizationId(1);
  vi.resetModules();
});

afterEach(() => window.history.replaceState(null, "", "/"));

describe("?org=", () => {
  it("gana a la que estaba elegida", async () => {
    expect(await elegida("/oportunidades/7?tab=conversacion&org=3")).toBe(3);
  });

  it.each(["/resumen", "/resumen?org=", "/resumen?org=abc", "/resumen?org=-2", "/resumen?org=1.5"])(
    "sin una válida se queda la elegida: %s",
    async (ruta) => {
      expect(await elegida(ruta)).toBe(1);
    },
  );
});
