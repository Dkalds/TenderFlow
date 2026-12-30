import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, within, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";

const { busqueda } = vi.hoisted(() => ({ busqueda: { params: new URLSearchParams() } }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => busqueda.params,
  // La página limpia `?baja=<n>` tras avisar de la baja de correos.
  useRouter: () => ({ replace: vi.fn() }),
}));

const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

import MiWatchlistPage from "@/app/(dashboard)/mi-watchlist/page";

const RULE = {
  id: 42,
  nombre: "SAP en Madrid",
  keyword: "SAP",
  cpv: "72000000",
  min_importe: 50000,
  ccaa: "Madrid",
  frequency: "daily" as const,
  active: true,
  match_count: 7,
  email: "user@example.com",
};

const RULE_NO_EMAIL = { ...RULE, id: 43, email: null, keyword: "Salesforce" };

function jsonResponse(body: unknown, ok = true, status = 200) {
  return { ok, status, json: async () => body };
}

/** Router de fetch por (method, url) -- las páginas de este repo usan fetch
 * crudo con credentials:"include" contra la API real, no el cliente OpenAPI. */
function mockFetchRouter(handlers: {
  onPut?: (id: number, body: unknown) => void;
  onPost?: (body: Record<string, unknown>) => void;
  rules?: (typeof RULE)[];
  meta?: Record<string, unknown>;
}) {
  const rules = handlers.rules ?? [RULE, RULE_NO_EMAIL];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (url === "/api/v1/watchlist/rules" && method === "GET") {
        return jsonResponse({ items: rules });
      }
      if (url === "/api/v1/watchlist/rules" && method === "POST") {
        handlers.onPost?.(init?.body ? JSON.parse(init.body as string) : {});
        return jsonResponse({ id: 99 });
      }
      if (url.startsWith("/api/v1/watchlist/rules/") && url.includes("/matches")) {
        return jsonResponse({ items: [] });
      }
      if (url === "/api/v1/meta/filters") {
        return jsonResponse(handlers.meta ?? { ccaas: ["Madrid", "Cataluna"] });
      }
      const comparar = url === "/api/v1/watchlist/rules/preview?comparar_regla_id=42";
      if ((comparar || url === "/api/v1/watchlist/rules/preview") && method === "POST") {
        // Forma de `PreviewResult` (F5.5): ocho semanas, antiguas primero.
        return jsonResponse({
          total: 12,
          serie_semanal: [
            "2026-07-06",
            "2026-07-13",
            "2026-07-20",
            "2026-07-27",
            "2026-08-03",
            "2026-08-10",
            "2026-08-17",
            "2026-08-24",
          ].map((semana, i) => ({ semana, n: 60 + i })),
          umbral_semanal: 50,
          ruido_alto: true,
          revision: comparar
            ? {
                desde: "2026-06-01",
                analizadas: 1,
                limite_adjudicaciones: 200,
                recuperadas: 0,
                perdidas: 0,
                media_semanal_actual: 2,
                media_semanal_simulada: 63.5,
                omitidas: [
                  {
                    id_externo: "EXP-1",
                    titulo: "Soporte técnico",
                    empresa: "Rival",
                    adjudicacion: "2026-07-20",
                    llegada_tardia: true,
                    exclusiones: ["Comunidad: Madrid"],
                    exclusiones_simuladas: [],
                  },
                ],
              }
            : null,
        });
      }
      if (url.match(/\/api\/v1\/watchlist\/rules\/\d+$/) && method === "PUT") {
        const id = Number(url.split("/").pop());
        const body = init?.body ? JSON.parse(init.body as string) : {};
        handlers.onPut?.(id, body);
        return jsonResponse({ status: "ok" });
      }
      return jsonResponse({}, false, 404);
    }),
  );
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  // Las acciones de regla (activar / editar / eliminar) llevan `Tooltip`, y
  // `Tooltip.Root` de Radix revienta sin un `TooltipProvider` por encima: en la
  // app lo pone `components/providers.tsx`, aquí hay que ponerlo a mano.
  const pagina = () => (
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MiWatchlistPage />
      </TooltipProvider>
    </QueryClientProvider>
  );
  const vista = render(pagina());
  return { ...vista, repintar: () => vista.rerender(pagina()) };
}

afterEach(() => {
  busqueda.params = new URLSearchParams();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("MiWatchlistPage — edición de reglas", () => {
  it("displays the delivery email on each rule card", async () => {
    mockFetchRouter({});
    renderPage();

    await waitFor(() => expect(screen.getByText("user@example.com")).toBeInTheDocument());
    expect(screen.getByText("Solo notificaciones en TenderFlow")).toBeInTheDocument();
  });

  it("opens the edit sheet pre-filled with the rule's current values", async () => {
    mockFetchRouter({});
    renderPage();

    await waitFor(() => expect(screen.getAllByRole("button", { name: "Editar regla" })[0]).toBeInTheDocument());
    fireEvent.click(screen.getAllByRole("button", { name: "Editar regla" })[0]);

    expect(await screen.findByText("Editar regla")).toBeInTheDocument();
    const dialog = within(screen.getByRole("dialog"));
    // Sin asterisco: desde S4.4 la palabra clave dejó de ser obligatoria — una
    // regla puede filtrar solo por órgano, tecnología o banda del Radar.
    const keywordInput = dialog.getByLabelText("Palabra clave") as HTMLInputElement;
    expect(keywordInput.value).toBe("SAP");
    const cpvInput = dialog.getByLabelText("Filtro CPV") as HTMLInputElement;
    expect(cpvInput.value).toBe("72000000");
    const importeInput = dialog.getByLabelText("Importe mínimo") as HTMLInputElement;
    expect(importeInput.value).toBe("50000");
    // El email de entrega también se muestra dentro del panel de edición.
    expect(dialog.getByText(/Entrega por email a/)).toBeInTheDocument();
  });

  it("saves the edited rule via PUT with the updated fields", async () => {
    const onPut = vi.fn();
    mockFetchRouter({ onPut });
    renderPage();

    await waitFor(() => expect(screen.getAllByRole("button", { name: "Editar regla" })[0]).toBeInTheDocument());
    fireEvent.click(screen.getAllByRole("button", { name: "Editar regla" })[0]);
    await screen.findByText("Editar regla");

    const dialog = within(screen.getByRole("dialog"));
    const keywordInput = dialog.getByLabelText("Palabra clave");
    fireEvent.change(keywordInput, { target: { value: "SAP S/4HANA" } });
    fireEvent.click(dialog.getByRole("button", { name: "Guardar cambios" }));

    await waitFor(() => expect(onPut).toHaveBeenCalledTimes(1));
    const [id, body] = onPut.mock.calls[0];
    expect(id).toBe(42);
    expect(body.keyword).toBe("SAP S/4HANA");
    expect(body.cpv).toBe("72000000"); // el resto de campos precargados se preserva
  });

  it('"Probar regla" shows the match count without saving', async () => {
    const onPut = vi.fn();
    mockFetchRouter({ onPut });
    renderPage();

    await waitFor(() => expect(screen.getAllByRole("button", { name: "Editar regla" })[0]).toBeInTheDocument());
    fireEvent.click(screen.getAllByRole("button", { name: "Editar regla" })[0]);
    await screen.findByText("Editar regla");

    fireEvent.click(screen.getByRole("button", { name: /Probar regla/ }));

    expect(await screen.findByText(/12 licitación\(es\) coincidirían hoy/)).toBeInTheDocument();
    // F5.5 — la serie va en una tabla para el lector y el aviso lo decide el servidor.
    const tabla = screen.getByRole("table", { name: "Coincidencias por semana" });
    expect(within(tabla).getAllByRole("row")).toHaveLength(1 + 8 + 1);
    // Dentro del panel de edición: detrás puede haber otro `status` (el vacío
    // de «Resultados de tus reglas», que también se anuncia).
    expect(within(screen.getByRole("dialog")).getByRole("status")).toHaveTextContent(/esta regla va a hacer ruido/);
    const revision = screen.getByRole("region", { name: "Oportunidades omitidas" });
    fireEvent.click(within(revision).getByText(/Ver exclusiones/));
    expect(revision).toHaveTextContent(/Comunidad: Madrid/);
    expect(revision).toHaveTextContent(/La primera captura llegó con el plazo vencido/);
    expect(screen.getByText(/No confirma que se enviaran avisos/)).toBeInTheDocument();
    fireEvent.change(within(screen.getByRole("dialog")).getByLabelText("Palabra clave"), { target: { value: "BI" } });
    await waitFor(() => expect(revision).not.toBeInTheDocument());
    expect(onPut).not.toHaveBeenCalled();
  });
});

describe("MiWatchlistPage — alta con vista previa de ruido (F5.5)", () => {
  it("crear tras ver el aviso manda ruido_avisado; sin vista previa no lo manda", async () => {
    mockFetchRouter({});
    renderPage();

    // Con reglas creadas, el alta nace plegada.
    await screen.findByRole("heading", { name: "Reglas (2)" });
    fireEvent.click(screen.getByRole("button", { name: "Nueva regla de seguimiento" }));
    fireEvent.change(await screen.findByLabelText(/Palabra clave/), { target: { value: "ERP" } });
    fireEvent.click(screen.getByRole("button", { name: /Ver cuántas alertas daría/ }));
    // El aviso es un `status`; no el único de la página (el vacío de
    // «Resultados de tus reglas» también se anuncia), así que se busca por texto.
    expect((await screen.findByText(/va a hacer ruido/)).closest('[role="status"]')).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() =>
      expect(registrarEvento).toHaveBeenCalledWith("regla_creada", expect.objectContaining({ ruido_avisado: "si" })),
    );

    registrarEvento.mockClear();
    fireEvent.change(screen.getByLabelText(/Palabra clave/), { target: { value: "CRM" } });
    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("regla_creada", expect.anything()));
    expect(registrarEvento.mock.calls[0][1]).not.toHaveProperty("ruido_avisado");
  });
});

describe("MiWatchlistPage — alta desde el Investigador", () => {
  const PREFILL = {
    q: "limpieza",
    organo: "Ayuntamiento de Valencia",
    procedimiento: "6",
    plazo_min_dias: "0",
    importe_max: "500000",
    provincia: "sevilla",
    cierre_hasta: "2027-12-31",
  };
  const META = {
    ccaa: ["Madrid"],
    procedimiento: [{ codigo: "6", etiqueta: "Contrato menor", descripcion: "" }],
    provincia: [{ nombre: "Sevilla", ccaa: "Andalucía" }],
  };

  it("un mínimo por encima del máximo que trae se explica en el campo y no crea nada", async () => {
    busqueda.params = new URLSearchParams({ prefill: JSON.stringify(PREFILL) });
    const onPost = vi.fn();
    mockFetchRouter({ onPost, meta: META });
    renderPage();

    fireEvent.change(await screen.findByLabelText("Importe mínimo"), { target: { value: "600000" } });
    const anadir = screen.getByRole("button", { name: /Añadir regla/ });
    await waitFor(() => expect(anadir).toBeEnabled());
    fireEvent.click(anadir);
    expect(await screen.findByText("El mínimo no puede ser mayor que el máximo.")).toHaveAttribute(
      "id",
      "wl-importe-error",
    );
    expect(onPost).not.toHaveBeenCalled();
  });

  it("al elegir otra comunidad, la provincia que trae se quita: juntas no casan con nada", async () => {
    busqueda.params = new URLSearchParams({ prefill: JSON.stringify(PREFILL) });
    const onPost = vi.fn();
    mockFetchRouter({ onPost, meta: META });
    renderPage();

    await screen.findByText("Provincia: Sevilla");
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Comunidad autónoma" }), { key: "ArrowDown" });
    fireEvent.click(await screen.findByRole("option", { name: "Madrid" }));
    await waitFor(() => expect(screen.queryByText("Provincia: Sevilla")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(onPost).toHaveBeenCalled());
    expect(onPost.mock.calls[0][0]).toMatchObject({ ccaa: "Madrid", provincia: null });
  });

  it("una provincia que el catálogo no conoce no se manda, y se dice", async () => {
    // El ámbito del listado admite varias, y la API solo una y con su nombre.
    busqueda.params = new URLSearchParams({ prefill: JSON.stringify({ ...PREFILL, provincia: "Sevilla,Cádiz" }) });
    const onPost = vi.fn();
    mockFetchRouter({ onPost, meta: META });
    renderPage();

    await screen.findByText("Procedimiento: Contrato menor");
    expect(screen.queryByText(/^Provincia:/)).toBeNull();
    expect(screen.getByText(/«Sevilla,Cádiz»: una regla no puede guardarla/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(onPost).toHaveBeenCalled());
    expect(onPost.mock.calls[0][0]).toMatchObject({ keyword: "limpieza", provincia: null });
  });

  it("enseña los criterios que trae sin campo propio, y los guarda con la regla", async () => {
    busqueda.params = new URLSearchParams({ prefill: JSON.stringify(PREFILL) });
    const onPost = vi.fn();
    mockFetchRouter({ onPost, meta: META });
    renderPage();

    expect(await screen.findByText("Órgano: Ayuntamiento de Valencia")).toBeInTheDocument();
    expect(await screen.findByText("Procedimiento: Contrato menor")).toBeInTheDocument();
    expect(screen.getByText("En plazo")).toBeInTheDocument();
    expect(screen.getByText("Provincia: Sevilla")).toBeInTheDocument();
    expect(screen.getByText(/^Hasta 500\.000/)).toBeInTheDocument();
    expect(screen.getByText("Cierran hasta el 31 dic 2027")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(onPost).toHaveBeenCalled());
    expect(onPost.mock.calls[0][0]).toMatchObject({
      keyword: "limpieza",
      organo: "Ayuntamiento de Valencia",
      procedimiento: "6",
      plazo_min_dias: 0,
      max_importe: 500000,
      provincia: "Sevilla",
      cierre_desde: null,
      cierre_hasta: "2027-12-31",
    });
    // La siguiente regla no los hereda.
    await waitFor(() => expect(screen.queryByText(/Además filtra por/)).toBeNull());
  });

  it("desde Renovaciones llegan también el CPV, a su campo, y el tipo de contrato, a la vista (CU-43)", async () => {
    busqueda.params = new URLSearchParams({
      prefill: JSON.stringify({ tecnologia: "SAP", cpv: "722", tipo_contrato: "2" }),
    });
    const onPost = vi.fn();
    mockFetchRouter({
      onPost,
      meta: { ...META, tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: "" }] },
    });
    renderPage();

    expect(await screen.findByLabelText(/CPV/)).toHaveValue("722");
    expect(await screen.findByText("Contrato: Servicios")).toBeInTheDocument();
    expect(screen.getByText(/de los contratos de ese segmento que vencen/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(onPost).toHaveBeenCalled());
    expect(onPost.mock.calls[0][0]).toMatchObject({ tecnologia: "SAP", cpv: "722", tipo_contrato: "2" });
  });

  it("si el prefill llega con la pantalla ya abierta, el alta se abre con él", async () => {
    mockFetchRouter({ meta: META });
    const { repintar } = renderPage();
    await screen.findByText("Reglas (2)");
    expect(screen.queryByLabelText(/Palabra clave/)).toBeNull();

    busqueda.params = new URLSearchParams({ prefill: JSON.stringify(PREFILL) });
    repintar();
    expect(await screen.findByLabelText(/Palabra clave/)).toHaveValue("limpieza");
  });

  it("«Quitar» los deja fuera de la regla", async () => {
    busqueda.params = new URLSearchParams({ prefill: JSON.stringify(PREFILL) });
    const onPost = vi.fn();
    mockFetchRouter({ onPost, meta: META });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Quitar" }));
    expect(screen.queryByText(/Además filtra por/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Añadir regla/ }));
    await waitFor(() => expect(onPost).toHaveBeenCalled());
    expect(onPost.mock.calls[0][0]).toMatchObject({
      keyword: "limpieza",
      organo: null,
      procedimiento: null,
      plazo_min_dias: null,
      max_importe: null,
      provincia: null,
      cierre_hasta: null,
    });
  });
});
