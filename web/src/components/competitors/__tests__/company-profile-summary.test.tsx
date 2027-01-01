/** El resumen del dossier. Los bloques con test propio van con dobles. */
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { EMPTY } from "@/lib/utils";

vi.mock("../company-actas", () => ({ CompanyActas: () => <p>puntos por acta</p> }));
vi.mock("../company-cortes", () => ({
  CompanyCortes: ({ minimo }: { minimo: number }) => <p>cortes con mínimo {minimo}</p>,
}));
vi.mock("../company-ute-participations", () => ({ CompanyUteParticipations: () => null }));
vi.mock("../company-year-trend", () => ({ CompanyYearTrend: () => null }));

import { CompanyProfileSummary } from "../company-profile-summary";
import type { CompanyBreakdown, CompanyProfileData } from "../company-profile-types";

const reparto = (label: string, extra: Partial<CompanyBreakdown> = {}): CompanyBreakdown => ({
  label,
  contratos: 3,
  importe: 120_000,
  cuota_empresa_pct: 40,
  ...extra,
});

const PERFIL: CompanyProfileData = {
  empresa: { empresa_id: 7, nombre: "Ejemplo Digital", es_ute: false },
  scope: {},
  actividad_historica: { contratos: 8, importe_total: 900_000 },
  totales: {
    contratos: 12,
    importe_total: 480_000,
    importe_mediano: 35_000,
    baja_media_pct: 14.2,
    ofertas_medias: 3.4,
    cobertura_ofertas_pct: 82,
    organos: 5,
    territorios: 3,
    familias_cpv: 2,
    pct_oferta_unica: 25,
    pct_mayor_contrato: 20,
    pct_dos_mayores_contratos: 30,
    comparables: 9,
  },
  posicion_mercado: { cuota_pct: 4.5, rank: 6, empresas: 210, importe_segmento: 9_000_000 },
  comparacion: {
    desde: "2026-01-01",
    hasta: "2026-06-30",
    anterior_desde: "2025-07-01",
    anterior_hasta: "2025-12-31",
    contratos: 12,
    contratos_anterior: 15,
    importe: 480_000,
    importe_anterior: 400_000,
    variacion_importe_pct: 20,
    variacion_contratos_pct: -20,
  },
  concentracion_clientes: { top1_contratos_pct: 30, top1_importe_pct: 45, top3_importe_pct: 80 },
  corte_min_n: 5,
};

function pintar(cambios: Partial<CompanyProfileData> = {}) {
  render(<CompanyProfileSummary profile={{ ...PERFIL, ...cambios }} />, { wrapper: TooltipProvider });
}

describe("CompanyProfileSummary", () => {
  it("da la cuota con su puesto, la variación con su signo, y ningún bloque que la API no trae", () => {
    pintar();
    for (const texto of [
      /· #6$/,
      "Entre 210 empresas",
      "3,4 ofertas",
      /^\+20.*frente al periodo anterior$/,
      /^-20.*frente al periodo anterior$/,
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.queryByText("Procedimiento y tamaño")).toBeNull();
    expect(screen.queryByText("puntos por acta")).toBeNull();
    expect(screen.queryByRole("region", { name: "Cambios relevantes" })).toBeNull();
  });

  it("sin puesto ni ofertas lo dice en vez de inventar una cifra", () => {
    pintar({
      posicion_mercado: { cuota_pct: null, rank: null, empresas: 0, importe_segmento: 0 },
      totales: { ...PERFIL.totales, ofertas_medias: null },
    });
    expect(screen.getByText("Sin posición calculable")).toBeInTheDocument();
    expect(screen.queryByText(/#/)).toBeNull();
    expect(screen.queryByText(/ ofertas$/)).toBeNull();
    // Dos rayas: la de la cuota y la de las ofertas.
    expect(screen.getAllByText(EMPTY)).toHaveLength(2);
  });

  it("los repartos enseñan cinco filas, y el CPV con el nombre de su familia", () => {
    pintar({
      por_cpv: [reparto("72", { codigo: "72" })],
      organos_principales: [1, 2, 3, 4, 5, 6].map((n) => reparto(`Órgano ${n}`)),
    });
    const cpv = within(screen.getByRole("region", { name: "Especialización" }));
    expect(cpv.getByText("Servicios TI y consultoría tecnológica")).toBeInTheDocument();
    const clientes = within(screen.getByRole("region", { name: "Clientes principales" }));
    expect(clientes.getByText("Órgano 5")).toBeInTheDocument();
    expect(clientes.queryByText("Órgano 6")).toBeNull();
    expect(screen.getByText("Sin territorio identificado")).toBeInTheDocument();
  });

  it("con cortes, actas y movimientos los pinta, y de los movimientos solo los cuatro primeros", () => {
    pintar({
      corte_min_n: 8,
      por_tramo_importe: [{} as NonNullable<CompanyProfileData["por_tramo_importe"]>[number]],
      puntuaciones_acta: {} as NonNullable<CompanyProfileData["puntuaciones_acta"]>,
      movimientos: ["positive", "warning", "negative", "neutral", "neutral"].map((tone, i) => ({
        kind: "senal",
        title: `Movimiento ${i + 1}`,
        detail: "detalle",
        tone,
      })),
    });
    expect(screen.getByText("cortes con mínimo 8")).toBeInTheDocument();
    expect(screen.getByText(/Sin media por debajo de 8 adjudicaciones/)).toBeInTheDocument();
    expect(screen.getByText("puntos por acta")).toBeInTheDocument();
    const cambios = within(screen.getByRole("region", { name: "Cambios relevantes" }));
    expect(cambios.getAllByRole("listitem")).toHaveLength(4);
    expect(cambios.queryByText("Movimiento 5")).toBeNull();
  });
});
