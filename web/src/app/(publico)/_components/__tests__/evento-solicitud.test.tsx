import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";

/** Una conversión es un hecho que ocurre una vez, y dos resultados distintos en la misma sesión son dos hechos. */
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

const { track } = await import("@vercel/analytics");
const { EventoSolicitud } = await import("../evento-solicitud");

function conNavegacion(tipo: NavigationTimingType) {
  vi.spyOn(performance, "getEntriesByType").mockReturnValue([{ type: tipo } as PerformanceNavigationTiming]);
}

describe("EventoSolicitud", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    conNavegacion("navigate");
  });
  afterEach(() => vi.restoreAllMocks());

  it("cuenta una vez cada resultado, aunque se remonte", () => {
    render(<EventoSolicitud estado="email" />);
    render(<EventoSolicitud estado="ok" />);
    render(<EventoSolicitud estado="ok" />);

    expect(vi.mocked(track).mock.calls).toEqual([
      ["solicitud_acceso_resultado", { estado: "email" }],
      ["solicitud_acceso_resultado", { estado: "ok" }],
    ]);
  });

  it.each(["reload", "back_forward"] as const)("no cuenta si se llega con «%s»: no es un envío", (tipo) => {
    conNavegacion(tipo);
    render(<EventoSolicitud estado="ok" />);
    expect(track).not.toHaveBeenCalled();
  });

  it("sigue contando si el almacenamiento está bloqueado", () => {
    // Modo privado: perder la conversión entera sería peor que contar de más.
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("bloqueado");
    });
    render(<EventoSolicitud estado="ok" />);
    expect(track).toHaveBeenCalledTimes(1);
  });
});
