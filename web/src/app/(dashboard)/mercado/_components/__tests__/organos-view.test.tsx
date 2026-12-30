import * as React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act, cleanup } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * Lo que fija este suite: el ámbito activo llega a las DOS peticiones de la
 * vista, no sólo al ranking (el del ranking, en `use-organos-view.test.tsx`).
 *
 * El drill-down se pedía con un `fetch` desnudo, sin un solo parámetro. Entrando
 * en `/mercado?tecnologia=SAP&vista=organos` y abriendo un órgano, la tabla
 * contaba sus licitaciones SAP y el panel de al lado respondía con el histórico
 * completo del órgano — mismo encabezado, dos universos.
 */

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

// `useFilteredQuery` lee el ámbito de aquí; ExportPopover también. El perfil
// construye su enlace a Detalle con `useScopedHref`, que aquí no añade nada.
const mockFilterParams = vi.fn<() => Record<string, string>>();
vi.mock("@/lib/filters", () => ({
  useFilterParams: () => mockFilterParams(),
  useScopedHref: () => (path: string) => path,
}));

// El control «Seguir» del panel tampoco es el sujeto: pregunta por la
// organización activa y por la cuenta del órgano, dos peticiones más que el
// `fetch` falso de este fichero —respuestas sin cabeceras, pensadas para el
// ranking y el drill-down— no sabe contestar. Se prueba en `use-seguimiento`.
vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => false }));
vi.mock("@/hooks/use-seguir-cuenta", () => ({
  useCuentaDeOrgano: () => ({ data: null, isPending: false }),
}));

// Los gráficos no son el sujeto: recharts en jsdom sólo añade ruido y tiempo.
// El órgano se abre desde el ranking mariposa, que es una tabla con un botón
// real por fila y no necesita el mapa.
vi.mock("@/components/charts/organos-charts", () => ({
  OrganosMapaChart: () => null,
  OrganosAdjudicatariosChart: () => null,
  OrganosEstacionalidadChart: () => null,
}));

import OrganosView from "../organos-view";

const LISTA = {
  organos: [
    {
      organo_contratacion: "ORG A",
      count: 2,
      importe: 1_500_000,
      pct: 66.67,
      ccaa: "Madrid",
    },
    {
      organo_contratacion: "ORG B",
      count: 1,
      importe: 500_000,
      pct: 33.33,
      ccaa: "Madrid",
    },
  ],
  total_organos: 2,
  importe_total: 2_000_000,
  concentracion_top10: 100,
  treemap_breakdown: [],
};

const DETALLE = {
  kpis: {
    total_licitaciones: 1,
    importe_total: 1_000_000,
    importe_medio: 1_000_000,
    pct_adjudicado: 100,
    lead_time_medio: 10,
    top_adjudicatario: "CONSULTORA SAP",
    top_adj_importe: 900_000,
  },
  top_adjudicatarios: [{ nombre: "CONSULTORA SAP", count: 1, importe: 900_000 }],
  estacionalidad: [{ mes_numero: 1, count: 1 }],
  top_scored: [],
};

function makeResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: () => Promise.resolve(body),
  } as unknown as Response;
}

/** El detalle lleva el nombre del órgano en el path; el ranking no. */
const ES_DETALLE = /\/analytics\/organos\/[^?/]/;

/**
 * Presupuesto de espera de las aserciones asíncronas de este fichero.
 *
 * El default de testing-library es 1 s de **reloj de pared**, y aquí eso es un
 * umbral de latencia disfrazado de aserción: lo que se afirma es que la petición
 * acaba saliendo con el ámbito activo, no que salga en menos de un segundo. En
 * una máquina con la CPU saturada (varios runners a la vez, antivirus mordiendo
 * el disco) el render de esta vista —cuatro gráficos mockeados, una tabla y dos
 * queries— se acerca a ese segundo: el caso del drill-down se midió en 710 ms.
 *
 * Subirlo no debilita nada: si la reactividad se rompiera, la condición no se
 * cumpliría tampoco a los 15 s, sólo tardaría más en decirlo.
 */
const ESPERA_MS = 15_000;

/**
 * Tope del caso completo. Tiene que ir por encima de `ESPERA_MS` o el default de
 * vitest (5 s) abortaría el caso antes de que la espera llegue a agotarse, y el
 * fallo diría «timeout» en vez de decir qué URL faltaba.
 */
const TIMEOUT_CASO = 30_000;

/** URLs pedidas hasta ahora, en orden. */
function urls(): string[] {
  return (global.fetch as ReturnType<typeof vi.fn>).mock.calls.map((call) => String(call[0]));
}

function urlDetalle(): string | undefined {
  return urls().find((u) => ES_DETALLE.test(u));
}

function renderPage() {
  // Un solo QueryClient por render: el re-render del cambio de ámbito tiene que
  // refetchear por la key, no porque le hayamos vaciado la caché debajo. El
  // elemento se construye de nuevo en cada pasada — React descarta el re-render
  // si le llega la misma referencia y el cambio de ámbito no llegaría a correr.
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui = () =>
    React.createElement(
      QueryClientProvider,
      { client: queryClient },
      // `TooltipProvider`: el nombre del órgano abre un `Tooltip` (antes era
      // un `title` nativo, que no necesitaba proveedor).
      React.createElement(TooltipProvider, null, React.createElement(OrganosView)),
    );
  const utils = render(ui());
  return { ...utils, rerenderPage: () => utils.rerender(ui()) };
}

beforeEach(() => {
  mockFilterParams.mockReturnValue({});
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof fetch>()
      .mockImplementation((input: RequestInfo | URL) =>
        Promise.resolve(makeResponse(ES_DETALLE.test(String(input)) ? DETALLE : LISTA)),
      ),
  );
});

afterEach(() => {
  // Desmontar **antes** de retirar el doble de `fetch`, y no dejarlo en manos
  // del cleanup automático de testing-library. Ese cleanup está registrado al
  // importar la librería, o sea antes que este `afterEach`, y vitest ejecuta los
  // hooks en orden inverso al de registro: desmontaba después de
  // `unstubAllGlobals`, así que los árboles de los casos anteriores se
  // desmontaban con el `fetch` real —inexistente en jsdom— y sus queries en
  // vuelo quedaban colgando.
  //
  // El síntoma era desconcertante porque no era un fallo de aserción: el tercer
  // caso pasa en ~4 s ejecutado solo y tardaba 37 s cuando iba detrás de los
  // otros dos, hasta rebasar el tope de 30 s del caso. Cada árbol sin desmontar
  // seguía participando en los `act` del siguiente.
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Órganos — abrir un perfil desde el ranking", () => {
  it(
    "lleva el foco al perfil y, al cerrarlo, lo devuelve a la fila aunque se pulsara fuera del nombre",
    async () => {
      renderPage();
      const boton = await screen.findByRole("button", { name: "ORG B" }, { timeout: ESPERA_MS });

      fireEvent.click(boton.closest("tr")!);
      await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "ORG B" })).toHaveFocus(), {
        timeout: ESPERA_MS,
      });

      fireEvent.click(screen.getByRole("button", { name: "Cerrar perfil del órgano" }));
      await waitFor(() => expect(boton).toHaveFocus(), { timeout: ESPERA_MS });
    },
    TIMEOUT_CASO,
  );
});

describe("Órganos — el ámbito llega a las dos peticiones", () => {
  it(
    "pide el drill-down con el mismo ámbito que el ranking",
    async () => {
      mockFilterParams.mockReturnValue({ tecnologia: "SAP", ccaa: "Madrid" });

      renderPage();

      // El segundo, no el primero: el perfil arranca abierto con el primero del
      // ranking, así que su petición sale sin que nadie pulse. El nombre viaja
      // percent-encoded en el path, el ámbito en la query.
      const pedidaB = () => urls().find((u) => u.startsWith("/api/v1/analytics/organos/ORG%20B"));
      const boton = await screen.findByRole("button", { name: "ORG B" }, { timeout: ESPERA_MS });
      expect(pedidaB()).toBeUndefined();

      fireEvent.click(boton);
      await waitFor(() => expect(pedidaB()).toBeDefined(), { timeout: ESPERA_MS });

      const detalle = new URL(pedidaB()!, "http://localhost");
      expect(detalle.searchParams.get("tecnologia")).toBe("SAP");
      expect(detalle.searchParams.get("ccaa")).toBe("Madrid");
    },
    TIMEOUT_CASO,
  );

  it(
    "vuelve a pedir el drill-down cuando cambia el ámbito",
    async () => {
      mockFilterParams.mockReturnValue({ tecnologia: "SAP" });

      const { rerenderPage } = renderPage();

      fireEvent.click(await screen.findByRole("button", { name: "ORG A" }, { timeout: ESPERA_MS }));
      await waitFor(() => expect(urlDetalle()).toBeDefined(), { timeout: ESPERA_MS });

      // Cambiar de tecnología no puede dejar el panel anterior en pantalla: los
      // filtros forman parte de la key, así que la query se vuelve a pedir.
      mockFilterParams.mockReturnValue({ tecnologia: "SALESFORCE" });

      // El `act` asíncrono no es adorno. `rerender()` a secas sólo agota el
      // trabajo **síncrono** de React: deja encolado el efecto con el que React
      // Query monta el observador de la key nueva y lanza su fetch. Ese hueco se
      // le da luego al `waitFor`… que en este montaje no llega a cerrarlo: envuelve
      // su sondeo en su propio `act` y se queda esperando indefinidamente —el caso
      // moría por timeout del test (30 s) sin llegar a evaluar su propia espera de
      // 15 s, con duraciones medidas de 80 s y 167 s—. Con `await act` las
      // microtareas del efecto corren aquí, y para cuando se mira `urls()` la
      // petición del ámbito nuevo ya salió (medido: el caso pasa en ~0,5 s).
      //
      // No se relaja la aserción: la petición sigue teniendo que existir, con su
      // path y su query. Lo que cambia es que se la espera donde se produce.
      await act(async () => {
        rerenderPage();
      });

      await waitFor(
        () => expect(urls().some((u) => ES_DETALLE.test(u) && u.includes("tecnologia=SALESFORCE"))).toBe(true),
        { timeout: ESPERA_MS },
      );
    },
    TIMEOUT_CASO,
  );
});
