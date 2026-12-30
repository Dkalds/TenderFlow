/** Las cifras salen tal como las da el backend: aquí no se recalcula nada. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: (id: unknown) => id !== undefined,
}));

import { MiBajaPanel, formatDelta, ordenarSegmentos } from "@/components/pursuits/mi-baja";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { MiBajaSegmento } from "@/hooks/use-mi-baja";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

/** Un segmento de CPV con mercado y otro de órgano con muestra corta. */
const RESPUESTA = respuestaDeContrato("/api/v1/pursuits/mi-baja");
const [CPV, ORGANO] = RESPUESTA.segmentos;

function pintar(segmentos: MiBajaSegmento[], organo: string | null = null) {
  const fetchMock = vi.fn((..._args: unknown[]) => Promise.resolve(jsonResponse({ ...RESPUESTA, segmentos })));
  vi.stubGlobal("fetch", fetchMock);
  render(<MiBajaPanel organo={organo} />, { wrapper: conProveedores() });
  return fetchMock;
}

const filaDelCpv = async () => within((await screen.findByText("CPV 7220")).closest("tr")!);

afterEach(() => vi.unstubAllGlobals());

describe("MiBajaPanel", () => {
  it("pide la baja de la organización activa y pinta las cifras del backend", async () => {
    const fetchMock = pintar([CPV]);

    const fila = await filaDelCpv();
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/pursuits/mi-baja?organization_id=7");
    for (const cifra of ["12,5%", "10,0%", "40 contratos", "+2,5 pp"]) {
      expect(fila.getByText(cifra)).toBeInTheDocument();
    }
    expect(screen.getByText(/Sin IVA · 8 ofertas presentadas/)).toBeInTheDocument();
  });

  it("sube y marca el órgano de la ficha, y marca la muestra corta", async () => {
    pintar([CPV, { ...ORGANO, delta_pct: -1 }], "  ayuntamiento de getafe ");

    const [primera, segunda] = (await screen.findAllByRole("row")).slice(1).map((fila) => within(fila));
    for (const texto of ["Ayuntamiento de Getafe", "Este órgano", "Muestra corta", "−1,0 pp"]) {
      expect(primera.getByText(texto)).toBeInTheDocument();
    }
    expect(segunda.queryByText("Muestra corta")).toBeNull();
  });

  it("un segmento sin referencia de mercado lo dice, sin inventar diferencia", async () => {
    pintar([{ ...CPV, baja_mercado_pct: null, contratos_mercado: 0, delta_pct: null }]);

    const fila = await filaDelCpv();
    expect(fila.getByText("Sin referencia")).toBeInTheDocument();
    expect(fila.getByText("—")).toBeInTheDocument();
  });

  it("sin ofertas presentadas el vacío explica qué cuenta", async () => {
    pintar([]);

    expect(await screen.findByText("Todavía no hay ofertas tuyas con las que comparar")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

it("el signo es el del backend: positiva es bajar más que el mercado", () => {
  expect(formatDelta(2.25)).toBe("+2,3 pp");
  expect(formatDelta(0)).toBe("0,0 pp");
  expect(formatDelta(null)).toBe("—");
});

it("sin órgano en la ficha conserva el orden del backend", () => {
  expect(ordenarSegmentos(RESPUESTA.segmentos, null)).toBe(RESPUESTA.segmentos);
});
