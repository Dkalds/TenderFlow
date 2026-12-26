import { describe, it, expect } from "vitest";
import {
  GLOSARIO,
  glosario,
} from "@/lib/glosario";
import { ESTADO_LABELS } from "@/lib/estados";

describe("glosario", () => {
  it("explica todos los estados que la consola sabe etiquetar", () => {
    // Criterio de aceptación de F1.8. Un estado nuevo en `estados.ts` sin
    // definición falla aquí, que es el único sitio donde el fallo es barato.
    expect(Object.keys(ESTADO_LABELS).filter((codigo) => !(codigo in GLOSARIO))).toEqual([]);
  });

  it("cubre el vocabulario que el plan enumera", () => {
    for (const clave of ["baja", "ute", "pyme", "valor_estimado", "lote"]) {
      expect(glosario(clave), clave).toBeDefined();
    }
  });

  it("explica los indicadores de Competencia que llevan su «?»", () => {
    // Competencia pinta un `GlosarioHint` junto a estos dos KPIs; sin entrada
    // el «?» no se pintaría y el término quedaría sin explicar.
    expect(glosario("hhi")?.termino).toBe("Concentración (HHI)");
    expect(glosario("oferta_unica")?.termino).toBe("Oferta única");
  });

  it("resuelve por código de estado y por concepto, sin importar la caja", () => {
    expect(glosario("ADJ")?.termino).toBe("Adjudicada");
    expect(glosario("adj")?.termino).toBe("Adjudicada");
    expect(glosario("BAJA")?.termino).toBe("Baja");
    expect(glosario("  baja  ")?.termino).toBe("Baja");
  });

  it("devuelve undefined para lo que no sabe explicar", () => {
    expect(glosario("no-existe")).toBeUndefined();
    expect(glosario("")).toBeUndefined();
    expect(glosario(null)).toBeUndefined();
    expect(glosario(undefined)).toBeUndefined();
  });

  it("la etiqueta del glosario coincide con la de estados.ts", () => {
    // Dos textos para el mismo código serían dos productos distintos en la
    // misma pantalla: la tabla diciendo una cosa y su ayuda otra.
    for (const [codigo, etiqueta] of Object.entries(ESTADO_LABELS)) {
      expect(glosario(codigo)?.termino, codigo).toBe(etiqueta);
    }
  });

  it("toda entrada tiene término y definición no vacíos", () => {
    for (const [clave, entrada] of Object.entries(GLOSARIO)) {
      expect(entrada.termino.trim(), clave).not.toBe("");
      expect(entrada.definicion.trim().length, clave).toBeGreaterThan(20);
    }
  });
});
