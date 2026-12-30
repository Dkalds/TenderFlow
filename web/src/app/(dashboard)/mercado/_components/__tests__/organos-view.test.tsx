/** El ámbito activo llega a las dos peticiones de Órganos: el ranking y el perfil de al lado. */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { callUrl, servir } from "@/test/respuesta-api";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

const mockFilterParams = vi.fn<() => Record<string, string>>();
vi.mock("@/lib/filters", () => ({
  useFilterParams: () => mockFilterParams(),
  useScopedHref: () => (path: string) => path,
}));

// «Seguir» pide dos cosas más que este `fetch` no sabe contestar; se prueba en `use-seguimiento`.
vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => false }));
vi.mock("@/hooks/use-seguir-cuenta", () => ({ useCuentaDeOrgano: () => ({ data: null, isPending: false }) }));

// Recharts en jsdom solo añade ruido: el órgano se abre desde el ranking, que es una tabla.
vi.mock("@/components/charts/organos-charts", () => ({
  OrganosMapaChart: () => null,
  OrganosAdjudicatariosChart: () => null,
  OrganosEstacionalidadChart: () => null,
}));

import OrganosView from "../organos-view";

const LISTA = {
  organos: [{ organo_contratacion: "ORG A", count: 2, importe: 1_500_000, pct: 66.67, ccaa: "Madrid" }],
  total_organos: 1,
  importe_total: 1_500_000,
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

/** El detalle lleva el nombre del órgano en el path; el ranking no. */
const ES_DETALLE = /\/analytics\/organos\/[^?/]/;

// Se afirma que la petición sale, no que salga en 1 s: con la CPU saturada el montaje se
// acerca a ese tope. El del caso va por encima para que falle la espera y diga qué faltó.
const ESPERA = { timeout: 15_000 };
const TIMEOUT_CASO = 30_000;

let fetchMock: ReturnType<typeof servir>;

/** Las peticiones hechas al ranking o al perfil, en orden. */
const pedidas = (detalle: boolean) =>
  fetchMock.mock.calls
    .map(callUrl)
    .filter((url) => ES_DETALLE.test(url) === detalle)
    .map((url) => new URL(url, "http://localhost"));

async function abrirOrgano() {
  const vista = render(<OrganosView />, { wrapper: conProveedores() });
  fireEvent.click(await screen.findByRole("button", { name: "ORG A" }, ESPERA));
  await waitFor(() => expect(pedidas(true)).not.toHaveLength(0), ESPERA);
  return vista;
}

beforeEach(() => {
  fetchMock = servir((url) => (ES_DETALLE.test(url) ? DETALLE : LISTA));
});

describe("Órganos — el ámbito llega a las dos peticiones", () => {
  it(
    "pide el ranking y el perfil con el mismo ámbito",
    async () => {
      mockFilterParams.mockReturnValue({ tecnologia: "SAP", ccaa: "Madrid" });
      await abrirOrgano();

      const [[ranking], [detalle]] = [pedidas(false), pedidas(true)];
      expect(ranking.pathname).toBe("/api/v1/analytics/organos");
      // El nombre viaja percent-encoded en el path, el ámbito en la query.
      expect(detalle.pathname).toBe("/api/v1/analytics/organos/ORG%20A");
      for (const { searchParams } of [ranking, detalle]) {
        expect(searchParams.get("tecnologia")).toBe("SAP");
        expect(searchParams.get("ccaa")).toBe("Madrid");
      }
    },
    TIMEOUT_CASO,
  );

  it(
    "vuelve a pedir el perfil cuando cambia el ámbito",
    async () => {
      mockFilterParams.mockReturnValue({ tecnologia: "SAP" });
      const { rerender } = await abrirOrgano();

      mockFilterParams.mockReturnValue({ tecnologia: "SALESFORCE" });
      // Con `rerender` a secas, el efecto que lanza la consulta nueva queda encolado y el
      // `waitFor` no llega a vaciarlo.
      await act(async () => {
        rerender(<OrganosView />);
      });

      await waitFor(
        () => expect(pedidas(true).map((url) => url.searchParams.get("tecnologia"))).toContain("SALESFORCE"),
        ESPERA,
      );
    },
    TIMEOUT_CASO,
  );
});
