import { describe, it, expect } from "vitest";
import type { LicitacionSummary } from "@/lib/api-types";
import { cierresEnVentana, filasQueCaben, fraseSinHora, plazoEnVentana, textoPlazo } from "../cola-cierre-data";
import { esNueva } from "../types";

const AHORA = Date.parse("2026-09-06T12:00:00Z");

const lic = (id: string, limite: string | null) => ({ id_externo: id, fecha_limite: limite }) as LicitacionSummary;
const enHoras = (id: string, horas: number) => lic(id, new Date(AHORA + horas * 3_600_000).toISOString());

// 00:10 del 7 en Madrid; en UTC todavía es 6.
const MADRUGADA = Date.parse("2026-09-06T22:10:00Z");
it.each([
  [
    "redondea hacia abajo: un plazo que se agota no regala tiempo",
    "2026-09-06T21:50:00Z",
    AHORA,
    { dias: 0, horas: 9 },
  ],
  ["con la hora ya pasada sale de la cola", "2026-09-06T11:59:00Z", AHORA, null],
  ["se abstiene sin fecha", null, AHORA, null],
  ["se abstiene sin el campo", undefined, AHORA, null],
  ["se abstiene con una fecha ilegible", "mañana por la tarde", AHORA, null],
  ["sin hora publicada, ayer ya cerró", "2026-09-05", AHORA, null],
  ["sin hora publicada cuenta por días", "2026-09-06", AHORA, { dias: 0, horas: null }],
  ["sin hora publicada llega a pasado mañana", "2026-09-08", AHORA, { dias: 2, horas: null }],
  ["sin hora publicada no pasa de ahí", "2026-09-09", AHORA, null],
  ["una medianoche sin zona es una fecha sola", "2026-09-06T00:00:00", AHORA, { dias: 0, horas: null }],
  ["de madrugada, el día anterior ya cerró en España", "2026-09-06", MADRUGADA, null],
  ["de madrugada, hoy es el día español", "2026-09-07", MADRUGADA, { dias: 0, horas: null }],
  ["de madrugada, con hora manda el instante", "2026-09-06T22:30:00+00:00", MADRUGADA, { dias: 0, horas: 0 }],
])("plazoEnVentana: %s", (_caso, limite, ahora, plazo) => {
  expect(plazoEnVentana(limite, ahora)).toEqual(plazo);
});

it.each([
  [{ dias: 0, horas: 5 }, "5 h"],
  [{ dias: 0, horas: 0 }, "menos de 1 h"],
  [{ dias: 0, horas: null }, "hoy"],
  [{ dias: 1, horas: null }, "mañana"],
  [{ dias: 2, horas: null }, "pasado mañana"],
])("textoPlazo: %j se dice «%s»", (plazo, texto) => {
  expect(textoPlazo(plazo)).toBe(texto);
});

it("fraseSinHora cuenta por día lo que el reloj no puede situar", () => {
  const [conHora, hoy, manana] = [
    { dias: 0, horas: 3 },
    { dias: 0, horas: null },
    { dias: 1, horas: null },
  ];
  expect(fraseSinHora([hoy, hoy, manana])).toBe("2 hoy y 1 mañana, sin hora publicada");
  expect(fraseSinHora([conHora, hoy, manana])).toBe("1 más hoy y 1 mañana, sin hora publicada");
  expect(fraseSinHora([conHora])).toBeNull();
});

describe("cierresEnVentana", () => {
  it("ordena por plazo ascendente, y descarta las que no lo traen o pasan de 48 h", () => {
    // La petición corta por día y trae algún cierre de más allá de la ventana.
    const items = [enHoras("C", 48), lic("SIN", null), enHoras("FUERA", 48.1), enHoras("A", 9), enHoras("B", 24)];
    expect(cierresEnVentana(items, AHORA).map((f) => [f.id, f.horas])).toEqual([
      ["A", 9],
      ["B", 24],
      ["C", 48],
    ]);
  });

  it("lo que no trae hora va al final de su día, no el primero", () => {
    const items = [enHoras("MAÑANA", 20), lic("HOY", "2026-09-06"), enHoras("TARDE", 5)];
    expect(cierresEnVentana(items, AHORA).map((f) => f.id)).toEqual(["TARDE", "HOY", "MAÑANA"]);
  });

  it("cae a un guion cuando falta el órgano, y no a «undefined»", () => {
    expect(cierresEnVentana([enHoras("X", 24)], AHORA)[0]).toMatchObject({ organo: "—", titulo: "X" });
  });
});

const CORTE = "2026-09-01T10:00:00Z";
it.each([
  ["publicada después del corte", "2026-09-02T00:00:00Z", CORTE, true],
  // El backend cuenta con `>=`: marcar con `>` dejaría fuera una fila que contó.
  ["publicada en el corte", CORTE, CORTE, true],
  ["publicada antes del corte", "2026-08-31T23:59:00Z", CORTE, false],
  ["sin corte", "2026-09-02T00:00:00Z", null, false],
  ["con el corte sin llegar", "2026-09-02T00:00:00Z", undefined, false],
  ["con la publicación ilegible", "no es una fecha", CORTE, false],
  ["con el corte ilegible", "2026-09-02T00:00:00Z", "tampoco", false],
  ["sin publicación", null, CORTE, false],
])("esNueva: %s", (_caso, publicada, corte, esperado) => {
  expect(esNueva(publicada, corte)).toBe(esperado);
});

it.each([
  [240, 6],
  [279, 6], // una fila a medias no se pinta
  [120, 4], // el mínimo: lo que se ve en un teléfono
  [0, 4],
])("filasQueCaben: en %i px entran %i filas de 40", (alto, filas) => {
  expect(filasQueCaben(alto)).toBe(filas);
});
