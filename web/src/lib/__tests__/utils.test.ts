/**
 * El formato exacto de cada formateador. Que ningún valor lance ni deje un `NaN`
 * en pantalla, y que sin dato salga la raya, lo prueba `utils.property.test.ts`.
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
  trimestreDe,
  truncate,
} from "@/lib/utils";

describe("cn", () => {
  it("junta cadenas, listas y condicionales, y entre dos utilidades en conflicto gana la última", () => {
    expect(cn("flex p-2", ["text-sm", null], { "font-bold": true, italic: false }, undefined, false, "p-4")).toBe(
      "flex text-sm font-bold p-4",
    );
    expect(cn()).toBe("");
  });

  it.each([
    // Sin configurar, tailwind-merge toma `text-tf-body` por un color.
    ["el color antes del tamaño", ["text-muted-foreground", "text-tf-body"], "text-muted-foreground text-tf-body"],
    [
      "un color arbitrario",
      ["font-mono text-tf-lede leading-none", "text-[hsl(var(--warning))]"],
      "font-mono text-tf-lede leading-none text-[hsl(var(--warning))]",
    ],
    ["dos pasos de la escala: gana el último", ["text-tf-meta", "text-tf-body"], "text-tf-body"],
    ["un tamaño de Tailwind detrás", ["text-tf-meta", "text-sm"], "text-sm"],
  ])("resuelve la escala tipográfica tf-* con %s", (_caso, clases, resultado) => {
    expect(cn(...clases)).toBe(resultado);
  });

  it("reconoce todos los tamaños que declara globals.css", () => {
    // Un tamaño nuevo que no entre en la configuración de `cn` se perdería junto
    // a cualquier color. `--text-campo` también cuenta: el tamaño que un
    // llamador pasa a `Input` tiene que sustituirlo.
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

describe("formatCurrency", () => {
  it.each([
    [0, "0\u00a0€"],
    [1500, "1500\u00a0€"],
    [1_000_000, "1.000.000\u00a0€"],
    [-500, "-500\u00a0€"],
    [99.99, "100\u00a0€"],
  ])("%d es %s", (valor, texto) => {
    expect(formatCurrency(valor)).toBe(texto);
  });

  it("admite otro idioma y otra moneda", () => {
    expect(formatCurrency(1000, "en-US", "USD")).toBe("$1,000");
  });
});

describe("formatCompactCurrency", () => {
  it.each([
    [0, "0\u00a0€"],
    [1_234_567, "1,2\u00a0M\u00a0€"],
    // Nunca «2,5B €»: un lector español lee billones (10¹²). Y la misma forma
    // por debajo y por encima de 10¹⁰, que CLDR escribe distinto.
    [2_922_800_000, "2,9 mil M €"],
    [11_000_000_000, "11 mil M €"],
    [-1_500_000_000, "-1,5 mil M €"],
  ])("%d es %s", (valor, texto) => {
    expect(formatCompactCurrency(valor)).toBe(texto);
  });
});

describe("formatNumber", () => {
  it.each([
    [0, "0"],
    [42, "42"],
    [-1234, "-1234"],
    [1_000_000, "1.000.000"],
    [3.14159, "3,142"],
  ])("%d es %s", (valor, texto) => {
    expect(formatNumber(valor)).toBe(texto);
  });

  it("admite otro idioma", () => {
    expect(formatNumber(1_000, "en-US")).toBe("1,000");
  });

  it.each([
    // `es-ES` deja «1038» sin separador y «417.182» con él.
    [1038, { agruparSiempre: true }, "1.038"],
    [4.25, { decimales: 1 }, "4,3"],
    [3, { decimales: 1 }, "3,0"],
    [0.1234, { decimales: 3 }, "0,123"],
    [0.5, { decimales: 2 }, "0,50"],
    [42.6, { decimales: 0 }, "43"],
    [12345.67, { decimales: 1 }, "12.345,7"],
    [1038.5, { decimales: 1, agruparSiempre: true }, "1.038,5"],
    [null, { decimales: 1 }, EMPTY],
    [Number.NaN, { decimales: 1 }, EMPTY],
  ])("%s con %o es %s", (valor, opciones, texto) => {
    expect(formatNumber(valor, "es-ES", opciones)).toBe(texto);
  });
});

describe("formatPercent", () => {
  it.each([
    [0, undefined, "0,0%"],
    [12.345, undefined, "12,3%"],
    [-5.5, undefined, "-5,5%"],
    [100, undefined, "100,0%"],
    [33.333, 2, "33,33%"],
    [42.6, 0, "43%"],
  ])("%d con %s decimales es %s", (valor, decimales, texto) => {
    expect(formatPercent(valor, decimales)).toBe(texto);
  });
});

describe("formatDate", () => {
  it.each([null, undefined, ""])("sin fecha (%j) es la raya", (fecha) => {
    expect(formatDate(fecha)).toBe(EMPTY);
  });

  // Los `Date` se construyen en hora local y valen en cualquier zona; el texto
  // ISO es medianoche UTC y lleva la suya.
  it.each<[string, Parameters<typeof formatDate>, string]>([
    ["un Date", [new Date(2024, 0, 15)], "15 ene 2024"],
    ["un texto ISO", ["2023-06-01", "es-ES", "Europe/Madrid"], "1 jun 2023"],
    ["otro idioma", [new Date(2024, 5, 1), "en-US"], "Jun 1, 2024"],
  ])("%s", (_caso, args, texto) => {
    expect(formatDate(...args)).toBe(texto);
  });
});

describe("truncate", () => {
  it.each([
    [null, undefined, ""],
    [undefined, undefined, ""],
    ["", undefined, ""],
    ["hello", 80, "hello"],
    ["a".repeat(80), undefined, "a".repeat(80)],
    ["a".repeat(81), undefined, `${"a".repeat(80)}…`],
    ["Hello, World!", 5, "Hello…"],
    ["a", 1, "a"],
    ["ab", 1, "a…"],
  ])("%j con máximo %s es %j", (texto, max, corto) => {
    expect(truncate(texto, max)).toBe(corto);
  });
});

describe("foldText", () => {
  it.each([
    ["Informática", "informatica"],
    ["Señalización", "senalizacion"],
    ["c++", "c++"],
  ])("pliega %s a %s", (texto, plegado) => {
    expect(foldText(texto)).toBe(plegado);
  });
});

describe("tiempo relativo", () => {
  it.each([
    [0.5, "hace 30 minutos"],
    [5, "hace 5 horas"],
    [72, "hace 3 días"],
  ])("%d horas es «%s»", (horas, texto) => {
    expect(formatRelativeHours(horas)).toBe(texto);
  });

  it("formatRelativeTime describe un instante pasado, y sin fecha legible da la raya", () => {
    expect(formatRelativeTime(new Date(Date.now() - 3 * 3_600_000).toISOString())).toBe("hace 3 horas");
    expect(formatRelativeTime(null)).toBe(EMPTY);
    expect(formatRelativeTime("no es una fecha")).toBe(EMPTY);
  });
});

describe("formatMonth", () => {
  it("abrevia sin el punto de «jul.»", () => {
    expect(formatMonth("2026-07")).toBe("jul");
    expect(formatMonth("2026-07", true)).toBe("jul 2026");
  });

  it("devuelve la cadena intacta si no tiene forma de mes", () => {
    expect(formatMonth("sin-fecha")).toBe("sin-fecha");
  });
});

describe("trimestreDe", () => {
  it.each([
    ["2026-Q1", "2026-01-01T00:00:00", "2026-03-31T23:59:59"],
    ["2026-Q2", "2026-04-01T00:00:00", "2026-06-30T23:59:59"],
    ["2026-Q3", "2026-07-01T00:00:00", "2026-09-30T23:59:59"],
    ["2026-Q4", "2026-10-01T00:00:00", "2026-12-31T23:59:59"],
    ["2024-Q1", "2024-01-01T00:00:00", "2024-02-29T00:00:00"],
  ])("%s va de %s a %s", (trimestre, inicio, cierre) => {
    expect([inicio, cierre].map((fecha) => trimestreDe(new Date(fecha)))).toEqual([trimestre, trimestre]);
  });

  // Vacía ordena antes que cualquier trimestre: nunca marca uno real como «con retraso».
  it.each([null, undefined, new Date("fecha-no-valida")])("devuelve cadena vacía para %s", (fecha) => {
    expect(trimestreDe(fecha)).toBe("");
  });
});

describe("días en el calendario de Madrid", () => {
  it("diaISO da el día de Madrid, no el UTC, de madrugada", () => {
    // 23:30 UTC del 9 de noviembre son las 00:30 del 10 en Madrid.
    expect(diaISO(Date.UTC(2026, 10, 9, 23, 30))).toBe("2026-11-10");
    expect(diaISO(Date.UTC(2026, 10, 9, 12, 0))).toBe("2026-11-09");
  });

  it("diaISOEnDias cuenta días de calendario y no se desvía en la madrugada tras el cambio de hora", () => {
    // 00:30 del 30 de marzo en Madrid (CEST): 22:30 UTC del 29. Restar 7 × 24 h
    // al instante cae en las 23:30 del 22 (CET), un día antes de lo debido.
    const madrugada = Date.UTC(2026, 2, 29, 22, 30);
    expect(diaISOEnDias(-7, madrugada)).toBe("2026-03-23");
    expect(diaISOEnDias(2, madrugada)).toBe("2026-04-01");
    expect(diaISOEnDias(0, madrugada)).toBe("2026-03-30");
  });

  it("daysLeft cuenta en el día de Madrid aunque en UTC aún sea ayer", () => {
    // 00:30 del 10 en Madrid; el cierre del 10 es hoy, no mañana.
    const ahora = Date.UTC(2026, 10, 9, 23, 30);
    expect(daysLeft("2026-11-10T13:00:00Z", ahora)).toBe(0);
    expect(daysLeft("2026-11-12", ahora)).toBe(2);
    expect(daysLeft("2026-11-09", ahora)).toBe(-1);
  });

  it("daysLeft devuelve null sin fecha o con una fecha que no lo es", () => {
    expect(daysLeft(null)).toBeNull();
    expect(daysLeft("no es fecha")).toBeNull();
  });
});
