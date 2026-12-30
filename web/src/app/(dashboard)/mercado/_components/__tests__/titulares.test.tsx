import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  detalleTiempo,
  titularCpv,
  titularGeografia,
  titularRenovaciones,
  titularTecnologias,
  titularTiempo,
  titularVencimientos,
} from "../titulares";

const texto = (titular: ReactNode) => render(<h2>{titular}</h2>).container.textContent?.replace(/\s/g, " ");

const comunidad = (ccaa: string) => ({ ccaa, count: 1, importe: 0, pct: 0, importe_medio: null });

describe("titulares de Mercado", () => {
  it("dice el sentido de la variación, y no la afirma sin año anterior", () => {
    expect(texto(titularTiempo(7.7))).toBe("Las mismas fuentes publican un 8% más de licitaciones que hace un año");
    expect(texto(titularTiempo(-12.2))).toBe(
      "Las mismas fuentes publican un 12% menos de licitaciones que hace un año",
    );
    expect(texto(titularTiempo(-0.3))).toBe("Las mismas fuentes publican tantas licitaciones como hace un año");
    expect(titularTiempo(null)).toBeNull();
  });

  it("nombra las fuentes comparadas por su portal, una vez cada uno", () => {
    expect(detalleTiempo(["placsp", "placsp_agregadas", "pscp"])).toMatch(/entonces: PLACSP y PSCP\.$/);
    expect(detalleTiempo(["pscp"])).toMatch(/entonces: PSCP\.$/);
  });

  it("nombra las tres comunidades que suman la concentración", () => {
    const tres = ["Madrid", "Cataluña", "Islas Baleares"].map(comunidad);
    expect(texto(titularGeografia([...tres, comunidad("Galicia")], 61.2))).toBe(
      "Madrid, Cataluña e Islas Baleares concentran el 61% de las licitaciones",
    );
    // Con tres o menos, «concentran el 100 %» no dice nada.
    expect(titularGeografia(tres, 100)).toBeNull();
  });

  it("concuerda en singular y dice el cero con palabras", () => {
    expect(texto(titularVencimientos(1))).toBe("1 licitación cierra en los próximos 7 días");
    expect(titularVencimientos(0)).toBe("Ninguna licitación cierra en los próximos 7 días");
    expect(titularVencimientos(undefined)).toBeNull();
    expect(titularRenovaciones({ contratos_venciendo: 0, importe_en_juego: 0 }, "6")).toBe(
      "Ningún contrato vence en los próximos 6 meses",
    );
    expect(titularRenovaciones(undefined, "6")).toBeNull();
  });

  it("el líder se dice con su cifra", () => {
    const tecnologias = { tecnologia_lider: "SAP", lider_count: 120, total: 900 } as Parameters<
      typeof titularTecnologias
    >[0];
    expect(texto(titularTecnologias(tecnologias))).toBe(
      "SAP es la tecnología que más se detecta: 120 de 900 licitaciones",
    );
    const cpv = { cpv: "72000000", importe_total: 5_000_000 };
    expect(texto(titularCpv(cpv, "Servicios TI"))).toMatch(
      /^«Servicios TI» \(CPV 72000000\) es lo que más importe mueve: 5/,
    );
    // Código fuera del catálogo: sin nombre que dar, se cita el código.
    expect(texto(titularCpv(cpv, ""))).toMatch(/^El CPV 72000000 es el que más importe mueve: 5/);
  });

  it("sin líder no hay titular", () => {
    expect(titularTecnologias(undefined)).toBeNull();
    expect(titularCpv(undefined)).toBeNull();
    expect(titularCpv({ cpv: "72000000", importe_total: 0 })).toBeNull();
  });
});
