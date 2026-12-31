/** El espacio Ops: seis vistas, sus contadores y los `?vista=` que ya no son vista propia. */
import { describe, expect, it, vi } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

// Cada vista tiene su propio test; aquí importa cuál se monta y con qué.
vi.mock("../_components/health-strip", () => ({ OpsHealthStrip: () => <p>tira de salud</p> }));
vi.mock("../_components/observabilidad-view", () => ({ default: () => <p>vista hoy</p> }));
vi.mock("../_components/clientes-view", () => ({ default: () => <p>vista clientes</p> }));
vi.mock("../_components/ejecuciones-view", () => ({ default: () => <p>vista ejecuciones</p> }));
vi.mock("../_components/calidad-datos-view", () => ({ default: () => <p>vista datos</p> }));
vi.mock("../_components/active-learning-view", () => ({ default: () => <p>vista etiquetado</p> }));
vi.mock("../_components/administracion-view", () => ({
  default: ({ ancla }: { ancla?: string }) => <p>vista administración{ancla ? ` en ${ancla}` : ""}</p>,
}));

import OpsPage from "../page";
import { montarOps, pedidas } from "./montar-ops";

function montar(ruta = "/ops", admin = true) {
  irA(ruta);
  return montarOps(
    <OpsPage />,
    (url) => {
      if (url.startsWith("/api/v1/admin/ejecuciones")) {
        return {
          ventana_dias: 7,
          horizonte_dias: 90,
          pasos_en_error: 2,
          pasos: [],
          trabajos: [],
          generado_at: "2026-10-09T02:00:00+00:00",
        };
      }
      if (url.startsWith("/api/v1/analytics/quality")) {
        return { duplicados_pendientes: 4, organos_revision_pendiente: null };
      }
      if (url === "/api/v1/admin/solicitudes-acceso/invitados") {
        return [
          { id: 1, email: "a@x.es", tiene_acceso: false, caducada: false },
          { id: 2, email: "b@x.es", tiene_acceso: false, caducada: true },
          { id: 3, email: "c@x.es", tiene_acceso: true, caducada: true },
        ];
      }
      if (!url.startsWith("/api/v1/admin/solicitudes-acceso")) return {};
      return [1, 2, 3].map((id) => ({ id, email: `${id}@x.es`, estado: "pendiente" }));
    },
    admin,
  );
}

describe("OpsPage", () => {
  it("ofrece seis vistas, en el orden del turno de guardia", async () => {
    montar();

    await screen.findByText("vista hoy");
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent?.replace(/\s*\d+$/, ""))).toEqual([
      "Hoy",
      "Clientes",
      "Ejecuciones",
      "Datos",
      "Etiquetado",
      "Accesos y claves",
    ]);
  });

  it("la tira de salud acompaña a la guardia, no al trabajo", async () => {
    montar("/ops?vista=calidad");
    await screen.findByText("vista datos");
    expect(screen.getByText("tira de salud")).toBeInTheDocument();
    cleanup();

    montar("/ops?vista=etiquetado");
    await screen.findByText("vista etiquetado");
    expect(screen.queryByText("tira de salud")).not.toBeInTheDocument();
    cleanup();

    montar("/ops?vista=clientes");
    await screen.findByText("vista clientes");
    expect(screen.queryByText("tira de salud")).not.toBeInTheDocument();
  });

  // `flags` y `webhooks` eran vistas: aterrizan en su sección de Administración.
  it.each([
    ["ejecuciones", "vista ejecuciones", /Ejecuciones/],
    ["flags", "vista administración en feature-flags", /Accesos y claves/],
    ["webhooks", "vista administración en webhooks", /Accesos y claves/],
  ])("con `?vista=%s` monta «%s»", async (vista, montada, pestana) => {
    montar(`/ops?vista=${vista}`);

    expect(await screen.findByText(montada)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: pestana })).toHaveAttribute("aria-selected", "true");
  });

  it("las pestañas con trabajo esperando llevan su recuento", async () => {
    montar();

    expect(await screen.findByRole("tab", { name: "Ejecuciones 2" })).toBeInTheDocument();
    // Duplicados y órganos por decidir; una cola sin medir no suma ni rompe la otra.
    expect(await screen.findByRole("tab", { name: "Datos 4" })).toBeInTheDocument();
    // Tres solicitudes y el invitado sin acceso; una invitación caducada la arregla su equipo.
    expect(await screen.findByRole("tab", { name: "Accesos y claves 4" })).toBeInTheDocument();
    // Sin nada esperando, la pestaña va sin número.
    expect(screen.getByRole("tab", { name: "Hoy" })).toBeInTheDocument();
  });

  it("sin permisos de administrador no pide los recuentos", async () => {
    const fetchMock = montar("/ops", false);

    await screen.findByText("vista hoy");
    expect(pedidas(fetchMock).some((url) => url.includes("/admin/"))).toBe(false);
    expect(screen.getByRole("tab", { name: "Ejecuciones" })).toBeInTheDocument();
  });
});
