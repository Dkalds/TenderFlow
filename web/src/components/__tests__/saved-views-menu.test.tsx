import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { snapshotFilters } from "@/lib/saved-views";
import { useUiStore } from "@/lib/ui-store";

// Only the nuqs-backed useFilters is stubbed (covered by filters-hooks.test);
// the saved-views query/mutation hooks stay real so they get exercised.
const setQ = vi.fn();
const filtersStub = {
  q: "obras",
  rango: { desde: null, hasta: null },
  estados: [] as string[],
  ccaas: [] as string[],
  tecnologias: [] as string[],
  importeMin: null,
  soloAbiertas: false,
  setQ,
  setRango: vi.fn(),
  setEstados: vi.fn(),
  setCcaas: vi.fn(),
  setTecnologias: vi.fn(),
  setImporteMin: vi.fn(),
  setImporteMax: vi.fn(),
  setProcedimientos: vi.fn(),
  setProvincias: vi.fn(),
  setSoloAbiertas: vi.fn(),
};
vi.mock("@/lib/filters", () => ({ useFilters: () => filtersStub }));

import { SavedViewsMenu } from "@/components/saved-views-menu";

const VIEWS = [
  { id: 1, name: "Vista A", filters_json: '{"q":"cloud","estados":["PUB"]}', created_at: "2024-01-01" },
  { id: 2, name: "Vista B", filters_json: "{}", created_at: "2024-02-01" },
];

function renderMenu(opts: { views?: unknown; pendingFetch?: boolean } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  if (opts.views !== undefined) qc.setQueryData(["saved-views"], opts.views);
  return render(
    <QueryClientProvider client={qc}>
      <SavedViewsMenu />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  setQ.mockClear();
  useUiStore.setState({ savedViewsOpen: false });
});

describe("SavedViewsMenu", () => {
  it("opens the menu and lists saved views", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu({ views: VIEWS });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    // Radix Popover.Content renders with role="dialog" (a non-modal popover,
    // unlike Sheet's aria-modal="true" dialog).
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Vista A")).toBeInTheDocument();
    expect(screen.getByText("Vista B")).toBeInTheDocument();
  });

  it("shows an empty state when there are no views", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu({ views: [] });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    expect(screen.getByText("No tienes vistas guardadas")).toBeInTheDocument();
  });

  it("shows a loading state while the query is pending", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    expect(screen.getByText("Cargando…")).toBeInTheDocument();
  });

  it("applies a saved view's snapshot back onto the filters", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu({ views: VIEWS });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    // Exact match: a regex here would also match "Eliminar vista Vista A".
    fireEvent.click(screen.getByRole("button", { name: "Vista A" }));
    // applySnapshot replays the snapshot's q value onto the filter store.
    expect(setQ).toHaveBeenCalledWith("cloud");
  });

  it("guarda el ámbito de ahora con el nombre escrito y vacía el campo", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => jsonResponse({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);
    renderMenu({ views: [] });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    const campo = screen.getByLabelText("Nombre de la vista");
    fireEvent.change(campo, { target: { value: "Nueva vista" } });
    fireEvent.click(screen.getByRole("button", { name: /Guardar vista actual/ }));

    await waitFor(() => expect(campo).toHaveValue(""));
    const escrituras = fetchMock.mock.calls.filter((call) => callMethod(call) === "POST");
    expect(escrituras.map(callUrl)).toEqual(["/api/v1/saved-filters"]);
    expect(JSON.parse(String((escrituras[0][1] as RequestInit).body))).toEqual({
      name: "Nueva vista",
      filters_json: snapshotFilters(filtersStub),
    });
  });

  it("eliminar una vista borra esa y no la aplica", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => jsonResponse({ items: VIEWS }));
    vi.stubGlobal("fetch", fetchMock);
    renderMenu({ views: VIEWS });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    fireEvent.click(screen.getByRole("button", { name: "Eliminar vista Vista A" }));

    const borrados = () => fetchMock.mock.calls.filter((call) => callMethod(call) === "DELETE").map(callUrl);
    await waitFor(() => expect(borrados()).toEqual(["/api/v1/saved-filters/1"]));
    expect(setQ).not.toHaveBeenCalled();
  });

  it("opens when the ui store's savedViewsOpen flag is set externally (e.g. from the command palette)", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu({ views: VIEWS });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    act(() => {
      useUiStore.getState().openSavedViews();
    });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  /**
   * `/saved-filters` se pedía al montar la barra, en cada carga de cada
   * pantalla con ámbito, para un menú que casi nunca se abre y cuyo botón no
   * enseña ningún contador.
   */
  describe("carga bajo demanda", () => {
    const pidioVistas = (fetchMock: ReturnType<typeof vi.fn>) =>
      fetchMock.mock.calls.filter((call) => String(call[0]).includes("/api/v1/saved-filters")).length;

    it("no pide las vistas al montar", async () => {
      const fetchMock = vi.fn(() => new Promise(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      renderMenu();
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 20));
      });
      expect(pidioVistas(fetchMock)).toBe(0);
    });

    it("las pide al abrir el menú", () => {
      const fetchMock = vi.fn(() => new Promise(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      renderMenu();
      fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
      expect(pidioVistas(fetchMock)).toBe(1);
    });

    it("las adelanta al acercarse al botón, sin repetir la petición al abrir", () => {
      const fetchMock = vi.fn(() => new Promise(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      renderMenu();
      const boton = screen.getByRole("button", { name: /Vistas/ });

      fireEvent.pointerEnter(boton);
      expect(pidioVistas(fetchMock)).toBe(1);

      fireEvent.click(boton);
      expect(screen.getByText("Cargando…")).toBeInTheDocument();
      expect(pidioVistas(fetchMock)).toBe(1);
    });

    it("también al llegar con el teclado", () => {
      const fetchMock = vi.fn(() => new Promise(() => {}));
      vi.stubGlobal("fetch", fetchMock);
      renderMenu();
      act(() => screen.getByRole("button", { name: /Vistas/ }).focus());
      expect(pidioVistas(fetchMock)).toBe(1);
    });
  });

  it("closing (e.g. Escape) also updates the shared ui store", () => {
    // Real pointer-outside-click dismissal relies on Radix's DismissableLayer
    // capturing a native pointerdown on `document`, which jsdom + fireEvent's
    // synthetic events cannot reproduce reliably (see sheet.test.tsx); Escape
    // exercises the same `onOpenChange(false)` codepath deterministically.
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    renderMenu({ views: VIEWS });
    fireEvent.click(screen.getByRole("button", { name: /Vistas/ }));
    expect(useUiStore.getState().savedViewsOpen).toBe(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(useUiStore.getState().savedViewsOpen).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
