/**
 * El titular de Órganos lleva la cifra de concentración, y el panel de al lado
 * deja de escribirla porque está aquí: no puede faltar por otra consulta.
 */
import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/export-popover", () => ({ ExportPopover: () => null }));

import { OrganosCabecera } from "../organos-cabecera";

function pintar(concentracionTop10: number | null, totalLicitaciones: number | null) {
  const { container } = render(
    <OrganosCabecera
      concentracionTop10={concentracionTop10}
      totalLicitaciones={totalLicitaciones}
      totalOrganos={300}
      metrica="count"
      onMetricaChange={() => {}}
      filter=""
      onFilterChange={() => {}}
      sugerencias={[]}
      isLoading={false}
    />,
  );
  return container.textContent?.replace(/\s+/g, " ");
}

describe("OrganosCabecera", () => {
  it("dice la concentración con el total del ámbito", () => {
    expect(pintar(62, 1284)).toMatch(/10 órganos concentran el 62 ?% de las 1\.?284 licitaciones del ámbito/);
  });

  it("sin el total, la concentración se sigue diciendo", () => {
    expect(pintar(62, null)).toMatch(/10 órganos concentran el 62 ?% de las licitaciones del ámbito/);
  });

  it("sin concentración queda la pregunta de la vista", () => {
    expect(pintar(null, 1284)).toContain("Quién compra en el ámbito actual");
  });
});
