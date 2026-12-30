import { afterEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";

// Los bloques que traen su propia consulta y su propio test no se montan aquí.
vi.mock("@/components/source-freshness-panel", () => ({ SourceFreshnessPanel: () => null }));
vi.mock("@/components/calibracion-baja", () => ({ CalibracionBajaBlock: () => null }));
vi.mock("@/components/charts/calidad-datos-charts", () => ({
  CalidadCompletenessChart: () => <p>gráfico de completitud</p>,
  CalidadTendenciaChart: () => <p>gráfico de tendencia</p>,
}));

import CalidadDatosView from "../_components/calidad-datos-view";
import { fallo, montarOps } from "./montar-ops";

const CALIDAD = {
  total_records: 713000,
  pct_cpv: 91,
  pct_importe: 80,
  pct_fecha: 99,
  pct_titulo: 100,
  cobertura_nif: null,
  cobertura_modulo_sap: null,
  dlq_count: 6,
  pct_fecha_iso: 100,
  fechas_no_iso: 0,
  last_scrape_hours_ago: 4,
  reportes_por_tipo: {},
  tendencia_completitud: [],
};

const montar = (calidad: unknown) =>
  montarOps(<CalidadDatosView />, (url) => (url.startsWith("/api/v1/analytics/quality") ? calidad : {}));

afterEach(() => vi.unstubAllGlobals());

describe("Ops › Datos", () => {
  it("dice una vez sobre cuántos registros van los porcentajes, sin coberturas sin medir ni lo de la tira", async () => {
    montar(CALIDAD);

    expect(await screen.findByText(/sobre 713\.000 registros/)).toBeInTheDocument();
    expect(screen.getByText("Completitud por columna")).toBeInTheDocument();
    for (const ausente of [
      "Registros totales",
      "Cobertura de NIF",
      "Cobertura de módulo SAP",
      /Cola de errores/,
      "Frescura de la ingesta",
      "Resumen de la ingesta",
    ]) {
      expect(screen.queryByText(ausente)).not.toBeInTheDocument();
    }
  });

  it("con la consulta caída dice que falló, no pinta paneles a cero y deja seguir decidiendo", async () => {
    montar(fallo());

    expect(await screen.findByText("No se pudieron cargar las métricas de calidad")).toBeInTheDocument();
    expect(screen.queryByText("Completitud por columna")).not.toBeInTheDocument();
    // Las colas de revisión y la auditoría traen su propia consulta.
    for (const name of ["Duplicados dudosos", "Órganos dudosos", "Verdad del dato"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
  });
});
