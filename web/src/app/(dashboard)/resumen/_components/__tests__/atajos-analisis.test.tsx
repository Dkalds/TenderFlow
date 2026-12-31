import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const scope = vi.hoisted(() => ({ qs: "" }));

vi.mock("@/lib/filters", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/filters")>();
  return { ...real, useScopedHref: () => (path: string) => real.mergeFiltersIntoPath(path, scope.qs) };
});

import { AtajosAnalisis } from "../atajos-analisis";

function hrefs(qs: string) {
  scope.qs = qs;
  render(<AtajosAnalisis />, { wrapper: conProveedores() });
  return screen.getAllByRole("link").map((link) => link.getAttribute("href") ?? "");
}

describe("AtajosAnalisis", () => {
  it("enlaza a las vistas de hoy, no a las rutas heredadas que redirigen, y dice dónde están", () => {
    expect(hrefs("")).toEqual(["/mercado?vista=tiempo", "/mercado?vista=tecnologias", "/organos?vista=todos"]);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("aria-label"))).toEqual([
      "Ir a Tendencias, en Mercado",
      "Ir a Tecnologías, en Mercado",
      "Ir a Órganos",
    ]);
  });

  it("arrastra el ámbito activo junto a la vista", () => {
    for (const href of hrefs("?ccaa=Madrid&tecnologia=SAP")) {
      expect(href).toContain("vista=");
      expect(href).toContain("ccaa=Madrid");
      expect(href).toContain("tecnologia=SAP");
    }
  });
});
