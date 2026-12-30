import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { initialCompanyProfilePeriod } from "../company-profile";
import { buildExecutiveSummary, cpvFamilyLabel, type CompanyProfileData } from "../company-profile-types";
import { CompanyYearTrend } from "../company-year-trend";

it("opens the complete history unless a global date range is active", () => {
  expect(initialCompanyProfilePeriod(false)).toBe("all");
  expect(initialCompanyProfilePeriod(true)).toBe("global");
});

it("translates known CPV families", () => {
  expect(cpvFamilyLabel("72")).toBe("Servicios TI y consultoría tecnológica");
  expect(cpvFamilyLabel("99")).toBe("Familia CPV 99");
});

it("builds an operational summary with specialization, territory, client and trend", () => {
  // Solo lo que lee el resumen.
  const perfil = {
    comparacion: { variacion_importe_pct: 25 },
    concentracion_clientes: { organo_principal: "Ministerio de Ejemplo", top1_importe_pct: 60 },
    por_cpv: [{ codigo: "72", label: "CPV 72", contratos: 4, importe: 500000, cuota_empresa_pct: 100 }],
    por_ccaa: [{ label: "Madrid", contratos: 3, importe: 400000, cuota_empresa_pct: 80 }],
  } as CompanyProfileData;
  const summary = buildExecutiveSummary(perfil);
  for (const dato of [
    "Servicios TI y consultoría tecnológica",
    "Madrid",
    "Ministerio de Ejemplo",
    // Con coma decimal, como el resto de cifras de la consola.
    "crece un 25,0%",
  ]) {
    expect(summary).toContain(dato);
  }
});

it("marks the current year as partial instead of presenting a misleading annual delta", () => {
  const anio = new Date().getFullYear();
  const rows = [
    { anio: anio - 1, contratos: 4, importe: 200000 },
    { anio, contratos: 2, importe: 100000 },
  ];
  render(<CompanyYearTrend rows={rows} />, { wrapper: TooltipProvider });
  expect(screen.getByText("Año en curso · dato parcial")).toBeInTheDocument();
});
