import { describe, it, expect, vi, afterEach, beforeEach } from "vitest";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useUiStore } from "@/lib/ui-store";

const { apiGet, registrarEvento, acceso } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  registrarEvento: vi.fn(),
  // Quién mira: administrador de la plataforma y rol en la organización
  // activa (la 7), que juntos deciden qué espacios ofrece la paleta.
  acceso: { admin: true, rol: "member" },
}));
vi.mock("@/lib/api-client", () => ({ apiGet }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));
vi.mock("@/hooks/use-organization", () => ({
  // Réplica de la real: `undefined` es «todavía no se sabe»; `null`, «no hay
  // ninguna», que sí es una respuesta y deja pasar la consulta.
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
  useOrganizations: () => ({
    isLoading: false,
    data: [{ id: 7, name: "Acme", role: acceso.rol, is_personal: false }],
  }),
}));

const push = vi.fn();
const setTheme = vi.fn();
const writeText = vi.fn();
let filterParamsStub: Record<string, string> = {};
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "light", setTheme }) }));
vi.mock("@/hooks/use-admin", () => ({ useAdmin: () => acceso.admin }));
vi.mock("@/lib/filters", () => ({
  useWithFilters: () => (p: string) => p,
  useFilterParams: () => filterParamsStub,
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { CommandPalette } from "@/components/command-palette";
import { toast } from "@/lib/toast";

function renderPalette() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={client}>
      <CommandPalette />
    </QueryClientProvider>,
  );
}

// `triggerDownload` arma el fichero desde un blob, así que jsdom necesita las
// dos mitades que no implementa: la respuesta y el object URL.
const fetchSpy = vi.fn();

beforeEach(() => {
  useUiStore.setState({ commandOpen: false, savedViewsOpen: false });
  fetchSpy.mockReset();
  fetchSpy.mockResolvedValue(new Response("id;titulo", { status: 200, headers: { "Content-Type": "text/csv" } }));
  vi.stubGlobal("fetch", fetchSpy);
  URL.createObjectURL = vi.fn(() => "blob:stub");
  URL.revokeObjectURL = vi.fn();
  push.mockClear();
  apiGet.mockReset();
  registrarEvento.mockReset();
  setTheme.mockClear();
  writeText.mockClear();
  vi.mocked(toast.success).mockClear();
  filterParamsStub = {};
  acceso.admin = true;
  acceso.rol = "member";
  Object.assign(navigator, { clipboard: { writeText } });
});
afterEach(() => {
  vi.useRealTimers();
  useUiStore.setState({ commandOpen: false, savedViewsOpen: false });
});

describe("CommandPalette", () => {
  it("renders nothing while the store flag is closed", () => {
    const { container } = renderPalette();
    expect(container.firstChild).toBeNull();
  });

  it("renders the palette dialog with action items when open", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    expect(screen.getByRole("dialog", { name: /Paleta de comandos/ })).toBeInTheDocument();
    expect(screen.getByText("Abrir asistente")).toBeInTheDocument();
    expect(screen.getByText(/Cambiar tema/)).toBeInTheDocument();
  });

  it("es una capa modal opaca, con la lupa del buscador y sin destellos", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    const dialogo = screen.getByRole("dialog", { name: "Paleta de comandos" });
    // El campo de ⌘K es un buscador: Search, no Sparkles (que decía «IA»).
    expect(dialogo.querySelector(".lucide-sparkles")).toBeNull();
    expect(dialogo.querySelector(".lucide-search")).not.toBeNull();
    // Superficie opaca con la sombra de lo modal, como el diálogo; sin vidrio.
    expect(dialogo.innerHTML).not.toMatch(/tf-glass|shadow-2xl|backdrop-blur/);
    expect(dialogo.querySelector(".bg-popover")).toHaveClass("shadow-lg");
  });

  it("encuentra un espacio por sus términos de oficio aunque la descripción no los nombre", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.change(screen.getByPlaceholderText(/Buscar páginas/), { target: { value: "scoring" } });
    expect(screen.getByText("Mi perfil")).toBeInTheDocument();
  });

  it("ofrece Dirección a la propietaria del equipo, y Ops no", () => {
    // Mismo criterio que el rail: la paleta es la otra puerta a los espacios, y
    // si una de las dos escondiera Dirección, la propietaria seguiría sin saber
    // que existe.
    acceso.admin = false;
    acceso.rol = "owner";
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    // El espacio y, como pista, cada una de sus vistas.
    expect(screen.getAllByText("Dirección").length).toBeGreaterThan(0);
    expect(screen.queryByText("Administración")).not.toBeInTheDocument();
  });

  it("no ofrece Dirección a un miembro del equipo", () => {
    acceso.admin = false;
    acceso.rol = "member";
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    expect(screen.queryAllByText("Dirección")).toHaveLength(0);
  });

  it("navigates when a section page item is selected", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    // "Resumen" is a dashboard page item; selecting it routes and closes.
    fireEvent.click(screen.getByText("Resumen"));
    expect(push).toHaveBeenCalledWith("/resumen");
    expect(useUiStore.getState().commandOpen).toBe(false);
  });

  it("toggles the theme from the palette", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText(/Cambiar tema/));
    expect(setTheme).toHaveBeenCalledWith("dark");
  });

  it("shows a 'jump to licitación' item for id-like queries", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.change(screen.getByPlaceholderText(/Buscar páginas/), {
      target: { value: "ES-2024-12345" },
    });
    expect(screen.getByText("Saltar a")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Ir a licitación/));
    expect(push).toHaveBeenCalledWith("/detalle?lic=ES-2024-12345");
  });
});

describe("CommandPalette — Acciones con filtros", () => {
  it("does not render the group when there are no active filters", () => {
    filterParamsStub = {};
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    expect(screen.queryByText("Acciones con filtros")).not.toBeInTheDocument();
  });

  it("renders the group when at least one filter is active", () => {
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    expect(screen.getByText("Acciones con filtros")).toBeInTheDocument();
    expect(screen.getByText("Guardar vista actual")).toBeInTheDocument();
    expect(screen.getByText("Crear regla de watchlist con estos filtros")).toBeInTheDocument();
    expect(screen.getByText("Exportar CSV (vista actual)")).toBeInTheDocument();
    expect(screen.getByText("Exportar Excel (vista actual)")).toBeInTheDocument();
    expect(screen.getByText("Copiar enlace con filtros")).toBeInTheDocument();
  });

  it("'Guardar vista actual' opens the saved views popover and closes the palette", () => {
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Guardar vista actual"));
    expect(useUiStore.getState().savedViewsOpen).toBe(true);
    expect(useUiStore.getState().commandOpen).toBe(false);
  });

  it("'Crear regla de watchlist' navigates to mi-watchlist with an encoded prefill param", () => {
    filterParamsStub = { q: "obras", estado: "PUB" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Crear regla de watchlist con estos filtros"));
    expect(push).toHaveBeenCalledWith(`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(filterParamsStub))}`);
  });

  // La descarga dejó de ser un `<a download>` a ciegas: ahora pasa por `fetch`,
  // comprueba `res.ok` y sólo entonces arma el ancla. Estos dos tests afirman
  // sobre la URL pedida y no sobre el click, que es lo que de verdad importa —
  // el bug que motivó el cambio era mandar `format=xlsx`, un valor que la API
  // rechaza con 422, y espiar el click no lo habría detectado nunca.
  it("'Exportar CSV (vista actual)' pide el CSV con los filtros activos", async () => {
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Exportar CSV (vista actual)"));

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    const url = new URL(fetchSpy.mock.calls[0][0] as string, "http://localhost");
    expect(url.searchParams.get("format")).toBe("csv");
    expect(url.searchParams.get("q")).toBe("obras");
    await waitFor(() => expect(clickSpy).toHaveBeenCalledTimes(1));
    clickSpy.mockRestore();
  });

  it("'Exportar Excel (vista actual)' lo pide como `excel`, no como `xlsx`", async () => {
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Exportar Excel (vista actual)"));

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    const url = new URL(fetchSpy.mock.calls[0][0] as string, "http://localhost");
    expect(url.searchParams.get("format")).toBe("excel");
    await waitFor(() => expect(clickSpy).toHaveBeenCalledTimes(1));
    clickSpy.mockRestore();
  });

  it("'Copiar enlace con filtros' copies the current URL and shows a toast", async () => {
    writeText.mockResolvedValueOnce(undefined);
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Copiar enlace con filtros"));
    expect(writeText).toHaveBeenCalledWith(window.location.href);
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Enlace copiado"));
  });

  it("si el portapapeles rechaza la copia, no dice «Enlace copiado»", async () => {
    writeText.mockRejectedValueOnce(new Error("NotAllowedError"));
    filterParamsStub = { q: "obras" };
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    fireEvent.click(screen.getByText("Copiar enlace con filtros"));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("No se pudo copiar el enlace"));
    expect(toast.success).not.toHaveBeenCalled();
  });
});

describe("CommandPalette — búsqueda global (F1.2)", () => {
  function teclear(valor: string) {
    fireEvent.change(screen.getByPlaceholderText(/Buscar páginas/), { target: { value: valor } });
  }

  it("pide /search/global con la organización activa y agrupa por tipo", async () => {
    apiGet.mockResolvedValue({
      q: "indra",
      resultados: [
        { tipo: "empresa", id: "42", titulo: "Indra Soluciones", subtitulo: "A28599033", exacto: false },
        { tipo: "organo", id: "ayto madrid", titulo: "Ayuntamiento de Madrid", subtitulo: "12", exacto: false },
        { tipo: "oportunidad", id: "9", titulo: "Soporte SAP Indra", subtitulo: "qualifying", exacto: false },
      ],
      por_tipo: { empresa: 1, organo: 1, oportunidad: 1 },
      tipos_buscados: ["expediente", "empresa", "organo", "oportunidad"],
    });
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    teclear("indra");

    await waitFor(() => expect(screen.getByText("Indra Soluciones")).toBeInTheDocument());
    expect(apiGet).toHaveBeenCalledWith(
      "/api/v1/search/global",
      expect.objectContaining({
        params: { query: { q: "indra", limit: 5, organization_id: 7 } },
      }),
    );
    expect(screen.getByText("Empresas")).toBeInTheDocument();
    expect(screen.getByText("Órganos")).toBeInTheDocument();
    expect(screen.getByText("12 expedientes")).toBeInTheDocument();
    expect(screen.getByText("Oportunidades de tu equipo")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Indra Soluciones"));
    expect(push).toHaveBeenCalledWith("/competencia/empresa/42");
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", {
      superficie: "paleta",
      con_resultados: "si",
      tipo_resultado: "empresa",
    });
    expect(useUiStore.getState().commandOpen).toBe(false);
  });

  it("un órgano abre el ranking de órganos con el filtro sembrado", async () => {
    apiGet.mockResolvedValue({
      q: "madrid",
      resultados: [{ tipo: "organo", id: "ayto madrid", titulo: "Ayuntamiento de Madrid", exacto: false }],
      por_tipo: { organo: 1 },
      tipos_buscados: ["expediente", "empresa", "organo", "oportunidad"],
    });
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    teclear("madrid");

    fireEvent.click(await screen.findByText("Ayuntamiento de Madrid"));
    expect(push).toHaveBeenCalledWith(
      `/mercado?vista=organos&organo_q=${encodeURIComponent("Ayuntamiento de Madrid")}`,
    );
  });

  it("un NIF exacto abre el perfil sin pasar por la lista", async () => {
    apiGet.mockResolvedValue({
      q: "A28599033",
      resultados: [{ tipo: "empresa", id: "42", titulo: "Indra", subtitulo: "A28599033", exacto: true }],
      por_tipo: { empresa: 1 },
      tipos_buscados: ["expediente", "empresa", "organo", "oportunidad"],
    });
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    teclear("A28599033");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/competencia/empresa/42"));
    expect(useUiStore.getState().commandOpen).toBe(false);
  });

  it("sin coincidencias dice qué buscó y ofrece buscar en licitaciones", async () => {
    apiGet.mockResolvedValue({
      q: "zzzz",
      resultados: [],
      por_tipo: {},
      tipos_buscados: ["expediente", "empresa", "organo"],
    });
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    teclear("zzzz");

    const aviso = await screen.findByText(/Sin coincidencias para «zzzz»/);
    expect(aviso).toHaveTextContent("en expedientes, empresas y órganos.");
    // Sin `oportunidad` en lo buscado, la paleta no deja creer que el equipo no tiene ninguna.
    expect(aviso).toHaveTextContent("Sin organización activa no se buscan oportunidades.");

    fireEvent.click(screen.getByText(/en licitaciones/));
    expect(push).toHaveBeenCalledWith("/detalle?q=zzzz");
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", {
      superficie: "paleta",
      con_resultados: "no",
    });
  });

  it("no consulta con menos de tres caracteres", () => {
    useUiStore.setState({ commandOpen: true });
    renderPalette();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    teclear("in");
    act(() => vi.advanceTimersByTime(350));
    expect(apiGet).not.toHaveBeenCalled();
  });
});
