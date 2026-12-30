/**
 * `toast()` sin Sonner en el First Load: lo que se pide antes de que Sonner
 * llegue se entrega al llegar, en orden; después, la llamada es directa.
 */
import { beforeEach, expect, it, vi } from "vitest";

const sonner = vi.hoisted(() =>
  Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), warning: vi.fn(), dismiss: vi.fn() }),
);
vi.mock("sonner", () => ({ toast: sonner }));

// Si Sonner ya llegó es estado del módulo: cada test estrena uno.
let modulo: typeof import("@/lib/toast");

beforeEach(async () => {
  vi.clearAllMocks();
  vi.resetModules();
  modulo = await import("@/lib/toast");
});

it("guarda las llamadas hasta que llega Sonner y las entrega en orden", async () => {
  modulo.toast.success("Guardado", { description: "detalle" });
  modulo.toast("Regla en pausa");
  modulo.toast.error("Falló");
  expect(sonner.success).not.toHaveBeenCalled();

  await modulo.cargarSonner();

  expect(sonner.success).toHaveBeenCalledWith("Guardado", { description: "detalle" });
  expect(sonner).toHaveBeenCalledWith("Regla en pausa");
  expect(sonner.error).toHaveBeenCalledWith("Falló");
  expect(sonner.success).toHaveBeenCalledBefore(sonner);
});

it("con Sonner ya cargado, la llamada es inmediata", async () => {
  await modulo.cargarSonner();
  modulo.toast.warning("Cuidado");
  modulo.toast.dismiss();
  expect(sonner.warning).toHaveBeenCalledWith("Cuidado");
  expect(sonner.dismiss).toHaveBeenCalledWith(undefined);
});
