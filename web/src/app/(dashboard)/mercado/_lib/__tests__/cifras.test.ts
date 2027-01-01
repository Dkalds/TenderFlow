import { describe, expect, it } from "vitest";

import { ambito, IBM, MERCADO, SAP, TODA } from "../../__tests__/datos";
import { baja, cambio, corto, enFrase, filtrosDe, fraseCambio, procedencia } from "../cifras";

/** Los espacios duros, como los lee una persona. */
const llano = (texto: string) => texto.replace(/\u00a0/g, " ");

describe("cifras de Mercado", () => {
  it.each([
    [192, 137, "−29 %", "Un 29 % menos que el anterior."],
    [396, 450, "+14 %", "Un 14 % más que el anterior."],
    [229, 227, "−1 %", "Casi las mismas que el anterior."],
    [300, 300, "igual", "Casi las mismas que el anterior."],
    // Con tan pocas, el porcentaje engaña: se dice cuántas eran.
    [47, 72, "eran 47", "El anterior fueron 47."],
    [1, 3, "era 1", "El anterior fue una."],
    [1, 1, "era 1", "El anterior, otra."],
    [8, 8, "eran 8", "Las mismas que el anterior."],
    [0, 1, "no había", "El anterior no hubo ninguna."],
  ])("de %i a %i: «%s»", (anterior, actual, celda, frase) => {
    expect(llano(cambio({ anterior, actual }))).toBe(celda);
    expect(llano(fraseCambio({ anterior, actual }))).toBe(frase);
  });

  it("dice «nada» si el precio no baja ni media décima, y distingue el dato que falta", () => {
    expect([baja(0.002), baja(11.5), baja(null)].map(llano)).toEqual(["nada", "11,5 %", "—"]);
  });

  it("acorta los nombres largos y respeta marcas y siglas dentro de una frase", () => {
    const servicios = { codigo: "72000000", nombre: "Servicios TI: consultoría y desarrollo", grupo: "cpv" as const };
    expect(corto(servicios)).toBe("Servicios TI");
    expect(enFrase(servicios)).toBe("servicios TI");
    expect(enFrase({ codigo: "ERP", nombre: "ERP (genérico)", grupo: "proyecto" })).toBe("ERP genérico");
    expect(enFrase(SAP)).toBe("SAP");
    expect(enFrase(TODA)).toBe("tecnología");
  });

  it("el enlace a Licitaciones lleva justo lo que se mira", () => {
    expect(filtrosDe(SAP, "Madrid")).toEqual({ tecnologia: "SAP", ccaa: "Madrid" });
    expect(filtrosDe(TODA)).toEqual({ sin_tecnologia: "-" });
  });

  it("la procedencia dice las fechas y lo que les falta a las cifras", () => {
    expect(procedencia(MERCADO, TODA)).toMatch(
      /^Del 1 de enero al 31 de diciembre de 2026, .* 34 no dicen su presupuesto sin IVA y 258 no dicen su comunidad\.$/,
    );
    expect(
      procedencia({ desde: "2025-07-01", hasta: "2026-06-30" }, ambito("X", 90, 90, { sin_comunidad: 1 })),
    ).toMatch(/^Del 1 de julio de 2025 al 30 de junio de 2026, .* Una no dice su comunidad\.$/);
    // Sin medias, lo que no dice su presupuesto no cambia nada.
    expect(procedencia(MERCADO, { ...IBM, sin_importe: 2 })).toMatch(/en ambos años\.$/);
  });
});
