import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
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
    expect(texto(titularTiempo(36.6))).toBe("Se licita un 37% más que hace un año");
    expect(texto(titularTiempo(-12.2))).toBe("Se licita un 12% menos que hace un año");
    expect(texto(titularTiempo(-0.3))).toBe("Se licita lo mismo que hace un año");
    expect(titularTiempo(null)).toBeNull();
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

  it("sin líder no hay titular", () => {
    expect(titularTecnologias(undefined)).toBeNull();
    expect(titularCpv(undefined)).toBeNull();
    expect(titularCpv({ cpv: "72000000", importe_total: 0 })).toBeNull();
  });
});
