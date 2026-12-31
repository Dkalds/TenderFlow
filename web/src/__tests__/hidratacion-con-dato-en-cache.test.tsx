/**
 * El HTML del servidor se hidrata aunque el navegador ya sepa algo que el
 * servidor no sabía: una consulta del marco que contestó antes de que llegara
 * la página, o un sello en `localStorage`. Si el primer render del cliente no
 * casa, React descarta el HTML entero (error #418).
 */
import type { ComponentType } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { QueryClient } from "@tanstack/react-query";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SourceFreshnessPanel } from "@/components/source-freshness-panel";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { filteredQueryKey } from "@/lib/filtered-query";
import { analyticsKeys, metaKeys, organizationKeys, organoKeys } from "@/lib/query-keys";
import { setJSON } from "@/lib/storage";
import { conAmbito } from "@/test/con-ambito";
import { servir } from "@/test/respuesta-api";
import { useCalidadDatos } from "@/app/(dashboard)/ops/_hooks/use-calidad-datos";
import { useDetalleFavoritos } from "@/app/(dashboard)/detalle/_hooks/use-detalle-favoritos";
import { useRadarConsola } from "@/app/(dashboard)/radar/_hooks/use-radar-consola";
import Reparto from "@/app/(dashboard)/organos/_components/reparto";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/radar",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ({ tecnologias: [] }), useFilterParams: () => ({}) }));

const clienteNuevo = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
const CLAVE_REPARTO = filteredQueryKey(organoKeys.reparto, "/api/v1/organos/reparto", {});

const Rol = () => (usePuedeEscribir() ? "Nueva cuenta" : null);
const Catalogo = () => (useMetaFilters().data ? "Abierto" : "1");
const Calidad = () => (useCalidadDatos().isLoading ? "cargando" : "medido");
// El servidor no sabe si la fila es nueva: no la anuncia.
const VisitaDetalle = () => (useDetalleFavoritos().lastViewed < 2_000 ? "nueva" : null);
const VisitaRadar = () => (useRadarConsola().lastVisit > 0 ? "nueva" : null);

beforeEach(() => {
  localStorage.clear();
  servir(() => new Promise(() => {}));
});

afterEach(() => void (document.body.innerHTML = ""));

it.each<[string, ComponentType, (cliente: QueryClient) => void, string, string]>([
  [
    "el rol de la organización, que el marco pide antes (/organos)",
    Rol,
    (c) => c.setQueryData(organizationKeys.all, [{ id: 7, name: "Equipo", role: "owner", is_personal: false }]),
    "",
    "Nueva cuenta",
  ],
  [
    "el catálogo de códigos, que la barra pide con un chip (/detalle?procedimiento=)",
    Catalogo,
    (c) => c.setQueryData(metaKeys.filters, {}),
    "1",
    "Abierto",
  ],
  [
    "la calidad del dato, que la página de Ops pide antes que su vista",
    Calidad,
    (c) => c.setQueryData(analyticsKeys.quality, {}),
    "cargando",
    "medido",
  ],
  [
    "la frescura por fuente, que la tira de salud pide antes",
    SourceFreshnessPanel,
    (c) => c.setQueryData(analyticsKeys.sourceFreshness, { sources: [] }),
    expect.any(String),
    expect.stringContaining("Aún no hay fuentes con actividad registrada"),
  ],
  [
    "cómo se reparte el mercado, que la página de Órganos cuenta en su pestaña",
    Reparto,
    (c) => c.setQueryData(CLAVE_REPARTO, { organos: 0, licitaciones: 0, importe: 0 }),
    "",
    expect.stringContaining("Ningún órgano publica con estos filtros"),
  ],
  [
    "la última visita a /detalle, que marca las filas nuevas",
    VisitaDetalle,
    () => setJSON("detalle_last_viewed", 1_000),
    "",
    "nueva",
  ],
  ["la última visita al Radar", VisitaRadar, () => setJSON("radar-last-visit", 1_000), "", "nueva"],
])("hidrata con el dato ya en el navegador: %s", async (_caso, Pantalla, yaSabido, delServidor, despues) => {
  const pagina = (cliente: QueryClient) => conAmbito("", cliente)({ children: <Pantalla /> });
  const raiz = document.createElement("div");
  document.body.appendChild(raiz);
  raiz.innerHTML = renderToString(pagina(clienteNuevo()));
  expect(raiz.textContent).toEqual(delServidor);

  const cliente = clienteNuevo();
  yaSabido(cliente);
  const alDescartar = vi.fn();
  let root!: ReturnType<typeof hydrateRoot>;
  await act(async () => {
    root = hydrateRoot(raiz, pagina(cliente), { onRecoverableError: alDescartar });
  });
  expect(raiz.textContent).toEqual(despues);
  expect(alDescartar).not.toHaveBeenCalled();
  await act(async () => root.unmount());
});
