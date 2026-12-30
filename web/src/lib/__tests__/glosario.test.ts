import { describe, it, expect } from "vitest";
import { GLOSARIO, glosario } from "@/lib/glosario";
import { ESTADO_LABELS } from "@/lib/estados";

describe("glosario", () => {
  // Un estado nuevo en `estados.ts` sin definición, o con otro nombre, falla aquí.
  it.each(Object.entries(ESTADO_LABELS))("explica el estado %s con su misma etiqueta, «%s»", (codigo, etiqueta) => {
    expect(GLOSARIO[codigo]?.termino).toBe(etiqueta);
  });

  it.each(["ute", "pyme", "valor_estimado", "lote"])("explica «%s»", (clave) => {
    expect(glosario(clave)).toBeDefined();
  });

  it.each([
    // Los indicadores de Competencia que llevan su «?»: sin entrada no se pinta.
    ["hhi", "Concentración (HHI)"],
    ["oferta_unica", "Oferta única"],
    // Sin importar la caja ni los espacios.
    ["ADJ", "Adjudicada"],
    ["adj", "Adjudicada"],
    ["BAJA", "Baja"],
    ["  baja  ", "Baja"],
    ["no-existe", undefined],
    ["", undefined],
    [null, undefined],
    [undefined, undefined],
  ])("«%s» se titula «%s»", (clave, termino) => {
    expect(glosario(clave)?.termino).toBe(termino);
  });

  it("toda entrada tiene término y definición no vacíos", () => {
    for (const [clave, entrada] of Object.entries(GLOSARIO)) {
      expect(entrada.termino.trim(), clave).not.toBe("");
      expect(entrada.definicion.trim().length, clave).toBeGreaterThan(20);
    }
  });
});
