import { describe, it, expect, vi, afterEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Feature, Polygon } from "geojson";
import type { PathOptions } from "leaflet";
import { SpainMap } from "@/components/charts/spain-map";

type Region = Feature<Polygon, { name: string }>;

interface CapaDePrueba {
  bindTooltip: (contenido: string, opciones: Record<string, unknown>) => void;
  getElement: () => SVGPathElement;
  on: (handlers: { add?: () => void }) => void;
}

/** Cliente nuevo por test: la caché de los contornos no se arrastra entre casos. */
function nuevoCliente() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderMapa(ui: React.ReactElement, client = nuevoCliente()) {
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

// react-leaflet cannot initialise a real Leaflet map in jsdom. Mock the pieces
// SpainMap uses and, for GeoJSON, invoke the `style` and `onEachFeature`
// callbacks so the color-scale and label helpers are actually exercised.
vi.mock("react-leaflet", () => ({
  MapContainer: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="map-container">{children}</div>
  ),
  ZoomControl: () => null,
  GeoJSON: ({
    style,
    onEachFeature,
  }: {
    style?: (feature: Region) => PathOptions;
    onEachFeature?: (feature: Region, layer: CapaDePrueba) => void;
  }) => {
    const feature: Region = {
      type: "Feature",
      properties: { name: "Madrid" },
      geometry: { type: "Polygon", coordinates: [] },
    };
    style?.(feature);
    // El trazo de la región: Leaflet lo crea al añadir la capa y lo entrega
    // con `getElement()`. Aquí es un `<path>` real colgado del documento para
    // poder afirmar sus atributos y mandarle teclas.
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("data-testid", "region-madrid");
    document.body.appendChild(path);
    onEachFeature?.(feature, {
      bindTooltip: () => {},
      getElement: () => path,
      on: (handlers) => handlers.add?.(),
    });
    return <div data-testid="geojson" />;
  },
}));

const GEOJSON = {
  type: "FeatureCollection",
  features: [
    { type: "Feature", properties: { name: "Madrid" }, geometry: { type: "Polygon", coordinates: [] } },
  ],
};

const DATA = [
  { ccaa: "Comunidad de Madrid", value: 1_500_000_000 },
  { ccaa: "Cataluña", value: 2_000_000 },
  { ccaa: "Galicia", value: 3_500 },
];

describe("SpainMap", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("shows a loading state before the geojson resolves", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderMapa(<SpainMap data={DATA} />);
    expect(screen.getByText("Cargando mapa…")).toBeInTheDocument();
  });

  it("shows an error state when the geojson fetch fails", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("network"))));
    renderMapa(<SpainMap data={DATA} />);
    expect(await screen.findByText("No se pudo cargar el mapa")).toBeInTheDocument();
  });

  it("shows an error state on a non-ok response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: false, status: 404 } as Response)),
    );
    renderMapa(<SpainMap data={DATA} />);
    expect(await screen.findByText("No se pudo cargar el mapa")).toBeInTheDocument();
  });

  it("renders the map once the geojson resolves, exercising the color/label helpers", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({ ok: true, json: () => Promise.resolve(GEOJSON) } as unknown as Response),
      ),
    );
    renderMapa(<SpainMap data={DATA} colorScale="green" metric="Importe" />);
    await waitFor(() => expect(screen.getByTestId("map-container")).toBeInTheDocument());
    expect(screen.getByTestId("geojson")).toBeInTheDocument();
  });

  it("cuando filtra, cada región es un botón con nombre que responde al teclado", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({ ok: true, json: () => Promise.resolve(GEOJSON) } as unknown as Response),
      ),
    );
    const onCcaaClick = vi.fn();
    renderMapa(<SpainMap data={DATA} metric="Licitaciones" onCcaaClick={onCcaaClick} />);
    expect(
      await screen.findByRole("region", { name: "Mapa de España por comunidad autónoma: Licitaciones" }),
    ).toHaveAccessibleDescription(/Tabulador/);

    const region = screen.getAllByTestId("region-madrid").at(-1)!;
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveAttribute("role", "button");
    expect(region.getAttribute("aria-label")).toMatch(/^Madrid: Licitaciones .*Filtrar por esta comunidad$/);
    fireEvent.keyDown(region, { key: "Enter" });
    expect(onCcaaClick).toHaveBeenCalledWith("Madrid");
  });

  it("sin acción de filtrar, las regiones no se vuelven botones", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({ ok: true, json: () => Promise.resolve(GEOJSON) } as unknown as Response),
      ),
    );
    renderMapa(<SpainMap data={DATA} />);
    await waitFor(() => expect(screen.getByTestId("map-container")).toBeInTheDocument());
    expect(screen.getAllByTestId("region-madrid").at(-1)).not.toHaveAttribute("tabindex");
  });

  it("los contornos se piden una sola vez aunque el mapa se vuelva a montar", async () => {
    // Antes vivían en un `useEffect`: cada montaje (cambiar de pestaña y
    // volver) bajaba otra vez el GeoJSON entero.
    const fetchMock = vi.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve(GEOJSON) } as unknown as Response),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = nuevoCliente();

    const primero = renderMapa(<SpainMap data={DATA} />, client);
    await waitFor(() => expect(screen.getByTestId("map-container")).toBeInTheDocument());
    primero.unmount();

    renderMapa(<SpainMap data={DATA} />, client);
    expect(screen.getByTestId("map-container")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
