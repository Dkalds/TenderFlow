/**
 * Tests del helper compartido `trimestreDe` (`@/lib/utils`), extraído para
 * deduplicar la clave `AAAA-QN` entre `PrevisionTrimestral` y
 * `TusOportunidades`.
 */
import { describe, expect, it } from "vitest";
import { trimestreDe } from "@/lib/utils";

describe("trimestreDe", () => {
  it("clasifica los cuatro trimestres (Q1–Q4) en sus días de inicio y cierre", () => {
    // Q1: enero – marzo
    expect(trimestreDe(new Date(2026, 0, 1))).toBe("2026-Q1");
    expect(trimestreDe(new Date(2026, 2, 31, 23, 59, 59))).toBe("2026-Q1");

    // Q2: abril – junio
    expect(trimestreDe(new Date(2026, 3, 1))).toBe("2026-Q2");
    expect(trimestreDe(new Date(2026, 5, 30, 23, 59, 59))).toBe("2026-Q2");

    // Q3: julio – septiembre
    expect(trimestreDe(new Date(2026, 6, 1))).toBe("2026-Q3");
    expect(trimestreDe(new Date(2026, 8, 30, 23, 59, 59))).toBe("2026-Q3");

    // Q4: octubre – diciembre
    expect(trimestreDe(new Date(2026, 9, 1))).toBe("2026-Q4");
    expect(trimestreDe(new Date(2026, 11, 31, 23, 59, 59))).toBe("2026-Q4");
  });

  it("resuelve correctamente los bordes de año y años bisiestos", () => {
    expect(trimestreDe(new Date(2025, 11, 31, 23, 59, 59))).toBe("2025-Q4");
    expect(trimestreDe(new Date(2026, 0, 1, 0, 0, 0))).toBe("2026-Q1");
    expect(trimestreDe(new Date(2024, 1, 29))).toBe("2024-Q1");
    expect(trimestreDe(new Date(2030, 0, 1))).toBe("2030-Q1");
    // Orden lexicográfico coherente en el cambio de año.
    expect(trimestreDe(new Date(2025, 11, 31)) < trimestreDe(new Date(2026, 0, 1))).toBe(true);
  });

  it("devuelve cadena vacía para fechas nulas, indefinidas o inválidas", () => {
    expect(trimestreDe(null)).toBe("");
    expect(trimestreDe(undefined)).toBe("");
    expect(trimestreDe(new Date(Number.NaN))).toBe("");
    expect(trimestreDe(new Date("fecha-no-valida"))).toBe("");
    // Garantiza que una fecha inválida nunca marque trimestres reales como «con retraso».
    expect("2026-Q1" < trimestreDe(new Date("fecha-no-valida"))).toBe(false);
  });
});
