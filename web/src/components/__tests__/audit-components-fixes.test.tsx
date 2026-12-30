import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { SimulacionPrecio } from "@/hooks/use-simulador-precio";
import { conProveedores } from "@/test/proveedores";

const REPOSO = { data: undefined, isLoading: false, isPending: false, isError: false, isPlaceholderData: false };

const { toastError, refetch, propio, todasLasAdjudicaciones } = vi.hoisted(() => ({
  toastError: vi.fn(),
  refetch: vi.fn(),
  /** Lo que devuelve la segunda consulta del simulador: la de la baja que se escribe. */
  propio: { estado: {} as object },
  todasLasAdjudicaciones: vi.fn(),
}));

const REFERENCIA: SimulacionPrecio = {
  licitacion_id: "LIC-1",
  formula_tipo: "proporcional_inversa",
  puntos_precio: 45,
  puntos_precio_origen: "pliego",
  peso_de_ted: false,
  temeridad_sobre_media: false,
  escenarios: [
    { baja: 0.05, puntos: 9, temeraria: false },
    { baja: 0.25, puntos: 45, temeraria: true },
  ],
  hueco_vs_referencia: null,
  baja_referencia: null,
  sin_calculo: null,
};

const ADJUDICACION = {
  licitacion_id: "EXP-100",
  titulo: "Servicios SAP",
  fecha_adjudicacion: "2026-06-01",
  organo_contratacion: "Ministerio de Hacienda",
  ccaa: "Madrid",
  cpv: "72000000",
  presupuesto_comparable: 100_000,
  presupuesto_licitacion: 100_000,
  importe_adjudicado: 85_000,
  baja_pct: 15,
  n_ofertas_recibidas: 4,
};

vi.mock("@/lib/toast", () => ({ toast: { error: toastError } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));
vi.mock("@/hooks/use-prediccion-baja", () => ({ usePrediccionBaja: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-tender-fact-sheet", () => ({ useTenderFactSheet: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-competencia-esperada", () => ({ useCompetenciaEsperada: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-simulador-precio", () => ({
  useSimuladorPrecio: (_id: string | null, bajas: readonly number[] = []) => ({
    ...REPOSO,
    ...(bajas.length > 0 ? propio.estado : { data: REFERENCIA }),
    refetch,
  }),
}));
vi.mock("@/hooks/use-empresa-competencia", () => ({
  useAdjudicacionesEmpresa: () => ({
    data: { total: 1, limit: 25, offset: 0, items: [ADJUDICACION] },
    isLoading: false,
    error: null,
  }),
  todasLasAdjudicaciones,
}));

import { MOTIVOS_SIN_CALCULO, SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { CompanyAwards } from "@/components/competitors/company-awards";

beforeEach(() => {
  vi.clearAllMocks();
});

describe("SimuladorPuntuacion — estados de la simulación propia", () => {
  function simularCon(estado: object) {
    propio.estado = estado;
    render(<SimuladorPuntuacion licitacionId="LIC-1" />, { wrapper: conProveedores() });
    fireEvent.change(screen.getByLabelText("Tu baja (%)"), { target: { value: "14" } });
    fireEvent.click(screen.getByRole("button", { name: "Simular" }));
  }

  it("un fallo se dice en línea y se puede reintentar", () => {
    simularCon({ isError: true, error: new Error("Tiempo de espera agotado") });

    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo simular tu baja");
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("mientras recalcula avisa y atenúa el resultado previo", () => {
    simularCon({
      data: { ...REFERENCIA, escenarios: [{ baja: 0.1, puntos: 30, temeraria: false }] },
      isPlaceholderData: true,
    });

    const aviso = screen.getByRole("status");
    expect(aviso).toHaveTextContent(/Calculando…/);
    expect(aviso.closest("[aria-busy='true']")).toBeNull();
    const resultado = screen.getByText(/Con una baja del 10,0% obtienes/);
    expect(resultado.closest("p")).toHaveClass("opacity-50");
    expect(resultado.closest("[aria-busy='true']")).not.toBeNull();
  });

  it("la primera vez avisa de que está calculando", () => {
    simularCon({ isLoading: true, isPending: true });
    expect(screen.getByRole("status")).toHaveTextContent("Calculando…");
  });

  it("si no se puede calcular dice el motivo", () => {
    simularCon({ data: { ...REFERENCIA, escenarios: [], sin_calculo: "formula_no_calculable" } });

    expect(screen.getByText("Sin puntos que simular")).toBeInTheDocument();
    expect(screen.getByText(MOTIVOS_SIN_CALCULO.formula_no_calculable)).toBeInTheDocument();
  });
});

describe("CompanyAwards", () => {
  it("si la exportación falla avisa y deja volver a pulsar", async () => {
    // Un rechazo no controlado lo da por fallo el propio vitest.
    todasLasAdjudicaciones.mockRejectedValueOnce(new Error("Fallo de red al exportar"));
    render(<CompanyAwards empresaId={42} scopeQuery="" />, { wrapper: conProveedores() });
    const boton = screen.getByRole("button", { name: /Exportar CSV/ });
    fireEvent.click(boton);

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("No se pudo exportar el CSV", {
        description: "Fallo de red al exportar",
      }),
    );
    await waitFor(() => expect(boton).toBeEnabled());
  });
});
