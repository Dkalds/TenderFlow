import { beforeEach, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";

const sesion = vi.hoisted(() => ({ isAuthenticated: true }));
vi.mock("@/lib/auth", () => ({ useSession: () => sesion }));
vi.mock("@/lib/analytics", async (original) => ({
  ...(await original<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));

import { CorreoTelemetry } from "@/components/correo-telemetry";
import { registrarEvento } from "@/lib/analytics";

const FICHA = "/detalle?lic=PA-S%202026%2F000058&desde=resumen&intencion=interesa";

beforeEach(() => {
  vi.mocked(registrarEvento).mockReset();
  window.localStorage.clear();
  sesion.isAuthenticated = true;
});

/** Abre `url` como lo haría el enlace del correo: carga completa de la consola. */
async function abrir(url: string) {
  window.history.replaceState(null, "", url);
  const { unmount } = render(<CorreoTelemetry />);
  await Promise.resolve();
  unmount();
}

it("cuenta el clic, quita solo su marca y reconoce el segundo clic del mismo correo", async () => {
  await abrir(`${FICHA}&correo=resumen.2026123007-daily.interesa`);
  const llegada = { espacio: "correo", origen: "correo" };
  expect(registrarEvento).toHaveBeenLastCalledWith("espacio_abierto", {
    ...llegada,
    resumen_enlace: "interesa",
    correo_nuevo: "resumen",
  });
  const query = new URLSearchParams(window.location.search);
  expect(Object.fromEntries(query)).toEqual({
    lic: "PA-S 2026/000058",
    desde: "resumen",
    intencion: "interesa",
  });

  await abrir("/radar?alertas=1&correo=resumen.2026123007-daily.radar");
  expect(registrarEvento).toHaveBeenLastCalledWith("espacio_abierto", { ...llegada, resumen_enlace: "radar" });

  // Otros correos, aunque salgan en la misma pasada.
  for (const serie of ["7", "42"]) {
    await abrir(`/ajustes?vista=notificaciones&correo=aviso.2026123007-${serie}.ajustes`);
    expect(registrarEvento).toHaveBeenLastCalledWith("espacio_abierto", {
      ...llegada,
      aviso_enlace: "ajustes",
      correo_nuevo: "aviso",
    });
  }
  expect(registrarEvento).toHaveBeenCalledTimes(4);
});

it.each(["/radar", "/radar?correo=ana@example.com", "/radar?correo=resumen.2026123007-daily.otro"])(
  "no cuenta %s",
  async (url) => {
    await abrir(url);
    expect(registrarEvento).not.toHaveBeenCalled();
  },
);

it("sin sesión espera: la marca sigue en la URL para después de entrar", async () => {
  sesion.isAuthenticated = false;
  window.history.replaceState(null, "", "/radar?correo=resumen.2026123007-daily.radar");
  const { rerender } = render(<CorreoTelemetry />);
  await Promise.resolve();
  expect(registrarEvento).not.toHaveBeenCalled();
  expect(window.location.search).toBe("?correo=resumen.2026123007-daily.radar");

  sesion.isAuthenticated = true;
  rerender(<CorreoTelemetry />);
  await waitFor(() => expect(registrarEvento).toHaveBeenCalledOnce());
  expect(window.location.search).toBe("");
});
