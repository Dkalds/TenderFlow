import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { cpvFamilyLabel } from "../company-profile-types";
import { CompanyYearTrend } from "../company-year-trend";

it("translates known CPV families", () => {
  expect(cpvFamilyLabel("72")).toBe("Servicios TI y consultoría tecnológica");
  expect(cpvFamilyLabel("99")).toBe("Familia CPV 99");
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
