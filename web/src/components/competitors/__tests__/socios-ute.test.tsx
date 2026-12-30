// F3.3 — socios de UTE sugeridos en la ficha de la oportunidad.
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { apiGet, registrarEvento } = vi.hoisted(() => ({ apiGet: vi.fn(), registrarEvento: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiGet }));
vi.mock("@/lib/analytics", () => ({ registrarEvento }));

import { prefijoCpv, SociosUte } from "../socios-ute";

function pintar(cpv: string | null, respuesta: object = {}, ccaa: string | null = null) {
  apiGet.mockResolvedValue({ socios: [], lideres: [], n_adjudicaciones: 2, sin_resultados: null, ...respuesta });
  render(<SociosUte cpv={cpv} ccaa={ccaa} />, { wrapper: conProveedores() });
}

afterEach(() => {
  apiGet.mockReset();
  registrarEvento.mockReset();
});

describe("prefijoCpv", () => {
  it.each([
    ["72212000-4", "72212"],
    ["72000000", "72"],
    ["48000000-8, 72000000-5", "48"],
    ["30200000", "302"],
    ["", null],
    [null, null],
    ["X", null],
  ])("%s → %s", (cpv, esperado) => {
    expect(prefijoCpv(cpv)).toBe(esperado);
  });
});

describe("SociosUte", () => {
  it("pide el segmento del expediente y pinta cada socio con su motivo", async () => {
    const socio = {
      empresa: "Consultora Norte",
      empresa_key: "42",
      n_contratos: 7,
      importe_total: 900000,
      n_organos: 4,
      pct_ute: 60,
      es_pyme: true,
      motivos: ["Adjudicataria en 4 órganos distintos de este segmento.", "Es PYME: puede sumar."],
    };
    const lider = {
      empresa: "Gran Integrador",
      empresa_key: "GRAN INTEGRADOR",
      n_contratos: 30,
      importe_total: 5_000_000,
      cuota_pct: 41.5,
    };
    pintar("72212000-4", { socios: [socio], lideres: [lider], n_adjudicaciones: 120 }, "Madrid");

    expect(await screen.findByText("Consultora Norte")).toHaveAttribute("href", "/competencia/empresa/42");
    expect(apiGet).toHaveBeenCalledWith("/api/v1/competitive/partners", {
      params: { query: { cpv: "72212", ccaa: "Madrid", limit: 5 } },
    });
    expect(screen.getByText(socio.motivos[0])).toBeInTheDocument();
    expect(screen.getByText(/sobre 120 adjudicaciones/)).toBeInTheDocument();
    // Los líderes no se ofrecen como socios, y sin id del maestro no hay enlace.
    expect(screen.getByText(/son contra quién se compite/)).toBeInTheDocument();
    expect(screen.getByText("Gran Integrador").tagName).toBe("SPAN");
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("partners_consultado", { con_resultados: "si" }));
  });

  it("si la carga llegó a su tope lo dice: es una muestra, no el segmento entero", async () => {
    pintar("72000000", { n_adjudicaciones: 5000, truncado: true });
    expect(
      await screen.findByText(/sobre las 5\.?000 adjudicaciones más recientes · muestra parcial del segmento/),
    ).toBeInTheDocument();
  });

  it("sin base suficiente declara la lista vacía con el motivo del backend", async () => {
    const sin_resultados = "Menos de 3 contratos por empresa en este segmento.";
    pintar("72000000", { sin_resultados });
    expect(await screen.findByText(sin_resultados)).toBeInTheDocument();
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("partners_consultado", { con_resultados: "no" }));
  });

  it("sin CPV no pide nada y lo dice", () => {
    pintar(null);
    expect(screen.getByText(/no trae CPV/)).toBeInTheDocument();
    expect(apiGet).not.toHaveBeenCalled();
  });
});
