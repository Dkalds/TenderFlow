import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { snapshotFilters } from "@/lib/saved-views";
import { useUiStore } from "@/lib/ui-store";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, pedidas } from "@/test/respuesta-api";

// Solo se dobla `useFilters` (nuqs, con su propio test): la consulta y las
// mutaciones de las vistas guardadas son las de verdad.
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
vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { toast } from "@/lib/toast";
import { SavedViewsMenu } from "@/components/saved-views-menu";

const VIEWS = [
  { id: 1, name: "Vista A", filters_json: '{"q":"cloud","estados":["PUB"]}', created_at: "2024-01-01" },
  { id: 2, name: "Vista B", filters_json: "{}", created_at: "2024-02-01" },
];

/** Por defecto la red no contesta. */
const fetchMock = vi.fn();
const pidioVistas = () => fetchMock.mock.calls.filter(([url]) => String(url).includes("/api/v1/saved-filters")).length;

function renderMenu(views?: typeof VIEWS) {
  const client = crearQueryClientDePrueba();
  if (views) client.setQueryData(["saved-views"], views);
  render(<SavedViewsMenu />, { wrapper: conProveedores(client) });
}
const boton = () => screen.getByRole("button", { name: /Vistas/ });

beforeEach(() => {
  fetchMock.mockReset().mockReturnValue(new Promise(() => {}));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => useUiStore.setState({ savedViewsOpen: false }));

describe("SavedViewsMenu", () => {
  it("lists the saved views and applies one back onto the filters", () => {
    renderMenu(VIEWS);
    fireEvent.click(boton());
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Vista B")).toBeInTheDocument();
    // Nombre exacto: con una regex casaría también «Eliminar vista Vista A».
    fireEvent.click(screen.getByRole("button", { name: "Vista A" }));
    expect(setQ).toHaveBeenCalledWith("cloud");
  });

  it("shows an empty state when there are no views", () => {
    renderMenu([]);
    fireEvent.click(boton());
    expect(screen.getByText("No tienes vistas guardadas")).toBeInTheDocument();
  });

  it("guarda el ámbito de ahora con el nombre escrito y vacía el campo", async () => {
    renderMenu([]);
    fireEvent.click(boton());
    fetchMock.mockImplementation(async () => Response.json({ items: [] }));
    const nombre = screen.getByLabelText("Nombre de la vista");
    fireEvent.change(nombre, { target: { value: "Nueva vista" } });
    fireEvent.click(screen.getByRole("button", { name: /Guardar vista actual/ }));
    await waitFor(() => expect(nombre).toHaveValue(""));
    expect(escrituras(fetchMock)).toEqual([
      ["POST", "/api/v1/saved-filters", { name: "Nueva vista", filters_json: snapshotFilters(filtersStub) }],
    ]);
  });

  it("eliminar una vista borra esa y no la aplica", async () => {
    renderMenu(VIEWS);
    fireEvent.click(boton());
    fetchMock.mockImplementation(async () => Response.json({ items: VIEWS }));
    fireEvent.click(screen.getByRole("button", { name: "Eliminar vista Vista A" }));
    await waitFor(() => expect(pedidas(fetchMock, "DELETE")).toEqual(["DELETE /api/v1/saved-filters/1"]));
    expect(setQ).not.toHaveBeenCalled();
  });

  it("y se puede deshacer: la vuelve a guardar tal como estaba, también si era del equipo", async () => {
    const deEquipo = { ...VIEWS[0], visibility: "organization", organization_id: 3 };
    renderMenu([deEquipo]);
    fireEvent.click(boton());
    fetchMock.mockImplementation(async () => Response.json({ items: [] }));
    fireEvent.click(screen.getByRole("button", { name: "Eliminar vista Vista A" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Vista eliminada", expect.anything()));

    const { description, action } = vi.mocked(toast).mock.calls[0][1] as unknown as {
      description: string;
      action: { label: string; onClick: () => void };
    };
    expect([description, action.label]).toEqual(["Vista A", "Deshacer"]);
    act(() => action.onClick());
    const { name, filters_json, visibility, organization_id } = deEquipo;
    await waitFor(() =>
      expect(escrituras(fetchMock)).toEqual([
        ["DELETE", "/api/v1/saved-filters/1", undefined],
        ["POST", "/api/v1/saved-filters", { name, filters_json, visibility, organization_id }],
      ]),
    );
  });

  it("opens from the ui store (command palette) and Escape closes it there too", () => {
    renderMenu(VIEWS);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    act(() => useUiStore.getState().openSavedViews());
    // Escape recorre el mismo `onOpenChange(false)` que el clic fuera, que jsdom no reproduce.
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(useUiStore.getState().savedViewsOpen).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  describe("carga bajo demanda", () => {
    it("no pide las vistas al montar", async () => {
      renderMenu();
      await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
      expect(pidioVistas()).toBe(0);
    });

    it("las pide al abrir el menú, y mientras llegan lo dice", () => {
      renderMenu();
      fireEvent.click(boton());
      expect(useUiStore.getState().savedViewsOpen).toBe(true);
      expect(screen.getByText("Cargando…")).toBeInTheDocument();
      expect(pidioVistas()).toBe(1);
    });

    it("las adelanta al acercarse al botón, sin repetir la petición al abrir", () => {
      renderMenu();
      fireEvent.pointerEnter(boton());
      expect(pidioVistas()).toBe(1);

      fireEvent.click(boton());
      expect(screen.getByText("Cargando…")).toBeInTheDocument();
      expect(pidioVistas()).toBe(1);
    });

    it("también al llegar con el teclado", () => {
      renderMenu();
      act(() => boton().focus());
      expect(pidioVistas()).toBe(1);
    });
  });
});
