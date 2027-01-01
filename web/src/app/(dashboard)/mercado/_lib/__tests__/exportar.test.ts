import { describe, expect, it } from "vitest";

import { MERCADO, SAP, TODA } from "../../__tests__/datos";
import { filasDelMercado, type VistaMercado } from "../exportar";

const filas = (vista: VistaMercado, ambito = TODA) => filasDelMercado(MERCADO, ambito, vista);

describe("la descarga de Mercado", () => {
  it.each(["panorama", "tecnologias", "territorio"] as const)("en %s ninguna fila se sale de la cabecera", (vista) => {
    const [cabecera, ...resto] = filas(vista);
    expect(resto.length).toBeGreaterThan(0);
    for (const fila of resto) expect(fila.length).toBeLessThanOrEqual(cabecera.length);
  });

  it("lleva los meses, los tramos y las ofertas que se ven en Panorama", () => {
    const dadas = filas("panorama", SAP);
    expect(dadas).toContainEqual(["Mes", "2026-12", 137 / 12]);
    expect(dadas).toContainEqual(["Presupuesto", "0 a 15000", 5, 500_000]);
    expect(dadas.filter(([seccion]) => seccion === "Ofertas").map(([, rango]) => rango)).toEqual([
      1,
      2,
      "3 a 4",
      "5 o más",
    ]);
  });

  it("en Panorama no lista las comunidades incompletas, que la pantalla tampoco enseña", () => {
    const comunidades = filas("panorama").filter(([seccion]) => seccion === "Comunidad");
    expect(comunidades.map(([, ccaa]) => ccaa)).toEqual(["Madrid", "Cataluña", "Ceuta"]);
  });

  it("dice qué comunidades están incompletas", () => {
    const vasco = filas("territorio").find(([ccaa]) => ccaa === "País Vasco")!;
    expect(vasco.slice(-2)).toEqual([220, "sí"]);
  });
});
