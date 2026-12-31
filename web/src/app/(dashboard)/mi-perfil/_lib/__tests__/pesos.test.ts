/** Qué pesa más: el reparto suma siempre 100, se mueva como se mueva. */
import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { comprobar } from "@/test/propiedades";
import {
  DEFAULT_WEIGHTS,
  hydrateWeights,
  moverPeso,
  PASO_PESO,
  PENALIZACIONES,
  REPARTOS,
  repartoActivo,
  sonPesosGlobales,
  sumWeights,
} from "../pesos";

const DIMENSIONES = Object.keys(DEFAULT_WEIGHTS);

/** Seis enteros no negativos que suman 100 (las distancias entre cinco cortes), con la afinidad por debajo. */
const REPARTO = fc
  .array(fc.integer({ min: 0, max: 100 }), { minLength: 5, maxLength: 5 })
  .map((cortes) => {
    const limites = [0, ...cortes.toSorted((a, b) => a - b), 100];
    return {
      ...PENALIZACIONES,
      ...Object.fromEntries(DIMENSIONES.map((d, i) => [d, limites[i + 1] - limites[i]])),
    } as Record<string, number>;
  })
  .filter((w) => w.afinidad < 100);

describe("moverPeso", () => {
  it("mueve cinco puntos justos y los compensa con otra, sin salirse nunca", () =>
    comprobar(
      fc.property(
        REPARTO,
        fc.constantFrom(...DIMENSIONES),
        fc.constantFrom(1 as const, -1 as const),
        (w, clave, signo) => {
          const nuevo = moverPeso(w, clave, signo);
          if (!nuevo) return;
          expect(sumWeights(nuevo)).toBe(100);
          expect(nuevo[clave]).toBe(w[clave] + signo * PASO_PESO);
          expect(nuevo.afinidad).toBeLessThan(100);
          expect(Math.min(...DIMENSIONES.map((d) => nuevo[d]))).toBeGreaterThanOrEqual(0);
          expect(nuevo.organo_anula_frecuente).toBe(w.organo_anula_frecuente);
        },
      ),
    ));

  it("al subir cede la que más tiene, y al bajar gana la que menos", () => {
    expect(moverPeso(DEFAULT_WEIGHTS, "plazo", 1)).toMatchObject({ plazo: 20, importe: 15 });
    expect(moverPeso(DEFAULT_WEIGHTS, "plazo", -1)).toMatchObject({ plazo: 10, senal_tecnica: 15 });
  });

  it("no baja de cero ni deja la afinidad con todo", () => {
    const solo = (clave: string, peso: number) => ({
      ...Object.fromEntries(DIMENSIONES.map((d) => [d, 0])),
      [clave]: peso,
      plazo: 100 - peso,
    });
    expect(moverPeso(solo("margen", 0), "margen", -1)).toBeNull();
    expect(moverPeso(solo("afinidad", 95), "afinidad", 1)).toBeNull();
  });
});

describe("repartos de un clic", () => {
  it("suman 100, tienen todas las dimensiones y se reconocen puestos", () => {
    for (const { clave, pesos } of REPARTOS) {
      expect(sumWeights(pesos)).toBe(100);
      expect(Object.keys(pesos).toSorted()).toEqual(DIMENSIONES.toSorted());
      expect(repartoActivo({ ...pesos, organo_anula_frecuente: 0 })).toBe(clave);
    }
    expect(repartoActivo({ ...DEFAULT_WEIGHTS, importe: 25, margen: 15 })).toBe("");
  });
});

describe("hydrateWeights", () => {
  it("sin perfil son los globales; con uno antiguo, lo que falta va a cero menos la penalización", () => {
    expect(sonPesosGlobales(hydrateWeights(null))).toBe(true);
    // Rellenarla con 0 la apagaría en silencio al guardar.
    expect(hydrateWeights({ importe: 60, plazo: 40 })).toEqual({
      importe: 60,
      plazo: 40,
      competencia: 0,
      margen: 0,
      afinidad: 0,
      senal_tecnica: 0,
      organo_anula_frecuente: 8,
    });
  });
});
