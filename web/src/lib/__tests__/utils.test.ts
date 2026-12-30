/**
 * Tests for web/src/lib/utils.ts
 *
 * Covers: cn, formatCurrency, formatNumber, formatPercent, formatDate, truncate
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, it, expect } from "vitest";
import {
  EMPTY,
  cn,
  foldText,
  daysLeft,
  diaISO,
  diaISOEnDias,
  formatCompactCurrency,
  formatCurrency,
  formatNumber,
  formatRelativeHours,
  formatRelativeTime,
  formatPercent,
  formatDate,
  formatMonth,
  truncate,
} from "@/lib/utils";

// ---------------------------------------------------------------------------
// cn
// ---------------------------------------------------------------------------

describe("cn", () => {
  it("combines multiple class strings", () => {
    expect(cn("foo", "bar")).toBe("foo bar");
  });

  it("deduplicates conflicting tailwind utilities (last wins)", () => {
    // twMerge should resolve p-2 vs p-4 — only the last should remain
    expect(cn("p-2", "p-4")).toBe("p-4");
  });

  it("deduplicates text color conflicts", () => {
    expect(cn("text-red-500", "text-blue-700")).toBe("text-blue-700");
  });

  it("ignores undefined / falsy values", () => {
    expect(cn("foo", undefined, false, null as never, "bar")).toBe("foo bar");
  });

  it("returns empty string when called with no arguments", () => {
    expect(cn()).toBe("");
  });

  it("handles conditional objects (clsx object syntax)", () => {
    expect(cn({ "font-bold": true, italic: false })).toBe("font-bold");
  });

  it("handles array inputs", () => {
    expect(cn(["text-sm", "underline"])).toBe("text-sm underline");
  });

  it("preserves non-conflicting classes from both arguments", () => {
    const result = cn("flex items-center", "gap-2 text-sm");
    expect(result).toBe("flex items-center gap-2 text-sm");
  });

  describe("escala tipográfica tf-*", () => {
    it("conserva el tamaño tf-* junto a un color de texto", () => {
      // Regresión: tailwind-merge tomaba `text-tf-body` por un color y lo
      // descartaba en favor del color que venía después. El path de fases y las
      // cifras de la ficha de oportunidad se pintaban con el tamaño del padre.
      expect(cn("text-tf-body", "text-muted-foreground")).toBe("text-tf-body text-muted-foreground");
      // Y al revés: con el color primero, lo que desaparecía era el color.
      expect(cn("text-muted-foreground", "text-tf-body")).toBe("text-muted-foreground text-tf-body");
    });

    it("conserva el tamaño cuando el color llega condicionado y arbitrario", () => {
      // La forma real de la ficha y la tarjeta: el ámbar solo cuando falta el importe.
      const sinImporte = true;
      expect(cn("font-mono text-tf-lede leading-none", sinImporte && "text-[hsl(var(--warning))]")).toBe(
        "font-mono text-tf-lede leading-none text-[hsl(var(--warning))]",
      );
    });

    it("deduplica dos pasos de la escala (gana el último)", () => {
      expect(cn("text-tf-meta", "text-tf-body")).toBe("text-tf-body");
    });

    it("resuelve un paso tf-* contra los tamaños de Tailwind como cualquier tamaño", () => {
      expect(cn("text-sm", "text-tf-meta")).toBe("text-tf-meta");
      expect(cn("text-tf-meta", "text-sm")).toBe("text-sm");
    });

    it("reconoce todos los tamaños que declara globals.css", () => {
      // Un tamaño nuevo en la hoja que no entre en la configuración de `cn`
      // volvería a perderse junto a cualquier color, sin que nada avise. Lee
      // todos los `--text-*`, no solo la escala: `--text-campo` también cuenta,
      // porque el tamaño que un llamador pasa a `Input` tiene que sustituirlo.
      const css = readFileSync(
        path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../app/globals.css"),
        "utf8",
      );
      const pasos = [...new Set([...css.matchAll(/--text-([a-z][\w-]*):/g)].map((m) => m[1]))]
        // `--text-tf-meta--line-height` y compañía no son tamaños.
        .filter((nombre) => !nombre.includes("--"));
      expect(pasos).toEqual(expect.arrayContaining(["tf-meta", "campo"]));
      for (const paso of pasos) {
        expect(cn(`text-${paso}`, "text-foreground"), paso).toBe(`text-${paso} text-foreground`);
        expect(cn("text-sm", `text-${paso}`), paso).toBe(`text-${paso}`);
      }
    });
  });
});

// ---------------------------------------------------------------------------
// formatCurrency
// ---------------------------------------------------------------------------

describe("formatCurrency", () => {
  it.each<[Parameters<typeof formatCurrency>, string]>([
    [[0], "0 €"],
    [[1500], "1500 €"],
    [[1_000_000], "1.000.000 €"],
    [[-500], "-500 €"],
    [[99.99], "100 €"],
    [[1000, "en-US", "USD"], "$1,000"],
  ])("%j → %s", (args, esperado) => {
    // `Intl` separa el símbolo con un espacio duro, que aquí no se distinguiría a la vista.
    expect(formatCurrency(...args).replace(/\s/g, " ")).toBe(esperado);
  });
});

// ---------------------------------------------------------------------------
// formatNumber
// ---------------------------------------------------------------------------

describe("formatNumber", () => {
  it("agrupa los miles cuando se le pide, aunque el locale no lo haría", () => {
    // `es-ES` deja "1038" sin separador y "417.182" con él: leídas en fila, en
    // la franja de la portada, parecen cifras de dos sistemas distintos.
    expect(formatNumber(1038)).toBe("1038");
    expect(formatNumber(1038, "es-ES", { agruparSiempre: true })).toBe("1.038");
  });

  it("formats zero", () => {
    expect(formatNumber(0)).toBe("0");
  });

  it("formats a positive integer", () => {
    expect(formatNumber(42)).toBe("42");
  });

  it("formats negative numbers", () => {
    expect(formatNumber(-1234)).toBe("-1234");
  });

  it("adds thousands separators for large numbers (es-ES uses dot)", () => {
    expect(formatNumber(1_000_000)).toBe("1.000.000");
  });

  it("formats a decimal number", () => {
    const result = formatNumber(3.14);
    expect(result).toMatch(/3/);
    expect(result).toMatch(/14/);
  });

  it("uses custom locale", () => {
    const result = formatNumber(1_000, "en-US");
    expect(result).toBe("1,000");
  });

  describe("decimales", () => {
    it("fija el número exacto de decimales con coma", () => {
      expect(formatNumber(4.25, "es-ES", { decimales: 1 })).toBe("4,3");
      expect(formatNumber(3, "es-ES", { decimales: 1 })).toBe("3,0");
      expect(formatNumber(0.1234, "es-ES", { decimales: 3 })).toBe("0,123");
      expect(formatNumber(0.5, "es-ES", { decimales: 2 })).toBe("0,50");
    });

    it("con cero decimales redondea al entero", () => {
      expect(formatNumber(42.6, "es-ES", { decimales: 0 })).toBe("43");
    });

    it("agrupa los miles como el resto de cifras, no como toFixed", () => {
      expect(formatNumber(12345.67, "es-ES", { decimales: 1 })).toBe("12.345,7");
      expect(formatNumber(1038.5, "es-ES", { decimales: 1, agruparSiempre: true })).toBe("1.038,5");
    });

    it("sigue devolviendo EMPTY sin dato", () => {
      expect(formatNumber(null, "es-ES", { decimales: 1 })).toBe(EMPTY);
      expect(formatNumber(Number.NaN, "es-ES", { decimales: 1 })).toBe(EMPTY);
    });

    it("sin la opción conserva el formato de siempre", () => {
      expect(formatNumber(3.14159)).toBe("3,142");
    });
  });
});

// ---------------------------------------------------------------------------
// formatPercent
// ---------------------------------------------------------------------------

describe("formatPercent", () => {
  it("formats 0 as '0,0%'", () => {
    expect(formatPercent(0)).toBe("0,0%");
  });

  it("formats a positive value with 1 decimal by default", () => {
    expect(formatPercent(12.345)).toBe("12,3%");
  });

  it("formats negative values", () => {
    expect(formatPercent(-5.5)).toBe("-5,5%");
  });

  it("supports custom decimal places", () => {
    expect(formatPercent(33.333, 2)).toBe("33,33%");
  });

  it("formats 100 as '100,0%'", () => {
    expect(formatPercent(100)).toBe("100,0%");
  });

  it("formats with 0 decimals", () => {
    expect(formatPercent(42.6, 0)).toBe("43%");
  });
});

// ---------------------------------------------------------------------------
// formatDate
// ---------------------------------------------------------------------------

describe("formatDate", () => {
  it("returns EMPTY for null", () => {
    expect(formatDate(null)).toBe(EMPTY);
  });

  it("returns EMPTY for undefined", () => {
    expect(formatDate(undefined)).toBe(EMPTY);
  });

  it("returns EMPTY for empty string", () => {
    expect(formatDate("")).toBe(EMPTY);
  });

  // Los `Date` se construyen en hora local, así que valen en cualquier zona; el
  // texto ISO es medianoche UTC y lleva la suya.
  it.each<[string, Parameters<typeof formatDate>, string]>([
    ["un Date", [new Date(2024, 0, 15)], "15 ene 2024"],
    ["un texto ISO", ["2023-06-01", "es-ES", "Europe/Madrid"], "1 jun 2023"],
    ["otro locale", [new Date(2024, 5, 1), "en-US"], "Jun 1, 2024"],
  ])("%s", (_caso, args, esperado) => {
    expect(formatDate(...args)).toBe(esperado);
  });
});

// ---------------------------------------------------------------------------
// truncate
// ---------------------------------------------------------------------------

describe("truncate", () => {
  it("returns '' for null", () => {
    expect(truncate(null)).toBe("");
  });

  it("returns '' for undefined", () => {
    expect(truncate(undefined)).toBe("");
  });

  it("returns '' for empty string", () => {
    expect(truncate("")).toBe("");
  });

  it("returns text unchanged when shorter than max", () => {
    expect(truncate("hello", 80)).toBe("hello");
  });

  it("returns text unchanged when exactly at max length", () => {
    const text = "a".repeat(80);
    expect(truncate(text, 80)).toBe(text);
  });

  it("truncates text that exceeds max and appends an ellipsis", () => {
    const text = "a".repeat(81);
    const result = truncate(text, 80);
    expect(result).toBe("a".repeat(80) + "…");
    expect(result.length).toBe(81);
  });

  it("uses default max of 80", () => {
    const text = "x".repeat(100);
    const result = truncate(text);
    expect(result).toBe("x".repeat(80) + "…");
  });

  it("supports custom max length", () => {
    const result = truncate("Hello, World!", 5);
    expect(result).toBe("Hello…");
  });

  it("does not truncate a string of length exactly 1 with max=1", () => {
    expect(truncate("a", 1)).toBe("a");
  });

  it("truncates a string of length 2 with max=1", () => {
    expect(truncate("ab", 1)).toBe("a…");
  });
});

// ---------------------------------------------------------------------------
// foldText
// ---------------------------------------------------------------------------

describe("foldText", () => {
  it("strips accents and lowercases", () => {
    expect(foldText("Informática")).toBe("informatica");
    expect(foldText("INFORMÁTICA")).toBe(foldText("informatica"));
  });

  it("folds ñ to n", () => {
    expect(foldText("Señalización")).toBe("senalizacion");
  });

  it("leaves plain ascii unchanged", () => {
    expect(foldText("c++")).toBe("c++");
  });

  it("matches accented organ names from unaccented queries", () => {
    const organo = "Gerencia de Informática de la Seguridad Social";
    expect(foldText(organo).includes(foldText("gerencia de informatica"))).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// formatCompactCurrency
// ---------------------------------------------------------------------------

describe("formatCompactCurrency", () => {
  it("never abbreviates thousands of millions as 'B'", () => {
    // Regresión: la versión a mano emitía "2.5B €", que un lector español lee
    // como 2,5 billones (10¹²) — mil veces la cifra real.
    const result = formatCompactCurrency(2_500_000_000);
    expect(result).not.toMatch(/B/);
    expect(result).toContain("M");
  });

  it("escribe igual los miles de millones por debajo y por encima de 10¹⁰", () => {
    // CLDR daba «2922,8 M €» junto a «11 mil M €» en la misma lista.
    expect(formatCompactCurrency(2_922_800_000)).toBe("2,9 mil M €");
    expect(formatCompactCurrency(11_000_000_000)).toBe("11 mil M €");
    expect(formatCompactCurrency(-1_500_000_000)).toBe("-1,5 mil M €");
  });

  it("uses the es-ES decimal comma, not a point", () => {
    // La barra de KPI mezclaba "1.5M €" (punto decimal) con "1.234.567"
    // (punto de millares) a pocos píxeles de distancia.
    expect(formatCompactCurrency(1_234_567)).toContain(",");
    expect(formatCompactCurrency(1_234_567)).not.toMatch(/\d\.\d/);
  });

  it("drops the trailing zero decimal", () => {
    expect(formatCompactCurrency(0)).not.toContain(",0");
    expect(formatCompactCurrency(2_500_000_000)).not.toContain(",0");
  });
});

// ---------------------------------------------------------------------------
// formatRelativeTime / formatRelativeHours
// ---------------------------------------------------------------------------

describe("formatRelativeHours", () => {
  it("scales the unit with the age", () => {
    expect(formatRelativeHours(0.5)).toMatch(/minuto/);
    expect(formatRelativeHours(5)).toMatch(/hora/);
    expect(formatRelativeHours(72)).toMatch(/día/);
  });
});

describe("formatRelativeTime", () => {
  it("returns EMPTY for null and unparsable input", () => {
    expect(formatRelativeTime(null)).toBe(EMPTY);
    expect(formatRelativeTime("no es una fecha")).toBe(EMPTY);
  });

  it("describes a recent instant in the past", () => {
    const threeHoursAgo = new Date(Date.now() - 3 * 3_600_000).toISOString();
    expect(formatRelativeTime(threeHoursAgo)).toMatch(/hace 3 horas/);
  });
});

// ---------------------------------------------------------------------------
// formatMonth (venía del test de la tira de contexto del Resumen, retirada)
// ---------------------------------------------------------------------------

describe("formatMonth", () => {
  it("abrevia sin el punto de «jul.»", () => {
    expect(formatMonth("2026-07")).toBe("jul");
    expect(formatMonth("2026-07", true)).toBe("jul 2026");
  });

  it("devuelve la cadena intacta si no tiene forma de mes", () => {
    expect(formatMonth("sin-fecha")).toBe("sin-fecha");
  });
});

describe("diaISO", () => {
  it("da el día de Madrid, no el UTC, de madrugada", () => {
    // 23:30 UTC del 9 de noviembre son las 00:30 del 10 en Madrid.
    expect(diaISO(Date.UTC(2026, 10, 9, 23, 30))).toBe("2026-11-10");
    expect(diaISO(Date.UTC(2026, 10, 9, 12, 0))).toBe("2026-11-09");
  });
});

describe("diaISOEnDias", () => {
  it("cuenta días de calendario y no se desvía en la madrugada tras el cambio de hora", () => {
    // 00:30 del 30 de marzo en Madrid (CEST): 22:30 UTC del 29. Restar 7 × 24 h
    // al instante cae en las 23:30 del 22 (CET), un día antes de lo debido.
    const madrugada = Date.UTC(2026, 2, 29, 22, 30);
    expect(diaISO(madrugada - 7 * 86400000)).toBe("2026-03-22");
    expect(diaISOEnDias(-7, madrugada)).toBe("2026-03-23");
    expect(diaISOEnDias(2, madrugada)).toBe("2026-04-01");
    expect(diaISOEnDias(0, madrugada)).toBe("2026-03-30");
  });
});

describe("daysLeft", () => {
  it("cuenta en el día de Madrid aunque en UTC aún sea ayer", () => {
    // 00:30 del 10 en Madrid; el cierre del 10 es hoy, no mañana.
    const ahora = Date.UTC(2026, 10, 9, 23, 30);
    expect(daysLeft("2026-11-10T13:00:00Z", ahora)).toBe(0);
    expect(daysLeft("2026-11-12", ahora)).toBe(2);
    expect(daysLeft("2026-11-09", ahora)).toBe(-1);
  });

  it("devuelve null sin fecha o con una fecha que no lo es", () => {
    expect(daysLeft(null)).toBeNull();
    expect(daysLeft("no es fecha")).toBeNull();
  });
});
