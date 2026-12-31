import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { apiGet, apiMutate, registrarEvento } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  registrarEvento: vi.fn(),
}));

vi.mock("@/lib/api-client", () => ({ apiGet, apiMutate }));
vi.mock("@/lib/analytics", () => ({ registrarEvento }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
}));

import { DesdeUltimaVisita } from "../_components/desde-ultima-visita";

const renderBanda = () => render(<DesdeUltimaVisita />, { wrapper: conProveedores() });

function novedad(i: number, extra: Record<string, unknown> = {}) {
  return {
    subtipo: "plazo_ampliado",
    titulo: `Plazo ampliado en expediente ${i}`,
    detalle: "Nueva fecha límite: 30/09/2026.",
    licitacion_id: `ES-${i}`,
    cuando: "2026-09-17T10:00:00+00:00",
    ...extra,
  };
}

const diff = (items: ReturnType<typeof novedad>[], ventana_recortada = false) => ({
  desde: "2026-09-16T08:00:00+00:00",
  items,
  por_subtipo: items.length > 0 ? { plazo_ampliado: items.length } : {},
  ventana_recortada,
});

const SIN_CAMBIOS = { name: /^Sin cambios en lo que sigues desde el / };

afterEach(() => vi.resetAllMocks());

describe("DesdeUltimaVisita", () => {
  it("pide el diff con la organización activa y enlaza cada cambio a su expediente", async () => {
    const titulo = `Soporte SAP ${"de los sistemas de información ".repeat(5)}del Ayuntamiento`;
    const detalle = "Tu equipo la pasó a «Preparando oferta».";
    apiGet.mockResolvedValue(diff([novedad(1), novedad(2, { subtipo: "pursuit", titulo, detalle })]));
    renderBanda();

    expect(await screen.findByRole("heading", { name: /^2 cambios en lo que sigues desde el / })).toBeInTheDocument();
    // Sin la organización no entrarían las oportunidades del equipo.
    expect(apiGet).toHaveBeenCalledWith("/api/v1/analytics/resumen/desde-mi-ultima-visita", {
      params: { query: { organization_id: 21 } },
    });
    expect(screen.getByText("Plazo ampliado en expediente 1").closest("a")).toHaveAttribute(
      "href",
      "/detalle?lic=ES-1",
    );
    // El título entero, sin cortar: lo recorta el ancho de la línea, no el texto.
    expect(screen.getByText(titulo)).toBeInTheDocument();
    expect(screen.getByText(detalle)).toBeInTheDocument();
    expect(screen.queryByText(/no se mira más atrás/)).not.toBeInTheDocument();
    await waitFor(() =>
      expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", {
        espacio: "mi-watchlist",
        origen: "pantalla",
        banda: "desde_ultima_visita",
      }),
    );
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("cero ítems pinta una banda que lo dice, sin nada que marcar", async () => {
    apiGet.mockResolvedValue(diff([]));
    renderBanda();

    expect(await screen.findByRole("heading", SIN_CAMBIOS)).toBeInTheDocument();
    expect(screen.getByRole("region")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Marcar todo como visto/ })).not.toBeInTheDocument();
  });

  it("«marcar todo como visto» mueve la marca y vuelve a pedir la banda", async () => {
    apiGet.mockResolvedValueOnce(diff([novedad(1)])).mockResolvedValue(diff([]));
    apiMutate.mockResolvedValue({ visto_en: "2026-09-19T10:00:00+00:00" });
    renderBanda();

    fireEvent.click(await screen.findByRole("button", { name: /Marcar todo como visto/ }));

    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/analytics/resumen/desde-mi-ultima-visita/visto"),
    );
    expect(await screen.findByRole("heading", SIN_CAMBIOS)).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledTimes(2);
  });

  it("declara el recorte de la ventana y pliega lo que no cabe", async () => {
    apiGet.mockResolvedValue(
      diff(
        [1, 2, 3, 4, 5, 6, 7, 8].map((i) => novedad(i)),
        true,
      ),
    );
    renderBanda();

    expect(await screen.findByText(/no se mira más atrás/)).toBeInTheDocument();
    expect(screen.getByText("Ver 2 más")).toBeInTheDocument();
    // Una sola clase de cambio: su nombre, sin una barra llena que no reparte nada.
    expect(screen.getByText("Plazos ampliados")).toBeInTheDocument();
    expect(document.querySelector("rect[fill]")).toBeNull();
  });
});
