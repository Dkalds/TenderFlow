// CU-29 — la campana enseña solo lo tuyo y marca como leído lo que abres.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { apiMutate, apiGet, fetchWithAuth, toast } = vi.hoisted(() => ({
  apiMutate: vi.fn().mockResolvedValue({}),
  apiGet: vi.fn(),
  fetchWithAuth: vi.fn(() => new Promise(() => {})),
  toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }),
}));
vi.mock("@/lib/api-client", () => ({ apiGet, apiMutate, fetchWithAuth }));
vi.mock("@/lib/report-error", () => ({ reportError: vi.fn() }));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: (id: unknown) => id !== undefined,
}));
vi.mock("@/lib/toast", () => ({ toast }));
// «Ver todas» se carga bajo demanda con `next/dynamic`; aquí, el componente real.
vi.mock("next/dynamic", async () => {
  const { VerTodasSheet } = await import("@/components/campana/ver-todas-sheet");
  return { default: () => VerTodasSheet };
});

import { NotificationBell } from "@/components/notification-bell";
import { radarKeys } from "@/lib/query-keys";
import { crearQueryClientDePrueba } from "@/test/query-client";

const REGLA_ALERTA = {
  id: 5,
  created_at: "2026-10-11T09:00:00+00:00",
  type: "watchlist_rule",
  title: "SAP en Madrid",
  body: null as string | null,
  licitacion_id: "LIC-9" as string | null,
  rule_id: 3 as number | null,
  pursuit_id: null as number | null,
  read: false,
};
const MENCION = {
  ...REGLA_ALERTA,
  id: 6,
  type: "pursuit_mencion:44",
  title: "Te han mencionado en un comentario",
  rule_id: null,
  pursuit_id: 12,
  read: true,
};
const REGLA = {
  id: 3,
  nombre: "SAP",
  keyword: "SAP",
  min_importe: 50000,
  ccaa: "Madrid",
  frequency: "daily",
  active: true,
  organization_id: 7,
  visibility: "private",
  match_count: 4,
};

function renderBell(
  items: Array<typeof REGLA_ALERTA & { ids?: number[] }> = [REGLA_ALERTA, MENCION],
  total = items.length,
) {
  apiGet.mockImplementation(async (path: string, init?: { params?: { query?: object } }) => {
    if (path === "/api/v1/notifications/alerts") {
      return { items, total, sin_leer: items.filter((a) => !a.read).length, ...init?.params?.query };
    }
    if (path === "/api/v1/watchlist/rules") return { items: [REGLA] };
    throw new Error(`ruta inesperada ${path}`);
  });
  const client = crearQueryClientDePrueba();
  render(<NotificationBell />, { wrapper: conProveedores(client) });
  return client;
}

/** Radix abre con `pointerdown`, no con un `click` sintético, y solo entonces monta el contenido. */
function abrirMenu(name = /Notificaciones/) {
  fireEvent.pointerDown(screen.getByRole("button", { name }), { button: 0, pointerId: 1, pointerType: "mouse" });
}

async function abrirConAvisos(...datos: Parameters<typeof renderBell>) {
  const client = renderBell(...datos);
  await screen.findByRole("button", { name: /sin leer/ });
  abrirMenu();
  return client;
}

const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("menuitem", { name }));

const eventSource = vi.fn();
beforeEach(() => vi.stubGlobal("EventSource", eventSource));

describe("NotificationBell — solo lo tuyo", () => {
  it("cuenta lo sin leer de la organización activa, y abrirla no marca nada ni enseña el mercado ni un SSE", async () => {
    renderBell();
    expect(await screen.findByRole("button", { name: "Notificaciones (1 sin leer)" })).toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledWith(
      "/api/v1/notifications/alerts",
      expect.objectContaining({
        params: { query: { organization_id: 7, estado: "todas", limit: 8, offset: 0, agrupadas: true } },
      }),
    );

    abrirMenu();
    expect(screen.getByRole("menuitem", { name: /^SAP en Madrid/ })).toBeInTheDocument();
    // La mención, al hilo donde se escribió.
    expect(screen.getByRole("menuitem", { name: MENCION.title })).toHaveAttribute(
      "href",
      "/oportunidades/12?tab=conversacion",
    );
    expect(apiMutate).not.toHaveBeenCalled();

    expect(screen.queryByText("Nuevas 24h")).not.toBeInTheDocument();
    expect(screen.queryByText("Sin conexión en vivo")).not.toBeInTheDocument();
    expect(eventSource).not.toHaveBeenCalled();
    expect(fetchWithAuth).not.toHaveBeenCalledWith("/api/v1/notifications", expect.anything());
  });

  it.each([
    ["abrir un aviso lo marca como leído a él solo", /^SAP en Madrid/, { ids: [5] }],
    ["«Marcar todo como leído» es una acción explícita", "Marcar todo como leído", { all: true }],
  ])("%s", async (_caso, opcion, cuerpo) => {
    await abrirConAvisos();
    pulsar(opcion);
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/notifications/alerts/read", {
        ...cuerpo,
        organization_id: 7,
      }),
    );
    expect(apiMutate).toHaveBeenCalledTimes(1);
  });

  it("lo que una regla encontró de golpe es un aviso: lleva al Radar y se marca entero", async () => {
    const title = "3 licitaciones nuevas para «SAP»";
    const client = await abrirConAvisos([{ ...REGLA_ALERTA, title, body: "Mantenimiento SAP", ids: [5, 4, 3] }]);
    client.setQueryData(radarKeys.scoring, { opportunities: [] });

    const aviso = screen.getByRole("menuitem", { name: /^3 licitaciones nuevas para «SAP»/ });
    expect(aviso).toHaveAttribute("href", "/radar?alertas=1");
    expect(within(aviso).getByText("Mantenimiento SAP · y 2 más")).toBeInTheDocument();
    // Aplazar es de una licitación; de varias, silenciaría solo la primera.
    expect(screen.queryByRole("menuitem", { name: /Silenciar 30 días/ })).not.toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Silenciar esta regla/ })).toBeInTheDocument();

    fireEvent.click(aviso);
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/notifications/alerts/read", {
        ids: [5, 4, 3],
        organization_id: 7,
      }),
    );
    // El ranking en caché puede ser de antes de lo que el aviso anuncia.
    expect(client.getQueryState(radarKeys.scoring)?.isInvalidated).toBe(true);
  });

  it("sin nada pendiente no ofrece marcar y lo dice en lenguaje de usuario", async () => {
    renderBell([]);
    await waitFor(() => expect(apiGet).toHaveBeenCalled());
    abrirMenu();

    expect(await screen.findByText(/Nada por ahora/)).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Marcar todo como leído" })).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /Ver todas/ })).not.toBeInTheDocument();
  });

  it("F5.6: una alerta sobre un expediente se puede ocultar o posponer desde la campana", async () => {
    await abrirConAvisos([
      REGLA_ALERTA,
      { ...REGLA_ALERTA, id: 8, title: "Sin expediente", licitacion_id: null, rule_id: null },
    ]);

    // Sin expediente no hay nada que aplazar: solo una pareja de acciones.
    expect(screen.getAllByRole("menuitem", { name: /Silenciar 30 días/ })).toHaveLength(1);
    pulsar("Silenciar 30 días: SAP en Madrid");
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/radar/dismissals", {
        id_externo: "LIC-9",
        organization_id: 7,
        score: null,
        banda: null,
        accion: "silenciar",
        dias: 30,
      }),
    );
  });

  it("«Silenciar esta regla» la pone en pausa sin tocar sus criterios", async () => {
    await abrirConAvisos();
    pulsar("Silenciar esta regla: SAP en Madrid");

    await waitFor(() => expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/watchlist/rules/3", expect.anything()));
    const [, , cuerpo] = apiMutate.mock.calls.find((c) => c[0] === "PUT")!;
    expect(cuerpo).toMatchObject({ active: false, keyword: "SAP", min_importe: 50000, ccaa: "Madrid" });
    expect(cuerpo).not.toHaveProperty("visibility");
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Regla en pausa: deja de avisarte", expect.anything()));
  });

  it("«Ver todas» abre la bandeja completa con filtro de lectura", async () => {
    await abrirConAvisos([REGLA_ALERTA, MENCION], 30);
    pulsar("Ver todas (30)");

    const panel = await screen.findByRole("dialog", { name: "Notificaciones" });
    await within(panel).findByText("1–20 de 30");
    fireEvent.click(within(panel).getByRole("button", { name: /Sin leer/ }));
    await waitFor(() =>
      expect(apiGet).toHaveBeenCalledWith(
        "/api/v1/notifications/alerts",
        expect.objectContaining({
          params: { query: { organization_id: 7, estado: "sin_leer", limit: 20, offset: 0, agrupadas: true } },
        }),
      ),
    );

    fireEvent.keyDown(panel, { key: "Escape" });
    await waitFor(() => expect(screen.getByRole("button", { name: /^Notificaciones/ })).toHaveFocus());
  });
});
