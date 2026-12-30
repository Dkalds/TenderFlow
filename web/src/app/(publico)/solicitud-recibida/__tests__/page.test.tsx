import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

/**
 * La página monta el contador de la conversión. `evento-solicitud.test.tsx`
 * prueba que `EventoSolicitud` cuenta bien, y seguiría en verde si la etiqueta
 * desapareciera de este `page.tsx`.
 */
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

const { track } = await import("@vercel/analytics");
const { default: SolicitudRecibida } = await import("../page");

describe("SolicitudRecibida", () => {
  beforeEach(() => sessionStorage.clear());

  it("cuenta la conversión cuando la solicitud entró", async () => {
    render(await SolicitudRecibida({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole("heading", { name: "Solicitud recibida" })).toBeInTheDocument();
    expect(track).toHaveBeenCalledExactlyOnceWith("solicitud_acceso_resultado", { estado: "ok" });
  });

  it("al que no consiguió enviar lo cuenta con su motivo, no como conversión", async () => {
    render(await SolicitudRecibida({ searchParams: Promise.resolve({ estado: "consentimiento" }) }));

    expect(track).toHaveBeenCalledExactlyOnceWith("solicitud_acceso_resultado", { estado: "consentimiento" });
  });

  // Las claves son las `ESTADO_*` de `api/routes/publico_solicitudes.py`.
  it.each([
    ["email", "Ese email no parece válido"],
    ["consentimiento", "Falta aceptar el tratamiento de los datos"],
    ["limite", "Demasiados envíos desde tu conexión"],
    ["error", "No hemos podido registrar la solicitud"],
    ["un-estado-desconocido", "No hemos podido registrar la solicitud"],
  ])("con estado «%s» dice qué falló y devuelve al formulario", async (estado, titulo) => {
    render(await SolicitudRecibida({ searchParams: Promise.resolve({ estado }) }));

    expect(screen.getByRole("heading", { name: titulo })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver al formulario" })).toHaveAttribute("href", "/#solicitar-acceso");
  });
});
