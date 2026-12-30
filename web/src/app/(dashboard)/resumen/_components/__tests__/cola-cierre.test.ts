import { describe, it, expect } from "vitest";
import type { LicitacionSummary } from "@/lib/api-types";
import { filasQueCaben, horasEnVentana, horasRestantes, proximasACerrar } from "../cola-cierre-data";
import { esNueva } from "../types";

const AHORA = Date.parse("2026-09-06T12:00:00Z");

const lic = (id: string, limite: string | null) => ({ id_externo: id, fecha_limite: limite }) as LicitacionSummary;
const enHoras = (id: string, horas: number) => lic(id, new Date(AHORA + horas * 3_600_000).toISOString());

it.each([
  ["redondea hacia abajo: un plazo que se agota no regala tiempo", "2026-09-06T21:50:00Z", 9],
  ["no baja de cero aunque el cierre ya haya pasado", "2026-09-05T12:00:00Z", 0],
  ["se abstiene sin fecha", null, null],
  ["se abstiene sin el campo", undefined, null],
  ["se abstiene con una fecha ilegible", "mañana por la tarde", null],
])("horasRestantes %s", (_caso, limite, horas) => {
  expect(horasRestantes(limite, AHORA)).toBe(horas);
});

describe("proximasACerrar", () => {
  it("ordena por plazo ascendente, no por el orden en que llegan, y descarta las que no lo traen", () => {
    const filas = proximasACerrar([enHoras("C", 48), lic("SIN", null), enHoras("A", 9), enHoras("B", 24)], AHORA);
    expect(filas.map((f) => [f.id, f.horas])).toEqual([
      ["A", 9],
      ["B", 24],
      ["C", 48],
    ]);
  });

  it("recorta a las que caben, cuatro si no se dice otra cosa", () => {
    const muchas = Array.from({ length: 9 }, (_, i) => enHoras(`L${i}`, i + 1));
    expect(proximasACerrar(muchas, AHORA)).toHaveLength(4);
    expect(proximasACerrar(muchas, AHORA, 2).map((f) => f.id)).toEqual(["L0", "L1"]);
  });

  it("cae a un guion cuando falta el órgano, y no a «undefined»", () => {
    expect(proximasACerrar([enHoras("X", 24)], AHORA)[0]).toMatchObject({ organo: "—", titulo: "X" });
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

it("horasEnVentana coloca todas las traídas, menos lo que pasa de 48 h y lo que no tiene fecha", () => {
  // La petición corta por día y trae algún cierre de más allá de la ventana.
  const items = [1, 2, 3, 4, 5, 47, 49].map((h) => enHoras(`H${h}`, h));
  expect(horasEnVentana([...items, lic("SIN", null)], AHORA)).toEqual([1, 2, 3, 4, 5, 47]);
});

it.each([
  [240, 6],
  [279, 6], // una fila a medias no se pinta
  [120, 4], // el mínimo: lo que se ve en un teléfono
  [0, 4],
])("filasQueCaben: en %i px entran %i filas de 40", (alto, filas) => {
  expect(filasQueCaben(alto)).toBe(filas);
});
