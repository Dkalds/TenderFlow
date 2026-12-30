/** El ámbito activo llega al perfil de al lado, y no solo al ranking (ese, en `use-organos-view.test.tsx`). */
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
  organos: [
    { organo_contratacion: "ORG A", count: 2, importe: 1_500_000, pct: 66.67, ccaa: "Madrid" },
    { organo_contratacion: "ORG B", count: 1, importe: 500_000, pct: 33.33, ccaa: "Madrid" },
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

/** El detalle lleva el nombre del órgano en el path; el ranking no. */
const ES_DETALLE = /\/analytics\/organos\/[^?/]/;

// Se afirma que la petición sale, no que salga en 1 s: con la CPU saturada el montaje se
// acerca a ese tope. El del caso va por encima para que falle la espera y diga qué faltó.
const ESPERA = { timeout: 15_000 };
const TIMEOUT_CASO = 30_000;

let fetchMock: ReturnType<typeof servir>;

/** Las peticiones del perfil de ORG B, en orden: el nombre va percent-encoded en el path y el ámbito, en la query. */
const pedidasB = () =>
  fetchMock.mock.calls
    .map((call) => new URL(callUrl(call), "http://localhost"))
    .filter((url) => url.pathname === "/api/v1/analytics/organos/ORG%20B");

/** Abre el segundo: el perfil del primero sale solo, sin que nadie pulse. */
async function abrirOrgano() {
  const vista = render(<OrganosView />, { wrapper: conProveedores() });
  const boton = await screen.findByRole("button", { name: "ORG B" }, ESPERA);
  expect(pedidasB()).toHaveLength(0);
  fireEvent.click(boton);
  await waitFor(() => expect(pedidasB()).not.toHaveLength(0), ESPERA);
  return vista;
}

beforeEach(() => {
  fetchMock = servir((url) => (ES_DETALLE.test(url) ? DETALLE : LISTA));
});

describe("Órganos — abrir un perfil desde el ranking", () => {
  it(
    "lleva el foco al perfil y, al cerrarlo, lo devuelve a la fila aunque se pulsara fuera del nombre",
    async () => {
      render(<OrganosView />, { wrapper: conProveedores() });
      const boton = await screen.findByRole("button", { name: "ORG B" }, ESPERA);

      fireEvent.click(boton.closest("tr")!);
      await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "ORG B" })).toHaveFocus(), ESPERA);

      fireEvent.click(screen.getByRole("button", { name: "Cerrar perfil del órgano" }));
      await waitFor(() => expect(boton).toHaveFocus(), ESPERA);
    },
    TIMEOUT_CASO,
  );
});

describe("Órganos — el ámbito llega al perfil", () => {
  it(
    "pide el perfil del órgano pulsado con el ámbito activo",
    async () => {
      mockFilterParams.mockReturnValue({ tecnologia: "SAP", ccaa: "Madrid" });
      await abrirOrgano();

      const [{ searchParams }] = pedidasB();
      expect(searchParams.get("tecnologia")).toBe("SAP");
      expect(searchParams.get("ccaa")).toBe("Madrid");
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
        () => expect(pedidasB().map((url) => url.searchParams.get("tecnologia"))).toContain("SALESFORCE"),
        ESPERA,
      );
    },
    TIMEOUT_CASO,
  );
});
