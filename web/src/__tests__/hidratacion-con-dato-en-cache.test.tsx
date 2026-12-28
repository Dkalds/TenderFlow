/**
 * El HTML del servidor se hidrata aunque el navegador ya sepa algo que el
 * servidor no sabía: una consulta del marco que contestó antes de que llegara
 * la página, o un sello en `localStorage`. Si el primer render del cliente no
 * casa, React descarta el HTML entero (error #418).
 */
import type { ReactElement } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SourceFreshnessPanel } from "@/components/source-freshness-panel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useFeatureFlag } from "@/hooks/use-feature-flag";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { analyticsKeys, featureFlagKeys, metaKeys, organizationKeys } from "@/lib/query-keys";
import { setJSON } from "@/lib/storage";
import { useCalidadDatos } from "@/app/(dashboard)/ops/_hooks/use-calidad-datos";
import { useDetalleFavoritos } from "@/app/(dashboard)/detalle/_hooks/use-detalle-favoritos";
import { useRadarConsola } from "@/app/(dashboard)/radar/_hooks/use-radar-consola";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/radar",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ({ tecnologias: [] }) }));

function clienteNuevo() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
}

/** Pinta en «servidor», aplica lo que el navegador ya sabe e hidrata. */
async function hidratar(pantalla: ReactElement, yaSabido: (cliente: QueryClient) => void) {
  const raiz = document.createElement("div");
  document.body.appendChild(raiz);
  raiz.innerHTML = renderToString(<QueryClientProvider client={clienteNuevo()}>{pantalla}</QueryClientProvider>);
  const delServidor = raiz.textContent;

  const cliente = clienteNuevo();
  yaSabido(cliente);
  const alDescartar = vi.fn();
  let root!: ReturnType<typeof hydrateRoot>;
  await act(async () => {
    root = hydrateRoot(raiz, <QueryClientProvider client={cliente}>{pantalla}</QueryClientProvider>, {
      onRecoverableError: alDescartar,
    });
  });
  const despues = raiz.textContent;
  await act(async () => root.unmount());
  return { delServidor, despues, alDescartar };
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => {})),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("hidratar con el dato ya en el navegador", () => {
  it("el rol de la organización, que el marco pide antes (/cuentas)", async () => {
    function Pantalla() {
      return usePuedeEscribir() ? <button type="button">Nueva cuenta</button> : null;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, (cliente) =>
      cliente.setQueryData(organizationKeys.all, [{ id: 7, name: "Equipo", role: "owner", is_personal: false }]),
    );
    expect(delServidor).toBe("");
    expect(despues).toBe("Nueva cuenta");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("el catálogo de códigos, que la barra pide con un chip (/detalle?procedimiento=)", async () => {
    function Pantalla() {
      return <p>{useMetaFilters().data ? "Abierto" : "1"}</p>;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, (cliente) =>
      cliente.setQueryData(metaKeys.filters, {}),
    );
    expect(delServidor).toBe("1");
    expect(despues).toBe("Abierto");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("una flag apagada, que Mercado pide para sus pestañas antes que la vista", async () => {
    function Pantalla() {
      return <p>{useFeatureFlag("mercado_clusters").enabled ? "contenido" : "Vista desactivada"}</p>;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, (cliente) =>
      cliente.setQueryData(featureFlagKeys.list, [{ flag: "mercado_clusters", enabled: false }]),
    );
    expect(delServidor).toBe("contenido");
    expect(despues).toBe("Vista desactivada");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("la calidad del dato, que la página de Ops pide antes que su vista", async () => {
    function Pantalla() {
      return <p>{useCalidadDatos().isLoading ? "cargando" : "medido"}</p>;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, (cliente) =>
      cliente.setQueryData(analyticsKeys.quality, {}),
    );
    expect(delServidor).toBe("cargando");
    expect(despues).toBe("medido");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("la frescura por fuente, que la tira de salud pide antes", async () => {
    const { despues, alDescartar } = await hidratar(
      <TooltipProvider>
        <SourceFreshnessPanel />
      </TooltipProvider>,
      (cliente) => cliente.setQueryData(analyticsKeys.sourceFreshness, { sources: [] }),
    );
    expect(despues).toContain("Aún no hay fuentes con actividad registrada");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("la última visita a /detalle, que marca las filas nuevas", async () => {
    const publicada = 2_000;
    function Pantalla() {
      return publicada > useDetalleFavoritos().lastViewed ? <b>nueva</b> : null;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, () =>
      setJSON("detalle_last_viewed", 1_000),
    );
    // El servidor no sabe si es nueva: no la anuncia.
    expect(delServidor).toBe("");
    expect(despues).toBe("nueva");
    expect(alDescartar).not.toHaveBeenCalled();
  });

  it("la última visita al Radar", async () => {
    function Pantalla() {
      return useRadarConsola().lastVisit > 0 ? <b>nueva</b> : null;
    }
    const { delServidor, despues, alDescartar } = await hidratar(<Pantalla />, () =>
      setJSON("radar-last-visit", 1_000),
    );
    expect(delServidor).toBe("");
    expect(despues).toBe("nueva");
    expect(alDescartar).not.toHaveBeenCalled();
  });
});
